"""The landing page: point it at a dataset, get a metadata record.

This is the tool as someone who wants metadata uses it. They have a folder — tables,
a codebook, a README — and a standard to fill; they do not have a view about catalog
resolution, source types or quote grounding, and should not need one to get an
answer. So this page asks three questions, runs the whole path, and shows the results:
the record — what was filled, where each value came from, and what is missing — its
metadata, and each stage's file beside them, a tab each, as the Result viewer shows
them once downloaded.

The stages are still there — the run reports its progress as it passes through them —
but as progress, not as pages to visit. Everything a stage can be tuned by lives on the
**Modules** page, which is where you go when you want to know *why* the pipeline did
what it did, or to change it.

One technical fact cannot be hidden, and the page states it plainly rather than
failing later: reading the values needs a model, because deciding which source answers
a field is a judgement, and without one the sources are the best lexical guesses and
nothing rejected the rest.
"""

from __future__ import annotations

import io
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import streamlit as st
from rich.console import Console

from demo import navigation, run_results, workspace, workspace_folders
from demo import settings as pipeline_settings
from demo.settings import PipelineSettings
from demo.components.bundle_controls import choose_bundle, pick_bundle
from demo.components import runner
from demo.components.downloads import format_picker
from demo.components.console_view import console_html, recording_console, render_console_html
from demo.components.kept_values import choose, keep, starting, starting_index
from demo.components.result_tabs import TABS, render_result_tabs
from demo.components.run_metrics import render_run_metrics
from demo.pages import (
    catalog_resolver,
    data_explorer,
    external_lookup,
    extraction,
    field_router,
    modules,
    standard_viewer,
)
from metasource.cli.external_lookup import LookupRun
from metasource.cli.options import console_log
from metasource.config import named_endpoint
from metasource.extract import UnjudgedRouting
from metasource.llm_calls import calls_so_far
from metasource.llm_roles import ROLES
from metasource.pipelines import (
    DEFAULT_BUNDLE,
    DEFAULT_STANDARD,
    build_arbiter,
    build_judges,
    build_readers,
    build_term_chooser,
    extract,
    look_up,
    resolve_directory,
    route,
)
from metasource.pipelines.field_driven import FieldDrivenRun
from metasource.result_files import (
    TIME_FORMAT,
    dataset_file_name,
    described,
    filled,
    looked_up,
    routed,
    run_artifacts,
    run_metrics,
)
from metasource.standards import read_standard

KEY = "pipeline"

#: Where this page keeps its last run.
OUTPUT_KEY = f"{KEY}.output"

#: Whether a run shows its terminal while it runs.
DEBUG_KEY = f"{KEY}.debug"

#: Every stage's result in one file, after the dataset's name (:func:`dataset_file_name`).
RESULTS_FILE = "results.zip"


def open_on(*, bundle: Optional[Path] = None, standard: Optional[str] = None) -> None:
    """Pick ``bundle`` or ``standard`` for the next run, switching to this page — the
    Data explorer's and the Standard viewer's way back."""
    if bundle is not None:
        choose_bundle(KEY, bundle)
    if standard is not None:
        choose(f"{KEY}.standard", standard)
    navigation.go_to("pipeline")


def last_run() -> Optional[FieldDrivenRun]:
    """What this page last produced, or ``None`` before a run has succeeded."""
    return (st.session_state.get(OUTPUT_KEY) or {}).get("result")


def main() -> None:
    """Render the page: the three questions, the run, and the record."""

    bundle, standard, debug = _ask()
    # Every model and threshold the run uses, collapsed: the three questions above are
    # what the page asks, and this is the same answers in full. It sits on the page
    # that *runs* the pipeline, so nothing a run depends on is set somewhere else.
    settings = pipeline_settings.render()

    # A run goes on a thread, so Extract metadata is a Stop button while one is in
    # flight, and the stages report themselves as they pass (demo/components/runner.py).
    started = _render_actions(runner.running(KEY))
    if runner.running(KEY) is None:
        # Where the last run's results went, under the buttons that made and offer them.
        _render_saved((st.session_state.get(OUTPUT_KEY) or {}).get("saved"))
    finished = runner.watch(KEY, stop=False)

    if started:
        started = _inputs_ready(bundle, standard)
    if started:
        # The last run's results go with it: left below a run in flight, they read as
        # this run's.
        st.session_state.pop(OUTPUT_KEY, None)
        console = recording_console() if debug else None
        runner.start(
            lambda report: _stages(bundle, standard, settings, report, console),
            key=KEY, label="Reading your dataset", console=console,
        )
        st.rerun()
    if finished is not None:
        output = _outcome(finished, standard)
        if output["result"] is not None:
            with st.spinner("Saving the results…"):
                output["saved"] = run_results.save(output["result"], _metrics(output),
                                                   output["finished"])
        st.session_state[OUTPUT_KEY] = output
        # The buttons above were drawn while the run was still in flight — Stop, and
        # the download greyed out: once more, to start a run and offer this one's results.
        st.rerun()

    # While a run is in flight there is nothing below the progress: the last run's
    # results were dropped when it started.
    if runner.running(KEY) is None:
        _render_output(st.session_state.get(OUTPUT_KEY))


def _inputs_ready(bundle: Path, standard: str) -> bool:
    """Check the dataset and the standard against their remote storage, when they are
    in one, just before a run reads them: what changed there is fetched, and one no
    longer there stops the run from starting. Whether both are ready."""
    problem = workspace_folders.ready(bundle, check=True)
    if problem:
        st.error(problem)
        return False
    return workspace.standard_ready(standard, check=True)


def _render_actions(job: Optional[runner.Job]) -> bool:
    """**Extract metadata** — **Stop** while ``job`` is in flight — and beside it the
    way into the last run on the Modules page and its results to download in the format
    picked, both greyed out until a run has finished. Whether a run was asked for."""
    start, inspect, download, pick = st.columns([2, 1, 1, 1], vertical_alignment="bottom")
    with pick:
        fmt = format_picker(KEY)
    finished = None if job is not None else st.session_state.get(OUTPUT_KEY)
    _inspect_button(inspect, finished)
    _download_results(download, finished, fmt)
    if job is not None:
        runner.stop_button(job, key=KEY, where=start, type="primary", width="stretch")
        return False
    return start.button(
        "Extract metadata", type="primary", width="stretch", key=f"{KEY}.run"
    )


# ---------------------------------------------------------------------------
# The three questions
# ---------------------------------------------------------------------------


def _ask() -> tuple[Path, str, bool]:
    """Which files, which standard, and whether a model may read the prose — and with
    one, whether to show the run's terminal as it runs (Debug).

    Whether to use a model is not returned: the switch is a view of the panel's
    settings, which the run is given whole."""
    with st.container(border=True):
        files, target, model = st.columns([1.2, 1.2, 1.4], gap="medium")
        with files:
            bundle = _bundle_picker()
        with target:
            standard = _standard_picker()
        with model:
            debug = _model_choice(standard)
    return bundle, standard, debug


def _bundle_picker() -> Path:
    """The folder to read, and the way to see its files as the run will read them. A
    dataset is a folder; nothing here asks about file roles."""
    st.markdown("**Your dataset**")
    bundle = pick_bundle(
        f"{KEY}.bundle", "Folder", default=DEFAULT_BUNDLE,
        help="A folder of tables — CSV files, text files of delimited columns, or "
             "workbooks — with the documents that describe them: a codebook, a README. "
             "Which file is which is worked out from its contents.",
    )
    if st.button("Open in Data explorer", key=f"{KEY}.explore",
                 help="See each file of this folder as the run will read it."):
        data_explorer.open_on(bundle)
    return bundle


def _standard_picker() -> str:
    """The metadata standard to fill, and the way to read its fields — they are what
    the run goes looking for."""
    st.markdown("**Metadata standard**")
    options, key = workspace.standard_choices(), f"{KEY}.standard"
    standard = keep(key, st.selectbox(
        "Standard", options, index=starting_index(key, options, DEFAULT_STANDARD) or 0,
        key=key, format_func=workspace.standard_label,
        help="The schema to fill. Its fields are the queries: the run looks for what "
             "answers each one. Your own standard is a YAML file, uploaded or fetched "
             "through Data storage, top right.",
    ))
    workspace.standard_ready(standard, picked_by=key)
    if st.button("Open in Standard viewer", key=f"{KEY}.view_standard",
                 help="See the fields this standard asks for."):
        standard_viewer.open_on(standard)
    return standard


def _looked_up(standard: str) -> list[str]:
    """The fields ``standard`` looks up — in a public registry, or in a vocabulary; none
    for one that cannot be read, which the run itself then says."""
    try:
        fields = read_standard(standard).fields
    except ValueError:
        return []
    return [spec.path for spec in fields if spec.lookup is not None or spec.vocabulary]


def _model_choice(standard: str) -> bool:
    """Whether to use a language model — the one technical choice left on this page —
    and, under it, whether to look ``standard``'s fields up in public registries and
    ontologies (:func:`demo.settings.render_lookup_switch`), greyed out for a standard
    that looks nothing up.

    It is one question standing for the panel's three stage switches, and a view of them
    rather than a rival to them (:func:`demo.settings.render_model_switch`), so turning
    it off here turns all three off there. The caption says what each answer gets you.
    With a model on, it also asks how many calls the field router issues at once — a view
    of the panel's setting too (:func:`demo.settings.render_concurrent_calls`) — beside
    the switch, level with the other two questions' pickers. **Debug**, between them,
    asks for the run's terminal; it is what this returns, and is off without a model.
    """
    st.markdown("**Language model and lookups**")
    configured = _model_configured()
    switch, calls = st.columns(2, vertical_alignment="bottom")
    with switch:
        use_model = pipeline_settings.render_model_switch(
            key=f"{KEY}.model", configured=configured
        )
    if use_model:
        with calls:
            # Only the field router issues calls concurrently; with its model off this
            # changes nothing, and says so by being greyed out.
            pipeline_settings.render_concurrent_calls(
                disabled="field router" not in pipeline_settings.llm_stages_on()
            )
    lookup, debug_switch = st.columns(2, vertical_alignment="bottom")
    with lookup:
        pipeline_settings.render_lookup_switch(disabled=not _looked_up(standard))
    with debug_switch:
        debug = keep(DEBUG_KEY, st.checkbox(
            "Debug", value=starting(DEBUG_KEY, False), key=DEBUG_KEY, disabled=not use_model,
            help="Show the run's terminal while it runs: each stage as it starts, and "
                 "every model call as it is made — the prompt, the answer, or the error. "
                 "Without a model there are no calls to show.",
        ))
    if use_model and not configured:
        st.caption(":orange[No model configured:] name `llm.endpoint` and `llm.model` in "
                   "`settings/default.yaml`.")
    elif use_model:
        on = pipeline_settings.llm_stages_on()
        where = ("" if len(on) == len(pipeline_settings.LLM_STAGES)
                 else f" For the {' and '.join(on)} only; the settings below set each stage.")
        st.caption(f"Model: {_models_in_use()}.{where}")
    return use_model and debug


def _models_in_use() -> str:
    """The model the run uses, named plainly — or, when the roles differ, where to look."""
    settings = pipeline_settings.current()
    used = {(m.model, m.endpoint) for m in (settings.model_for(r.key) for r in ROLES)}
    if len(used) == 1:
        model, endpoint = used.pop()
        return f"`{model}` on `{endpoint}`"
    return "a model per role (see the settings below)"


def _model_configured() -> bool:
    """Has every LLM role an endpoint to call, and a model to ask for? Either missing
    fails mid-run, so it is asked here."""
    settings = pipeline_settings.current()
    for r in ROLES:
        model = settings.model_for(r.key)
        try:
            endpoint = named_endpoint(model.endpoint)
        except ValueError:              # named, but not defined in .env
            return False
        if not (endpoint.base_url and model.model):
            return False
    return True


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _outcome(job: runner.Job, standard: str) -> dict[str, Any]:
    """What the finished run came to, in the shape the page below reads.

    Three endings, and they are not the same thing: it finished, somebody stopped it,
    or it refused to read values from a routing no judge decided.
    """
    kept = {"llm_calls": job.llm_calls, "standard": standard,
            "terminal": console_html(job.console) if job.console is not None else None,
            "finished": datetime.now()}
    if job.stopped:
        return {"result": None, "error": "stopped", **kept}
    if job.error:
        return {"result": None, "error": job.error, **kept}
    unjudged = job.result is not None and job.result.record is None
    return {"result": job.result, "error": "unjudged" if unjudged else None, **kept}


def _stages(
    bundle: Path, standard: str, settings: PipelineSettings, report: runner.Report,
    console: Optional[Console] = None,
) -> FieldDrivenRun:
    """The stages, each reporting the progress it is making: the external lookup only
    when its switch is on.

    This is :func:`metasource.pipelines.run` with its steps narrated. It is spelled out
    rather than called because the narration is the point: the stages stay visible as
    progress even though they are not visible as pages.

    It runs on the runner's worker thread, so it reports through ``report`` rather than
    writing to the page — drawing is the watching script's job, and Streamlit elements
    belong to the thread that owns the script. ``settings`` are the panel's, which the
    switch above it is a view of: each stage runs its LLM roles when its own switch is
    on, each role on the model the panel gives it.

    With ``console`` (Debug), each step is printed there too, and every model call the
    roles make — the prompt, then the answer or the error — as it is made.
    """
    log = console_log(console) if console is not None else None

    def tell(line: str) -> None:
        report(line)
        if console is not None:
            console.print(line.replace("**", ""), highlight=False)

    tell("**Describing the columns** — from codebooks, glossaries and the values themselves.")
    models = settings.models
    seconds: dict[str, float] = {}
    calls: dict[str, int] = {}
    started, counted = time.monotonic(), calls_so_far()
    resolved = resolve_directory(bundle, readers=build_readers(
        enabled=settings.run("resolve", "llm"), models=models, log=log))
    seconds["resolve"], started = time.monotonic() - started, time.monotonic()
    counted = _count_since(calls, "resolve", counted)
    tell(f"… {described(resolved)}.")

    tell("**Finding what answers each field** — a column, a computation, or a sentence.")
    judges = build_judges(
        enabled=settings.run("route", "llm"), batch=settings.run("route", "llm_batch"),
        workers=settings.run("route", "llm_workers"), models=models, log=log,
    )
    field_plan = route(resolved, standard, judges=judges)
    seconds["route"], started = time.monotonic() - started, time.monotonic()
    counted = _count_since(calls, "route", counted)
    tell(f"… {routed(field_plan)}.")

    tell("**Reading the values** — from those sources, and no others.")
    try:
        record = extract(
            field_plan, resolved, standard,
            arbiter=build_arbiter(
                enabled=settings.run("extract", "llm"), models=models, log=log
            ).arbiter,
        )
        seconds["extract"], started = time.monotonic() - started, time.monotonic()
        _count_since(calls, "extract", counted)
        tell(f"… {filled(record)}.")
    except UnjudgedRouting:
        # Not a failure, and not the end of what was found: the columns and the sources
        # are still worth keeping, and are what the page offers to show instead.
        tell("… not read — see below.")
        record = None
    lookups = None
    if record is not None and settings.run("external_lookup", "run"):
        tell("**Looking up in public registries** — linking values to their entries, "
             "and filling or checking the fields taken from them.")
        chooser = build_term_chooser(
            enabled=settings.run("external_lookup", "llm"), models=models, log=log
        ).chooser
        lookups = look_up(record, standard, chooser=chooser)
        seconds["external-lookup"] = time.monotonic() - started
        tell(f"… {looked_up(lookups)}.")
    return FieldDrivenRun(resolved, field_plan, standard, record, seconds, calls,
                          lookups=lookups)


def _count_since(calls: dict[str, int], stage: str, before: int | None) -> int | None:
    """Record the model calls ``stage`` made — those counted since ``before`` — and
    return the count now, for the next stage to start from."""
    now = calls_so_far()
    if now is not None and before is not None:
        calls[stage] = now - before
    return now


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


def _render_output(output: Optional[dict[str, Any]]) -> None:
    """The results, a tab per file, or why there are none."""
    if output is None:
        return

    if output["error"] == "stopped":
        st.info("Run stopped. Nothing was kept from it.")
    elif output["error"] == "unjudged":
        _render_run_metrics(output)
        _render_unjudged(output["result"])
    elif output["error"]:
        st.error(output["error"])
    elif output["result"] is not None and output["result"].record is not None:
        _render_run_metrics(output)
        _render_results(output["result"])
    _render_terminal(output.get("terminal"), failed=bool(output["error"]) and
                     output["error"] not in ("stopped", "unjudged"))


def _render_terminal(html: Optional[str], *, failed: bool) -> None:
    """What the run printed with Debug on, as it was shown while it ran — open under a
    run that failed, where it says what led up to the failure."""
    if html:
        with st.expander("Terminal", expanded=failed, icon=":material/terminal:"):
            render_console_html(html)


def _render_results(run: FieldDrivenRun) -> None:
    """The files **Download results** holds, a tab each, as the Result viewer shows them
    once downloaded — so the answer here and its files read the same."""
    record = run.record
    render_result_tabs(
        {
            "record": record.to_dict() if record is not None else None,
            "plan": run.field_plan.to_dict(),
            "catalog": run.resolved.to_dict(),
            "metadata": record.metadata() if record is not None else None,
            "extracted": run.extracted.to_dict() if run.extracted is not None else None,
            "external_lookups": run.lookups.to_dict() if run.lookups is not None else None,
        },
        key=f"{KEY}.results",
        missing=lambda name: (
            "No external lookups: switch on **Look up in public registries** to ask them."
            if name == "external_lookups" and record is not None
            else f"No {TABS[name].lower()}: the values were not read."),
        file_names={name: dataset_file_name(run.resolved.root, f"{name}.json")
                    for name in TABS},
    )


def _render_saved(saved: Optional[run_results.Saved]) -> None:
    """Where the last run's results were saved, in a box of its own under the buttons;
    a warning when they were not, or will not last."""
    if saved is None:
        return
    if saved.problem:
        st.warning(f"These results are not saved: {saved.problem}. Download them, or "
                   "set a Results folder on Data storage.", icon=":material/warning:")
    elif not saved.lasting:
        st.warning(f"Saved in `{saved.where}`, which is deleted when you log out. "
                   "Download them, or set a Results folder on a remote storage.",
                   icon=":material/warning:")
    else:
        st.success(f"Results saved in `{saved.where}`", icon=":material/cloud_done:")


def _metrics(output: dict[str, Any]) -> dict[str, Any]:
    """How the run went, and what it was made from by place, as ``<dataset>_run.json``
    saves them (:func:`demo.run_results.inputs_of`)."""
    run = output["result"]
    return {**run_metrics(run, output.get("llm_calls") or 0),
            run_results.INPUTS: run_results.inputs_of(run.resolved.root,
                                                      output.get("standard") or "")}


def _render_run_metrics(output: dict[str, Any]) -> None:
    """What the record filled and how well, how long the run took and how many model
    calls it made — in all, and by stage, with what each stage came to."""
    run = output.get("result")
    if run is not None:
        render_run_metrics(run_metrics(run, output.get("llm_calls") or 0), run.record)


def _render_unjudged(run: FieldDrivenRun) -> None:
    """The run that stopped on purpose, said as a choice rather than as a failure."""
    st.warning(
        "**The sources were found, but the values were not read.** Deciding which "
        "source answers a field is a judgement, and without a model the sources are "
        "only the best word-for-word matches, with nothing rejecting the rest. "
        "Filling a record from those would give every wrong value a citation.\n\n"
        "Tick **Use LLM** and run again, or **Inspect in Modules** to see what was "
        "found for each field.",
        icon="⚠️",
    )
    _render_results(run)


def _download_results(where: Any, output: Optional[dict[str, Any]], fmt: str) -> None:
    """One zip of what the three module pages would each produce, and how the run went,
    built on click; greyed out without a run to download. Its files are in a folder
    named after the dataset and the time the run finished, as the zip is, so each run's
    results unzip into a folder of their own — the folder the Result viewer opens."""
    run = (output or {}).get("result")
    folder = results_folder(run, (output or {}).get("finished"))
    where.download_button(
        "Download results",
        data=(lambda: all_results(run, fmt, _metrics(output), folder=folder))
        if run is not None else b"",
        file_name=f"{folder}.zip",
        mime="application/zip", key=f"{KEY}.download_results", width="stretch",
        type="primary", disabled=run is None,
        # Nothing on the page changes for a download, so it does not rerun it.
        on_click="ignore",
        help="Every stage's result in one zip: the catalog, the field plan, what the "
             "files say, what the registries said when they were asked, and the final "
             "record with its metadata once values are read — and how the run went, "
             "its time and model calls. As JSON, each is ready for the next command, "
             "`metasource route --catalog`, `metasource extract --plan` and "
             "`metasource external-lookup --extracted`, and for the Result viewer. Ready once a run has finished; greyed out while one "
             "is in progress.",
    )


def results_folder(run: Optional[FieldDrivenRun], finished: Optional[datetime]) -> str:
    """The name a run's results are downloaded under: ``<dataset>_results_<finished>``,
    so two runs on one dataset are two folders, in the order they ran."""
    name = dataset_file_name(run.resolved.root if run else None, RESULTS_FILE)
    name = name.removesuffix(".zip")
    return f"{name}_{finished:{TIME_FORMAT}}" if finished is not None else name


def all_results(
    run: FieldDrivenRun, fmt: str = "JSON", metrics: Optional[dict[str, Any]] = None,
    *, folder: Optional[str] = None,
) -> bytes:
    """Every stage's result in ``fmt``, zipped, each under the name its page gives it,
    in ``folder`` when one is named: the files :func:`~metasource.result_files.run_artifacts`
    lists for the run."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for artifact in run_artifacts(run, metrics):
            name = dataset_file_name(run.resolved.root, artifact.file_name(fmt))
            archive.writestr(f"{folder}/{name}" if folder else name, artifact.text(fmt))
    return buffer.getvalue()


def _inspect_button(where: Any, output: Optional[dict[str, Any]]) -> None:
    """The way from an answer to why it is that answer: the run opened on the Modules
    page. Greyed out without a run that resolved and routed."""
    if where.button(
        "Inspect in Modules", key=f"{KEY}.inspect", width="stretch", type="primary",
        disabled=(output or {}).get("result") is None,
        help="See how the run got there — every column's meaning and its evidence, what "
             "was considered for each field and rejected, and every setting — on the "
             "Modules page, a stage at a time. Ready once a run has finished.",
    ):
        _hand_over()
        modules.open_module("Catalog resolver")


def _hand_over() -> None:
    """Publish this run where the module pages look for theirs.

    A module page reads its upstream's last run from session state, so handing the
    artifacts over is all it takes for the debugging view to open on the run that was
    just made rather than on nothing.
    """
    output = st.session_state.get(OUTPUT_KEY) or {}
    run = output.get("result")
    if run is None:
        return
    # Each module's form says what its result was run with, so it opens on this run's
    # folder, sources, standard and settings rather than on what it was last left at.
    catalog_resolver.start_form_on(run.resolved.root)
    field_router.start_form_on(run.standard)
    extraction.start_form_on_settings()
    # A run that stopped before reading the values still resolved and routed, and those
    # are exactly what someone clicking through to the modules wants to look at.
    blank = {"html": "", "text": "", "error": None, "dataset": run.resolved.root}
    seconds, calls = run.seconds, run.llm_calls

    def stage(name: str) -> dict[str, Any]:
        """A module page's own share: its stage's time, and its stage's model calls."""
        return {"seconds": seconds.get(name), "llm_calls": calls.get(name, 0)}

    st.session_state[catalog_resolver.OUTPUT_KEY] = {
        **blank, "result": run.resolved, "command": "metasource resolve", **stage("resolve"),
    }
    st.session_state[field_router.OUTPUT_KEY] = {
        **blank, "result": run, "command": "metasource route", **stage("route"),
    }
    if run.record is not None:
        st.session_state[extraction.OUTPUT_KEY] = {
            **blank, "result": run, "command": "metasource extract", **stage("extract"),
        }
    if run.lookups is not None:
        external_lookup.start_form_on_settings()
        st.session_state[external_lookup.OUTPUT_KEY] = {
            **blank, "result": LookupRun(run.extracted, run.lookups, run.record),
            "command": "metasource external-lookup", **stage("external-lookup"),
        }


if __name__ == "__main__":
    main()

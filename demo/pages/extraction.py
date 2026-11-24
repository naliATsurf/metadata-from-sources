"""Streamlit page for the extraction example.

Read the routed plan into a record where every value cites its evidence. It extracts
what the field router page last routed — the plan and the resolution handed on in
memory, not routed again — or a plan and a catalog saved earlier
(:mod:`demo.components.stage_input`), so extraction can be tried on its own.

Two things are statements rather than choices, because the routing already settled
them: *which* routing is extracted, and which standard it was routed for. Extracting a
plan against a different standard would fill fields nobody routed, so the command
refuses it and the page does not offer it. What is left to choose is how values that
disagree are settled: in code alone, or with the arbiter for what code could not.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from demo import settings as pipeline_settings
from demo import workspace
from demo.components.arg_form import Defaults
from demo.components.downloads import format_picker, offer_download
from demo.components.example_runner import render_last_output, run_example
from demo.components.kept_values import forget, starting
from demo.components.record_view import render_record_view
from demo.components.stage_input import THIS_SESSION, Picked, pick_input, read_json_or_yaml
from demo.components.viewer_links import render_viewer_links
from demo.pages import catalog_resolver, field_router
from metasource.cli import extract as extract_command
from metasource.cli.options import model_groups
from metasource.extract import MetadataRecord
from metasource.llm_roles import named
from metasource.result_files import extracted_artifact
from metasource.pipelines.field_driven import FieldDrivenRun
from metasource.router import FieldPlan, ResolvedBundle
from metasource.standards import read_standard

KEY = "extraction"
TITLE = "Extraction"

#: Where this page's last run is kept, and so where the landing page looks for it.
OUTPUT_KEY = f"{KEY}.output"


def last_record() -> tuple[MetadataRecord, str] | None:
    """The record this page last produced, and the command that produced it.

    ``None`` until a run has succeeded in this session.
    """
    output = st.session_state.get(OUTPUT_KEY) or {}
    result = output.get("result")
    if result is None or result.extracted is None:
        return None
    return result.extracted, output["command"]


#: Where the page keeps where its plan, and its catalog, come from.
PLAN_KEY, CATALOG_KEY = f"{KEY}.plan_input", f"{KEY}.catalog_input"


def main() -> None:
    """Render the extraction page."""
    st.title(TITLE)
    upstream = field_router.last_routing()
    plan = pick_input(
        PLAN_KEY, what="plan", upstream=upstream[1] if upstream else None,
        upstream_name="Field router",
        patterns=("*plan*.json", "*plan*.yaml", "*plan*.yml"),
        read=lambda text: FieldPlan.from_dict(read_json_or_yaml(text)),
    )
    if plan is None:
        return
    field_plan = plan.value
    if upstream is not None and plan.path is None and field_plan is upstream[1]:
        # This session's routing comes with the resolution it was routed over.
        resolved, standard, preceding = upstream[0], upstream[2], upstream[3]
        catalog = None
    else:
        catalog = pick_input(
            CATALOG_KEY, what="catalog", upstream=upstream[0] if upstream else None,
            upstream_name="Field router", patterns=("*catalog*.json",),
            read=lambda text: ResolvedBundle.from_dict(read_json_or_yaml(text)),
            beside=plan.path,
        )
        if catalog is None:
            return
        resolved, preceding = catalog.value, None
        if workspace.outside([resolved.root, *resolved.tables, *resolved.codebooks,
                              *resolved.documents]):
            st.error("This catalog names files outside the workspace, so it is not read "
                     "here. Upload its dataset and resolve it again.")
            return
        standard = standard_routed_for(field_plan)
        if standard is None:
            st.error(f"No standard in the workspace is the one this plan was routed "
                     f"for ({field_plan.schema_name}).")
            return
    render_viewer_links(f"{KEY}.viewers", bundle=resolved.root, standard=standard,
                        saved=plan.path or (catalog.path if catalog is not None else None))
    settings = pipeline_settings.current()
    run_example(
        extract_command,
        key=KEY,
        script="metasource extract",
        title="",
        intro=(
            "Read every routed field from the sources its routing names, and no "
            "others. What the evidence does not give is left empty and said to be: "
            "a required field left empty, and a field whose evidence did not settle, "
            "are what this bundle cannot answer."
        ),
        overrides={
            "catalog": _routing_input(resolved, field_plan, catalog),
            # The plan is handed on in memory; on the command line it is the file it
            # was read from, or the one `metasource route` saved, this flag's default.
            "plan": lambda action, key: plan.path,
            "standard": _standard_statement(standard),
            # Writing a file is a command-line act; the page offers a download instead.
            "out": lambda action, key: None,
        },
        defaults=Defaults(
            settings.extraction_arguments(),
            token=settings.token(),
            note=pipeline_settings.FORM_NOTE,
        ),
        inputs={"resolved": resolved, "field_plan": field_plan},
        preceding_command=preceding,
        render=_render,
        dataset=resolved.root,
        layout=[["Input", "Metadata standard", "Settling"],
                model_groups("extract")],
        enabled_by={group: "llm" for group in model_groups("extract")},
    )


def standard_routed_for(field_plan: FieldPlan) -> str | None:
    """The standard in the workspace a plan was routed for, by the name the plan
    records it as."""
    for name in workspace.standard_choices():
        try:
            if read_standard(name).schema_name == field_plan.schema_name:
                return name
        except (ValueError, OSError):    # not a standard, or not fetched from Nextcloud
            continue
    return None


def _routing_input(resolved, field_plan: FieldPlan, catalog: Picked | None):
    """The ``--catalog`` widget: not a choice, a statement of what will be extracted.

    It states the *routing* as well, because that is what extraction actually reads;
    the resolution is there to open the files the routing points into.
    """
    def widget(action, key) -> Path:
        coverage = field_plan.coverage()
        st.markdown(f"**Routing** — `{resolved.root.name}`")
        st.caption(
            f"From {'the field router' if catalog is None else 'saved files'}: "
            f"{coverage['routed']}/{coverage['total']} fields "
            f"routed over {_count(len(resolved.tables), 'table')} and "
            f"{_count(len(resolved.documents), 'document')} · "
            + ("judged" if field_plan.judged else "**not judged**")
        )
        if not field_plan.judged:
            st.warning(
                "This routing was made without the router's LLM roles, so each "
                "field's source is the top lexical match and nothing rejected the rest. "
                "Extraction refuses it — route again with **Run the "
                f"{named('route')}** on.",
                icon="⚠️",
            )
        # What the command line names; the run itself is handed the objects.
        return (catalog.path if catalog is not None and catalog.path
                else Path(catalog_resolver.RESOLUTION_PATH))
    return widget


def _count(number: int, noun: str) -> str:
    """``1 table``, ``2 tables`` — a caption reads as a sentence or it reads as a bug."""
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _standard_statement(standard: str):
    """The ``--standard`` widget: fixed by the routing, so it is shown, not offered.

    A plan routed for one standard and extracted against another would fill fields
    that were never routed and drop the ones that were, so the command refuses the
    mismatch rather than half-filling a record. There is nothing here to choose.
    """
    def widget(action, key) -> str:
        st.markdown(f"**Standard** — `{standard}`")
        return standard
    return widget


def start_form_on_settings() -> None:
    """Start the form on the pipeline settings — what a Pipeline run extracted with — not
    on what it was left at."""
    forget(f"{KEY}.")


def render_last_result(key: str) -> None:
    """This page's last record without its form — what the split view shows."""
    render_last_output(
        OUTPUT_KEY, key=key, nothing="Nothing extracted yet. Run **Extraction**",
        render=lambda result, llm_calls: _render(result, llm_calls, key=key),
    )


def _render(result: FieldDrivenRun, llm_calls: int, *, key: str = KEY) -> None:
    # Said in the split view too, where it matters most: a record beside the routing
    # it was not read from would compare two different runs.
    upstream = field_router.last_routing()
    from_session = starting(f"{PLAN_KEY}.source", THIS_SESSION) == THIS_SESSION
    if from_session and upstream is not None and result.field_plan is not upstream[1]:
        st.warning(
            "The catalog has been routed again since this extraction ran. "
            "Run again to extract the current routing."
        )
    render_record_view(result.extracted, key=key, llm_calls=llm_calls)
    if result.extracted is not None:
        offer_download(
            st, "Download extracted record", extracted_artifact(result.extracted),
            fmt=format_picker(key), bundle=result.resolved.root,
            key=f"{key}.download_record",
            help="Every field's value with its status, grade and citation, every value "
                 "considered, the evidence those values cite, and the gaps — as JSON, "
                 "what `metasource extract --out` writes; as CSV, a row per field.",
        )


if __name__ == "__main__":
    main()

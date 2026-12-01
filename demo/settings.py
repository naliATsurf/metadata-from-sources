"""Every configurable parameter of the pipeline, as one value.

The pipeline is several stages deep and each stage has knobs: whether its LLM roles run,
which model each of them runs, how many candidates the router keeps per field. Those answers lived in ``.env`` and
in per-example flags, which meant the app could only ever run the configuration its
process started with, and that the same question ("which model?") was asked once per
page.

They are gathered here instead, as :class:`PipelineSettings`. The Modules page
renders it with :func:`render`; each module reads the same value through
:func:`current` and starts its form from it. Nothing is applied globally — a run is
handed the settings it should use, so two pages disagreeing is a visible override
rather than a hidden one.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping

import streamlit as st

from metasource.config import (
    LLMSettings,
    endpoint_names,
    llm_settings,
)
from metasource import llm_roles
from metasource import thresholds as threshold_registry
from metasource.run_settings import RUN_SETTINGS, configured_runs, run_setting
from metasource.thresholds import Thresholds, env_name


#: Where the panel's widgets keep their state.
_WIDGET_PREFIX = "pipeline"

#: Where the assembled settings are published for the other pages to read.
_SESSION_KEY = "pipeline.settings"

#: Whether the panel is open. Outside the widget prefix, so Reset leaves it open.
_PANEL_KEY = "pipeline_settings_open"

#: Shown under a module page's command line, so it is clear where its form started.
FORM_NOTE = (
    "Defaults come from the pipeline settings above. "
    "Changing a control here overrides them for this run only."
)


@dataclass(frozen=True)
class PipelineSettings:
    """What the whole pipeline should run as.

    Args:
        models: The model each LLM role runs, keyed by the role's key in
            :mod:`metasource.llm_roles`.
        runs: Each command's switches and budgets, by command, then by name, as
            :data:`metasource.run_settings.RUN_SETTINGS` declares them:
            ``runs["route"]["llm_workers"]``. They start from the profile, as the
            commands' flags do.
        catalog_debug: Log every prompt and raw response of catalog resolution's roles.
        router_refresh_tool_cache: Ask the tool matcher again rather than reuse its
            saved answers.
        thresholds: The numbers the catalog resolver, the router and extraction
            decide by (:mod:`metasource.thresholds`).
    """

    models: Mapping[str, LLMSettings] = field(default_factory=dict)
    runs: Mapping[str, Mapping[str, Any]] = field(default_factory=configured_runs)
    # One run's choices, which no profile sets.
    catalog_debug: bool = False
    router_refresh_tool_cache: bool = False
    thresholds: Thresholds = field(default_factory=Thresholds.configured)

    def run(self, command: str, name: str) -> Any:
        """One command setting: ``run("route", "llm")``."""
        return self.runs[command][name]

    def with_runs(self, changed: Mapping[str, Mapping[str, Any]]) -> "PipelineSettings":
        """These settings with some command settings changed: ``{"route": {"llm": True}}``."""
        return replace(self, runs={command: {**values, **changed.get(command, {})}
                                   for command, values in self.runs.items()})

    # -- what a run is given ------------------------------------------------

    def catalog_arguments(self) -> dict[str, Any]:
        """Starting values for the ``resolve`` command's form, by ``dest``."""
        return {
            **self._flags("resolve"),
            # There are no prompts to log unless a model is the one reading.
            "debug": self.catalog_debug and self.run("resolve", "llm"),
            **self._model_arguments("resolve"),
        }

    def router_arguments(self) -> dict[str, Any]:
        """Starting values for the ``route`` command's form, by ``dest``.

        The router routes a catalog the resolver page already resolved, so it takes
        only its own settings: the candidate budget, and its LLM roles and their models.
        """
        return {
            **self._flags("route"),
            "refresh_tool_cache": self.router_refresh_tool_cache,
            **self._model_arguments("route"),
        }

    def extraction_arguments(self) -> dict[str, Any]:
        """Starting values for the ``extract`` command's form, by ``dest``.

        Extraction reads a routing the router page already produced, so it takes only
        its own settings: the arbiter and its model.
        """
        return {**self._flags("extract"), **self._model_arguments("extract")}

    def external_lookup_arguments(self) -> dict[str, Any]:
        """Starting values for the ``external-lookup`` command's form, by ``dest``: the
        term chooser and its model."""
        return {**self._flags("external_lookup"), **self._model_arguments("external-lookup")}

    def _flags(self, command: str) -> dict[str, Any]:
        """``command``'s settings that are flags of its form, by the flag's ``dest``."""
        return {name: value for name, value in self.runs[command].items()
                if RUN_SETTINGS[command][name].flag}

    def _model_arguments(self, command: str) -> dict[str, Any]:
        """The model of each LLM role ``command`` runs, by the ``dest`` of its flags."""
        values: dict[str, Any] = {}
        for r in llm_roles.roles(command):
            model = self.model_for(r.key)
            values[f"{r.key}_endpoint"] = model.endpoint
            values[f"{r.key}_model"] = model.model
            values[f"{r.key}_temperature"] = model.temperature
        return values

    # -- identity -----------------------------------------------------------

    def model_for(self, role: str) -> LLMSettings:
        """The model one LLM role runs, falling back to its own configuration."""
        return self.models.get(role) or llm_settings(role)

    def to_dict(self) -> dict[str, Any]:
        """A JSON-friendly view, for hashing and for recording what a run used."""
        return {
            "models": {
                module: vars(settings) for module, settings in sorted(self.models.items())
            },
            "runs": {command: dict(values) for command, values in self.runs.items()},
            "catalog_debug": self.catalog_debug,
            "router_refresh_tool_cache": self.router_refresh_tool_cache,
            "thresholds": self.thresholds.to_dict(),
        }

    def token(self) -> str:
        """A short stable digest of these settings.

        Two things key off it: a cached result, which belongs to the settings that
        produced it, and the widgets whose defaults these settings are, which must
        be new widgets once the answer behind them changes.
        """
        payload = json.dumps(self.to_dict(), sort_keys=True, default=str)
        return hashlib.blake2s(payload.encode(), digest_size=5).hexdigest()


def defaults() -> PipelineSettings:
    """The settings the environment configures, before anyone touches the panel."""
    return PipelineSettings(
        models={r.key: llm_settings(r.key) for r in llm_roles.ROLES},
        thresholds=Thresholds.configured(),
    )


def current() -> PipelineSettings:
    """What the app is configured to do, as last set in the settings panel.

    A page reached before the panel has rendered — a deep link, a fresh
    session — gets the environment's own answer rather than nothing.
    """
    settings = st.session_state.get(_SESSION_KEY)
    return settings if isinstance(settings, PipelineSettings) else defaults()


def render() -> PipelineSettings:
    """Render the settings panel, publish the result, and return it.

    One tab per module, named as the module is named elsewhere in the app, holding
    everything that module takes — its own parameters and the model it calls — plus
    an **Overview** tab gathering every module's settings on one page. The overview
    and the module tabs are two views of the same values: a change made in either is
    what the other shows (see :class:`_View`).

    Returns:
        The settings every stage should run with.
    """
    settings = current()
    # The label is fixed: Streamlit knows an expander by its label, so one naming the
    # current state would be a new, closed expander after every change. The key keeps
    # whether it is open across reruns.
    with st.expander("⚙️ Detailed settings", key=_PANEL_KEY, on_change="rerun"):
        overview_tab, *module_tabs = st.tabs(["Overview", *(m.title for m in _MODULES)])
        with overview_tab:
            chosen: dict[str, _Chosen] = {}
            for module in _MODULES:
                with st.container(border=True):
                    st.markdown(f"#### {module.title}")
                    chosen[module.command] = module.render(_View("overview"))
        for module, tab in zip(_MODULES, module_tabs):
            with tab:
                module.render(_View("module"))

        if st.button("Reset to the configured defaults", key=f"{_WIDGET_PREFIX}.reset"):
            _clear_widgets()
            st.rerun()

    settings = PipelineSettings(
        # Each tab draws a row for every role its command runs (metasource/llm_roles.py),
        # so between them they hold every role's model.
        models={key: model for c in chosen.values() for key, model in c.models.items()},
        runs={command: c.runs for command, c in chosen.items()},
        thresholds=Thresholds(**{name: value for c in chosen.values()
                                 for name, value in c.limits.items()}),
        **{name: value for c in chosen.values() for name, value in c.once.items()},
    )
    st.session_state[_SESSION_KEY] = settings
    return settings


def llm_switches_on() -> bool:
    """Is any stage's ``llm`` switch on?

    *Any*, not *all*: a panel left with the router's roles on and the catalog's off is a
    deliberate state, and the one-switch view of it is "yes, a model is being used".
    """
    return any(st.session_state.get(_key(m.section, "llm"), False) for m in _MODULES)


def llm_stages_on() -> list[str]:
    """The stages whose ``llm`` switch is on, named as their tabs are, in pipeline order."""
    return [m.title.lower() for m in _MODULES
            if st.session_state.get(_key(m.section, "llm"), False)]


def llm_switches_state(enabled: bool) -> dict[str, Any]:
    """The stored values that turn every stage's ``llm`` switch on or off.

    :func:`set_llm_switches` writes these into the running session; this returns them,
    which is what a caller seeding a session before it starts needs — a test that must
    not reach a model endpoint, most of all.
    """
    return {_key(m.section, "llm"): enabled for m in _MODULES}


def set_llm_switches(enabled: bool) -> None:
    """Turn every stage's ``llm`` switch on or off together."""
    st.session_state.update(llm_switches_state(enabled))


def render_model_switch(*, key: str, configured: bool) -> bool:
    """One checkbox for every stage's ``llm`` switch — the Pipeline page's third question.

    Someone extracting metadata wants a model or does not; which roles it plays is the
    panel's business. So this is a *view* of the three stored switches in the same
    sense the panel's own widgets are: it reads them before it draws and writes all
    three when it changes, and the two can therefore never disagree.

    The first time, each switch starts as the profile sets it (``resolve.llm``,
    ``route.llm``, ``extract.llm``), which is where the panel and the module pages
    start too, so no page contradicts another. Only ``configured`` — is there a model
    to call? — can turn one off, so an app without an endpoint does not start in a
    state where every run refuses.
    """
    if not any(_key(m.section, "llm") in st.session_state for m in _MODULES):
        profile = current()
        seed = {m.command: configured and profile.run(m.command, "llm") for m in _MODULES}
        st.session_state.update({_key(m.section, "llm"): seed[m.command] for m in _MODULES})
        # The panel publishes its settings at the end of a run, so on this first one
        # nothing has published the seed yet and anything reading `current()` before
        # the panel draws — its own collapsed summary — would report the opposite.
        st.session_state[_SESSION_KEY] = profile.with_runs(
            {command: {"llm": on} for command, on in seed.items()})
    st.session_state[key] = llm_switches_on()
    return st.checkbox(
        "Use LLM",
        key=key,
        on_change=lambda: set_llm_switches(st.session_state[key]),
        help=(
            "With one, a model picks the source that answers each field — or says none "
            "does — reads the value from it, and settles values its sources disagree "
            "on once code has settled what it can. Every answer is checked against its "
            "source before it is used. Without one, no value is filled in: a lexical "
            "match is not evidence enough. Which stages use a model, and which model "
            "each role runs, is in the settings below."
        ),
    )


def render_concurrent_calls(*, disabled: bool) -> int:
    """The field router's concurrent calls — its LLM workers — on the Pipeline page.

    The one setting besides the model switch worth asking up front: on a slow model it is
    the largest saving, and it changes how long a run takes, not what it finds. A view of
    the panel's own setting in the same sense the panel's two views are (:class:`_View`),
    so the page and the panel never disagree. One line, its name beside a list of
    numbers, so it sits in a row of its own among the page's switches: a list applies a
    number as soon as it is picked, where a number box waits for Enter.
    """
    view = _View("pipeline").bind("routing", "llm_workers", run_setting("route", "llm_workers"))
    current = st.session_state[view["key"]]
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(":gray[Concurrent calls]" if disabled else "Concurrent calls",
                    width="content", help=_CONCURRENT_CALLS_HELP)
        return int(st.selectbox(
            "Concurrent calls", sorted({*range(1, 33), current}), disabled=disabled,
            label_visibility="collapsed", width=90, **view,
        ))


_CONCURRENT_CALLS_HELP = (
    "How many model calls the field router issues at once (`--llm-workers`). It makes "
    "most of a run's calls; the catalog's reader and the arbiter issue theirs one at a "
    "time. A self-hosted endpoint batches concurrent requests, so more at once is "
    "usually faster. Also under Field router in the settings below."
)


#: What the external lookup does, said once for the panel and the Pipeline page.
_LOOKUPS_HELP = (
    "After extraction, the public registries a schema names are asked about the "
    "record: a species name is linked to its entry in Catalogue of Life, and its genus "
    "and family are added where the files are silent, or checked where they are not. "
    "That contacts the registries, outside the dataset. The Schema viewer lists each "
    "schema's registries and the fields tied to them."
)


def render_lookup_switch(*, disabled: bool) -> bool:
    """Whether to look fields up in public registries, on the Pipeline page: a view of
    the panel's own setting, as :func:`render_concurrent_calls` is, so the two never
    disagree. ``disabled`` when the schema looks no field up."""
    return bool(st.checkbox(
        "Look up in public registries",
        disabled=disabled,
        help=_LOOKUPS_HELP + " Also under External lookup in the settings below.",
        **_View("pipeline").bind("external_lookup", "run",
                                 run_setting("external_lookup", "run")),
    ))


class _View:
    """One place the panel draws its controls: the overview, or a module's own tab.

    Streamlit ties a widget's value to its key, and no two widgets may share one, so a
    setting shown in two places is two widgets. Each setting therefore keeps one
    *stored* value, and every widget showing it is a view of that value: before a
    widget is drawn its state is set from the stored value, and when it is changed it
    writes back. The next rerun draws every view from the new value, so the overview
    and the module tab never disagree.

    Widgets are given no ``value=``/``index=`` of their own — their state comes from
    the stored value alone, which is what keeps Streamlit from warning that a widget
    has a default and a session-state value at once.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    def bind(self, section: str, setting: str, default: Any) -> dict[str, Any]:
        """Widget arguments that tie this view's widget to the stored value."""
        stored = _key(section, setting)
        widget = f"{stored}@{self.name}"
        if stored not in st.session_state:
            st.session_state[stored] = default
        st.session_state[widget] = st.session_state[stored]
        return {"key": widget, "on_change": _store, "args": (widget, stored)}


def _store(widget: str, stored: str) -> None:
    """Write a changed widget's value back to the setting it shows."""
    st.session_state[stored] = st.session_state[widget]


#: The columns of the models table: the role, then its endpoint, model and temperature.
_MODEL_COLUMNS = [1.3, 1.2, 2.4, 0.9]


def _render_model(view: _View, key: str, *, disabled: bool = False) -> LLMSettings:
    """One row of the models table: an LLM role, and the endpoint it is served on, its
    model and temperature.

    What the role decides, and what model it wants, is the role name's tooltip, so the
    row stays one line. ``disabled`` greys the row out while the role is not running;
    the values are kept, so turning it back on restores them.
    """
    r = llm_roles.role(key)
    configured = llm_settings(key)
    # The endpoints .env defines by name. A name the profile gives but .env does not
    # define is still offered, so the choice shows as made; a run then says what is
    # missing. With none named, nothing is chosen: an endpoint is named, not assumed.
    chosen = configured.endpoint
    endpoints = list(dict.fromkeys([*endpoint_names(), *([chosen] if chosen else [])]))
    role_column, endpoint_column, model_column, temperature_column = st.columns(
        _MODEL_COLUMNS, gap="small", vertical_alignment="center"
    )
    role_column.markdown(
        r.title,
        help=f"{r.decides} {r.wants} Same as `llm.{key}` in the settings profile; left "
             "alone, it follows `llm.endpoint` and `llm.model`.",
    )
    endpoint = endpoint_column.selectbox(
        f"{r.title} endpoint",
        options=endpoints,
        placeholder="None named",
        label_visibility="collapsed",
        disabled=disabled,
        **view.bind(key, "endpoint", chosen),
    )
    model = model_column.text_input(
        f"{r.title} model",
        placeholder="None named",
        label_visibility="collapsed",
        disabled=disabled,
        **view.bind(key, "model", configured.model or ""),
    ).strip()
    temperature = temperature_column.number_input(
        f"{r.title} temperature",
        min_value=0.0,
        max_value=2.0,
        step=0.05,
        format="%.2f",
        label_visibility="collapsed",
        disabled=disabled,
        **view.bind(key, "temperature", float(configured.temperature)),
    )
    return LLMSettings(
        model=model or configured.model,
        temperature=float(temperature),
        endpoint=endpoint,
    )


def _render_models(view: _View, command: str, *, disabled: bool) -> dict[str, LLMSettings]:
    """The models table: a row for every LLM role ``command`` runs, by role key."""
    st.markdown(
        "**Models**",
        help="Each role runs on a model of its own. An endpoint is one `.env` defines as "
             "`LLM_ENDPOINT_<NAME>_URL`; the model is named as that endpoint names it. "
             "Hover a role for what it decides.",
    )
    for column, heading in zip(
        st.columns(_MODEL_COLUMNS, gap="small"), ("Role", "Endpoint", "Model", "Temperature")
    ):
        column.caption(heading)
    return {
        r.key: _render_model(view, r.key, disabled=disabled)
        for r in llm_roles.roles(command)
    }


def _render_thresholds(view: _View, stage: str) -> dict[str, Any]:
    """The thresholds of ``stage``, behind a button; returns their values by name.

    Each starts from what is configured (``THRESHOLD_<NAME>`` in ``.env``, else the
    profile in force, else the default in :mod:`metasource.thresholds`), and a value set
    here reaches every run the app starts. They sit in a popover because they are
    tuned rarely: its content is always drawn, so the values are read either way.
    """
    configured = Thresholds.configured()
    specs = threshold_registry.specs(stage)
    values: dict[str, Any] = {}
    if not specs:
        return values
    with st.popover(f"Thresholds ({len(specs)})", icon=":material/tune:"):
        columns = st.columns(2, gap="medium")
        for index, spec in enumerate(specs):
            default = getattr(configured, spec.name)
            is_int = threshold_registry.value_type(spec) is int
            with columns[index % 2]:
                value = st.number_input(
                    spec.metadata["label"],
                    min_value=spec.metadata["min"] if is_int else float(spec.metadata["min"]),
                    step=1 if is_int else 0.05,
                    format=None if is_int else "%.2f",
                    help=f"{spec.metadata['help']} (`{env_name(spec.name)}`)",
                    **view.bind("thresholds", spec.name, default),
                )
            values[spec.name] = int(value) if is_int else float(value)
    return values


@dataclass(frozen=True)
class _Chosen:
    """What one module's tab set: its command's settings by name, its roles' models, its
    thresholds, and the one-run choices :class:`PipelineSettings` keeps by name."""

    runs: dict[str, Any]
    models: dict[str, LLMSettings]
    limits: dict[str, Any] = field(default_factory=dict)
    once: dict[str, Any] = field(default_factory=dict)


def _render_catalog(view: _View) -> _Chosen:
    """Catalog resolution: whether its LLM roles read what the codebooks leave, and their models."""
    llm_column, debug_column = st.columns([2, 1], gap="medium")
    with llm_column:
        llm = st.checkbox(
            f"Run the {llm_roles.named('resolve')}",
            help=(
                "Columns are resolved from the bundle's codebooks and their values "
                "first. The prose reader reads what the documents say a column means, "
                "for columns no codebook explains. The claim comparer decides which of "
                "a column's differently worded descriptions agree; without it, only "
                "identical wording does. The claim arbiter takes one of a column's "
                "disagreeing descriptions when nothing else settles it; without it, the "
                "column stays contested."
            ),
            **view.bind("catalog", "llm", run_setting("resolve", "llm")),
        )
    with debug_column:
        debug = st.checkbox(
            "Log prompts and responses",
            help=(
                "Show every prompt and raw response the catalog's roles exchange, and "
                "surface errors they would otherwise swallow into a silent abstention."
            ),
            disabled=not llm,
            **view.bind("catalog", "debug", False),
        )
    return _Chosen(
        runs={"llm": bool(llm)},
        models=_render_models(view, "resolve", disabled=not llm),
        limits=_render_thresholds(view, threshold_registry.CATALOG),
        once={"catalog_debug": bool(debug)},
    )


def _render_router(view: _View) -> _Chosen:
    """Field routing: whether its LLM roles match each field to its source, on what
    models and how their calls are issued, and how many candidates BM25 keeps."""
    llm = st.checkbox(
        f"Run the {llm_roles.named('route')}",
        help=(
            "Let models match each field to what answers it — a tool, a column, or a "
            "sentence in the documents — or say that nothing does. Ranking alone "
            "over-answers, since BM25's only reject rule is a non-empty score: without "
            "these roles, rank 1 wins on lexical score alone."
        ),
        **view.bind("routing", "llm", run_setting("route", "llm")),
    )
    models = _render_models(view, "route", disabled=not llm)

    st.markdown("**Calls**")
    workers_column, batch_column, refresh_column, _ = st.columns(
        [1, 1.1, 1.3, 1.4], gap="medium", vertical_alignment="bottom"
    )
    with workers_column:
        workers = st.slider(
            "Concurrent calls",
            min_value=1,
            max_value=32,
            step=1,
            disabled=not llm,
            help=(
                "A self-hosted endpoint batches concurrent requests internally, so this "
                "is usually the largest win on a slow model."
            ),
            **view.bind("routing", "llm_workers", run_setting("route", "llm_workers")),
        )
    with batch_column:
        batch = st.checkbox(
            "Many fields per call",
            disabled=not llm,
            help=(
                "Match many fields against the catalog, and read a passage for many "
                "fields, in one call. Turning it off judges every field independently, "
                "and costs a call each."
            ),
            **view.bind("routing", "llm_batch", run_setting("route", "llm_batch")),
        )
    with refresh_column:
        refresh = st.checkbox(
            "Ask the tool matcher again",
            disabled=not llm,
            help=(
                "The tool matcher's answers depend only on the schema, the tools and "
                "the model, so they are saved in .cache/tool_matcher and reused. Turn "
                "this on to ignore them and save the new answers in their place."
            ),
            **view.bind("routing", "refresh_tool_cache", False),
        )

    st.markdown("**Ranking**")
    candidates_column, _ = st.columns([1, 3.8], gap="medium")
    with candidates_column:
        candidates = st.number_input(
            "Candidates per field",
            min_value=1,
            max_value=20,
            step=1,
            help=(
                "How many ranked candidates BM25 keeps per field. Without the LLM roles, "
                "rank 1 is the answer. With them, this only limits the passages each "
                "field is offered when a bundle has too many to read whole."
            ),
            **view.bind("routing", "candidates", run_setting("route", "candidates")),
        )
    return _Chosen(
        runs={"llm": bool(llm), "candidates": int(candidates), "llm_workers": int(workers),
              "llm_batch": bool(batch)},
        models=models,
        limits=_render_thresholds(view, threshold_registry.ROUTER),
        once={"router_refresh_tool_cache": bool(refresh)},
    )


def _render_extraction(view: _View) -> _Chosen:
    """Extraction: how values that disagree are settled, and the arbiter's model."""
    llm = st.checkbox(
        f"Run the {llm_roles.named('extract')}",
        help=(
            "Tool and column values are computed from the data, and a value stated in "
            "prose was read by the field router's passage reader. Where sources still "
            "disagree once code has settled what it can, the arbiter is shown the "
            "values and where each came from — all of them in one call — and decides "
            "which answers the field, that they are the same, or that the field holds "
            "several. Without it they stay in conflict."
        ),
        **view.bind("extraction", "llm", run_setting("extract", "llm")),
    )
    return _Chosen(
        runs={"llm": bool(llm)},
        models=_render_models(view, "extract", disabled=not llm),
        limits=_render_thresholds(view, threshold_registry.EXTRACT),
    )


def _render_external_lookup(view: _View) -> _Chosen:
    """External lookup: whether a run asks the public registries about its record, and
    whether the term chooser, on its model, decides which ontology term a value means."""
    run = st.checkbox(
        "Look up in public registries",
        help=_LOOKUPS_HELP,
        **view.bind("external_lookup", "run", run_setting("external_lookup", "run")),
    )
    llm = st.checkbox(
        f"Run the {llm_roles.named('external-lookup')}",
        help=(
            "A value linked to a vocabulary — a habitat in ENVO, a unit in UO — is "
            "searched for in OLS. A term whose label or synonym is written as the value "
            "is taken; for the rest, the term chooser is shown the field and each "
            "candidate's label, synonyms and definition, and names the term the value "
            "means, or none. Every candidate is kept beside its choice. Without it only "
            "exact matches are linked."
        ),
        **view.bind("external_lookup", "llm", run_setting("external_lookup", "llm")),
    )
    return _Chosen(runs={"run": bool(run), "llm": bool(llm)},
                   models=_render_models(view, "external-lookup", disabled=not llm))


@dataclass(frozen=True)
class _Module:
    """A module the panel gives a tab: its title, the command whose settings it holds
    (:data:`~metasource.run_settings.RUN_SETTINGS`), the section its widgets' values are
    stored under, and what draws it."""

    title: str
    command: str
    section: str
    render: Callable[[_View], _Chosen]


#: The modules the panel gives a tab, in tab order, which is pipeline order.
_MODULES = (
    _Module("Catalog resolver", "resolve", "catalog", _render_catalog),
    _Module("Field router", "route", "routing", _render_router),
    _Module("Extraction", "extract", "extraction", _render_extraction),
    _Module("External lookup", "external_lookup", "external_lookup", _render_external_lookup),
)

#: Each stage with an ``llm`` switch, by the section it is stored under, named as its
#: tab is, in pipeline order.
LLM_STAGES = {m.section: m.title.lower() for m in _MODULES}


def _key(section: str, name: str) -> str:
    """The session-state key one setting keeps its stored value under."""
    return f"{_WIDGET_PREFIX}.{section}.{name}".lower()


def _clear_widgets() -> None:
    """Forget every setting and widget value, so each falls back to its configured default."""
    for key in [k for k in st.session_state if k.startswith(f"{_WIDGET_PREFIX}.")]:
        del st.session_state[key]

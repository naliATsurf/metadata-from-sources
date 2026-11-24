"""Streamlit page for the field router example.

The router starts from the schema's fields and routes each to whatever can answer
it. It routes a resolved catalog — the catalog resolver page's last run, or a catalog
saved earlier (:mod:`demo.components.stage_input`) — so this page is the router alone,
and routing can be tried again and again without resolving the catalog each time.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from demo import settings as pipeline_settings
from demo import workspace
from demo.components.arg_form import Defaults
from demo.components.kept_values import choose, forget, keep, starting, starting_index
from demo.components.downloads import format_picker, offer_download
from demo.components.example_runner import render_last_output, run_example
from demo.components.router_view import render_router_view
from demo.components.stage_input import THIS_SESSION, Picked, pick_input, read_json_or_yaml
from demo.components.viewer_links import render_viewer_links
from demo.pages import catalog_resolver
from metasource.cli import route as route_command
from metasource.cli.options import model_groups
from metasource.pipelines import DEFAULT_STANDARD
from metasource.pipelines.field_driven import FieldDrivenRun
from metasource.result_files import plan_artifact
from metasource.router import NONE, FieldPlan, ResolvedBundle


KEY = "field_router"
TITLE = "Field router"

#: Where this page's last run is kept, and so where the extraction page looks for it.
OUTPUT_KEY = f"{KEY}.output"


def last_routing() -> tuple[ResolvedBundle, FieldPlan, str, str] | None:
    """The routing this page last produced, with what it was routed over and how.

    ``None`` until a run has succeeded in this session. The resolution travels with
    the plan because extraction needs both: the plan says where each field is
    answered, the resolution holds the files it is answered from.
    """
    output = st.session_state.get(OUTPUT_KEY) or {}
    result = output.get("result")
    if result is None:
        return None
    return result.resolved, result.field_plan, result.standard, output["command"]


#: Where the page keeps where its catalog comes from.
INPUT_KEY = f"{KEY}.input"


def main() -> None:
    """Render the field router page."""
    st.title(TITLE)
    upstream = catalog_resolver.last_resolution()
    picked = pick_input(
        INPUT_KEY, what="catalog", upstream=upstream[0] if upstream else None,
        upstream_name="Catalog resolver", patterns=("*catalog*.json",),
        read=lambda text: ResolvedBundle.from_dict(read_json_or_yaml(text)),
    )
    if picked is None:
        return
    resolved = picked.value
    if workspace.outside([resolved.root, *resolved.tables, *resolved.codebooks,
                          *resolved.documents]):
        st.error("This catalog names files outside the workspace, so it is not read "
                 "here. Upload its dataset and resolve it again.")
        return
    if not resolved.root.exists():
        st.warning(f"The dataset this catalog was resolved from, `{workspace.shown(resolved.root)}`, is "
                   "not on this computer, so its documents cannot be read.")
    from_session = picked.path is None and upstream is not None and resolved is upstream[0]
    render_viewer_links(f"{KEY}.viewers", bundle=resolved.root, saved=picked.path,
                        standard=starting(f"{KEY}.standard", DEFAULT_STANDARD))
    settings = pipeline_settings.current()
    run_example(
        route_command,
        key=KEY,
        script="metasource route",
        title="",
        intro=(
            "Fill a metadata standard field by field: route each schema field of the "
            "resolved catalog to whatever answers it. A field nothing can answer is "
            "flagged here, before extraction."
        ),
        overrides={
            "catalog": _catalog_input(resolved, picked),
            "search_doc": _document_picker(resolved),
            "standard": _standard_picker,
            # Writing a file is a command-line act; the page hands the plan on in memory.
            "out": lambda action, key: None,
        },
        defaults=Defaults(
            settings.router_arguments(),
            token=settings.token(),
            note=pipeline_settings.FORM_NOTE,
        ),
        inputs={"resolved": resolved},
        preceding_command=(f"{upstream[1]} --out {catalog_resolver.RESOLUTION_PATH}"
                           if from_session else None),
        render=_render,
        dataset=resolved.root,
        layout=[["Input", "Metadata standard", "Routing", "Model calls"], model_groups("route")],
        enabled_by={group: "llm" for group in ["Model calls", *model_groups("route")]},
    )


def _catalog_input(resolved: ResolvedBundle, picked: Picked):
    """The ``--catalog`` widget: not a choice, a statement of what will be routed."""
    def widget(action, key) -> Path:
        catalog = resolved.catalog
        described = sum(1 for c in catalog.columns if c.resolved)
        st.markdown(f"**Catalog** — `{resolved.root.name}`")
        st.caption(
            f"From {picked.named}: {described}/{len(catalog.columns)} columns "
            f"described across {len(resolved.tables)} tables · prose reader "
            f"{resolved.reader} · documents "
            f"{', '.join(p.name for p in resolved.documents) or 'none'}"
        )
        # What the command line names; the run itself is handed the resolution.
        return picked.path or Path(catalog_resolver.RESOLUTION_PATH)
    return widget


def _standard_picker(action, key) -> str:
    """The ``--standard`` widget: a standard in ``data/standards`` by name, or a
    standard file in the workspace by its path (:func:`demo.workspace.standard_choices`).
    """
    options = workspace.standard_choices()
    default = str(action.default)
    chosen = keep(key, st.selectbox(
        "Metadata standard", options,
        index=starting_index(key, options, default) or 0,
        help=action.help, key=key, format_func=workspace.standard_label,
    ))
    workspace.standard_ready(chosen, picked_by=key)
    return chosen


def _document_picker(resolved: ResolvedBundle):
    """The ``--search-doc`` widget: which of the resolution's documents are searched.

    The options are the *resolution's* documents, not the bundle's, because the router
    cannot route a file the resolver was never given — narrowing here re-routes in
    memory, where narrowing on the resolver page would resolve the catalog again.

    Everything is selected by default, which is the production behaviour. Turning some
    off is how a bundle carrying rival variants of one README — a short one, a prose
    rewrite, a whole methods section — is routed against one of them at a time.
    """
    def widget(action, key) -> list[str] | None:
        options = [path.name for path in resolved.documents]
        if not options:
            st.caption("No documents in this resolution.")
            return [NONE]
        # Keyed by resolution root for the same reason the resolver's picker is
        # keyed by bundle: a selection belongs to the files it was made against.
        widget = f"{key}@{resolved.root}"
        chosen = keep(widget, st.multiselect(
            "Documents", options,
            default=[o for o in starting(widget, options) if o in options],
            help=action.help, key=widget,
        ))
        return chosen or [NONE]
    return widget


def start_form_on(standard: str) -> None:
    """Start the form on ``standard`` with every document searched, and the rest on the
    pipeline settings — what a Pipeline run routed — not on what it was left at."""
    forget(f"{KEY}.")
    # The form's key for ``--standard``: not a setting, so not versioned (arg_form.Defaults).
    choose(f"{KEY}.standard", standard)


def render_last_result(key: str) -> None:
    """This page's last routing without its form — what the split view shows."""
    render_last_output(
        OUTPUT_KEY, key=key, nothing="Nothing routed yet. Run the **Field router**",
        render=lambda result, llm_calls: _render(result, llm_calls, key=key),
    )


def _render(result: FieldDrivenRun, llm_calls: int, *, key: str = KEY) -> None:
    upstream = catalog_resolver.last_resolution()
    from_session = starting(f"{INPUT_KEY}.source", THIS_SESSION) == THIS_SESSION
    if from_session and upstream is not None and result.resolved is not upstream[0]:
        st.warning(
            "The catalog has been resolved again since this routing ran. "
            "Run again to route the current catalog."
        )
    render_router_view(result, key=key, llm_calls=llm_calls)
    offer_download(
        st, "Download plan", plan_artifact(result.field_plan), fmt=format_picker(key),
        bundle=result.resolved.root, key=f"{key}.download_plan",
        help="Every field's routing: its candidates, the judges' choices and the values "
             "they read — as JSON or YAML, what `metasource extract --plan` reads; as "
             "CSV, a row per field.",
    )


if __name__ == "__main__":
    main()

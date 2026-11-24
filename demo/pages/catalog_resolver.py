"""Streamlit page for the catalog resolver example.

Catalog resolution turns opaque column names into described columns by harvesting
meanings from the rest of a bundle. This renders the example's arguments as a form
and its resolved catalog as a table. Its last run is also what the field router page
routes: the resolution is handed on in memory, not resolved again.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from demo import settings as pipeline_settings
from demo.components.arg_form import Defaults
from demo.components.bundle_controls import (
    CODEBOOKS,
    DOCUMENTS,
    bundle_picker,
    choose_bundle,
    selected_bundle,
    source_picker,
)
from demo.components.catalog_view import render_catalog_view
from demo.components.sources import files_of
from demo.components.downloads import format_picker, offer_download
from demo.components.viewer_links import render_viewer_links
from demo.components.example_runner import render_last_output, run_example
from demo.components.kept_values import forget
from metasource.cli import resolve as resolve_command
from metasource.cli.options import model_groups
from metasource.result_files import catalog_artifact
from metasource.router import ResolvedBundle


KEY = "catalog_resolver"
TITLE = "Catalog resolver"

#: Where this page's last run is kept, and so where the router page looks for it.
OUTPUT_KEY = f"{KEY}.output"

#: Where the equivalent command line saves it. Everything a run writes goes under
#: ``data/``, which is ignored by git, so a reader who copies a command out of the app
#: does not end up with an artifact in the repository root.
RESOLUTION_PATH = "data/output/catalog.json"


def last_resolution() -> tuple[ResolvedBundle, str] | None:
    """The resolution this page last produced, and the command that produced it.

    ``None`` until a run has succeeded in this session.
    """
    output = st.session_state.get(OUTPUT_KEY) or {}
    if output.get("result") is None:
        return None
    return output["result"], output["command"]


def main() -> None:
    """Render the catalog resolver page."""
    bundle = Path(selected_bundle(KEY))
    st.title(TITLE)
    render_viewer_links(f"{KEY}.viewers", bundle=bundle)
    settings = pipeline_settings.current()
    run_example(
        resolve_command,
        key=KEY,
        script="metasource resolve",
        title="",
        intro=(
            "Resolve a bundle's columns into described columns, and show the "
            "evidence: how each column was resolved, on what citation, at what "
            "confidence, and anything that conflicted along the way. The field "
            "router routes the last catalog resolved here."
        ),
        overrides={
            "bundle": bundle_picker,
            "dictionary": source_picker(CODEBOOKS),
            "doc": source_picker(DOCUMENTS),
            # Writing a file is a command-line act; the page hands the resolution on
            # in memory and offers it as a download instead.
            "out": lambda action, key: None,
        },
        defaults=Defaults(
            settings.catalog_arguments(),
            token=settings.token(),
            note=pipeline_settings.FORM_NOTE,
        ),
        render=_render,
        dataset=bundle,
        # The models and the prompt log belong to the LLM roles; without them they do nothing.
        enabled_by={**{group: "llm" for group in model_groups("resolve")}, "debug": "llm"},
    )


def start_form_on(bundle: Path) -> None:
    """Start the form on ``bundle`` with every source in it, and the rest on the
    pipeline settings — what a Pipeline run resolved — not on what it was left at."""
    forget(f"{KEY}.")
    choose_bundle(KEY, bundle)


def render_last_result(key: str) -> None:
    """This page's last resolution without its form — what the split view shows."""
    render_last_output(
        OUTPUT_KEY, key=key, nothing="Nothing resolved yet. Run the **Catalog resolver**",
        render=lambda resolved, llm_calls: _render(resolved, llm_calls, key=key),
    )


def _render(resolved: ResolvedBundle, llm_calls: int, *, key: str = KEY) -> None:
    render_catalog_view(resolved.catalog, key=key, llm_calls=llm_calls,
                        files=files_of(resolved))
    offer_download(
        st, "Download resolution", catalog_artifact(resolved), fmt=format_picker(key),
        bundle=resolved.root, key=f"{key}.download_resolution",
        help="The catalog and the files it was resolved from — as JSON, what "
             "`metasource route --catalog` reads; as CSV, a row per column.",
    )


if __name__ == "__main__":
    main()

"""Streamlit page for the external lookup.

The stage after extraction: the public registries a standard names, and OLS, are asked
about an extracted record — a species name linked to its entry, its genus filled, a
country linked and its continent filled, a habitat or a unit linked to its ontology
term. It looks up the extraction page's last record, or a record saved earlier
(:mod:`demo.components.stage_input`), so lookups can be tried on their own, without
reading the dataset again.

What it shows is what a run of it writes: the final record, its fields' outcomes with
the working read from the record and the lookups, and what the registries said, a row
per field looked up.
"""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from demo import settings as pipeline_settings
from demo.components.arg_form import Defaults
from demo.components.downloads import format_picker, offer_download
from demo.components.example_runner import render_last_output, run_example
from demo.components.kept_values import forget
from demo.components.lookup_tables import render_lookup_tables
from demo.components.record_tables import render_record_tables, with_working
from demo.components.stage_input import Picked, pick_input
from demo.components.viewer_links import render_viewer_links
from demo.pages import extraction
from metasource.cli import external_lookup as external_lookup_command
from metasource.cli.external_lookup import LookupRun
from metasource.cli.options import model_groups
from metasource.extract import MetadataRecord
from metasource.result_files import lookups_artifact, record_artifact

KEY = "external_lookup"
TITLE = "External lookup"

#: Where this page's last run is kept.
OUTPUT_KEY = f"{KEY}.output"

#: Where the page keeps where its record comes from.
INPUT_KEY = f"{KEY}.input"


def main() -> None:
    """Render the external lookup page."""
    st.title(TITLE)
    upstream = extraction.last_record()
    picked = pick_input(
        INPUT_KEY, what="extracted record", upstream=upstream[0] if upstream else None,
        upstream_name="Extraction", patterns=("*extracted*.json", "*record*.json"),
        read=lambda text: MetadataRecord.from_dict(json.loads(text)),
    )
    if picked is None:
        return
    record = picked.value
    from_session = picked.path is None and upstream is not None and record is upstream[0]
    render_viewer_links(f"{KEY}.viewers", standard=record.standard, saved=picked.path)
    settings = pipeline_settings.current()
    run_example(
        external_lookup_command,
        key=KEY,
        script="metasource external-lookup",
        title="",
        intro=(
            "Ask the public registries a standard names, and OLS, about an extracted "
            "record: link a value to the entry or the ontology term it names, and fill "
            "or check the fields taken from that entry. The record is not changed: what "
            "they said is a file of its own, and the final record joins the two."
        ),
        overrides={
            "extracted": _record_input(record, picked),
            "standard": _standard_statement(record),
            # Writing files is a command-line act; the page offers downloads instead.
            "out": lambda action, key: None,
            "record": lambda action, key: None,
        },
        defaults=Defaults(
            settings.external_lookup_arguments(),
            token=settings.token(),
            note=pipeline_settings.FORM_NOTE,
        ),
        inputs={"extracted": record},
        preceding_command=upstream[1] if from_session else None,
        render=_render,
        layout=[["Input", "Output", "Linking to vocabularies"],
                model_groups("external-lookup")],
        enabled_by={group: "llm" for group in model_groups("external-lookup")},
    )


def _record_input(record: MetadataRecord, picked: Picked):
    """The ``--extracted`` widget: not a choice, a statement of what will be looked up."""
    def widget(action, key) -> Path | None:
        answered = sum(1 for value in record.values.values() if value.answered)
        st.markdown(f"**Extracted record** — `{record.standard}`")
        st.caption(f"From {picked.named}: {answered} of {len(record.values)} fields "
                   "answered.")
        return picked.path
    return widget


def _standard_statement(record: MetadataRecord):
    """The ``--standard`` widget: the record's own, shown, not offered."""
    def widget(action, key) -> str | None:
        st.markdown(f"**Standard** — `{record.standard}`")
        return None
    return widget


def start_form_on_settings() -> None:
    """Start the form on the pipeline settings — what a Pipeline run looked up with."""
    forget(f"{KEY}.")


def render_last_result(key: str) -> None:
    """This page's last run without its form — what the split view shows."""
    render_last_output(
        OUTPUT_KEY, key=key, nothing="Nothing looked up yet. Run the **External lookup**",
        render=lambda result, llm_calls: _render(result, llm_calls, key=key),
    )


def _render(result: LookupRun, llm_calls: int, *, key: str = KEY) -> None:
    """The final record, with its working, and what the registries said."""
    lookups = result.lookups.to_dict()
    record_tab, lookups_tab = st.tabs(["Record", "External lookups"])
    with record_tab:
        render_record_tables(
            with_working(result.record.to_dict(), result.extracted.to_dict(), lookups),
            key=f"{key}.record")
    with lookups_tab:
        render_lookup_tables(lookups, key=f"{key}.lookups")
    fmt = format_picker(key)
    left, right = st.columns(2)
    offer_download(left, "Download final record", record_artifact(result.record), fmt=fmt,
                   bundle=None, key=f"{key}.download_record",
                   help="Each field's outcome, with what the registries added — as JSON, "
                        "what `metasource external-lookup --record` writes.")
    offer_download(right, "Download lookups", lookups_artifact(result.lookups), fmt=fmt,
                   bundle=None, key=f"{key}.download_lookups",
                   help="What the registries said, field by field, with the evidence — "
                        "as JSON, what `metasource external-lookup --out` writes.")


if __name__ == "__main__":
    main()

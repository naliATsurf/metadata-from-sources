"""Downloads in the format the reader picks: JSON, YAML or CSV.

What each file holds, and how each format writes it, is the library's
(:mod:`metasource.result_files`), so a download and a file ``metasource batch`` saves are
the same file. This module offers them on a page.

The format is picked once per page, above its downloads, and a page drawn later starts
on the last pick: someone who wants CSV wants it from every page.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from demo.components.kept_values import keep, starting
from metasource.result_files import FORMATS, Artifact, dataset_file_name

_MIME = {"JSON": "application/json", "YAML": "application/yaml", "CSV": "text/csv"}

#: The last format picked on any page, which every page's picker starts on.
_LAST_PICKED = "downloads.format"


def format_picker(key: str) -> str:
    """The format this page's downloads are offered in."""
    widget = f"{key}.format"
    return keep(_LAST_PICKED, st.segmented_control(
        "Download as", FORMATS, default=starting(_LAST_PICKED, FORMATS[0]),
        required=True, key=widget,
        help="JSON and YAML hold everything. A CSV holds the main table — a row per "
             "column, or per field — with lists and objects in a cell written as JSON. "
             "JSON is what the commands and the Result viewer read back.",
    ))


def offer_download(
    where: Any, label: str, artifact: Artifact, *, fmt: str, bundle: Path, key: str,
    help: str, **button: Any,
) -> None:
    """A download button for ``artifact`` in ``fmt``, named after ``bundle``; the file is
    written when the button is pressed, not on every run of the page."""
    where.download_button(
        label, data=lambda: artifact.text(fmt),
        file_name=dataset_file_name(bundle, artifact.file_name(fmt)), mime=_MIME[fmt],
        key=key, help=help, **button,
    )

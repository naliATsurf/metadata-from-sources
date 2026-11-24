"""The way from a module page to the viewers of what it reads.

A module runs a stage on a dataset, for a standard, perhaps from a file a run saved; each
of those has a page of its own that shows it whole: the Data explorer the dataset's
files, the Standard viewer the standard's fields and external resources, the Result
viewer the run a saved file belongs to. :func:`render_viewer_links` puts a button to each
that applies above a module's form, so a reader checks what goes in without leaving to
look for it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Tuple

import streamlit as st

#: A button: its label, its icon, what it shows, and what a click does.
Link = Tuple[str, str, str, Callable[[], None]]


def render_viewer_links(
    key: str,
    *,
    bundle: Optional[Path] = None,
    standard: Optional[str] = None,
    saved: Optional[Path] = None,
) -> None:
    """A button, side by side, to each viewer of what a module reads: ``bundle``'s files,
    ``standard``'s fields, and the run ``saved`` was saved with — each only when given,
    and there to show."""
    links = viewer_links(bundle=bundle, standard=standard, saved=saved)
    if not links:
        return
    for column, (label, icon, help_text, go) in zip(st.columns(len(links) + 1), links):
        if column.button(label, key=f"{key}.{label}", icon=icon, help=help_text,
                         width="stretch"):
            go()


def viewer_links(
    *, bundle: Optional[Path] = None, standard: Optional[str] = None,
    saved: Optional[Path] = None,
) -> List[Link]:
    """The buttons :func:`render_viewer_links` draws, in order."""
    # Imported here: the viewer pages import the components that draw the modules.
    from demo import workspace
    from demo.pages import data_explorer, result_viewer, standard_viewer

    links: List[Link] = []
    if bundle is not None and bundle.is_dir():
        links.append(("Open in Data explorer", ":material/folder_open:",
                      "The dataset's files, as the pipeline reads them.",
                      lambda: data_explorer.open_on(bundle)))
    if standard and standard in workspace.standard_choices():
        links.append(("Open in Standard viewer", ":material/rule:",
                      "The standard's fields, and the external resources they are tied to.",
                      lambda: standard_viewer.open_on(standard)))
    if saved is not None and result_viewer.saved_records(saved.parent):
        links.append(("Open in Result viewer", ":material/fact_check:",
                      "The run this file was saved with, every file of it a tab.",
                      lambda: result_viewer.open_on(saved.parent)))
    return links

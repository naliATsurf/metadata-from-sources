"""Choosing which optional columns a results table shows.

A results table has a couple of columns that identify a row and several that qualify
it. Which of the latter are worth screen space depends on what the reader is looking
for, and a table that shows all of them scrolls sideways and clips the last. So the
optional set is theirs to pick, and kept across a switch to another module
(:mod:`demo.components.kept_values`).
"""

from __future__ import annotations

from typing import Any, Sequence

import streamlit as st

from demo.components.kept_values import keep, starting


def column_chooser(
    optional: Sequence[str],
    *,
    key: str,
    container: Any = None,
    label: str = "Columns shown",
    shown_at_first: Sequence[str] | None = None,
) -> list[str]:
    """Render the chooser and return the optional columns to show.

    Args:
        optional: The columns a reader may hide, in table order.
        key: Session-state key prefix for the widget.
        container: Where to draw. Defaults to the current context.
        label: The widget's label.
        shown_at_first: The columns shown before the reader chooses; all of them when
            not given.

    Returns:
        The chosen column names, in the order given by ``optional``.
    """
    target = container if container is not None else st
    widget = f"{key}.columns"
    first = list(shown_at_first if shown_at_first is not None else optional)
    chosen = keep(widget, target.multiselect(
        label,
        list(optional),
        default=[name for name in starting(widget, first) if name in optional],
        key=widget,
        help="Hide what you are not reading; the table fits the window instead of "
             "scrolling sideways.",
    ))
    return [name for name in optional if name in chosen]

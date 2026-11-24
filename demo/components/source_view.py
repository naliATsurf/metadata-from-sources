"""Show a source where it is, highlighted: a quote in its document, a column in its
table, a row in its codebook, a calculation with the columns it was given.

A result names each source as ``source#location`` (:mod:`demo.components.sources`). To
check one, a reader would open the file and count characters. So wherever a result
names a source it opens the source in a dialog over the page, so the reader keeps their
place in the results: in a line, as a button (:func:`source_button`, and
:func:`render_lines` for a line naming several); in a table, as a cell a click on which
opens it (:func:`clicked_cell`). What the dialog shows:

- a quote: the document's text, scrolled to the quote, the quoted characters marked;
  for a PDF, also the page the quote is on, with the quote marked on it;
- a column: its table, the column marked and pinned, and what its values are;
- a codebook row: the codebook around the row, the row marked;
- a calculation: what it computes, the table it was run on, and the columns it was
  given, marked in the table.

A source that cannot be shown says why (:func:`~demo.components.sources.find`), and
shows what the result itself saved of it: a quote's words, a codebook row restated. The
whole file is a button away, in the Data explorer, and a calculation's code in the Tool
explorer.
"""

from __future__ import annotations

import html
import inspect
import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple

import streamlit as st

from demo.components import file_view
from demo.components.marks import CLICK_MARK, NOT_EXACT_MARK, escape_markdown
from demo.components.sources import (
    CALCULATION, COLUMN, LOOKUP, NO_FILES, QUOTE, ROW, WHOLE_DATASET, Found, Source,
    SourceFiles, find, readable_location,
)
from metasource.context.pdf_text import page_label
from metasource.registries import registry_title

#: How a marked place is coloured: a light yellow, with dark text, under either theme.
MARK_STYLE = "background-color: #ffe066; color: #1f1f1f"

#: Rows of a table shown with its column marked.
ROWS_SHOWN = 1_000

#: Rows of a codebook shown either side of the row.
ROWS_AROUND = 5

#: The height of a document's text, in pixels.
TEXT_HEIGHT = 360


@dataclass(frozen=True)
class Line:
    """A line of Markdown naming sources: ``text``, each source a button after it, then
    ``after`` on the same line and ``below`` under it."""

    text: str
    sources: Tuple[Source, ...] = ()
    after: str = ""
    below: str = ""

    @property
    def markdown(self) -> str:
        """The line as Markdown, its sources written out as ``source#location``."""
        line = " ".join(part for part in (
            self.text, *(f":gray[· {escape_markdown(str(s))}]" for s in self.sources),
            self.after,
        ) if part)
        return f"{line}  \n{self.below}" if self.below else line


def render_lines(lines: Sequence[Line], *, files: SourceFiles, key: str) -> None:
    """Each line, its sources as buttons that show them where they are."""
    for index, line in enumerate(lines):
        if not line.sources:
            st.markdown(line.markdown)
            continue
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.markdown(line.text, width="content")
            for number, source in enumerate(line.sources):
                source_button(source, files=files, key=f"{key}.{index}.{number}")
            if line.after:
                st.markdown(line.after, width="content")
        if line.below:
            st.markdown(line.below)


def source_label(source: Source, files: SourceFiles = NO_FILES) -> str:
    """Where ``source`` is, in words (:func:`~demo.components.sources.readable_location`);
    for a quote that is not the document's own characters, saying so."""
    label = readable_location(source, files)
    return label if source.exact else f"{label} · {NOT_EXACT_MARK}"


def source_button(source: Source, *, files: SourceFiles, key: str) -> None:
    """Where ``source`` is, as a button that shows it there."""
    if st.button(escape_markdown(source_label(source, files)), key=key, type="tertiary",
                 icon=":material/find_in_page:",
                 help="Show in source: the place in its file, highlighted."):
        show_source(source, files=files, key=key)


def show_source(
    source: Source, *, files: SourceFiles, key: str,
    on_dismiss: Optional[Callable[[], None]] = None,
) -> None:
    """``source`` where it is, in a dialog over the page; ``on_dismiss`` is called when
    the reader closes it."""
    @st.dialog("Show in source", width="large", on_dismiss=on_dismiss or "ignore")
    def show() -> None:
        render_in_source(source, files=files, key=f"{key}.shown")

    show()


def clicked_cell(selection: Mapping[str, Any], *, table: str) -> Optional[Tuple[int, str]]:
    """The cell of the table under the key ``table`` clicked since the last run, as
    ``(row, column)``; ``None`` when none was.

    A clicked cell stays selected, and every widget's change reruns the page: only a
    cell other than the last one seen is a click, so a dialog it opens does not open
    again on the next change elsewhere. :func:`unclick` clears it, so the same cell can
    be clicked again.
    """
    cells = [tuple(cell) for cell in selection.get("cells", [])]
    clicked = cells[0] if cells else None
    seen = f"{table}.clicked"
    if clicked == st.session_state.get(seen):
        return None
    st.session_state[seen] = clicked
    return clicked


def marked_sources(rows: Sequence[dict[str, Any]], sources: Sequence[Optional[Source]], *,
                   column: str) -> list[dict[str, Any]]:
    """``rows``, the ``column`` cell of each one with a source to show marked
    :data:`~demo.components.marks.CLICK_MARK`, so a reader sees which cells a click
    opens, and a quote that is not exact marked so too. ``sources`` are the rows' own,
    in their order."""
    def marked(cell: str, source: Source) -> str:
        return f"{CLICK_MARK} {cell}" + ("" if source.exact else f" · {NOT_EXACT_MARK}")

    return [{**row, column: marked(row[column], source)} if source else row
            for row, source in zip(rows, sources)]


def unclick(table: str) -> Callable[[], None]:
    """A callback clearing the cell selected in the table under the key ``table``, its
    selected rows kept: what closing the dialog a cell opened does."""
    def clear() -> None:
        state = st.session_state.get(table)
        rows = list(getattr(getattr(state, "selection", None), "rows", None) or [])
        st.session_state[table] = {"selection": {"rows": rows, "columns": [], "cells": []}}
        st.session_state[f"{table}.clicked"] = None

    return clear


def render_in_source(source: Source, *, files: SourceFiles, key: str) -> None:
    """``source`` where it is, highlighted, or why it cannot be shown."""
    found = find(source, files)
    named = f"**{escape_markdown(source_label(source, files))}**"
    if found.path is not None:
        named += f" · `{found.path.name}`"
    st.markdown(named)
    if found.changed:
        st.warning(f"`{found.path.name}` changed since the catalog was made: what is "
                   "shown may not be what the run read.", icon=":material/history:")
    if found.problem:
        st.warning(found.problem, icon=":material/search_off:")
        _render_saved(source)
        _render_open(found, files, key=key)
        return
    {QUOTE: _render_quote, COLUMN: _render_column, ROW: _render_row,
     CALCULATION: _render_calculation, LOOKUP: _render_lookup}[source.kind](found, key=key)
    _render_open(found, files, key=key)


def _render_saved(source: Source) -> None:
    """What the result saved of a source whose file cannot be shown: a quote's words,
    a codebook row restated."""
    if source.kind in (QUOTE, ROW) and source.quote:
        mark = "" if source.exact else f" · {NOT_EXACT_MARK}"
        st.markdown(f"**Saved with the result**{mark} · “{escape_markdown(source.quote)}”")


# ---------------------------------------------------------------------------
# A quote
# ---------------------------------------------------------------------------


def _render_quote(found: Found, *, key: str) -> None:
    """The quote, to check against the text; then the document's text scrolled to it,
    and a PDF's page with it marked."""
    start, end = found.source.span
    if found.source.quote:
        st.markdown(f"**Quoted** · “{escape_markdown(found.source.quote)}”")
    if found.differs:
        st.warning("The text at these characters is not the quote: the file may have "
                   "changed since the run.", icon=":material/difference:")
    elif not found.source.exact:
        st.info("Not exact: the quote is found here only once case, spacing, and "
                "characters other than letters and digits are set aside, such as a "
                "hyphen at a line end or a symbol the PDF has no character for. Compare "
                "the quote with the text marked below.", icon=":material/difference:")
    if found.pdf is None:
        st.caption(f"Characters {start:,}–{end:,} of {len(found.text):,}, marked.")
        _render_text(found.text, start, end, key=key)
        return
    _render_pdf_quote(found, key=key)


def _render_pdf_quote(found: Found, *, key: str) -> None:
    """A PDF's quote on its page, any other page a step away, beside the text read from
    the page shown, the quote marked in both; in full screen, the page alone, larger
    and sharper."""
    pdf, (start, end) = found.pdf, found.source.span
    first, last = pdf.pages_of(start, end)
    page_key, full_key = f"{key}.page@{found.source}", f"{key}.full@{found.source}"
    # Opened on the quote's page. Set here, not as the widget's value: the buttons turning
    # the page set it too, and Streamlit warns of a widget given both.
    st.session_state.setdefault(page_key, first)
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        page = int(st.number_input(
            "Page", min_value=1, max_value=pdf.page_count, step=1,
            key=page_key, width=150,
            help=f"Any page of the {pdf.page_count}; the quote is on {page_label((first, last))}.",
        ))
        file_view.render_page_steps(page_key, page, pdf.page_count)
        st.button("Back to the quote", key=f"{key}.back@{found.source}",
                  icon=":material/format_quote:", disabled=first <= page <= last,
                  on_click=_set, args=(page_key, first))
        full = file_view.full_screen_toggle(full_key)
    on_it = first <= page <= last
    st.caption(
        f"Page {page} of {pdf.page_count} · the quote is on {page_label((first, last))}"
        + (", marked" if on_it else "")
        + "."
    )
    boxes = [box[1:] for box in pdf.boxes_of(start, end) if box[0] == page]
    if full:
        st.html(file_view.FULL_SCREEN)
        st.image(file_view.page_url(found.path, page, boxes,
                                    resolution=file_view.FULL_SCREEN_RESOLUTION),
                 caption=f"Page {page}", width="stretch")
        return
    page_side, text_side = st.columns([3, 2], gap="medium")
    with page_side:
        st.image(file_view.page_url(found.path, page, boxes),
                 caption=f"Page {page}", width="stretch")
    with text_side:
        _render_page_text(pdf, page, start, end, key=key)


def _render_page_text(pdf: Any, page: int, start: int, end: int, *, key: str) -> None:
    """The text read from page ``page``, the part of ``[start, end)`` on it marked and
    scrolled to."""
    first, last = pdf.page_span(page)
    text = pdf.text[first:last]
    if not text.strip():
        st.info("Nothing on this page is in the text: what it holds is left out, such as "
                "the reference list, or it has no text, such as a full-page figure.")
        return
    marked = (max(start, first) - first, min(end, last) - first) if start < last and end > first else (0, 0)
    _render_text(text, *marked, key=f"{key}-page-{page}", height=TEXT_HEIGHT * 2)


def _set(key: str, value: Any) -> None:
    """A callback setting the widget under ``key`` to ``value``."""
    st.session_state[key] = value


def _render_text(text: str, start: int, end: int, *, key: str,
                 height: int = TEXT_HEIGHT) -> None:
    """``text`` in a box of its own height, ``[start, end)`` marked and scrolled to; none
    of it when ``start`` is ``end``."""
    box = "source-text-" + re.sub(r"[^A-Za-z0-9_-]", "-", key)
    mark = (f'<mark style="{MARK_STYLE}; padding: 0.1rem 0;">'
            f"{html.escape(text[start:end])}</mark>") if start < end else ""
    st.html(
        f'<div id="{box}" style="position: relative; height: {height}px; '
        "overflow-y: auto; white-space: pre-wrap; font-family: monospace; "
        "font-size: 0.85rem; line-height: 1.5; padding: 0.75rem 1rem; "
        'border: 1px solid rgba(128, 128, 128, 0.35); border-radius: 0.5rem;">'
        f"{html.escape(text[:start])}{mark}{html.escape(text[end:])}</div>"
        # Scrolled so the mark is a third of the way down the box: the box only, not
        # the page or the dialog around it.
        "<script>(function scroll(tries) {"
        f'  const box = document.getElementById("{box}");'
        '  const mark = box && box.querySelector("mark");'
        "  if (mark && box.clientHeight) {"
        "    box.scrollTop = Math.max(0, mark.offsetTop - box.clientHeight / 3);"
        "  } else if (tries > 0) { setTimeout(() => scroll(tries - 1), 50); }"
        "})(40);</script>",
        unsafe_allow_javascript=True,
    )


# ---------------------------------------------------------------------------
# A column, a codebook row, a calculation
# ---------------------------------------------------------------------------


def _render_column(found: Found, *, key: str) -> None:
    """The table, the column marked and pinned first, and what its values are."""
    [column] = found.columns
    facts = file_view.columns_of(found.frame[[column]]).iloc[0]
    st.caption(
        # In a code span, as written: Markdown's escapes would show.
        f"Column `{column}` of {len(found.frame.columns)}, marked: "
        f"read as {facts['read as']} · {facts['missing']:,} missing · "
        f"{facts['distinct']:,} distinct · {found.rows:,} rows"
    )
    _render_table(found, key=key)


def _render_row(found: Found, *, key: str) -> None:
    """The codebook around the row, the row marked, rows numbered from 1."""
    frame, row = found.frame, found.row
    low, high = max(0, row - ROWS_AROUND), min(len(frame), row + ROWS_AROUND + 1)
    shown = frame.iloc[low:high].copy()
    shown.index = range(low + 1, high + 1)
    around = "" if (low, high) == (0, len(frame)) else ", with the rows around it"
    st.caption(f"Row {row + 1} of {len(frame):,}, marked{around}.")
    st.dataframe(
        shown.style.apply(
            lambda cells: [MARK_STYLE if cells.name == row + 1 else ""] * len(cells), axis=1,
        ),
        key=f"{key}.row",
    )


def _render_calculation(found: Found, *, key: str) -> None:
    """What the calculation computes, what it was run on and given, and its columns
    marked in the table."""
    tool = found.tool
    # Its first paragraph, as the Tool explorer writes it: its ``code`` in backticks.
    computes = inspect.cleandoc(tool.description or tool.name).split("\n\n")[0]
    computes = " ".join(computes.split()).replace("``", "`")
    st.markdown(f"**{escape_markdown(tool.name)}** · {computes}")
    given = ", ".join(f"`{argument}` = `{column}`" for argument, column in found.source.arguments)
    on = f"`{found.source.resource}`" if found.source.resource else WHOLE_DATASET
    st.markdown(f"**Run on** · {on}" + (f" · **given** {given}" if given else ""))
    if found.frame is not None and found.columns:
        _render_table(found, key=key)


def _render_table(found: Found, *, key: str) -> None:
    """The table's first rows, ``found.columns`` marked and pinned."""
    shown = found.frame.head(ROWS_SHOWN)
    if found.rows > len(shown):
        st.caption(f"The first {len(shown):,} of {found.rows:,} rows.")
    marked = list(found.columns)
    st.dataframe(
        shown.style.set_properties(subset=marked, **_css(MARK_STYLE)),
        column_config={str(column): st.column_config.Column(pinned=True) for column in marked},
        key=f"{key}.table",
    )


def _css(style: str) -> dict[str, str]:
    """``"a: b; c: d"`` as ``{"a": "b", "c": "d"}``."""
    return dict(part.split(": ", 1) for part in style.split("; "))


# ---------------------------------------------------------------------------
# A lookup in a public registry
# ---------------------------------------------------------------------------


def _render_lookup(found: Found, *, key: str) -> None:
    """The records the registry gave for the query, a row each."""
    source = found.source
    registry = registry_title(source.resource)
    if not source.records:
        st.caption(f"{registry} {source.edition} holds no record for "
                   f"“{escape_markdown(source.name)}”.")
        return
    several = len(source.records) > 1
    st.caption(f"{registry} {source.edition} · “{escape_markdown(source.name)}”"
               + (f" · {len(source.records)} records, none chosen" if several else ""))
    st.dataframe([dict(record) for record in source.records], hide_index=True,
                 key=f"{key}.records")


# ---------------------------------------------------------------------------
# The whole file
# ---------------------------------------------------------------------------


def _render_open(found: Found, files: SourceFiles, *, key: str) -> None:
    """A button to the whole file in the Data explorer, or the calculation's code in the
    Tool explorer."""
    # Imported here: the pages import the views that show sources.
    if found.source.kind == CALCULATION and found.tool is not None:
        if st.button("Open in Tool explorer", key=f"{key}.tools", icon=":material/calculate:",
                     help="What the calculation is given, how it combines tables, and "
                          "its code."):
            from demo.pages import tool_explorer

            tool_explorer.open_on(found.source.tool)
    elif found.path is not None and files.root is not None:
        if st.button("Open in Data explorer", key=f"{key}.explorer",
                     icon=":material/folder_open:",
                     help="The whole file as the pipeline reads it, among the folder's."):
            from demo.pages import data_explorer

            page = None
            if found.pdf is not None and found.source.span:
                page = found.pdf.pages_of(*found.source.span)[0]
            data_explorer.open_at(files.root, found.path, page=page)

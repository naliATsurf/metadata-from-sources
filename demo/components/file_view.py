"""One file of a bundle as the pipeline reads it — what the Data explorer shows.

Each file is read through the context the pipeline reads it through
(:func:`metasource.context.create_context`), so what is shown is what the stages get. A
file read wrongly shows here as it reaches them: a table read with the wrong delimiter
as one column, a number column read as text, a README in another encoding with odd
characters, a PDF read out of order with its columns run together.

- A table: its rows, each column's type, missing and distinct values, and the file's
  first lines as written, to hold the reading against.
- A document: its text, and the passages search ranks and a citation points into.
- A PDF: each page beside the text it was converted to, then its text and passages as
  for any document.
- A workbook: each sheet as it was split — which cells were read as a table, a codebook
  or notes — coloured over the sheet as written, and each piece as the pipeline reads it.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any, Optional, Sequence

import pandas as pd
import streamlit as st

from metasource.context import TextContext, create_context
from metasource.context.pdf_text import PdfText, page_label, read_pdf_text
from metasource.context.text_context import is_pdf
from metasource.context.workbook import (
    CODEBOOK,
    NOTES,
    TABLE,
    Region,
    WorkbookLayout,
    sheet_as_written,
)

#: Rows of a table read for the page; a larger table says how many it has.
ROWS_SHOWN = 10_000

#: Lines of a file shown as written.
RAW_LINES = 40

#: How sharp a PDF page is drawn, in dots per inch: an A4 page some 2,500 pixels wide,
#: sharp beside its text on a high-density screen.
PAGE_RESOLUTION = 300

#: How sharp a PDF page is drawn in full screen: an A4 page some 3,300 pixels wide,
#: enough to fill a high-density laptop screen.
FULL_SCREEN_RESOLUTION = 400

#: A dialog widened to the window, for a page to be read: only while its content holds
#: this, so only in full screen.
FULL_SCREEN = (
    '<style>div[role="dialog"] { width: 96vw !important; max-width: 96vw !important; }'
    "</style>"
)

#: The height of a pane of text, in pixels: about a page drawn beside it.
TEXT_HEIGHT = 720

_DELIMITERS = {",": "comma-separated", "\t": "tab-separated", ";": "semicolon-separated",
               " ": "space-separated",
               "|": "pipe-separated"}
_ENCODINGS = {"cp1252": "Windows' encoding (cp1252)", "latin-1": "Latin-1"}


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def render_table(path: Path, role: str) -> None:
    """A table: its rows, its columns, and its first lines as written."""
    try:
        table = _table(str(path), path.stat().st_mtime_ns)
    except Exception as problem:  # noqa: BLE001 — a file that cannot be read is the finding
        st.error(f"The pipeline cannot read this table. {type(problem).__name__}: {problem}")
        _render_as_written(path)
        return
    frame, rows = table["frame"], table["rows"]
    st.caption(" · ".join([
        role, f"{rows:,} rows", f"{len(frame.columns)} columns",
        _DELIMITERS.get(table["delimiter"], f"separated by {table['delimiter']!r}"),
        _size(path),
    ]))
    rows_tab, columns_tab, written_tab = st.tabs(["Rows", "Columns", "As written"])
    with rows_tab:
        if rows > len(frame):
            st.caption(f"The first {len(frame):,} of {rows:,} rows.")
        st.dataframe(frame)
    with columns_tab:
        if rows > len(frame):
            st.caption(f"Of the first {len(frame):,} rows.")
        st.dataframe(columns_of(frame), hide_index=True)
    with written_tab:
        _render_as_written(path)


def table_as_read(path: Path) -> dict[str, Any]:
    """The table read as the pipeline reads it: its first :data:`ROWS_SHOWN` rows as
    ``frame``, how many it has as ``rows``, and its ``delimiter``."""
    return _table(str(path), path.stat().st_mtime_ns)


@st.cache_data(show_spinner=False, max_entries=16)
def _table(path: str, mtime: int) -> dict[str, Any]:
    """The table read as the pipeline reads it; ``mtime`` only keys the cache."""
    context = create_context(path, name=Path(path).stem)
    resource = context.resources[0]
    return {
        "frame": context.read_resource(resource, limit=ROWS_SHOWN),
        "rows": context.get_resource_info(resource).item_count,
        "delimiter": context.get_delimiter(resource),
    }


def columns_of(frame: pd.DataFrame) -> pd.DataFrame:
    """A row per column: the type it was read as, its missing and distinct values, and a
    few of them."""
    return pd.DataFrame({
        "column": [str(name) for name in frame.columns],
        "read as": [_kind(frame[name]) for name in frame.columns],
        "missing": [int(frame[name].isna().sum()) for name in frame.columns],
        "distinct": [int(frame[name].nunique()) for name in frame.columns],
        "examples": [
            ", ".join(str(value) for value in frame[name].dropna().unique()[:5])
            for name in frame.columns
        ],
    })


def _kind(column: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(column):
        return "true/false"
    if pd.api.types.is_integer_dtype(column):
        return "whole number"
    if pd.api.types.is_float_dtype(column):
        return "number"
    if pd.api.types.is_datetime64_any_dtype(column):
        return "date"
    return "text"


def _render_as_written(path: Path) -> None:
    """The file's first lines as its bytes have them, to compare a reading with."""
    with path.open("rb") as file:
        head = file.read(64 * 1024)
    lines = head.decode("utf-8", errors="replace").splitlines()[:RAW_LINES]
    st.caption(f"The first {len(lines)} lines.")
    st.code("\n".join(lines), language=None)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def render_document(path: Path, role: str, *, key: str) -> None:
    """A document: its text as read, and its passages. A PDF is shown page by page too,
    the page picked kept under ``key``."""
    if is_pdf(path):
        _render_pdf(path, role, key=key)
        return
    try:
        document = _document(str(path), path.stat().st_mtime_ns)
    except Exception as problem:  # noqa: BLE001 — a file that cannot be read is the finding
        st.error(f"The pipeline cannot read this document. {type(problem).__name__}: {problem}")
        _render_as_written(path)
        return
    facts = [role, f"{len(document['text'].split()):,} words",
             f"{len(document['passages'])} passages", _size(path)]
    if document["encoding"] in _ENCODINGS:
        facts.append(f"not UTF-8: read in {_ENCODINGS[document['encoding']]}")
    st.caption(" · ".join(facts))
    text_tab, passages_tab = st.tabs(["Text", "Passages"])
    with text_tab:
        _render_text(document["text"])
    with passages_tab:
        _render_passages(path.stem, document["passages"])


def document_as_read(path: Path) -> dict[str, Any]:
    """The document read as the pipeline reads it: its ``text``, its ``encoding``, and
    its ``passages`` as ``(start, end, text)``."""
    return _document(str(path), path.stat().st_mtime_ns)


@st.cache_data(show_spinner=False, max_entries=16)
def _document(path: str, mtime: int) -> dict[str, Any]:
    """The document read as the pipeline reads it; ``mtime`` only keys the cache."""
    resource = Path(path).stem
    context = TextContext({resource: path})
    return {
        "text": context.read_text(resource),
        "encoding": context.get_resource_info(resource).encoding,
        "passages": [
            (chunk.start_offset, chunk.start_offset + len(chunk.text), chunk.text)
            for chunk in context.get_chunks(resource)
        ],
    }


def _render_pdf(path: Path, role: str, *, key: str) -> None:
    converted = read_pdf_text(str(path))
    count = converted.page_count
    if not count:
        return
    facts = [role, f"PDF, {count} pages"]
    if converted.text:
        facts.append(f"{len(converted.text.split()):,} words")
    st.caption(" · ".join([*facts, _size(path)]))
    tabs = (["Page by page", "Text", "Passages", "Headings"] if converted.text
            else ["Page by page"])
    pages_tab, *text_tabs = st.tabs(tabs)
    with pages_tab:
        _render_pages(path, converted, key=key)
    if text_tabs:
        with text_tabs[0]:
            _render_text(converted.text)
        with text_tabs[1]:
            passages = _document(str(path), path.stat().st_mtime_ns)["passages"]
            _render_passages(path.stem, passages, pages=converted.pages_of)
        with text_tabs[2]:
            _render_headings(path, converted, key=key)


def _render_pages(path: Path, converted: PdfText, *, key: str) -> None:
    """A page of the PDF beside the text it was converted to; in full screen, the page
    alone in a dialog widened to the window, larger and sharper, any other page a step
    away."""
    count = converted.page_count
    page_key, full_key = f"{key}.page@{path}", f"{key}.full@{path}"

    def controls() -> tuple[int, bool]:
        with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
            page = int(st.number_input("Page", min_value=1, max_value=count, step=1,
                                       key=page_key, width=150,
                                       help=f"Any page of the {count}."))
            render_page_steps(page_key, page, count)
            return page, full_screen_toggle(full_key)

    if st.session_state.get(full_key):
        def leave() -> None:
            st.session_state[full_key] = False

        @st.dialog(path.name, width="large", on_dismiss=leave)
        def full_screen() -> None:
            page, full = controls()
            if not full:
                st.rerun()
            st.html(FULL_SCREEN)
            st.image(page_url(path, page, resolution=FULL_SCREEN_RESOLUTION),
                     caption=f"Page {page} of {count}", width="stretch")

        full_screen()
        st.caption(f"Page {st.session_state.get(page_key, 1)} of {count}, in full screen.")
        return
    page, _ = controls()
    st.caption(f"Page {page} of {count}.")
    drawn, read = st.columns([3, 2], gap="medium")
    with drawn:
        st.image(page_url(path, page), caption=f"Page {page}", width="stretch")
    with read:
        text = converted.text[slice(*converted.page_span(page))].strip() if converted.text else ""
        if text:
            _render_text(text)
        elif converted.unreadable:
            st.info(f"No text: {converted.unreadable}.")
        else:
            st.info(
                "Nothing on this page is in the text: what it holds is left out, such as "
                "the reference list, or it has no text, such as a full-page figure."
            )


def _render_headings(path: Path, converted: PdfText, *, key: str) -> None:
    """Every line the conversion read as a heading, what set it apart, and what it did —
    the reference list left out starts and ends at them — beside the PDF's own outline,
    which says what its headings are where it has one."""
    st.caption(f"Body text: {converted.body_size:g} pt.")
    acting = st.checkbox(
        "Only the headings that start or end the reference list", key=f"{key}.acting@{path}",
    )
    rows = [
        {"page": heading.page, "heading": heading.text, "size": f"{heading.size:g}",
         "found by": heading.found_by, "does": heading.does}
        for heading in converted.headings
        if not acting or heading.does.startswith(("starts", "ends"))
    ]
    if rows:
        st.dataframe(
            pd.DataFrame(rows).style.apply(
                lambda row: [_HEADING_SHADE.get(_heading_kind(row["does"]), "")] * len(row),
                axis=1,
            ),
            hide_index=True, width="stretch",
            column_config={"heading": st.column_config.TextColumn(width="large"),
                           "does": st.column_config.TextColumn(width="medium")},
        )
    else:
        st.caption("None.")
    outline = _outline(str(path), path.stat().st_mtime_ns)
    st.markdown("**The PDF's own outline**")
    if outline:
        st.dataframe(
            pd.DataFrame([{"level": level, "title": f"{'— ' * (level - 1)}{title}"}
                          for level, title in outline]),
            hide_index=True, width="stretch",
        )
    else:
        st.caption("None.")


#: The shade of a heading's row by what it did: start the reference list, or end it.
_HEADING_SHADE = {
    "starts": "background-color: rgba(255, 140, 0, 0.18)",
    "ends": "background-color: rgba(46, 160, 67, 0.15)",
}


def _heading_kind(does: str) -> str:
    """``starts`` for a heading that starts the reference list, ``ends`` for one that
    ends it; else ``""``."""
    if "starts the" in does:
        return "starts"
    return "ends" if does.startswith("ends") else ""


@st.cache_data(show_spinner=False, max_entries=16)
def _outline(path: str, mtime: int) -> list[tuple[int, str]]:
    """The PDF's outline — its bookmarks — as ``(level, title)``; ``mtime`` only keys
    the cache. Empty when it has none, or one that cannot be read."""
    import pdfplumber

    try:
        with pdfplumber.open(path) as pdf:
            return [(level, " ".join(str(title).split()))
                    for level, title, *_ in pdf.doc.get_outlines()]
    except Exception:  # noqa: BLE001 — no outline, or a broken one: nothing to compare
        return []


def page_image(path: Path, page: int, boxes: Sequence[tuple] = (), *,
               resolution: int = PAGE_RESOLUTION) -> bytes:
    """Page ``page`` of the PDF drawn as a PNG at ``resolution`` dots per inch, with
    ``boxes`` — ``(x0, top, x1, bottom)`` in points from the page's top left — marked on
    it."""
    return _page_image(str(path), path.stat().st_mtime_ns, page,
                       tuple(map(tuple, boxes)), resolution)


def page_url(path: Path, page: int, boxes: Sequence[tuple] = (), *,
             resolution: int = PAGE_RESOLUTION) -> str:
    """:func:`page_image` as a data URL, which Streamlit shows as it is: an image it
    serves itself it shrinks to 1,460 pixels wide, blurring the page."""
    png = page_image(path, page, boxes, resolution=resolution)
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def render_page_steps(page_key: str, page: int, count: int) -> None:
    """Buttons to the page before and after ``page`` of ``count`` — also the left and
    right arrow keys — turning the page chooser under ``page_key``."""
    for label, icon, shortcut, to, said in (
        ("Previous", ":material/chevron_left:", "Left", page - 1, "The page before."),
        ("Next", ":material/chevron_right:", "Right", page + 1, "The page after."),
    ):
        st.button(label, key=f"{page_key}.{label.lower()}", icon=icon, shortcut=shortcut,
                  disabled=not 1 <= to <= count, help=said,
                  on_click=_set_page, args=(page_key, to))


def _set_page(page_key: str, page: int) -> None:
    st.session_state[page_key] = page


def full_screen_toggle(key: str) -> bool:
    """Whether a PDF page is shown in full screen, as the toggle under ``key`` says."""
    return st.toggle("Full screen", key=key,
                     help="The page alone, the window widened to the screen and the page "
                          "drawn sharper, to read it.")


#: How a box is marked on a page: filled in a light yellow, edged in a darker one.
_BOX_FILL, _BOX_EDGE = (255, 214, 0, 80), (230, 150, 0, 255)


@st.cache_data(show_spinner=False, max_entries=64)
def _page_image(path: str, mtime: int, page: int, boxes: tuple = (),
                resolution: int = PAGE_RESOLUTION) -> bytes:
    """Page ``page`` of the PDF drawn as a PNG, ``boxes`` marked on it; ``mtime`` only
    keys the cache."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        drawn = pdf.pages[page - 1].to_image(resolution=resolution)
        if boxes:
            margin = 1.5
            drawn.draw_rects(
                [(x0 - margin, top - margin, x1 + margin, bottom + margin)
                 for x0, top, x1, bottom in boxes],
                fill=_BOX_FILL, stroke=_BOX_EDGE, stroke_width=max(1, resolution // 100),
            )
        image = drawn.annotated if boxes else drawn.original
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _render_text(text: str) -> None:
    st.code(text, language=None, wrap_lines=True, height=TEXT_HEIGHT)


def _render_passages(resource: str, passages: list, pages: Optional[Any] = None) -> None:
    """The passages search ranks, each with the citation a quote from it would carry."""
    rows = [
        {
            "citation": f"{resource}#{start}-{end}",
            **({"page": page_label(pages(start, end))} if pages else {}),
            "text": text,
        }
        for start, end, text in passages
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True)


# ---------------------------------------------------------------------------
# Files the pipeline does not read
# ---------------------------------------------------------------------------


_NOT_READ_YET: dict[str, str] = {}


def render_unused(path: Path) -> None:
    """A file of a kind the pipeline does not read."""
    st.info(
        _NOT_READ_YET.get(path.suffix.lower())
        or "The pipeline does not read this kind of file. It reads tables in CSV, and "
           "documents in .md, .txt and .pdf."
    )
    st.caption(_size(path))


def _size(path: Path) -> str:
    size = path.stat().st_size
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 ** 2:,.1f} MB"


# ---------------------------------------------------------------------------
# Workbooks
# ---------------------------------------------------------------------------


#: Rows of a sheet shown as written.
SHEET_ROWS = 100

#: What each kind of region is shown as, and the colour it is marked in over the sheet:
#: light, with dark text, so it reads under either theme.
_REGION_MARKS = {
    TABLE: ("table", "#dff3e4"),
    CODEBOOK: ("codebook", "#dde9fb"),
    NOTES: ("notes", "#fdf1cf"),
}


def render_workbook(
    path: Path, layout: WorkbookLayout, *, codebooks: set[Path], key: str
) -> None:
    """A workbook: a sheet at a time, how it was split and each piece as read.

    ``codebooks`` are the pieces the bundle read as codebooks: a table the workbook
    holds is one when its values are the bundle's column names, as for any CSV.
    """
    regions = [r for sheet in layout.sheets for r in sheet.regions]
    pieces = {r.path: r for r in regions}
    tables = sum(1 for p in pieces if p.endswith(".csv") and Path(p) not in codebooks)
    books = sum(1 for p in pieces if p.endswith(".csv") and Path(p) in codebooks)
    st.caption(" · ".join([
        "Workbook", f"{len(layout.sheets)} sheets", f"{tables} tables", f"{books} codebooks",
        *(["notes"] if layout.notes else []), _size(path),
    ]))
    names = [sheet.name for sheet in layout.sheets]
    picked = st.selectbox(
        "Sheet", names, key=f"{key}.sheet@{path}",
        format_func=lambda n: n + (" (hidden)" if _sheet(layout, n).hidden else ""),
    )
    sheet = _sheet(layout, picked)
    if not sheet.regions:
        st.info("The sheet is empty.")
        return
    read_tab, written_tab = st.tabs(["How it was read", "As written"])
    with read_tab:
        st.dataframe(pd.DataFrame([
            {"cells": r.cells, "read as": _read_as(r, codebooks), "piece": r.name, "how": r.how}
            for r in sheet.regions
        ]), hide_index=True)
        shown = list(dict.fromkeys(r.path for r in sheet.regions))
        piece = st.selectbox(
            "Piece", shown, key=f"{key}.piece@{path}@{picked}",
            format_func=lambda p: pieces[p].name,
        )
        region = pieces[piece]
        if piece.endswith(".csv"):
            render_table(Path(piece), _read_as(region, codebooks).capitalize())
        else:
            render_document(Path(piece), "Notes", key=f"{key}.notes")
    with written_tab:
        _render_sheet(path, sheet.name, sheet.regions)


def _sheet(layout: WorkbookLayout, name: str):
    return next(sheet for sheet in layout.sheets if sheet.name == name)


def _read_as(region: Region, codebooks: set[Path]) -> str:
    if region.kind == NOTES:
        return "notes"
    return "codebook" if Path(region.path) in codebooks else "data table"


def _render_sheet(path: Path, sheet: str, regions: tuple) -> None:
    """The sheet's first rows as written, each cell marked with the region it is in."""
    letters, rows = _sheet_cells(str(path), path.stat().st_mtime_ns, sheet)
    if not rows:
        st.info("The sheet is empty.")
        return
    frame = pd.DataFrame(rows, columns=letters, index=range(1, len(rows) + 1))
    marks = pd.DataFrame("", index=frame.index, columns=frame.columns)
    for region in regions:
        r0, c0, r1, c1 = region.box
        colour = _REGION_MARKS[region.kind][1]
        marks.iloc[r0:min(r1 + 1, len(rows)), c0:c1 + 1] = f"background-color: {colour}; color: #1f1f1f"
    shown = f"The first {len(rows)} rows" if len(rows) == SHEET_ROWS else "Every row"
    st.caption(
        f"{shown}. "
        + " · ".join(f":{name}[{label}]" for label, name in (
            ("table", "green"), ("codebook", "blue"), ("notes", "orange")))
    )
    st.dataframe(frame.style.apply(lambda _: marks, axis=None))


@st.cache_data(show_spinner=False, max_entries=16)
def _sheet_cells(path: str, mtime: int, sheet: str) -> tuple:
    """The sheet as written; ``mtime`` only keys the cache."""
    return sheet_as_written(path, sheet, SHEET_ROWS)

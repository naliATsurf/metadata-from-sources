"""A resolved catalog shown for reading: each column's description, and where it is stated.

The catalog's file names its parts as the resolver does — a link method, a link
confidence, alternatives — and keeps the shape of every column's values. A reader of a
run wants less: for each column, its description and unit, the type of source the
description is from and where it is stated, the quote, and the confidence. So the
Catalog tab shows that, a row per column, and a selected row every source's claim on it and what
its values look like. A click on a source shows it where it is, highlighted, and so
does every source the column's detail names (:mod:`demo.components.source_view`).
Collapsed below: every column more than one source spoke to, with
each source's claim — corroborated, in conflict, or kept as an alternative — and what
the catalog was made from: the folder, its files and the reader. The file itself is a button away
(:mod:`demo.components.result_tabs`); the module page's view
(:mod:`demo.components.catalog_view`) keeps every part for looking inside.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import streamlit as st

from demo.components.catalog_view import (
    CLAIMS_LEGEND, claim_lines, claim_tallies, range_shown, source_location, spoken_to,
    units_shown,
)
from demo.components.marks import GRADE_MARK, escape_markdown
from demo.components.source_view import (
    clicked_cell, marked_sources, render_lines, show_source, unclick,
)
from demo.components.sources import (
    NO_FILES, QUOTE, Source, SourceFiles, files_of, of_citation,
)
from metasource.router.bundle import ResolvedBundle
from metasource.router.catalog import ResolvedColumn

#: The type of source a column's description is from — the resolver's link method —
#: marked apart from the source itself.
SOURCE_TYPE = {
    "structured_dictionary": "▤ codebook table",
    "text_codebook": "≡ definition list",
    "prose_read": "¶ document text",
    "contested": "⚖ contested",
    "none": "– none",
}

_COLUMNS = {
    "Table": st.column_config.TextColumn(width="small", pinned=True),
    "Column": st.column_config.TextColumn(width="medium", pinned=True),
    "Description": st.column_config.TextColumn(
        width="large",
        help="What the column holds, as its source describes it. ⚖ a description its "
             "sources contest: each one still claimed is a row of its own, and none is "
             "taken."),
    "Unit": st.column_config.TextColumn(
        width="small",
        help="The column's unit, as its source gives it: a codebook table's unit column; "
             "the brackets after a term or its definition in a list of definitions "
             "(mass (g) – body mass); or, from a document's text, the unit the model "
             "read beside the description. A note follows when the quote does not "
             "state it: taken from the column's name, or not in the quote."),
    "Source": st.column_config.TextColumn(
        width="large",
        help="Where the description is stated: its type, then source#location. ▤ A "
             "codebook table: the codebook and its row. ≡ A list of definitions in a "
             "document, or ¶ a document's text: the document and the characters the "
             "sentence is at, counted from its start. – none, when no source describes "
             "the column. Click one marked 🔍 to see it where it is, highlighted. Not "
             "exact: the quote is found only once case, spacing and what is not a letter "
             "or digit are set aside; compare it with the text."),
    "Quote": st.column_config.TextColumn(
        width="large",
        help="The sentence the description is read from: as the document has it, or for "
             "a quote that is not exact, as the model quoted it."),
    "Confidence": st.column_config.TextColumn(
        width="small", help="Confidence in the description, from how its source states it."),
}


def render_catalog_tables(resolved: ResolvedBundle, *, key: str) -> None:
    """A row per column, a selected one in full below with its source where it is, and
    the corroboration, the coverage and the inputs collapsed."""
    columns = resolved.catalog.columns
    files = files_of(resolved)
    if columns:
        _render_columns(columns, files=files, key=key)
        _render_claims(columns, files=files, key=f"{key}.claims")
        with st.expander("Coverage"):
            st.markdown("  \n".join(coverage_lines(columns)))
    else:
        st.info("The tables have no columns.")
    with st.expander("Inputs"):
        _render_inputs(resolved)


#: How many columns a coverage line names before it says how many more there are.
_NAMED_MAX = 8


def coverage_lines(columns: list[ResolvedColumn]) -> list[str]:
    """How many columns a description was taken for, from which type of source and how
    sure; and which are contested, described by nothing, or rest on a quote not found."""
    several = len({column.resource for column in columns}) > 1
    described = [column for column in columns if column.resolved]

    def named(of: list[ResolvedColumn]) -> str:
        names = [f"`{f'{c.resource} › ' if several else ''}{c.name.strip()}`"
                 for c in of[:_NAMED_MAX]]
        more = len(of) - _NAMED_MAX
        return ", ".join(names) + (f", and {more} more" if more > 0 else "")

    lines = [f"**Columns described** · {len(described)} of {len(columns)}"]
    by_type = {kind: sum(1 for c in described if c.link_method == kind)
               for kind in SOURCE_TYPE}
    if described:
        lines.append("**Columns described from each type of source** · " + " · ".join(
            f"{SOURCE_TYPE[kind]} {count}" for kind, count in by_type.items() if count))
        by_grade = {grade: sum(1 for c in described if c.link_confidence == grade)
                    for grade in GRADE_MARK}
        lines.append("**Columns described by confidence** · " + " · ".join(
            f"{GRADE_MARK[grade]} {count}" for grade, count in by_grade.items() if count))
    for label, of in (
        ("Contested", [c for c in columns if c.contested_claims]),
        ("Not described", [c for c in columns if c.link_method == "none"]),
        ("Described from a quote not found as written",
         [c for c in described if c.link_unconfirmed]),
    ):
        if of:
            lines.append(f"**{label}** · {len(of)}: {named(of)}")
    return lines


def _render_columns(columns: list[ResolvedColumn], *, files: SourceFiles, key: str) -> None:
    several = len({column.resource for column in columns}) > 1
    rows, owners, sources = [], [], []
    for column in columns:
        for row, source in zip(rows_of(column, with_table=several, files=files),
                               sources_of(column)):
            rows.append(row)
            owners.append(column)
            sources.append(source)
    table_key = f"{key}.columns"
    table = st.dataframe(
        marked_sources(rows, sources, column="Source"),
        width="stretch", hide_index=True, key=table_key,
        height=min(600, 40 + 35 * len(rows)), column_config=_COLUMNS,
        on_select="rerun", selection_mode=["single-row", "single-cell"],
    )
    selection = getattr(table, "selection", {})
    clicked = clicked_cell(selection, table=table_key)
    if clicked is not None and clicked[1] == "Source" and sources[clicked[0]]:
        show_source(sources[clicked[0]], files=files, key=f"{key}.clicked",
                    on_dismiss=unclick(table_key))
    selected = selection.get("rows", [])
    for index in selected:
        with st.container(border=True):
            _render_column(owners[index], files=files, key=f"{key}.column")


def rows_of(column: ResolvedColumn, *, with_table: bool,
            files: SourceFiles = NO_FILES) -> list[dict[str, Any]]:
    """A column's rows: one, with the description taken; or, for a contested column,
    one per description still claimed, each with its own unit, source — its type, then
    where it is in ``files`` (:func:`_source`) — quote and confidence. The table and the column are named on
    the first row only, so a column reads as one block."""
    quotes = [source.quote if source and source.kind == QUOTE else ""
              for source in sources_of(column)]
    if not column.contested_claims:
        return [_named(column, with_table=with_table, first=True) | {
            "Description": column.description or "",
            "Unit": units_shown(column.units, column.units_note),
            "Source": _source(column.link_method, column.link_evidence, files),
            "Quote": quotes[0],
            "Confidence": GRADE_MARK.get(column.link_confidence, "—"),
        }]
    return [
        _named(column, with_table=with_table, first=index == 0) | {
            "Description": f"⚖ {claim.get('description') or ''}",
            "Unit": units_shown(claim.get("units"), claim.get("units_note")),
            "Source": _source(claim.get("method"), claim.get("evidence"), files),
            "Quote": quote,
            "Confidence": GRADE_MARK.get(claim.get("confidence"), "—"),
        }
        for index, (claim, quote) in enumerate(zip(column.contending, quotes))
    ]


def _source(method: Optional[str], evidence: Optional[str], files: SourceFiles) -> str:
    """Where a description is stated: its type of source (:data:`SOURCE_TYPE`), then
    where it is in ``files``; :data:`SOURCE_TYPE`'s none, for a column nothing
    describes."""
    kind = SOURCE_TYPE.get(method or "none", method or "")
    return " · ".join(part for part in (kind, source_location(evidence or "", files)) if part)


def sources_of(column: ResolvedColumn) -> list[Optional[Source]]:
    """The source of each of the column's rows (:func:`rows_of`): where its description
    is stated, or each contested claim's; ``None`` for a column no source describes. A
    quote that is not exact carries the words the model quoted."""
    claims = column.contending if column.contested_claims else [
        {"evidence": column.link_evidence, "quote": column.link_quote,
         "inexact_quote": column.link_inexact_quote}]
    return [of_citation(claim.get("evidence") or "",
                        claim.get("inexact_quote") or claim.get("quote") or "",
                        exact=not claim.get("inexact_quote"))
            for claim in claims]


def _named(column: ResolvedColumn, *, with_table: bool, first: bool) -> dict[str, Any]:
    """The table and the column a row is of: named on a column's first row only."""
    named = {"Table": column.resource if first else ""} if with_table else {}
    named["Column"] = column.name.strip() if first else ""
    return named


def _render_column(column: ResolvedColumn, *, files: SourceFiles, key: str) -> None:
    """One column: every source's claim on it, each source a button that shows it where
    it is, and what its values look like."""
    st.markdown(f"**{escape_markdown(column.name.strip())}** · "
                f"{escape_markdown(column.resource)}")
    if column.link_method != "none":
        render_lines(claim_lines(column), files=files, key=key)
    values = _values(column)
    if values:
        st.markdown(f"**Values** · {escape_markdown(values)}")


def _render_claims(columns: list[ResolvedColumn], *, files: SourceFiles, key: str) -> None:
    """Every column more than one source spoke to, each source's claim on a line,
    collapsed: corroborated, in conflict, or kept as an alternative."""
    spoken = spoken_to(columns)
    if not spoken:
        return
    several = len({column.resource for column in columns}) > 1
    with st.expander(f"Corroboration, conflicts and alternatives · {len(spoken)} columns"):
        st.caption(CLAIMS_LEGEND)
        for index, column in enumerate(spoken):
            name = column.name.strip()
            heading = f"{column.resource} › {name}" if several else name
            tallies = claim_tallies(column)
            with st.container(gap="xxsmall"):
                st.markdown(f"**{escape_markdown(heading)}**"
                            + (f" · {tallies}" if tallies else ""))
                render_lines(claim_lines(column), files=files, key=f"{key}.{index}")


def _values(column: ResolvedColumn) -> str:
    """What the column's values look like: their kind, range and how many differ."""
    parts = [column.value_label or "", range_shown(column)]
    if column.distinct_values:
        parts.append(", ".join(column.distinct_values))
    elif column.distinct_count is not None:
        parts.append(f"{column.distinct_count} different values")
    return " · ".join(part for part in parts if part)


def _render_inputs(resolved: ResolvedBundle) -> None:
    """The folder and the files the catalog was resolved from, and what read them."""
    def names(paths: list[Path]) -> str:
        return ", ".join(f"`{Path(path).name}`" for path in paths) or "none"

    st.markdown("  \n".join([
        f"**Folder** · `{Path(resolved.root).name}`",
        f"**Tables** · {names(resolved.tables)}",
        f"**Codebooks** · {names(resolved.codebooks)}",
        f"**Documents** · {names(resolved.documents)}",
        f"**Reader** · {escape_markdown(resolved.reader or 'no model')}",
    ]))

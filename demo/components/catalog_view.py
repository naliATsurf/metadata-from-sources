"""Render a resolved catalog as native Streamlit elements.

The terminal renderer in :mod:`metasource.router.display` draws the catalog as a Rich
table because that is what a terminal can show. A browser can do better: the
same evidence becomes a sortable table you can filter, with the contested
columns broken out underneath. Both read the resolved columns directly, so
there is no second copy of the catalog's meaning — only a second presentation.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from demo.components.kept_values import keep, starting
from demo.components.marks import GRADE_MARK, escape_markdown
from demo.components.source_view import Line, render_lines
from demo.components.sources import NO_FILES, SourceFiles, of_citation, readable_location
from demo.components.table_columns import column_chooser
from metasource.router.catalog import Catalog, ResolvedColumn


_UNRESOLVED = "— unresolved"
_CONTESTED = "⚖ contested:"


def render_catalog_view(
    catalog: Catalog, *, key: str, llm_calls: int = 0, files: SourceFiles = NO_FILES,
) -> None:
    """Render the filterable column table first, then the summary and the conflicts.

    Args:
        catalog: The resolved catalog to display.
        key: Prefix for this view's widget keys.
        llm_calls: LLM calls the resolution made; shown among the tallies when any.
        files: The files the catalog was resolved from: each claim's source is a button
            that shows it there.
    """
    columns = catalog.columns
    if not columns:
        st.info("The catalog resolved no columns.")
        return

    matching = _render_filters(columns, key=key)
    if not matching:
        st.caption("No columns match the current filters.")
    else:
        _render_table(
            matching,
            st.session_state.get(f"{key}.columns", list(OPTIONAL_COLUMNS)),
            key,
            files=files,
        )
    _render_summary(columns, llm_calls)
    _render_conflicts(columns, key, files=files)


def _render_summary(columns: list[ResolvedColumn], llm_calls: int) -> None:
    """Show the headline tallies: how much resolved, how well, how contested."""
    resolved = [c for c in columns if c.resolved]
    high = [c for c in resolved if c.link_confidence == "high"]
    contested = [c for c in columns if c.conflicts]

    resolved_col, high_col, conflict_col, source_col, *llm_col = st.columns(
        5 if llm_calls else 4
    )
    if llm_col:
        llm_col[0].metric("LLM calls", llm_calls)
    resolved_col.metric("Resolved", f"{len(resolved)}/{len(columns)}")
    high_col.metric("High confidence", len(high))
    conflict_col.metric("Conflicts", len(contested))
    source_col.metric(
        "Methods used",
        len({c.link_method for c in resolved}) or 0,
        help=", ".join(sorted({c.link_method for c in resolved})) or None,
    )

    if resolved:
        st.progress(len(resolved) / len(columns))


def _render_filters(
    columns: list[ResolvedColumn], *, key: str
) -> list[ResolvedColumn]:
    """Render the filter controls and return the columns that survive them."""
    resources = sorted({c.resource for c in columns})
    methods = sorted({c.link_method for c in columns})

    with st.container(border=True):
        search_col, resource_col, method_col = st.columns([2, 1.5, 1.5], gap="medium")
        query = search_col.text_input(
            "Search columns", placeholder="column name or meaning",
            value=starting(f"{key}.query", ""), key=f"{key}.query",
        ).strip().lower()
        chosen_resources = resource_col.multiselect(
            "Tables", resources, default=[], key=f"{key}.resources",
            placeholder="all tables",
        )
        chosen_methods = method_col.multiselect(
            "Methods",
            methods,
            default=[],
            key=f"{key}.methods",
            placeholder="all methods",
        )
        control_col, column_col = st.columns([1, 3], gap="medium")
        unresolved_only = control_col.checkbox(
            "Unresolved only", value=False, key=f"{key}.unresolved"
        )
        column_chooser(OPTIONAL_COLUMNS, key=key, container=column_col)

    def keeps(column: ResolvedColumn) -> bool:
        if chosen_resources and column.resource not in chosen_resources:
            return False
        if chosen_methods and column.link_method not in chosen_methods:
            return False
        if unresolved_only and column.resolved:
            return False
        if query:
            haystack = f"{column.name} {column.description or ''}".lower()
            if query not in haystack:
                return False
        return True

    keep(f"{key}.query", query)
    return [column for column in columns if keeps(column)]


# Named as the catalog names them, and as `metasource resolve` prints them. Always shown:
# the column and what it was resolved to. The rest are optional, so a narrow window can
# be given to the ones being read rather than clipping the last.
OPTIONAL_COLUMNS = (
    "link_confidence", "units", "link_evidence", "link_quote", "link_method", "value_label",
    "value_range",
)

# Only the two prose-bearing columns get a fixed width. The rest size to their content,
# so the grid fits the container instead of overflowing a fixed total and scrolling.
_WIDTHS = {"description": "medium", "link_quote": "large"}

_HELP = {
    "description": "What the column means, as resolved.",
    "link_confidence": "How sure the resolution is.",
    "value_label": "Coarse prior read from the column's own values.",
    "value_range": "The least and greatest value of a numeric column, in the profiled rows.",
    "link_method": "How the meaning was resolved.",
    "link_evidence": "Where the meaning was taken from.",
    "link_quote": "What that source actually says — the codebook row, or the sentence "
                  "located in the document.",
}


def _render_table(columns: list[ResolvedColumn], visible: list[str], key: str, *,
                  files: SourceFiles = NO_FILES) -> None:
    """Show the resolved columns as a sortable table.

    The explicit ``key`` matters: without one Streamlit identifies a dataframe by its
    position in the render tree, so switching to another module reuses this element
    for a differently shaped table and the frontend keeps the previous one's column
    sizing and sort state.
    """
    multi_table = len({c.resource for c in columns}) > 1
    rows = [
        _row(column, include_table=multi_table, visible=visible, files=files)
        for column in columns
    ]
    if not rows:
        return

    config: dict[str, Any] = {}
    for name in rows[0]:
        config[name] = st.column_config.TextColumn(
            width=_WIDTHS.get(name),
            help=_HELP.get(name),
            # Keep the identifying columns in view while the rest scroll.
            pinned=name in ("resource", "name"),
        )

    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
        height=min(600, 40 + 35 * len(rows)),
        column_config=config,
        key=f"{key}.table",
    )


def range_shown(column: ResolvedColumn) -> str:
    """A numeric column's range as the column matcher is shown it: ``0.97 to 1.11``."""
    if not column.value_range:
        return ""
    low, high = column.value_range
    return f"{low:g} to {high:g}"


def units_shown(units: str | None, note: str | None) -> str:
    """Units with where they are from, when that is not the quote: ``g — not in the
    quote``, so a unit is never shown as if the sentence beside it stated it."""
    if not units:
        return ""
    return f"{units} — {note}" if note else units


def _quote_shown(column: ResolvedColumn) -> str:
    """The quote, where it says more than the row beside it. A codebook row's is the row
    restated — its key, the description and units already shown — so only its notes
    are left; a sentence from a document is shown whole."""
    quote = column.link_quote or ""
    if column.link_method != "structured_dictionary":
        return quote
    rest = quote.split(" — ", 1)[1] if " — " in quote else ""
    for said in (column.description or "", f" [{column.units}]" if column.units else ""):
        rest = rest[len(said):] if said and rest.startswith(said) else rest
    rest = rest.strip()
    return rest[1:-1] if rest.startswith("(") and rest.endswith(")") else rest


def _row(
    column: ResolvedColumn, *, include_table: bool, visible: list[str],
    files: SourceFiles = NO_FILES,
) -> dict[str, Any]:
    """Flatten one resolved column into a table row, keeping only wanted columns."""
    available = {
        "link_quote": _quote_shown(column),
        "units": units_shown(column.units, column.units_note),
        "value_label": column.value_label or "",
        "value_range": range_shown(column),
        "link_method": column.link_method,
        "link_confidence": GRADE_MARK.get(column.link_confidence, ""),
        "link_evidence": source_location(column.link_evidence or "", files),
    }
    row: dict[str, Any] = {}
    if include_table:
        row["resource"] = _short(column.resource)
    row["name"] = column.name
    row["description"] = column.description or (
        f"{_CONTESTED} {' · '.join(column.contested_claims)}" if column.contested_claims
        else _UNRESOLVED
    )
    for name in OPTIONAL_COLUMNS:
        if name in visible:
            row[name] = available[name]
    return row


def _short(text: str, room: int = 44) -> str:
    """``text`` cut in the middle when longer than ``room``: a workbook's pieces share
    its long name, and differ only at the end, in the sheet."""
    if len(text) <= room:
        return text
    keep = room - 1
    return f"{text[:keep // 2]}…{text[-(keep - keep // 2):]}"


def source_location(citation: str, files: SourceFiles = NO_FILES) -> str:
    """A citation where it is, in words: a quote by its document's section and page or
    line, found in ``files`` (:func:`~demo.components.sources.readable_location`), and a
    codebook's ``codebook row 'mass'`` as ``codebook#row 'mass'``."""
    source = of_citation(citation)
    return readable_location(source, files) if source else citation


#: What the marks on each source's claim mean, wherever claims are listed.
CLAIMS_LEGEND = (
    "✓ taken · = agrees · ≠ differs · ⚠ the column's values disagree · ? quote not "
    "found as written · ⚖ contested, none taken"
)


def spoken_to(columns: list[ResolvedColumn]) -> list[ResolvedColumn]:
    """The columns more than one source spoke to: corroborated, in conflict, or with
    other claims kept."""
    return [c for c in columns if c.conflicts or c.corroborated_by or c.alternatives]


def claim_tallies(column: ResolvedColumn) -> str:
    """Coloured counts of a column's conflicts and agreeing sources, for its label."""
    parts = []
    differing = [a for a in column.alternatives if not agreement(a)[0]]
    findings = _findings(column)
    if findings or (column.conflicts and differing):
        count = len(findings) + (1 if any(_disagree(m) for m in column.conflicts) else 0)
        parts.append(f":orange[{count} conflict{'' if count == 1 else 's'}]")
    if column.corroborated_by:
        count = len(column.corroborated_by)
        parts.append(f":green[{count} agreeing source{'' if count == 1 else 's'}]")
    return " · ".join(parts)


def _disagree(message: str) -> bool:
    """The resolver's note that its sources disagree: shown by the claims themselves."""
    return message.startswith("sources disagree:")


def _summary(claim: dict[str, Any]) -> str:
    """A claim as the resolver names it in a conflict: ``method 'description'``."""
    return f"{claim.get('method')} '{claim.get('description') or claim.get('units') or '?'}'"


def _findings(column: ResolvedColumn) -> list[str]:
    """The conflicts the claims do not show: what the column's own values say of the
    claim taken."""
    alternatives = {_summary(a) for a in column.alternatives}
    return [
        m for m in column.conflicts
        if not _disagree(m) and m.split(": ", 1)[0] not in alternatives
    ]


#: A quote worth showing beside its claim: a sentence, not a codebook row restated.
_QUOTED = {"text_codebook", "prose_read"}


def _claim_line(
    mark: str, claim: dict[str, Any], *, colour: str = "", note: str = "", aside: str = "",
) -> Line:
    """One source's claim on a line: its mark, the value highlighted, and where it is
    from, as ``source#location`` in full — a button that shows it there. ``note`` is
    what the column's values say against it; a quote not found is said apart, as
    unconfirmed, not as a conflict."""
    text = escape_markdown(claim.get("description") or "no description")
    value = f"**{text}**" if not colour else f":{colour}-background[{text}]"
    units = units_shown(claim.get("units"), claim.get("units_note"))
    units = f" [{escape_markdown(units)}]" if units else ""
    evidence = claim.get("evidence") or ""
    inexact = claim.get("inexact_quote")
    source = of_citation(evidence, inexact or claim.get("quote") or "", exact=not inexact)
    head = f"{mark} {value}{units}"
    if evidence and source is None:
        head += f" :gray[· {escape_markdown(evidence)}]"
    below = []
    if note:
        below.append(f":orange[⚠ {escape_markdown(note)}]")
    unconfirmed = claim.get("unconfirmed") or claim.get("conflict")
    if unconfirmed:
        below.append(f":gray[? {escape_markdown(unconfirmed)}]")
    if claim.get("method") in _QUOTED and claim.get("quote"):
        below.append(f":gray[“{escape_markdown(claim['quote'])}”]")
    if inexact:
        below.append(f":gray[Quoted, not exact: “{escape_markdown(inexact)}”]")
    return Line(head, (source,) if source else (),
                after=f":gray[({escape_markdown(aside)})]" if aside else "",
                below="  \n".join(below))


#: A contested column's claims, a colour each, so the sources stating one meaning share it.
_CLAIM_COLOURS = ("blue", "orange", "violet", "red", "gray")


def _render_conflicts(columns: list[ResolvedColumn], key: str, *, files: SourceFiles) -> None:
    """Break out the columns more than one source spoke to: each source's claim on a
    line, the value it gives highlighted, so what differs is what stands out."""
    spoken = spoken_to(columns)
    if not spoken:
        return

    st.subheader("Conflicts, corroboration, and alternatives")
    st.caption(CLAIMS_LEGEND)
    several = len({c.resource for c in columns}) > 1
    for index, column in enumerate(spoken):
        meaning = column.description or ("contested" if column.contested_claims else "unresolved")
        name = f"{column.name} — {meaning}"
        label = escape_markdown(f"{_short(column.resource)} · {name}" if several else name)
        tallies = claim_tallies(column)
        if tallies:
            label = f"{label} · {tallies}"
        findings = _findings(column)
        with st.expander(label, expanded=bool(findings) or any(map(_disagree, column.conflicts))):
            render_lines(claim_lines(column), files=files, key=f"{key}.claims.{index}")


def claim_lines(column: ResolvedColumn) -> list[Line]:
    """Each source's claim on a column, a line each, its source beside it: the claim
    taken and every other, or — for a contested column — why none was taken, then each
    claim."""
    if column.contested_claims:
        return _contested_lines(column)
    return _claim_lines(column, _findings(column))


def _refutations(column: ResolvedColumn) -> dict[str, str]:
    """What the column's values say against each claim not taken, by its summary."""
    return {
        m.split(": ", 1)[0]: m.split(": ", 1)[1]
        for m in column.conflicts if ": " in m and not _disagree(m)
    }


def _claim_lines(column: ResolvedColumn, findings: list[str]) -> list[Line]:
    """The claim taken, what is wrong with it, then every other source's claim."""
    chosen = {
        "description": column.description, "units": column.units,
        "units_note": column.units_note, "method": column.link_method,
        "evidence": column.link_evidence, "quote": column.link_quote,
        "unconfirmed": column.link_unconfirmed, "inexact_quote": column.link_inexact_quote,
    }
    lines = [_claim_line("✓", chosen)]
    lines += [Line(f":orange[⚠ {escape_markdown(m)}]") for m in findings]
    refuted = _refutations(column)
    for claim in column.alternatives:
        agrees, counted = agreement(claim)
        lines.append(_claim_line(
            "=" if agrees else "≠", claim,
            colour="green" if counted else "gray" if agrees else "orange",
            note=refuted.get(_summary(claim), ""),
            aside=f"agrees, not counted: {claim['not_counted']}"
            if agrees and not counted else "",
        ))
    return lines


def agreement(claim: dict[str, Any]) -> tuple[bool, bool]:
    """Whether a claim not taken agrees with the one taken, and whether it counts as
    corroboration."""
    agrees = bool(claim.get("agrees"))
    return agrees, agrees and not claim.get("not_counted")


def _contested_lines(column: ResolvedColumn) -> list[Line]:
    """No claim taken: why, then each source's claim, coloured by the meaning it states."""
    count = len(column.contested_claims)
    lines = [Line(f"⚖ **No meaning taken**: {count} claims, equally backed, and nothing "
                  "in the evidence settles which is right.")]
    refuted = _refutations(column)
    for claim in column.alternatives:
        number = int(claim.get("claim") or 1)
        lines.append(_claim_line(
            "·", claim,
            colour=_CLAIM_COLOURS[(number - 1) % len(_CLAIM_COLOURS)],
            note=refuted.get(_summary(claim), ""),
        ))
    return lines

"""Render a field routing, natively.

The router inverts the pipeline: instead of surveying sources and hoping the schema's
fields fall out, it starts from the fields that must be filled and routes each to
whatever can answer it. What matters when reading a run is therefore per field —
where it routed, on what evidence, and how well grounded — and which fields nothing
could answer, which is the signal the router exists to surface *before* extraction.

**The table follows what decided the routing**, because the two modes produce different
artifacts and reading one as the other is misleading:

- **With the judges on** every candidate is an answer a judge chose, carrying a quote,
  a citation or a tool's bound arguments, and BM25 scored nothing. So one row per field
  states the answer and its evidence, and selecting a row shows that field's full
  working below the table — the same the ``--debug`` flag prints.
- **Without them** the routing *is* the BM25 ranking, rank 1 is the answer by default,
  and the scores are the thing to read. So the ranked candidate rows stay.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from demo.components.marks import GRADE_MARK
from demo.components.source_view import source_button
from demo.components.sources import NO_FILES, SourceFiles, files_of, of_candidate, of_citation
from demo.components.table_columns import column_chooser
from metasource.router.route import NO_REASON


# What each type of source is (:data:`metasource.router.route.SOURCE_TYPES`).
_TYPE_HELP = {
    "tool": "Computed by a deterministic tool, from the data itself.",
    "column": "Read from a column, found through the resolved catalog.",
    "description": "Read in a column's description — its name, definition or unit — as "
                   "a data dictionary or a document gives it.",
    "document": "Quoted from a document, where the meaning is stated in prose.",
    "none": "Nothing in the bundle answers the field.",
}

ANSWER_VIEW, CANDIDATE_VIEW, FIELD_VIEW = "Answers", "Candidates", "Fields"

# For a judged plan, named as the field plan names them: one row per candidate — per
# quote, for a document field — under its field_path, with the field's own columns on
# its first row only, so a field reads as one block. The full working is a row's
# detail panel.
ANSWER_COLUMNS = (
    "kind", "match", "candidates", "value", "quotes", "reason", "citations",
    "column_choice", "column_note", "tool_choice", "tool_arguments", "tool_note",
    "mismatches", "varies",
)
#: The answer columns shown before the reader chooses: the rest are a click away.
ANSWER_SHOWN_AT_FIRST = (
    "kind", "match", "candidates", "value", "quotes", "reason", "citations",
    "tool_arguments", "mismatches",
)

# One row per ranked candidate — the artifact as the router emits it, named as a
# candidate names its parts: the rank and strength of the match, what was matched and
# where, then the two texts the match was made between.
CANDIDATE_COLUMNS = ("score", "kind", "match", "resource", "locator", "reason", "query",
                     "snippet")

# Repeated down a field's candidate rows because they belong to the field, not to any
# one candidate — printed once per group so the block reads as a block.
_FIELD_LEVEL = ("field_path", "query")
_ANSWER_FIELD_LEVEL = (
    "field_path", "column_choice", "column_note", "tool_choice", "tool_note",
    "mismatches", "varies",
)
# One row per field — the summary, where the first candidate is explicitly the top of a set.
FIELD_COLUMNS = ("match", "candidates", "query")

_ROUTING_COLUMNS = {
    "field_path": st.column_config.TextColumn(pinned=True),
    "#": st.column_config.NumberColumn(
        width="small", format="%d", help="Rank within this field's candidate set."
    ),
    "match": st.column_config.TextColumn(
        width="small",
        help="Is this the right source for the field? The weaker of the judge's "
             "confidence and the catalog's, capped when a type or unit does not fit; "
             "for a sentence, the passage reader's confidence. A field's own match — in "
             "the Fields view — is its leading source's. How the value follows from the "
             "source — its support — is graded at extraction, and the record's "
             "assurance is the weaker of the two.",
    ),
    "candidates": st.column_config.TextColumn(
        width="medium",
        help="Where the value comes from, as resource:locator — rank 1 first: a column, "
             "a tool and the table it runs on, or a document span. A document field's "
             "are the sentences its quotes were located at, or the whole passage for a "
             "quote that was not.",
    ),
    "value": st.column_config.TextColumn(
        width="medium",
        help="passage_values: for a document field, the value the passage reader read "
             "in the passage. A tool's or a column's value is computed at extraction.",
    ),
    "quotes": st.column_config.TextColumn(
        width="large",
        help="passage_values: the sentences the passage reader quoted as stating the "
             "value.",
    ),
    "citations": st.column_config.TextColumn(
        width="medium",
        help="passage_values: where each quote is, as resource#start-end. ✓ located in "
             "the passage word for word; ✗ quote not found — a paraphrase, kept but "
             "graded low; ✗ no quote given — a value with no sentence to show it in, "
             "kept but graded low.",
    ),
    "reason": st.column_config.TextColumn(
        width="large",
        help="Why this candidate was taken, as what chose it said: the column matcher "
             "for a column, the tool matcher and the column matcher for each argument "
             "of a tool run, the passage reader for a passage, or the words shared with "
             "the field's description for a BM25 hit; then the type-fit findings about "
             "it. For an unanswered field, why nothing answers it.",
    ),
    "column_choice": st.column_config.TextColumn(
        width="small",
        help="The column group the column matcher picked for the field, whatever "
             "answers it in the end; empty when it picked none.",
    ),
    "column_note": st.column_config.TextColumn(
        width="large", help="The column matcher's reason, for its pick or for none.",
    ),
    "tool_choice": st.column_config.TextColumn(
        width="small", help="The tool the tool matcher chose, whether or not it runs.",
    ),
    "tool_arguments": st.column_config.TextColumn(
        width="medium", help="The table and columns each run of the tool is given.",
    ),
    "tool_note": st.column_config.TextColumn(
        width="medium", help="Why the tool was chosen, and why it was not run if it was not.",
    ),
    "mismatches": st.column_config.TextColumn(
        width="medium",
        help="Candidates or tool arguments whose type or units do not fit the field.",
    ),
    "varies": st.column_config.TextColumn(
        width="medium", help="Columns whose values differ, noted only.",
    ),
    "query": st.column_config.TextColumn(
        width="medium", help="The field's description, used as the routing query."
    ),
    "snippet": st.column_config.TextColumn(
        width="large",
        help="What this candidate says — the text the query was matched against.",
    ),
    "score": st.column_config.NumberColumn(
        width="small", format="%.2f",
        help="BM25 score. Comparable within a field, not across fields.",
    ),
    "kind": st.column_config.TextColumn(
        width="small",
        help="What sort of source this candidate is: a tool run (tool), a column's "
             "values (computed_column), a column's description (column_description), "
             "or a sentence in a document (quoted_span).",
    ),
    "resource": st.column_config.TextColumn(width="small"),
    "locator": st.column_config.TextColumn(width="small"),
}


def render_router_view(result: Any, *, key: str, llm_calls: int = 0) -> None:
    """Render the per-field routing first, then the coverage.

    The catalog routed over is not repeated here; it is the catalog resolver page's.

    Args:
        result: The example's ``RouterResult``.
        key: Prefix for this view's widget keys.
        llm_calls: LLM calls the routing made; shown among the tallies when any.
    """
    _render_routings(result.field_plan, key=key, files=files_of(getattr(result, "resolved", None)))
    _render_coverage(result.field_plan.coverage(), result, llm_calls)


def _render_coverage(coverage: dict[str, Any], result: Any, llm_calls: int) -> None:
    """The headline: how much of the schema the bundle can answer."""
    total = coverage["total"]
    routed = coverage["routed"]
    unanswered = coverage["unanswered"]

    routed_col, unanswered_col, schema_col, *llm_col = st.columns(
        4 if llm_calls else 3
    )
    if llm_col:
        llm_col[0].metric("LLM calls", llm_calls)
    routed_col.metric("Routed", f"{routed}/{total}")
    unanswered_col.metric(
        "Unanswered", len(unanswered),
        help="Fields nothing in the bundle can answer — found before extraction, "
             "not discovered as a confabulation afterwards.",
    )
    schema_col.metric("Schema", result.schema)
    if total:
        st.progress(routed / total)

    if unanswered:
        st.markdown("**Unanswered fields** — " + ", ".join(f"`{f}`" for f in unanswered))


def _render_routings(field_plan: Any, key: str, *, files: SourceFiles = NO_FILES) -> None:
    """The router's output, in the shape of whatever decided it.

    A judged plan reads one row per field: the judges chose, so the row states the
    answer, and a selected row opens that field's working. An unjudged plan is a ranked
    set per field, rank 1 the answer by default, so a single "source" column would
    assert a decision nobody has made — its rows stay per candidate, with the scores.
    """
    judged = getattr(field_plan, "judged", False)
    types = sorted({kind for r in field_plan.routings.values() for kind in _types_of(r)})
    with st.container(border=True):
        if judged:
            view = ANSWER_VIEW
            search_col, type_col = st.columns([2, 2], gap="medium")
        else:
            view_col, search_col, type_col = st.columns([1.4, 2, 2], gap="medium")
            view = view_col.segmented_control(
                "View", [CANDIDATE_VIEW, FIELD_VIEW], default=CANDIDATE_VIEW,
                key=f"{key}.view",
                help="Candidates shows every ranked proposal; fields summarises one row "
                     "each.",
            ) or CANDIDATE_VIEW
        query = search_col.text_input(
            "Search fields", placeholder="field path, query, or evidence", key=f"{key}.query"
        ).strip().lower()
        chosen = set(type_col.multiselect(
            "Source types", types, default=[], key=f"{key}.types",
            placeholder="all source types",
            help="The fields with a source of these types. "
                 + " · ".join(f"{t}: {_TYPE_HELP[t]}" for t in types if t in _TYPE_HELP),
        ))
        optional = {
            ANSWER_VIEW: ANSWER_COLUMNS,
            CANDIDATE_VIEW: CANDIDATE_COLUMNS,
            FIELD_VIEW: FIELD_COLUMNS,
        }[view]
        shown = column_chooser(
            optional, key=f"{key}.{view}",
            shown_at_first=ANSWER_SHOWN_AT_FIRST if view == ANSWER_VIEW else None,
        )

    build = {
        ANSWER_VIEW: _answer_rows,
        CANDIDATE_VIEW: _candidate_rows,
        FIELD_VIEW: _field_rows,
    }[view]
    rows = [
        row
        for path, routing in field_plan.routings.items()
        for row in build(path, routing, shown)
    ]
    visible = [
        row
        for row in rows
        if (not chosen or chosen & row["_types"]) and (not query or query in row["_search"])
    ]
    for row in rows:
        row.pop("_search", None)
        row.pop("_types", None)
    if view == CANDIDATE_VIEW:
        _blank_repeats(visible, _FIELD_LEVEL)
    elif view == ANSWER_VIEW:
        _blank_repeats(visible, _ANSWER_FIELD_LEVEL)
    # Which field each row belongs to, now its field_path may be blank: what a selected
    # row opens the working of.
    fields = [row.pop("_field") for row in visible]
    if not visible:
        st.caption("No fields match the current filters.")
        return

    st.caption(
        f"{len(visible)} candidates across {len(field_plan.routings)} fields."
        if view == CANDIDATE_VIEW
        else f"{len(dict.fromkeys(fields))} fields, one row per candidate."
        if view == ANSWER_VIEW
        else f"{len(visible)} fields."
    )
    table = st.dataframe(
        visible,
        width="stretch",
        hide_index=True,
        key=f"{key}.routing_table.{view}",
        height=min(600, 40 + 35 * len(visible)),
        column_config=_ROUTING_COLUMNS,
        on_select="rerun" if view == ANSWER_VIEW else "ignore",
        selection_mode="single-row",
    )
    if view == ANSWER_VIEW:
        selected = getattr(table, "selection", {}).get("rows", [])
        for index in selected:
            path = fields[index]
            with st.container(border=True):
                st.markdown(f"**{path}**")
                _render_working(path, field_plan.routings[path], files=files,
                                key=f"{key}.working")


def _answer_rows(path: str, routing: Any, shown: list[str]) -> list[dict[str, Any]]:
    """One row per candidate — per quote, for a document field — under one field_path.

    The field's own columns are on every row here and blanked below its first when the
    table is drawn (:func:`_blank_repeats`), so a field reads as one block, the way
    merged cells would. A field with no candidate still gets its one row.
    """
    field_level = {
        "column_choice": routing.column_choice or "",
        "column_note": routing.column_note or "",
        "tool_choice": routing.tool_choice or "",
        "tool_note": routing.tool_note or "",
        "mismatches": " · ".join(routing.mismatches),
        "varies": " · ".join(routing.varies),
    }
    entries = _entries(routing) or [{"reason": routing.why_unanswered()}]
    search = " ".join(
        [path, routing.query, *(text for entry in entries for text in entry.values())]
    ).lower()
    rows = []
    for rank, entry in enumerate(entries, start=1):
        available = {
            **field_level,
            **{name: entry.get(name, "") for name in
               ("kind", "match", "candidates", "value", "quotes", "reason", "citations",
                "tool_arguments")},
        }
        row: dict[str, Any] = {"field_path": path,
                               "#": rank if routing.candidates else None}
        row.update({name: available[name] for name in ANSWER_COLUMNS if name in shown})
        row["_field"] = path
        row["_search"] = search
        row["_types"] = _types_of(routing)
        rows.append(row)
    return rows


def _entries(routing: Any) -> list[dict[str, str]]:
    """A routing's candidates, one entry each, with what belongs to each one: its
    reason; a tool run's arguments; for a column's description, the value read in it and
    where the description is; for each passage stating the field — whether it leads or
    follows the data's answer — each quote with its citation and value."""
    runs = iter(routing.tool_arguments)
    entries = []
    described = False
    for candidate in routing.candidates:
        if candidate.kind == "quoted_span" and routing.passage_values:
            continue                                  # listed quote by quote below
        if candidate.kind == "column_description" and routing.description_values:
            if not described:                         # once, for the merged columns
                entries += _description_entries(routing, candidate)
                described = True
            continue
        entry = {"kind": candidate.kind, "match": GRADE_MARK.get(candidate.match, ""),
                 "candidates": _locate(candidate)}
        # Tool candidates are one per run, in the order of the runs.
        arguments = next(runs, None) if candidate.kind == "tool" else None
        if arguments is not None:
            entry["tool_arguments"] = _run_of(arguments)
        entry["reason"] = " · ".join(
            [routing.reason_for(candidate, arguments) or NO_REASON]
            + routing.checks_on(candidate, arguments))
        entries.append(entry)
    return entries + (_quoted_entries(routing) if routing.passage_values else [])


def _description_entries(routing: Any, column: Any) -> list[dict[str, str]]:
    """One entry per source of the column's description the value was read in: the
    column, the value, and what the source says of the column, with its citation."""
    return [
        {"kind": column.kind, "match": GRADE_MARK.get(stated.confidence, ""),
         "candidates": _locate(column),
         "value": "" if stated.value is None else _short(stated.value),
         "quotes": quote, "reason": stated.because or NO_REASON,
         "citations": _citation_mark(citation)}
        for stated in routing.description_values
        for quote, citation in zip(stated.quotes, stated.citations)
    ]


def _quoted_entries(routing: Any) -> list[dict[str, str]]:
    """One entry per quote, each with the candidate it is: the sentence it was located
    at, or — when none of its passage's quotes was — the whole passage, kept instead.

    The router appends each stating passage's candidates in the order of
    ``passage_values``, so a passage with nothing located takes the next uncited one. A
    quote not located in a passage where another was has no candidate of its own: the
    router narrowed that passage to the sentence it could find. Each quote carries its
    passage's reason.
    """
    spans = [c for c in routing.candidates if c.kind == "quoted_span"]
    by_span = {_span_key(c): c for c in spans}
    cited = {_citation_key(c) for stated in routing.passage_values
             for c in stated.citations if c}
    passages = iter([c for c in spans if _span_key(c) not in cited])
    entries = []
    for stated in routing.passage_values:
        passage = None if any(stated.citations) else next(passages, None)
        value = "" if stated.value is None else _short(stated.value)
        for quote, citation in list(zip(stated.quotes, stated.citations)) or [("", None)]:
            candidate = by_span.get(_citation_key(citation)) if citation else passage
            entries.append({
                "kind": "quoted_span",
                "match": GRADE_MARK.get(stated.confidence, ""),
                "candidates": _locate(candidate) if candidate is not None else "",
                "value": value,
                "quotes": quote,
                "reason": stated.because or NO_REASON,
                "citations": _citation_mark(citation) if stated.quotes else "✗ no quote given",
            })
    return entries


def _span_key(candidate: Any) -> tuple[str, Any]:
    """A candidate as ``(resource, (start, end))``, whether its locator came back from a
    file as a list or was made as a tuple."""
    locator = candidate.locator
    return candidate.resource, tuple(locator) if isinstance(locator, (list, tuple)) else locator


def _citation_key(citation: str) -> tuple[str, Any]:
    """``resource#start-end`` in the form :func:`_span_key` gives a candidate."""
    resource, _, span = citation.rpartition("#")
    start, _, end = span.partition("-")
    return resource, (int(start), int(end)) if start.isdigit() and end.isdigit() else span


def _citation_mark(citation: str | None) -> str:
    """A quote's citation, marked as found in the passage or not.

    A shape rather than a colour: the coloured marks say the match, in the same table.
    """
    return f"✓ {citation}" if citation else "✗ quote not found"


def _short(value: Any, width: int = 120) -> str:
    """A value on one line, as the record would write it, cut to ``width``."""
    from metasource.extract.rules import as_text

    text = " ".join(as_text(value).split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _run_of(arguments: dict[str, Any]) -> str:
    """One run of a tool: its table, and the columns it is given."""
    columns = ", ".join(f"{name}={value}" for name, value in arguments.items()
                        if name != "resource")
    table = arguments.get("resource") or "the whole context"
    return f"{table} ({columns})" if columns else table


def _render_working(path: str, routing: Any, *, files: SourceFiles, key: str) -> None:
    """One field's full working, below the table — what ``--debug`` prints, rendered.

    Everything here is read off the routing artifact, which records each step already;
    an intermediate only a debug flag can show is one the artifact should have carried.
    Each located quote and each candidate is a button that shows it where it is.
    """
    st.caption(f"query: {routing.query} · match: {routing.match} · "
               f"status: {routing.status}")
    if routing.column_choice or routing.column_note:
        st.markdown(f"**column_choice** · `{routing.column_choice or 'none'}` — "
                    f"**column_note** · {routing.column_note or ''}")
    if routing.tool_choice:
        st.markdown(f"**tool_choice** · `{routing.tool_choice}` — {routing.tool_note or ''}")
    for arguments in routing.tool_arguments:
        bound = ", ".join(f"`{name}` = `{value}`" for name, value in arguments.items())
        st.markdown(f"**tool_arguments** · {bound or 'the whole context'}")
    for name, note in routing.tool_argument_notes.items():
        st.markdown(f"**tool_argument_notes** · `{name}` — {note}")
    if routing.unanswered_note:
        st.markdown(f"**unanswered_note** · {routing.unanswered_note}")
    for number, stated in enumerate(routing.passage_values):
        st.markdown(f"**passage_values** · value `{stated.value!r}` · confidence "
                    f"{stated.confidence} — {stated.because or NO_REASON}")
        for index, (quote, citation) in enumerate(zip(stated.quotes, stated.citations)):
            st.markdown(f"> {quote}")
            source = of_citation(citation, quote) if citation else None
            if source is None:
                st.caption(f":green[`{citation}` — located]" if citation
                           else ":red[quote not found in the passage]")
                continue
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                st.caption(":green[located at]", width="content")
                source_button(source, files=files, key=f"{key}.quote.{number}.{index}")
    for reason in routing.mismatches:
        st.warning(f"mismatches — {reason}", icon="⚠️")
    for note in routing.varies:
        st.caption(f"varies — {note}")
    if routing.candidates:
        st.dataframe(
            [
                {"#": rank, "kind": c.kind, "resource": c.resource or "",
                 "locator": str(c.locator), "snippet": c.snippet}
                for rank, c in enumerate(routing.candidates, start=1)
            ],
            width="stretch", hide_index=True, column_config=_ROUTING_COLUMNS,
        )
        runs = iter(routing.tool_arguments)
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.caption("Show in source:", width="content")
            for rank, candidate in enumerate(routing.candidates, start=1):
                source_button(of_candidate(candidate, runs), files=files,
                              key=f"{key}.candidate.{rank}")
    else:
        st.caption("No candidates.")


def _blank_repeats(rows: list[dict[str, Any]], names: tuple[str, ...]) -> None:
    """Print a field's own columns, ``names``, only on the first row of its run.

    The rows for one field are already adjacent; blanking the repeats is what makes
    that visible, so a five-candidate field reads as one block rather than five
    unrelated rows — what merged cells would show. Sorting the table by another column
    breaks the runs: the values are still correct per row, simply no longer grouped.
    """
    previous = None
    for row in rows:
        if row.get("_field") == previous:
            for name in names:
                if name in row:
                    row[name] = ""
        previous = row.get("_field")


def _candidate_rows(path: str, routing: Any, shown: list[str]) -> list[dict[str, Any]]:
    """Every ranked candidate for one field, one row each.

    A field with no candidate still gets a row, so an unanswered field is visible
    here rather than silently absent.
    """
    if not routing.candidates:
        row: dict[str, Any] = {"field_path": path, "#": None, "_types": {"none"}}
        row.update({n: None for n in CANDIDATE_COLUMNS if n in shown})
        if "query" in shown:
            row["query"] = routing.query
        row["_field"] = path
        row["_search"] = f"{path} {routing.query}".lower()
        return [row]

    rows = []
    for rank, candidate in enumerate(routing.candidates, start=1):
        available = {
            "score": round(candidate.score, 2),
            "kind": candidate.kind,
            "match": GRADE_MARK.get(candidate.match, ""),
            "resource": candidate.resource or "",
            "locator": str(candidate.locator),
            "reason": routing.reason_for(candidate),
            "query": routing.query,
            "snippet": candidate.snippet,
        }
        row = {"field_path": path, "#": rank, "_field": path, "_types": _types_of(routing)}
        row.update({n: available[n] for n in CANDIDATE_COLUMNS if n in shown})
        row["_search"] = f"{path} {routing.query} {candidate.snippet}".lower()
        rows.append(row)
    return rows


def _field_rows(path: str, routing: Any, shown: list[str]) -> list[dict[str, Any]]:
    """One row summarising a field's routing."""
    # One row per field: rank 1, and how many more there are, as `route` prints it.
    more = len(routing.candidates) - 1
    top = _locate(routing.candidates[0]) if routing.candidates else ""
    available = {
        "match": GRADE_MARK.get(routing.match, ""),
        "candidates": top + (f" (+{more} more)" if more > 0 else ""),
        "query": routing.query,
    }
    row: dict[str, Any] = {"field_path": path, "_field": path, "_types": _types_of(routing)}
    row.update({name: available[name] for name in FIELD_COLUMNS if name in shown})
    row["_search"] = f"{path} {routing.query} {_hit_of(routing)}".lower()
    return [row]


def _types_of(routing: Any) -> set[str]:
    """The types of a routing's sources; ``none`` for a field nothing answers."""
    return set(routing.source_types()) or {"none"}


def _locate(candidate: Any) -> str:
    """One candidate as ``resource:locator``."""
    return (
        f"{candidate.resource}:{candidate.locator}"
        if candidate.resource
        else str(candidate.locator)
    )


def _hit_of(routing: Any) -> str:
    """The winning candidate's own text — the document the query was ranked against.

    Routing is a lexical match between the field's description and this snippet, so
    putting the two side by side is what makes a match judgeable: a tool's declared
    purpose, a column's name and resolved meaning, or the retrieved span.
    """
    return routing.candidates[0].snippet if routing.candidates else ""

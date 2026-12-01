"""A field plan shown for reading: each field's mapped sources, and where in them the value is.

The plan's file names its parts as the router does — each matcher's choice and note,
each passage's value — and keeps every candidate it weighed. A reader of a run wants
less: for each field, what the documents state, each mapped source — its type, then
``source#location``, where extraction reads the value — why it was taken, the quote, and
its match confidence. So the Routing tab shows that, a row per mapped source, whether
the field applies last, and a selected row its field in full.
A click on a mapped source shows it where it is, highlighted, and so does every source
the field's detail names (:mod:`demo.components.source_view`). Collapsed below: the
coverage, and what the routing was made from. Below the table, for a property that
repeats, the records the documents describe, a row each. Which of a field's sources agree is
settled at extraction, and shown in the Record tab. The file itself is a button away
(:mod:`demo.components.result_tabs`); the module page's view
(:mod:`demo.components.router_view`) keeps every part for looking inside.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, NamedTuple, Optional

import pandas as pd
import streamlit as st

from demo.components.marks import GRADE_MARK, escape_markdown
from demo.components.source_view import (
    clicked_cell, marked_sources, show_source, source_button, unclick,
)
from demo.components.sources import (
    NO_FILES, Source, SourceFiles, of_candidate, of_citation, readable_location,
)
from metasource.extract.applicability import APPLIES, UNDECIDED, decision
from metasource.extract.record import NOT_APPLICABLE, FieldValue
from metasource.extract.rules import as_text
from metasource.schemas import group_label, read_schema, rule_text
from metasource.router.judge import TOOL_PREFIX
from metasource.router.route import (
    NO_REASON, DescribedRecord, FieldPlan, FieldRouting, source_type,
)

#: Each type of source (:data:`~metasource.router.route.SOURCE_TYPES`), marked apart
#: from the source itself, in the order the coverage lists them.
SOURCE_TYPE = {"column": "▦ column", "description": "▤ column description",
               "tool": "ƒ calculation", "document": "¶ document"}

#: A field nothing answers has no source, so no type.
NO_SOURCE = "– none"

_COLUMNS = {
    "Field": st.column_config.TextColumn(width="medium", pinned=True),
    "Stated value": st.column_config.TextColumn(
        width="medium",
        help="The value the documents state for the field, or a column's description "
             "states; ⊘ does not apply, when a passage says the field does not apply to "
             "the study. A column's or a calculation's value is read at extraction, and "
             "is in the Record."),
    "Mapped source": st.column_config.TextColumn(
        width="large",
        help="A source the field is mapped to — where extraction reads the value — the "
             "leading one first: its type, then where it is, as source#location. ▦ A "
             "column: its table and the column. ▤ A column's description: where it is "
             "read, a data dictionary's row or a document's sentence. ƒ A calculation: "
             "its table and the calculation run on it, with the columns it is given. ¶ A "
             "document: the characters a quote is at, counted from its start. – none, "
             "when nothing answers the field. Click one marked 🔍 to see it where it is, "
             "highlighted. Not exact: the quote is found only once case, spacing and "
             "what is not a letter or digit are set aside; compare it with the text."),
    "Reason": st.column_config.TextColumn(
        width="large",
        help="Why this source was taken, as what chose it said: the model's reason for "
             "a column, a calculation or a passage, or the words the source shares "
             "with the field's description; no reason given, when the model gave none. "
             "A column in several tables has one reason, as it was chosen once for all "
             "of them. A type or unit mismatch found for the source follows. For a field "
             "with no source, why none answers it."),
    "Quote": st.column_config.TextColumn(
        width="large", help="The sentence the stated value is read from, as the model "
                            "quoted it; for a column's description, what the data "
                            "dictionary or document says of the column."),
    "Match confidence": st.column_config.TextColumn(
        width=135,
        help="Confidence that this source answers the field. The leading source's is "
             "the field's. How well the value itself is supported is graded at "
             "extraction, in the Record."),
    "Applies": st.column_config.TextColumn(
        width="large",
        help="Whether the field applies to this dataset, by the schema's rule "
             "(applies_when), on the values extraction read: ✓ applies; ⊘ not "
             "applicable, the field it depends on holds another value; ? undecided, that "
             "field is not stated. Empty for a field the schema always asks for."),
}


def render_routing_tables(plan: FieldPlan, *, key: str, files: SourceFiles = NO_FILES,
                          applies: Optional[Mapping[str, str]] = None) -> None:
    """A row per mapped source, a click on one showing it where it is, a selected field
    in full below, and the corroboration, the coverage and the inputs collapsed.
    ``files`` are those the sources are in; ``applies``, whether each field with a rule
    applied (:func:`applicability_of`), shown when the schema has rules."""
    if not plan.judged:
        st.caption(":orange[Not chosen by a model: word matches only.]")
    rows, fields, sources = [], [], []
    for path, routing in plan.routings.items():
        rows += rows_of(path, routing, judged=plan.judged, applies=applies, files=files)
        mapped = mapped_sources(routing) or [Mapped(None, "")]
        fields += [path] * len(mapped)
        sources += [entry.source for entry in mapped]
    table_key = f"{key}.fields"
    table = st.dataframe(
        marked_sources(rows, sources, column="Mapped source"),
        width="stretch", hide_index=True, key=table_key,
        height=min(600, 40 + 35 * len(rows)), column_config=_COLUMNS,
        on_select="rerun", selection_mode=["single-row", "single-cell"],
    )
    selection = getattr(table, "selection", {})
    clicked = clicked_cell(selection, table=table_key)
    if clicked is not None and clicked[1] == "Mapped source" and sources[clicked[0]]:
        show_source(sources[clicked[0]], files=files, key=f"{key}.clicked",
                    on_dismiss=unclick(table_key))
    selected = selection.get("rows", [])
    for index in selected:
        with st.container(border=True):
            _render_field(fields[index], plan.routings[fields[index]], judged=plan.judged,
                          files=files, key=f"{key}.field")
    if plan.described:
        render_described(plan.described, key=f"{key}.described")
    with st.expander("Coverage"):
        _render_coverage(plan.coverage())
    with st.expander("Inputs"):
        _render_inputs(plan)


def render_described(described: Mapping[str, List[DescribedRecord]], *, key: str) -> None:
    """The records the documents describe of each property that repeats, a row each: its
    values side by side, and the sentences they are read in. Extraction matches them with
    the records the data holds, in the Record tab."""
    for path, records in described.items():
        st.markdown(f"**{escape_markdown(group_label(path))}** · {len(records)} "
                    f"record{'' if len(records) == 1 else 's'} the documents describe")
        fields = list(dict.fromkeys(field for record in records for field in record.values))
        st.dataframe(
            pd.DataFrame([{
                "Described": f"#{number}",
                **{field: as_text(record.values[field].value) if field in record.values else ""
                   for field in fields},
                "Quote": " · ".join(dict.fromkeys(
                    quote for value in record.values.values() for quote in value.quotes)),
            } for number, record in enumerate(records, 1)]),
            hide_index=True, width="stretch", key=f"{key}.{path}",
            column_config={
                "Described": st.column_config.TextColumn(
                    width="small", pinned=True,
                    help="One record a passage describes: values that belong together, "
                         "read together. Matched with the records the data holds at "
                         "extraction."),
                "Quote": st.column_config.TextColumn(
                    width="large", help="The sentences the values are read in, as the "
                                        "model quoted them."),
            },
        )


def rows_of(path: str, routing: FieldRouting, *, judged: bool,
            applies: Optional[Mapping[str, str]] = None,
            files: SourceFiles = NO_FILES) -> list[dict[str, Any]]:
    """A field's rows: one per mapped source — per quote, for a document's — each with
    the value stated there, its type and where it is (:func:`_located`), its own reason
    and quote, and its match confidence; the reason is
    :data:`~metasource.router.route.NO_REASON` where what chose it gave none. The field
    and whether it applies (with ``applies``) are on its first row only, so a field
    reads as one block; a field with no source is one row, its reason why nothing
    answers it."""
    rows = []
    nothing = Mapped(None, "", reason=_unanswered_reason(routing, judged=judged))
    for index, entry in enumerate(mapped_sources(routing) or [nothing]):
        first = index == 0
        rows.append({
            "Field": path if first else "",
            "Stated value": entry.value,
            "Mapped source": _located(entry, files),
            "Reason": entry.reason or NO_REASON,
            "Quote": entry.quote,
            "Match confidence": GRADE_MARK.get(entry.match, "—"),
            **({"Applies": applies.get(path, "") if first else ""} if applies else {}),
        })
    return rows


#: A quote that is not word for word in its passage's text.
QUOTE_NOT_FOUND = "quote not found"
#: A passage the reader gave a value for with no sentence to show it in.
NO_QUOTE = "no quote given"


def _located(entry: "Mapped", files: SourceFiles) -> str:
    """A mapped source's type, then where it is
    (:func:`~demo.components.sources.readable_location`, in ``files``), marked when it
    is a quote not found in its passage: the passage itself, when none of its quotes was
    found, or no place. A field with no source is :data:`NO_SOURCE`."""
    kind = SOURCE_TYPE.get(entry.type, NO_SOURCE)
    mark = QUOTE_NOT_FOUND if entry.quote else NO_QUOTE
    if entry.source is None:
        return f"{kind} · {mark}" if entry.type == "document" else kind
    where = f"{kind} · {readable_location(entry.source, files)}"
    return where if entry.found else f"{where} · {mark}"

#: What a passage states for a field it says does not apply.
DOES_NOT_APPLY = "⊘ does not apply"


def applicability_of(record: Optional[Mapping[str, Any]]) -> Dict[str, str]:
    """Whether each field with a rule applied, in words, by the rules of the schema
    ``record`` names and the values it holds: what the Routing tab's **Applies** column
    shows. Empty without a record, for a schema with no rules, or one that cannot be
    read now."""
    if not record or not record.get("schema"):
        return {}
    try:
        specs = read_schema(record["schema"]).fields
    except ValueError:
        return {}
    values = {path: FieldValue.from_dict({**entry, "field": path})
              for path, entry in (record.get("values") or {}).items()}
    shown: Dict[str, str] = {}
    for spec in specs:
        came = decision(spec, values)
        if came is None:
            continue
        state, decider, held = came
        rule = rule_text(spec.applies_when)
        value = values.get(spec.path)
        if state == APPLIES:
            shown[spec.path] = f"✓ applies: {rule}"
        elif state == UNDECIDED:
            shown[spec.path] = f"? undecided: {decider} is not stated; it applies when {rule}"
        elif value is not None and value.status != NOT_APPLICABLE:
            shown[spec.path] = (f"⊘ does not apply, yet a source states it: {decider} is "
                                f"{held}; it applies when {rule}")
        else:
            shown[spec.path] = f"⊘ not applicable: {decider} is {held}; it applies when {rule}"
    return shown


class Mapped(NamedTuple):
    """One source a field is mapped to: its place, its type, its match confidence, for a
    quote the value its passage states, and why it was taken. ``source`` is ``None`` for
    a quote not found in a passage where another was; ``found`` is false for any quote
    not found."""

    source: Optional[Source]
    type: str                   # column | tool | document; empty for no source
    match: str = "none"         # high | medium | low | none
    value: str = ""
    quote: str = ""
    reason: str = ""
    found: bool = True


def mapped_sources(routing: FieldRouting) -> list[Mapped]:
    """Every source the field is mapped to, the leading first: each column, column
    description or calculation run, then each quote with the value its passage states,
    graded as its passage is. ``str(source)`` is its ``source#location``.

    A column's description is where the catalog read it — a data dictionary's row, a
    document's sentence — with the value read in it; one the catalog cites no source
    for is the column itself (:func:`_described`).

    A quote's location is its citation. A passage none of whose quotes could be located
    stays mapped whole, so its quotes take its location; a quote not located in a
    passage where another was has none of its own: its source is ``None``. Either is
    marked not ``found``.

    Each carries its reason: a passage's quotes their passage's, every other source what
    chose it gave (:func:`_reason`).
    """
    runs = iter(routing.tool_arguments)
    mapped: list[Mapped] = []
    for candidate in routing.candidates:
        if candidate.kind == "quoted_span" and routing.passage_values:
            continue
        if candidate.kind == "column_description" and routing.description_values:
            if not any(entry.type == "description" for entry in mapped):
                mapped += _described(routing, candidate)
            continue
        arguments = next(runs, None) if candidate.kind == "tool" else None
        mapped.append(Mapped(
            of_candidate(candidate, iter([arguments] if arguments is not None else [])),
            source_type(candidate), candidate.match or "none",
            reason=_reason(routing, candidate, arguments)))
    cited = {citation for stated in routing.passage_values for citation in stated.citations
             if citation}
    spans = [of_candidate(candidate, runs) for candidate in routing.candidates
             if candidate.kind == "quoted_span"]
    passages = iter([span for span in spans if str(span) not in cited])
    for stated in routing.passage_values:
        whole = None if any(stated.citations) else next(passages, None)
        value = (DOES_NOT_APPLY if stated.not_applicable
                 else "" if stated.value is None else " ".join(as_text(stated.value).split()))
        quoted = list(zip(stated.quotes, stated.citations)) or [("", None)]
        for index, (quote, citation) in enumerate(quoted):
            source = (of_citation(citation, quote, exact=stated.is_exact(index)) if citation
                      else whole)
            mapped.append(Mapped(source, "document", stated.confidence, value, quote,
                                 reason=stated.because, found=citation is not None))
    return mapped


def _reason(routing: FieldRouting, candidate: Any,
            arguments: Optional[Mapping[str, str]]) -> str:
    """Why a column or a calculation run was taken
    (:meth:`~metasource.router.route.FieldRouting.reason_for`), then what type fit found
    about that one source."""
    reason = routing.reason_for(candidate, arguments)
    return " · ".join(([reason] if reason else []) + routing.checks_on(candidate, arguments))


def _described(routing: FieldRouting, column: Any) -> list[Mapped]:
    """The value read in a column's description, once per source the description is
    read from, with what that source says of the column; the column ``column`` itself
    where the catalog cites no source."""
    found = []
    for stated in routing.description_values:
        value = "" if stated.value is None else " ".join(as_text(stated.value).split())
        for quote, citation in zip(stated.quotes, stated.citations):
            source = (of_citation(citation, quote) if citation else None) or of_candidate(
                column, iter(()))
            found.append(Mapped(source, "description", stated.confidence, value, quote,
                                reason=stated.because))
    return found


def sources_of(routing: FieldRouting, *, judged: bool) -> list[Mapped]:
    """Each source the field is read from, once each, the leading first, with its type,
    match confidence and reason (:data:`~metasource.router.route.NO_REASON` where what
    chose it gave none); a passage's reason is with its value, not here. Without
    a model only the closest match is a source: the rest are guesses ranked below it."""
    candidates = routing.candidates if judged else routing.candidates[:1]
    runs = iter(routing.tool_arguments)
    unique: dict[str, Mapped] = {}
    for candidate in candidates:
        if candidate.kind == "column_description" and routing.description_values:
            for entry in _described(routing, candidate):
                unique.setdefault(str(entry.source), entry)
            continue
        arguments = next(runs, None) if candidate.kind == "tool" else None
        read = candidate.kind == "quoted_span" and routing.passage_values
        entry = Mapped(
            of_candidate(candidate, iter([arguments] if arguments is not None else [])),
            source_type(candidate), candidate.match or "none",
            reason="" if read else _reason(routing, candidate, arguments) or NO_REASON)
        unique.setdefault(str(entry.source), entry)
    return list(unique.values())


def _unanswered_reason(routing: FieldRouting, *, judged: bool) -> str:
    """Why nothing answers a field, as the models and the router said
    (:meth:`~metasource.router.route.FieldRouting.why_unanswered`); for a plan an older
    version saved without saying, in a reader's words."""
    return routing.why_unanswered() or (
        "No column, calculation or passage the models read answers this field." if judged
        else "No column or passage shares a word with the field's description.")


def _render_field(
    path: str, routing: FieldRouting, *, judged: bool, files: SourceFiles, key: str,
) -> None:
    """One field: its description, each source with its type and match confidence under
    the reason it was taken on — once for the sources sharing one — and every quote
    with its location and its passage's reason, each source a button that shows it
    where it is. A field nothing answers has its reason for that; a calculation chosen
    but not run, its own."""
    st.markdown(f"**{escape_markdown(path)}**")
    st.caption(f"Field description: {escape_markdown(routing.query)}")
    lines = []
    if routing.status == "unanswered":
        lines.append("**Reason** · "
                     + escape_markdown(_unanswered_reason(routing, judged=judged)))
    elif routing.tool_choice and routing.tool_note and not any(
            candidate.kind == "tool" for candidate in routing.candidates):
        tool = routing.tool_choice.removeprefix(TOOL_PREFIX)
        lines.append(f"**Reason for {escape_markdown(tool)}** · "
                     f"{escape_markdown(routing.tool_note)}")
    if lines:
        st.markdown("  \n".join(lines))
    sources = sources_of(routing, judged=judged)
    if sources:
        st.markdown(f"**{'Mapped sources' if judged else 'Closest match by words'}**")
    shown = ""
    for index, entry in enumerate(sources):
        if entry.reason and entry.reason != shown:
            st.markdown(f"**Reason** · {escape_markdown(entry.reason)}")
        shown = entry.reason
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.markdown(f"{SOURCE_TYPE.get(entry.type, NO_SOURCE)} · "
                        f"{GRADE_MARK.get(entry.match, '—')}", width="content")
            source_button(entry.source, files=files, key=f"{key}.source.{index}")
    for stated in routing.description_values:
        value = "no value" if stated.value is None else as_text(stated.value)
        grade = GRADE_MARK.get(stated.confidence)
        st.markdown("**Value in the column's description** · "
                    f"**{escape_markdown(value)}**" + (f" · {grade}" if grade else ""))
        for quote in stated.quotes:
            if quote:
                st.markdown(f"> {escape_markdown(quote)}")
    if routing.passage_values:
        st.markdown("**Stated values**")
    for number, stated in enumerate(routing.passage_values):
        value = ("it does not apply" if stated.not_applicable
                 else "no value" if stated.value is None else as_text(stated.value))
        grade = GRADE_MARK.get(stated.confidence)
        st.markdown(f"**{escape_markdown(value)}**" + (f" · {grade}" if grade else ""))
        st.markdown(f"**Reason** · {escape_markdown(stated.because or NO_REASON)}")
        if not stated.quotes:
            st.caption(NO_QUOTE)
        for index, (quote, citation) in enumerate(zip(stated.quotes, stated.citations)):
            st.markdown(f"> {escape_markdown(quote)}")
            source = (of_citation(citation, quote, exact=stated.is_exact(index)) if citation
                      else None)
            if source is None:
                st.caption(_where(citation))
            else:
                source_button(source, files=files, key=f"{key}.quote.{number}.{index}")
    for mismatch in routing.mismatches:
        st.warning(f"Type or unit mismatch: {mismatch}", icon="⚠️")
    for note in routing.varies:
        st.caption(f"Varies: {escape_markdown(note)}")


def _where(citation: Optional[str]) -> str:
    """Where a quote is, as its citation, ``source#location``."""
    if not citation:
        return ":orange[Quote not found: it is not word for word in the text.]"
    return escape_markdown(citation)


def _render_coverage(coverage: dict[str, Any]) -> None:
    """How many fields have a source, of which type, and with what match confidence."""
    lines = [f"**Fields with a source** · {coverage['routed']} of {coverage['total']}"]
    by_type = coverage.get("by_source_type") or {}
    if by_type:
        order = list(SOURCE_TYPE)
        types = sorted(by_type, key=lambda t: order.index(t) if t in order else len(order))
        lines.append("**Fields with a source of each type** · " + " · ".join(
            f"{SOURCE_TYPE.get(kind, kind)} {by_type[kind]}" for kind in types))
    by_match = {grade: count for grade, count in (coverage.get("by_match") or {}).items()
                if grade in GRADE_MARK}
    if by_match:
        lines.append("**Fields by their leading source's match confidence** · " + " · ".join(
            f"{GRADE_MARK[grade]} {count}" for grade, count in by_match.items()))
    unanswered = coverage.get("unanswered") or []
    if unanswered:
        lines.append("**Fields without a source** · "
                     + ", ".join(f"`{path}`" for path in unanswered))
    st.markdown("  \n".join(lines))


def _render_inputs(plan: FieldPlan) -> None:
    """The schema routed, how the sources were selected, and what the model was shown."""
    lines = [
        f"**Schema** · `{plan.schema_name}`",
        f"**Source selection** · {'by a model' if plan.judged else 'by word match'}",
    ]
    if plan.catalog_shown:
        lines.append(f"**Columns shown to the model** · {len(plan.catalog_shown)}")
    if plan.tools_shown:
        lines.append("**Calculations shown to the model** · " + ", ".join(
            f"`{ref.removeprefix(TOOL_PREFIX)}`" for ref in plan.tools_shown))
    st.markdown("  \n".join(lines))
    if plan.catalog_shown:
        # Each as ``table::column``: columns that mean the same thing are shown once,
        # by their first.
        st.caption(escape_markdown(" · ".join(
            ref.strip().replace("::", " › ") for ref in plan.catalog_shown)))

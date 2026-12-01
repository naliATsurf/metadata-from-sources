"""A metadata record shown for reading: each field's value, and where it came from.

The record's file names its parts as extraction does — a status, a match, a support, an
assurance, the values ``considered``, the arbiter that ``settled_by`` them — and keeps
the ledger of every read the values cite. A reader of a run wants less: for each field,
whether it was filled, every value its sources gave and which one was chosen, each
source its type then ``source#location``, and how far each value is backed. So the Record tab
shows that, a row per source of a value — the one the record cites first, then those
giving the same value, then those not taken, greyed; the field's own cells on its first
row — and a selected row the field in full. A click on a source shows it where it is,
highlighted, and so does every source the field's detail names
(:mod:`demo.components.source_view`). Collapsed below: the fields more than one source
gave a value for — corroborated, in conflict, or with values not taken — and the
coverage: how many fields the record answers, how, and its gaps. The
file itself is a button away (:mod:`demo.components.result_tabs`); the module page's
view (:mod:`demo.components.record_view`) keeps every part for looking inside.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, NamedTuple, Optional

import pandas as pd
import streamlit as st

from demo.components.marks import (
    GRADE_MARK, LOOKUP_MARK, REQUIREMENT_MARK, STATUS_MARK, escape_markdown,
)
from demo.components.source_view import (
    Line, clicked_cell, marked_sources, render_lines, show_source, unclick,
)
from demo.components.sources import (
    CALCULATION, COLUMN, LOOKUP, NO_FILES, QUOTE, ROW, Source, SourceFiles, of_evidence,
    readable_location,
)
from metasource.extract.arbiter import same_value
from metasource.registries import LinkedEntry
from metasource.schemas import GROUP_SEPARATOR, group_label, group_parents
from metasource.extract.rules import as_text

#: The type of each source, as the Routing tab marks it.
SOURCE_TYPE = {
    COLUMN: "▦ column", CALCULATION: "ƒ calculation", QUOTE: "¶ document",
    ROW: "▤ codebook row", LOOKUP: "◎ registry",
}

#: What a value a source gave is to the record, by its ``role``: the one the record
#: cites — for a field that varies, one per value — another source giving the same value,
#: or a value the record does not hold. A field in conflict takes none, and shows none.
CHOSEN, SAME, NOT_TAKEN = "★ chosen", "= same", "☆ not taken"
ROLE_MARK = {"chosen": CHOSEN, "same": SAME, "not_taken": NOT_TAKEN}

#: The marks of the corroboration section, by role.
_CLAIM_MARK = {"chosen": "✓", "same": "=", "not_taken": "≠"}
CLAIMS_LEGEND = "✓ chosen · = same value · ≠ not taken"

#: How a value not taken is drawn: greyed, under either theme.
_NOT_TAKEN_STYLE = "color: #8a8f98"

#: How directly a source gives its value, in words, by the record's ``support``.
SUPPORT = {
    "computed": "computed from the data",
    "quoted": "as written in the quote",
    "interpreted": "read from the quote, not as written",
    "looked_up": "as the registry's record gives it",
    "classified": "a listed term the quote means, not states",
}

_COLUMNS = {
    "Property": st.column_config.TextColumn(
        width="small", pinned=True,
        help="The property the schema groups the field under. Shown when it groups its "
             "fields."),
    "Field": st.column_config.TextColumn(width="medium", pinned=True),
    "Chosen": st.column_config.TextColumn(
        width=110,
        help="★ chosen: the source the record cites for its value. = same: another "
             "source giving that value, written alike or judged the same by the arbiter. "
             "☆ not taken: a value the record does not hold, greyed. Empty for a field "
             "in conflict, which takes none."),
    "Value": st.column_config.TextColumn(
        width="large", help="A value a source gave for the field, as the record writes it."),
    "Source": st.column_config.TextColumn(
        width="large",
        help="Where the value was read: its type, then source#location. ▦ A column: its "
             "table and the column. ƒ A calculation: its table and the calculation run "
             "on it, with the columns it is given. ¶ A document: the characters the quote "
             "is at, counted from its start. ▤ A codebook row. ◎ A registry: the release "
             "and what it was asked. Click one marked 🔍 to see it where it is, "
             "highlighted. Not exact: the quote is found only once case, spacing and "
             "what is not a letter or digit are set aside; compare it with the text."),
    "Reason": st.column_config.TextColumn(
        width="large", help="Why the field holds its value, or none."),
    "Required": st.column_config.TextColumn(
        width=100, help="Whether the schema requires the field."),
    "Status": st.column_config.TextColumn(
        width=120,
        help="What the field came to: ✓ filled; ≈ varies, its sources giving several "
             "values all true at once; ≠ conflict, its sources disagreeing with nothing "
             "to settle which is right; ∅ not stated; ✗ invalid, a value that cannot be "
             "the field's type; ⊘ not applicable, the schema's rule, or a source, says the "
             "field does not apply to this dataset — its reason says which."),
    "External lookup": st.column_config.TextColumn(
        width=130,
        help="What the public registries said: 🔗 linked, the value is an entry of "
             "theirs; ＋ added, the files are silent and a registry gives it; ✓ confirmed, "
             "a registry gives what the files state; ≠ differs, a registry gives "
             "something else, and the files' value is kept; ≈ several entries, none "
             "chosen; ∅ not found; – not made. Shown when the run looked fields up."),
    "Quote": st.column_config.TextColumn(
        width="large",
        help="The sentence the value is read from: as the file has it, or for a quote "
             "that is not exact, as the model quoted it."),
    "Confidence": st.column_config.TextColumn(
        width=120,
        help="How far the value is backed: the weaker of the match confidence — that "
             "the source answers the field — and how directly the source gives it: "
             "computed from the data, as written in a quote, or read from one."),
    "Identifier": st.column_config.LinkColumn(
        width="large",
        help="The registry entry the value is, as its persistent link: one per value, or "
             "per registry giving it, a row each. Click one to check it. Select the row "
             "for its name with who named it, and the release it was found in."),
}


def render_record_tables(record: dict[str, Any], *, key: str,
                         files: SourceFiles = NO_FILES) -> None:
    """A row per source of a value, a click on one showing it where it is, a selected
    field in full below, and the gaps collapsed. ``files`` are those the sources are
    in."""
    groups = record.get("records") or {}
    # A repeating property's shared values are its fields as any field is: rows here.
    values = {**(record.get("values") or {}),
              **{path: entry for group in groups.values()
                 for path, entry in (group.get("shared") or {}).items()}}
    if not values and not groups:
        st.info("The record holds no fields.")
        return
    if record.get("schema"):
        st.caption(f"Schema: `{record['schema']}`")
    ledger = ledger_of(record)
    rows, fields, sources = [], [], []
    for path, entry in values.items():
        offered = offered_values(entry, ledger) or [None]
        field_rows = rows_of(path, entry, ledger, files=files)
        rows += field_rows
        fields += [path] * len(field_rows)
        sources += [option.source if option else None for option in offered]
        sources += [None] * (len(field_rows) - len(offered))   # a row holding a link alone
    table_key = f"{key}.values"
    grouped = any(entry.get("group") for entry in values.values())
    looked_up = any(entry.get("lookup") for entry in values.values())
    table = st.dataframe(
        _greyed(marked_sources(rows, sources, column="Source"),
                grouped=grouped, looked_up=looked_up),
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
            _render_field(fields[index], values[fields[index]], ledger,
                          files=files, key=f"{key}.field")
    for path, group in groups.items():
        render_records(path, group, key=f"{key}.records.{path}")
    _render_corroboration(values, ledger, files=files, key=f"{key}.claims")
    with st.expander("Coverage"):
        st.markdown("  \n".join(coverage_lines(record, ledger)))


def render_records(path: str, group: dict[str, Any], *, key: str) -> None:
    """A repeating property's records, a row each: its fields' values, side by side, so
    a temperature reads with its photoperiod; where the records were found, or why none
    were. Its shared values are rows of the table above."""
    records = group.get("records") or []
    head = (f"**{escape_markdown(group_label(path))}** · {len(records)} "
            f"record{'' if len(records) == 1 else 's'}")
    if group.get("found_in"):
        head += f", found in {escape_markdown(group['found_in'])}"
    st.markdown(head)
    if group.get("note"):
        st.markdown(escape_markdown(group["note"]))
    if not records:
        return
    fields = list(dict.fromkeys(field for record in records for field in record))
    sources = group.get("sources") or []
    st.dataframe(
        pd.DataFrame([{"Record": f"#{number}",
                       "Found in": ", ".join(sources[number - 1]) if number <= len(sources) else "",
                       **{field: record_cell(record.get(field) or {}) for field in fields}}
                      for number, record in enumerate(records, 1)]),
        hide_index=True, width="stretch", key=key,
        column_config={
            "Record": st.column_config.TextColumn(
                width="small", pinned=True,
                help="One record of the property: values that belong together. (assumed): "
                     "what the schema says a record found in the data is, until a source "
                     "says otherwise."),
            "Found in": st.column_config.TextColumn(
                width="small",
                help="Where the record was found: the data's rows, a document describing "
                     "it, or both — a document's record matched to the data's on the "
                     "values that tell records apart."),
        },
    )


def record_cell(entry: dict[str, Any]) -> str:
    """A field of one record in a cell: its value, marked when it is the schema's
    assumption, or what it came to when it has none."""
    status = entry.get("status")
    if status == "filled":
        return shown(entry.get("value")) + (" (assumed)" if entry.get("support") == "assumed" else "")
    if status == "varies" and entry.get("value") is not None:
        return f"≈ {shown(entry['value'])}"
    return STATUS_MARK.get(status, status or "").split(" ")[0]


#: The columns only a record whose fields were looked up shows.
_LOOKUP_COLUMNS = ("External lookup", "Identifier")


def _greyed(rows: list[dict[str, Any]], *, grouped: bool = False,
            looked_up: bool = False) -> Any:
    """The rows as a table, those of a value not taken greyed; with the property each
    field is in, for a record whose fields are grouped, and what the external lookup came
    to, for one whose fields were looked up."""
    frame = pd.DataFrame(rows, columns=[
        c for c in _COLUMNS
        if (grouped or c != "Property") and (looked_up or c not in _LOOKUP_COLUMNS)])
    return frame.style.apply(
        lambda row: [_NOT_TAKEN_STYLE if row["Chosen"] == NOT_TAKEN else ""] * len(row),
        axis=1,
    )


class Offered(NamedTuple):
    """A value a source gave for a field: the value, what it is to the record, where it
    was read, and how far it is backed."""

    value: Any
    #: ``chosen``, ``same`` or ``not_taken``; empty for a field that takes none.
    role: str
    #: The place it was read; ``None`` when the ledger does not say, and ``citation``
    #: is all there is.
    source: Optional[Source]
    citation: str
    assurance: str
    match: str
    support: str


def with_working(record: dict[str, Any], extracted: Optional[dict[str, Any]] = None,
                 lookups: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The final record as the Record tab reads it: each field's outcome, with the values
    its sources gave and the evidence behind them taken from the stage files — the
    extracted record's, or the lookups' for a field the registries added. Joined to be
    shown, never saved: the final record keeps outcomes only. A record that keeps its
    own working — one saved before the stages were apart — is shown as it is."""
    if not extracted and not lookups:
        return record
    read = (extracted or {}).get("values") or {}
    looked = (lookups or {}).get("fields") or {}
    values = {}
    for path, entry in (record.get("values") or {}).items():
        working = ((looked.get(path) or {}).get("found") if entry.get("lookup") == "added"
                   else read.get(path)) or {}
        values[path] = {**entry,
                        "considered": entry.get("considered") or working.get("considered") or [],
                        "evidence": entry.get("evidence") or working.get("evidence") or []}
    # A repeating property's records are extraction's: shown with their working.
    records = (extracted or {}).get("records") or record.get("records")
    return {**record, "values": values, **({"records": records} if records else {}), "evidence": [
        *(record.get("evidence") or []), *((extracted or {}).get("evidence") or []),
        *((lookups or {}).get("evidence") or [])]}


def ledger_of(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The record's evidence ledger, each read by its id."""
    return {entry["id"]: entry for entry in record.get("evidence") or []
            if isinstance(entry, dict) and "id" in entry}


def offered_values(entry: dict[str, Any], ledger: dict[str, dict[str, Any]]) -> list[Offered]:
    """Every value the field's sources gave, one per source: the one the record cites
    first, then those giving the same value, then those not taken. A value read from a
    column in two tables, or from two quotes, is one value from each."""
    if entry.get("status") == "not_applicable":
        # No value: the sentences saying the field does not apply, when a source said so.
        read = [ledger[id_] for id_ in entry.get("evidence") or [] if id_ in ledger]
        return [Offered(None, "", source, str(entry.get("citation") or ""), "none",
                        str(entry.get("match") or "none"), "none")
                for source in map(of_evidence, read) if source]
    options = entry.get("considered") or (
        [{**entry, "role": "chosen"}] if entry.get("value") is not None else [])
    # Each value's role as the record gives it; an older record's are read off its
    # citation and value when it is read (metasource/old_saved_files.py).
    roles = [str(option.get("role") or "not_taken") for option in options
             if isinstance(option, dict)]
    if "chosen" not in roles:
        roles = [""] * len(roles)                 # a field that takes none: no marks
    offered = []
    for option, role in zip((o for o in options if isinstance(o, dict)), roles):
        read = [ledger[id_] for id_ in option.get("evidence") or [] if id_ in ledger]
        inexact = option.get("inexact_quotes") or {}
        places = [_as_quoted(source, inexact.get(entry["id"])) for entry in read
                  if (source := of_evidence(entry))] or [None]
        offered += [
            Offered(
                value=option.get("value"), role=role,
                source=place, citation=str(option.get("citation") or ""),
                assurance=str(option.get("assurance") or "none"),
                match=str(option.get("match") or "none"),
                support=str(option.get("support") or "none"),
            )
            for place in places
        ]
    order = {"chosen": 0, "same": 1, "not_taken": 2, "": 3}
    return sorted(offered, key=lambda option: order[option.role])


def _as_quoted(source: Source, words: Optional[str]) -> Source:
    """A quote's source with the words the model quoted, when they are not exactly the
    text read: ``words`` is ``None`` for a quote that is."""
    return source if words is None else replace(source, quote=words, exact=False)


def rows_of(path: str, entry: dict[str, Any],
            ledger: dict[str, dict[str, Any]], *,
            files: SourceFiles = NO_FILES) -> list[dict[str, Any]]:
    """A field's rows: one per source of a value, those the record holds first, each
    source its type, then where it is in ``files`` (:func:`_source`). The field's own cells — required, status, reason — are on its first row
    only, so a field reads as one block; a field no source gave a value for is one row."""
    field_cells = {
        "Property": group_label(entry.get("group")),
        "Field": path,
        "Required": REQUIREMENT_MARK[bool(entry.get("required"))],
        "Status": STATUS_MARK.get(entry.get("status"), entry.get("status") or ""),
        "External lookup": LOOKUP_MARK.get(entry.get("lookup"), entry.get("lookup") or ""),
        "Reason": entry.get("reason") or "",
    }
    links = identifier_links(entry.get("identifier") or [])
    rows = []
    for index, option in enumerate(offered_values(entry, ledger) or [None]):
        cells = field_cells if index == 0 else dict.fromkeys(field_cells, "")
        rows.append({
            "Property": cells["Property"],
            "Field": cells["Field"],
            "Chosen": ROLE_MARK.get(option.role, "") if option else "",
            "Value": shown(option.value) if option else "",
            "Source": _source(option, files),
            "Reason": cells["Reason"],
            "Required": cells["Required"],
            "Status": cells["Status"],
            "External lookup": cells["External lookup"],
            "Quote": option.source.quote
            if option and option.source and option.source.kind == QUOTE else "",
            "Confidence": GRADE_MARK.get(option.assurance, "—") if option else "—",
            "Identifier": links[index] if index < len(links) else None,
        })
    # An entry a cell each: a field linked to more entries than it has rows gets a row
    # for each of the rest, holding the link alone.
    rows += [{**dict.fromkeys(rows[0], ""), "Identifier": link} for link in links[len(rows):]]
    return rows


def _source(option: Optional["Offered"], files: SourceFiles) -> str:
    """Where a value was read: its type of source (:data:`SOURCE_TYPE`), then where it
    is in ``files`` (:func:`~demo.components.sources.readable_location`); the citation
    alone, where the evidence log does not say."""
    if option is None:
        return ""
    if option.source is None:
        return option.citation
    kind = SOURCE_TYPE.get(option.source.kind, "")
    where = readable_location(option.source, files)
    return f"{kind} · {where}" if kind else where


def identifier_links(linked: list[Any]) -> list[str]:
    """The links of the entries a value is linked to, each once, to click and check."""
    return list(dict.fromkeys(LinkedEntry.from_dict(entry).uri for entry in linked))


def identifier_line(linked: Any) -> str:
    """The entry a value is linked to, in words: its id as a link to it; its name, with
    who named it, and its status; and the release it was found in, with the entry as that
    release holds it, or else the day it was looked up."""
    entry = LinkedEntry.from_dict(linked)
    parts = [f"[{escape_markdown(str(entry))}]({entry.uri})"]
    named = " ".join(filter(None, [entry.name, entry.authorship]))
    if named:
        parts.append(escape_markdown(named) + (f" ({entry.status})" if entry.status else ""))
    if entry.release:
        release = escape_markdown(f"{entry.registry} {entry.release}".strip())
        if entry.release_doi:
            release = f"[{release}](https://doi.org/{entry.release_doi})"
        parts.append(f"found in {release}"
                     + (f", [as that release holds it]({entry.frozen})" if entry.frozen else ""))
    if entry.looked_up:
        parts.append(f"looked up {entry.looked_up}")
    return " · ".join(parts)


def shown(value: Any) -> str:
    """A value on one line, as the record writes it."""
    return "" if value is None else " ".join(as_text(value).split())


def _render_field(path: str, entry: dict[str, Any], ledger: dict[str, dict[str, Any]],
                  *, files: SourceFiles, key: str) -> None:
    """One field: what it came to and why, then every value its sources gave, each with
    how far it is backed and its sources as buttons that show them where they are."""
    status = STATUS_MARK.get(entry.get("status"), entry.get("status") or "")
    st.markdown(f"**{escape_markdown(path)}** · "
                f"{REQUIREMENT_MARK[bool(entry.get('required'))]} · {status}")
    lines = []
    if entry.get("value") is not None:
        lines.append(f"**Value** · {escape_markdown(shown(entry['value']))}")
    if entry.get("reason"):
        lines.append(f"**Reason** · {escape_markdown(entry['reason'])}")
    if entry.get("lookup"):
        note = entry.get("lookup_note") or ""
        lines.append(f"**External lookup** · {LOOKUP_MARK.get(entry['lookup'], entry['lookup'])}"
                     + (f" · {escape_markdown(note)}" if note else ""))
    for linked in entry.get("identifier") or []:
        lines.append(f"**Identifier** · {identifier_line(linked)}")
    if lines:
        st.markdown("  \n".join(lines))
    offered = offered_values(entry, ledger)
    if not offered:
        return
    st.markdown("**Values its sources gave**")
    render_lines([value_line(options) for options in by_source(offered)],
                 files=files, key=key)


def by_source(offered: list[Offered]) -> list[list[Offered]]:
    """The values offered, one group per source and value: a source's places together."""
    groups: dict[tuple, list[Offered]] = {}
    for option in offered:
        groups.setdefault((option.citation, same_value(option.value)), []).append(option)
    return list(groups.values())


def value_line(options: list[Offered]) -> Line:
    """One value a source gave: chosen, the same, or not taken, with its confidence, its
    sources, and what the confidence is made of."""
    first = options[0]
    mark = f":gray[{NOT_TAKEN}]" if first.role == "not_taken" else ROLE_MARK.get(first.role, "")
    value = (f"**{escape_markdown(shown(first.value))}** · "
             f"{GRADE_MARK.get(first.assurance, '—')}")
    sources = tuple(option.source for option in options if option.source)
    support = SUPPORT.get(first.support, "")
    below = f"Match confidence {GRADE_MARK.get(first.match, '—')}" + (
        f" · {support}" if support else "")
    return Line(
        f"{mark} · {value}" if mark else value,
        sources,
        after="" if sources else f":gray[· {escape_markdown(first.citation)}]",
        below=f":gray[{escape_markdown(below)}]",
    )


def _render_corroboration(values: dict[str, Any], ledger: dict[str, dict[str, Any]], *,
                          files: SourceFiles, key: str) -> None:
    """The fields more than one source gave a value for, collapsed: each source's value
    on a line, marked chosen, the same or not taken, and the arbiter's verdict where it
    settled the field."""
    spoken = [(path, entry, groups) for path, entry in values.items()
              if len(groups := by_source(offered_values(entry, ledger))) > 1]
    if not spoken:
        return
    with st.expander(f"Corroboration, conflicts and alternatives · {len(spoken)} fields"):
        st.caption(CLAIMS_LEGEND)
        for index, (path, entry, groups) in enumerate(spoken):
            heading = (f"**{escape_markdown(path)}** · "
                       f"{STATUS_MARK.get(entry.get('status'), entry.get('status') or '')}")
            if entry.get("verdict"):
                heading += f" · arbiter: {entry['verdict']}"
            with st.container(gap="xxsmall"):
                st.markdown(heading)
                render_lines([_claim_line(options) for options in groups],
                             files=files, key=f"{key}.{index}")


def _claim_line(options: list[Offered]) -> Line:
    """One source's value in the corroboration section: its mark, the value, its
    confidence and its sources."""
    first = options[0]
    mark = _CLAIM_MARK.get(first.role, "≠")
    value = f"**{escape_markdown(shown(first.value))}**" if first.role == "chosen" \
        else escape_markdown(shown(first.value))
    sources = tuple(option.source for option in options if option.source)
    return Line(
        f"{mark} {value} · {GRADE_MARK.get(first.assurance, '—')}", sources,
        after="" if sources else f":gray[· {escape_markdown(first.citation)}]",
    )


def coverage_lines(record: dict[str, Any], ledger: dict[str, dict[str, Any]]) -> list[str]:
    """How many fields the record answers — filled, or varying over values it lists —
    by status, by confidence and by the type of source their value is from; then its
    gaps, each with why."""
    values = record.get("values") or {}
    answered = {path: entry for path, entry in values.items() if _answered(entry)}
    lines = [f"**Fields answered** · {len(answered)} of {len(values)}"]
    by_status = {status: sum(1 for e in values.values() if e.get("status") == status)
                 for status in STATUS_MARK}
    lines.append("**Fields by status** · " + " · ".join(
        f"{STATUS_MARK[status]} {count}" for status, count in by_status.items() if count))
    if answered:
        by_grade = {grade: sum(1 for e in answered.values() if e.get("assurance") == grade)
                    for grade in GRADE_MARK}
        lines.append("**Fields answered by confidence** · " + " · ".join(
            f"{GRADE_MARK[grade]} {count}" for grade, count in by_grade.items() if count))
        by_type: dict[str, int] = {}
        for entry in answered.values():
            kinds = {option.source.kind for option in offered_values(entry, ledger)
                     if option.role == "chosen" and option.source}
            for kind in kinds:
                by_type[kind] = by_type.get(kind, 0) + 1
        if by_type:
            lines.append("**Fields answered from each type of source** · " + " · ".join(
                f"{SOURCE_TYPE[kind]} {by_type[kind]}" for kind in SOURCE_TYPE
                if kind in by_type))
    lines += _by_property(values)
    outcomes = {outcome: sum(1 for e in values.values() if e.get("lookup") == outcome)
                for outcome in LOOKUP_MARK}
    if any(outcomes.values()):
        lines.append("**Fields by external lookup** · " + " · ".join(
            f"{LOOKUP_MARK[outcome]} {count}" for outcome, count in outcomes.items() if count))
    gaps = _gaps_of(record)
    lines.append(f"**Gaps** · {len(gaps)}" if gaps else "**Gaps** · none")
    lines += [f"`{path}` · {escape_markdown(why)}" for path, why in gaps]
    return lines


def _by_property(values: dict[str, Any]) -> list[str]:
    """Fields answered of each property, a property counting the fields of its own
    properties too, each under the one it is in; none when no field is grouped."""
    if not any(entry.get("group") for entry in values.values()):
        return []
    counts: dict[str, list[int]] = {}
    for entry in values.values():
        for group in group_parents(entry["group"]) if entry.get("group") else [""]:
            count = counts.setdefault(group, [0, 0])
            count[0] += _answered(entry)
            count[1] += 1
    lines = ["**Fields answered by property**"]
    for group, (answered, total) in counts.items():
        depth = group.count(GROUP_SEPARATOR)
        name = group.split(GROUP_SEPARATOR)[-1] if group else "no property"
        # An em space indents: Markdown drops leading spaces.
        lines.append(f"{chr(0x2003) * depth}{'› ' if depth else ''}{name} · {answered} of {total}")
    return lines


def _answered(entry: dict[str, Any]) -> bool:
    """Does the record hold what the field's sources say: one value, or several?"""
    return entry.get("status") == "filled" or (
        entry.get("status") == "varies" and entry.get("value") is not None)


def _gaps_of(record: dict[str, Any]) -> list[tuple[str, str]]:
    """What the record could not say, as it lists it: each field, and why. A record
    saved without the list gives its required fields left unanswered."""
    if record.get("gaps") is not None:
        return [(str(gap.get("field")), str(gap.get("why") or "")) for gap in record["gaps"]]
    return [(path, f"required by the schema, and {entry.get('reason') or 'nothing states it'}")
            for path, entry in (record.get("values") or {}).items()
            if entry.get("required") and not _answered(entry)]

"""What the public registries said about a record, shown for reading.

The lookups file names its parts as the stage does — an outcome, what the record
``stated``, what the registries ``found``, the ``entries`` they gave. A reader wants, for
each field looked up: what it asks about, what the files said, what the registries
give, the entry that is, and what the two came to. So the External lookups tab shows
that, a row per field; a selected row the entries each registry gave and the values
they offered, each source a click away (:mod:`demo.components.record_tables`); and,
collapsed, how many fields came to each outcome.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from demo.components.marks import LOOKUP_MARK, escape_markdown
from demo.components.record_tables import (
    by_source, identifier_line, identifier_links, ledger_of, offered_values, shown, value_line,
)
from demo.components.source_view import render_lines
from demo.components.sources import NO_FILES, SourceFiles

_COLUMNS = {
    "Field": st.column_config.TextColumn(width="medium", pinned=True),
    "Looks up": st.column_config.TextColumn(
        width="medium",
        help="What is asked about: the field's own value, linked to the entry it names, "
             "or a part of the entry another field's value was linked to."),
    "Outcome": st.column_config.TextColumn(
        width=130,
        help="🔗 linked, the value is an entry of theirs; ＋ added, the files are "
             "silent and a registry gives it; ✓ confirmed, a registry gives what the files "
             "state; ≠ differs, a registry gives something else, and the files' value "
             "is kept; ≈ several entries, none chosen; ∅ not found; – not made."),
    "Files say": st.column_config.TextColumn(
        width="medium", help="The field's value in the extracted record."),
    "Registries give": st.column_config.TextColumn(width="medium"),
    "Identifier": st.column_config.LinkColumn(
        width="large", help="The entry the value is, as its persistent link, a row each. "
                            "Click one to check it. Select the row for its name with who "
                            "named it, and the release it was found in."),
    "Registries": st.column_config.TextColumn(
        width="medium", help="The registries asked, tier by tier: a later one only for "
                             "what no earlier one gave."),
    "Note": st.column_config.TextColumn(width="large"),
}


def render_lookup_tables(lookups: dict[str, Any], *, key: str,
                         files: SourceFiles = NO_FILES) -> None:
    """A row per field looked up, a selected one in full below, and the outcomes
    collapsed. ``files`` are those of the run, for a source in one."""
    fields = lookups.get("fields") or {}
    if not fields:
        st.info("The standard looks no field up.")
        return
    rows, paths = [], []
    for path, looked in fields.items():
        field_rows = _rows(path, looked)
        rows += field_rows
        paths += [path] * len(field_rows)
    table = st.dataframe(
        pd.DataFrame(rows, columns=list(_COLUMNS)), width="stretch", hide_index=True,
        key=f"{key}.fields", height=min(600, 40 + 35 * len(rows)), column_config=_COLUMNS,
        on_select="rerun", selection_mode="single-row",
    )
    ledger = ledger_of(lookups)
    for index in getattr(table, "selection", {}).get("rows", []):
        path = paths[index]
        with st.container(border=True):
            _render_field(path, fields[path], ledger, files=files, key=f"{key}.field")
    with st.expander("Outcomes"):
        st.markdown("  \n".join(outcome_lines(lookups)))


def _rows(path: str, looked: dict[str, Any]) -> list[dict[str, Any]]:
    """A field's row, and a row for each entry it is linked to past the first, holding
    the link alone: a cell holds one link."""
    links = identifier_links(looked.get("identifier") or []) or [None]
    first = {**_row(path, looked), "Identifier": links[0]}
    return [first] + [{**dict.fromkeys(first, ""), "Identifier": link} for link in links[1:]]


def _row(path: str, looked: dict[str, Any]) -> dict[str, Any]:
    found = looked.get("found") or {}
    return {
        "Field": path,
        "Looks up": looks_up(looked),
        "Outcome": LOOKUP_MARK.get(looked.get("outcome"), looked.get("outcome") or ""),
        "Files say": shown(looked.get("stated")),
        "Registries give": shown(found.get("value")),
        "Registries": looked.get("registries") or "",
        "Note": looked.get("note") or found.get("reason") or "",
    }


def looks_up(looked: dict[str, Any]) -> str:
    """What a field asks about: ``its own value``, or ``genus of species``."""
    if not looked.get("take") or looked.get("from") == looked.get("field"):
        return "its own value"
    return f"{looked['take']} of {looked.get('from')}"


def _render_field(path: str, looked: dict[str, Any], ledger: dict[str, dict[str, Any]],
                  *, files: SourceFiles, key: str) -> None:
    """One field: what it came to, the entries the registries gave, and the values they
    offered with their sources."""
    outcome = LOOKUP_MARK.get(looked.get("outcome"), looked.get("outcome") or "")
    st.markdown(f"**{escape_markdown(path)}** · {escape_markdown(looks_up(looked))} · {outcome}")
    if looked.get("note"):
        st.markdown(escape_markdown(looked["note"]))
    for linked in looked.get("identifier") or []:
        st.markdown(f"**Identifier** · {identifier_line(linked)}")
    entries = looked.get("entries") or []
    if entries:
        st.markdown("**Candidates the search found**" if _searched(entries)
                    else "**Entries the registries gave**")
        st.dataframe(entries_frame(entries), hide_index=True, width="stretch",
                     column_config={"Entry": st.column_config.LinkColumn(),
                                    "Score": st.column_config.NumberColumn(
                                        format="%.3f",
                                        help="The dense search's likeness of the term to "
                                             "the value: a rank, not a decision.")})
    offered = offered_values(looked.get("found") or {}, ledger)
    if offered:
        st.markdown("**Values the registries gave**")
        render_lines([value_line(options) for options in by_source(offered)],
                     files=files, key=key)


def entries_frame(entries: list[dict[str, Any]]) -> pd.DataFrame:
    """The entries a field's lookup found, a row each: for a registry, its name and
    status; for an ontology search, each candidate with its score, the searches that
    found it and its definition — the chosen one marked."""
    searched = _searched(entries)
    return pd.DataFrame([{
        "Query": entry.get("query", ""), "Registry": entry.get("registry", ""),
        "Entry": entry.get("identifier") or entry.get("id", ""),
        "Name": entry.get("name", ""), "Status": entry.get("status", ""),
        **({"Score": entry.get("score"), "Found by": entry.get("found_by", ""),
            "Definition": entry.get("definition", "")} if searched
           else {"Synonym of": entry.get("accepted", "")}),
    } for entry in entries])


def _searched(entries: list[dict[str, Any]]) -> bool:
    """Were these found by an ontology search, rather than given by a registry?"""
    return any("score" in entry for entry in entries)


def outcome_lines(lookups: dict[str, Any]) -> list[str]:
    """How many fields were looked up, and how many came to each outcome."""
    fields = (lookups.get("fields") or {}).values()
    counts = {outcome: sum(1 for looked in fields if looked.get("outcome") == outcome)
              for outcome in LOOKUP_MARK}
    lines = [f"**Fields looked up** · {len(fields)}"]
    if any(counts.values()):
        lines.append("**By outcome** · " + " · ".join(
            f"{LOOKUP_MARK[outcome]} {count}" for outcome, count in counts.items() if count))
    return lines

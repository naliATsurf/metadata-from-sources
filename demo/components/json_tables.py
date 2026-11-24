"""Render a JSON document as tables, every key under its own name.

For reading a saved artifact without reading JSON. An object's plain keys go in a
two-column table; a list of objects — or an object of objects, like a record's
``values`` — becomes a table with a row per entry; an object nested in another gets a
section of its own, headed by its path. Nothing is renamed, reordered or summarised, so
what is on the page can be found in the file by its name.

A cell that holds a table of its own says how many entries it has. Selecting the row
shows them, and the row's long text in full, which a table cell cuts off.
"""

from __future__ import annotations

import json
import re
from typing import Any

import streamlit as st

#: Tallest a table is drawn before it scrolls.
_MAX_HEIGHT = 600

#: What Markdown would read as formatting; ``st.table`` renders its cells as Markdown.
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()<>#+\-.!|$~])")


def render_json_tables(
    data: dict[str, Any], *, key: str, leave_out: tuple[str, ...] = (),
    tables_first: bool = False,
) -> None:
    """Show every key of ``data``, except those named in ``leave_out``, at any depth.

    Args:
        data: A parsed JSON object.
        key: Prefix for the tables' widget keys.
        leave_out: Keys not shown, wherever they occur.
        tables_first: Show ``data``'s tables before its plain keys, for a file whose
            table is its result and whose plain keys are what it was made from.
    """
    _render_object(_without(data, set(leave_out)), path=[], key=key, tables_first=tables_first)


def _without(value: Any, names: set[str]) -> Any:
    """``value`` with the keys in ``names`` removed, at every depth."""
    if isinstance(value, dict):
        return {k: _without(v, names) for k, v in value.items() if k not in names}
    if isinstance(value, list):
        return [_without(v, names) for v in value]
    return value


def _render_object(
    obj: dict[str, Any], *, path: list[str], key: str, tables_first: bool = False
) -> None:
    """Its plain keys in one table, and a section for each table or object it holds.

    With ``tables_first`` the sections come first, theirs too, and the plain keys after
    them — the file's own set apart from its last section by a rule. A selected row is
    still shown with its plain keys first.
    """
    plain = {name: value for name, value in obj.items() if not _is_section(value)}
    if not tables_first:
        _render_plain(plain)
    for name, value in obj.items():
        if name in plain:
            continue
        where = [*path, name]
        level = "#" * min(3 + len(path), 6)
        st.markdown(f"{level} {_escape(' › '.join(where))}")
        if _is_rows(value):
            _render_rows(value, path=where, key=f"{key}.{name}")
        else:
            _render_object(value, path=where, key=f"{key}.{name}", tables_first=tables_first)
    if tables_first and plain:
        if not path and len(plain) < len(obj):
            st.divider()
        _render_plain(plain)


def _render_plain(plain: dict[str, Any]) -> None:
    """Plain keys in a two-column table: each name in bold beside its value."""
    if plain:
        st.table(
            [{"key": f"**{_escape(name)}**", "value": _escape(_cell(value))}
             for name, value in plain.items()],
            hide_index=True, hide_header=True,
        )


def _render_rows(value: Any, *, path: list[str], key: str) -> None:
    """One row per entry, a column per key; a selected row shown in full below."""
    if isinstance(value, dict):
        labels = [str(name) for name in value]
        entries = list(value.values())
        # An entry that does not carry its own name would lose it in a table.
        if not all(name in entry.values() for name, entry in value.items()):
            entries = [{"key": name, **entry} for name, entry in value.items()]
    else:
        labels = [str(index) for index in range(len(value))]
        entries = value
    columns = list(dict.fromkeys(name for entry in entries for name in entry))
    table = st.dataframe(
        [{column: _cell(entry.get(column)) for column in columns} for entry in entries],
        width="stretch", hide_index=True, key=key,
        height=min(_MAX_HEIGHT, 40 + 35 * len(entries)),
        on_select="rerun", selection_mode="single-row",
    )
    selected = getattr(table, "selection", {}).get("rows", [])
    if not selected:
        st.caption(f"{_count(entries)}.")
    for index in selected:
        with st.container(border=True):
            _render_object(
                entries[index], path=[*path, labels[index]], key=f"{key}.{index}"
            )


def _is_rows(value: Any) -> bool:
    """A list of objects, or an object of objects: a table of its own."""
    items = value.values() if isinstance(value, dict) else value
    return (
        isinstance(value, (dict, list)) and bool(value)
        and all(isinstance(item, dict) for item in items)
    )


def _is_section(value: Any) -> bool:
    """Shown under a heading: a table, or an object holding more than plain values."""
    return _is_rows(value) or (isinstance(value, dict) and not _is_plain(value))


def _is_plain(value: Any) -> bool:
    """Fits one cell: a scalar, or a list or an object of scalars."""
    if not isinstance(value, (dict, list)):
        return True
    items = value.values() if isinstance(value, dict) else value
    return not any(isinstance(item, (dict, list)) for item in items)


def _cell(value: Any) -> str:
    """``value`` on one line: a table's entries counted, everything else written out."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return json.dumps(value)
    if _is_rows(value):
        return _count(value)
    if isinstance(value, dict) and _is_plain(value):
        return ", ".join(f"{name}: {_cell(item)}" for name, item in value.items())
    if isinstance(value, list) and _is_plain(value):
        return ", ".join(_cell(item) for item in value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return " ".join(str(value).split())


def _count(entries: Any) -> str:
    return f"{len(entries)} {'entry' if len(entries) == 1 else 'entries'}"


def _escape(text: str) -> str:
    return _MARKDOWN.sub(r"\\\1", text)

"""Render an extracted record, natively.

A record is read the way it is written: one row per field, stating what the field came
to and how far that is backed. Two things matter more here than in the routing view,
and the layout follows them:

- **What is empty is as much the result as what is filled.** ``not_stated`` is a
  finding — the bundle does not say — and ``varies``, ``conflict`` and ``invalid`` are
  findings of a different kind: the evidence was there and did not settle. So the
  status column is never hidden, and neither is ``required``: a required field left
  empty, and a status that did not settle, are the record's gaps, read in the table
  rather than listed again under it.
- **A value is only worth as much as its evidence.** Selecting a row opens what the
  field's sources offered, what each was backed by, and why the one in the record was
  taken — including, for a value nobody took, the values that were considered.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from demo.components.marks import GRADE_MARK, STATUS_MARK
from demo.components.table_columns import column_chooser

#: What each status says about the field. The wording is the record's own.
_STATUS_HELP = {
    "filled": "A value the evidence gives, with the citation it came from.",
    "not_stated": "Nothing the routing named states this field.",
    "varies": "One source offered several values; the field takes one.",
    "conflict": "Sources gave different values, equally backed.",
    "invalid": "A value was read but cannot be the field's type.",
    "not_applicable": ("The standard's rule, or a source, says the field does not apply, "
                       "and nothing states a value."),
}

#: How a value follows from its evidence — the second of the two hops behind a grade.
_SUPPORT_HELP = {
    "computed": "The value is a tool's result or a column's one value: recomputable.",
    "quoted": "The value appears as written in the located sentence: re-readable.",
    "interpreted": "The reader converted it, so it is not in the source as written.",
    "looked_up": "A public registry's record gives it: asked of the same edition again.",
    "classified": "A term the field allows, which the quote means rather than states.",
}

#: One row per field, named as the record names them, left to right. How far a value is
#: backed is read with what it came to, so assurance sits beside status.
_COLUMN_ORDER = (
    "field", "required", "status", "assurance", "value", "support", "citation", "reason",
    "settled_by",
)
#: Field, required, status and value are always shown; these a reader can hide.
VALUE_COLUMNS = ("assurance", "support", "citation", "reason", "settled_by")

_RECORD_COLUMNS = {
    "field": st.column_config.TextColumn(pinned=True),
    "required": st.column_config.TextColumn(
        width="small",
        help="Required by the standard: left empty, the field is a gap.",
    ),
    "status": st.column_config.TextColumn(
        width="small",
        help=" · ".join(f"{name}: {text}" for name, text in _STATUS_HELP.items()),
    ),
    "value": st.column_config.TextColumn(width="large"),
    "assurance": st.column_config.TextColumn(
        width="small",
        help="The weaker of two hops: the match — is this the right source? — and the "
             "support — how the value follows from it.",
    ),
    "support": st.column_config.TextColumn(
        width="small",
        help=" · ".join(f"{name}: {text}" for name, text in _SUPPORT_HELP.items()),
    ),
    "citation": st.column_config.TextColumn(
        width="medium", help="The tool call, the column, or the document span cited.",
    ),
    "reason": st.column_config.TextColumn(
        width="medium", help="Why the field is not filled, or how a value was chosen.",
    ),
    "settled_by": st.column_config.TextColumn(
        width="small", help="arbiter, when a model settled the field's disagreement.",
    ),
}


def render_record_view(record: Any, *, key: str, llm_calls: int = 0) -> None:
    """Render the record's coverage and its fields.

    Args:
        record: The ``MetadataRecord`` the run produced.
        key: Prefix for this view's widget keys.
        llm_calls: LLM calls the extraction made; shown among the tallies when any.
    """
    if record is None:
        st.info("This run produced no record.")
        return
    render_coverage(record, llm_calls)
    _render_values(record, key=key)


def render_coverage(record: Any, llm_calls: int = 0, *, bar: bool = True) -> None:
    """The headline: how much of the standard the bundle answered — filled with one
    value, or varying over several — how well, and its gaps."""
    coverage = record.coverage()
    total, filled = coverage["total"], coverage["filled"]

    filled_col, varies_col, gaps_col, high_col, *llm_col = st.columns(5 if llm_calls else 4)
    if llm_col:
        llm_col[0].metric("LLM calls", llm_calls)
    filled_col.metric("Filled", f"{filled}/{total}")
    varies_col.metric(
        "Varies", coverage.get("varies", 0),
        help="Fields whose sources give several values, each recorded.",
    )
    gaps_col.metric(
        "Gaps", len(record.gaps),
        help="Required fields left empty, and fields whose evidence did not settle. "
             "The record is deliberately not validated against the standard: a "
             "validator would push toward filling the gap.",
    )
    high_col.metric(
        "High assurance", coverage["by_assurance"].get("high", 0),
        help="Answered fields whose values are computed from the data, or quoted word "
             "for word from a located sentence, from a source the router was sure of.",
    )
    if bar and total:
        st.progress(filled / total)


def _render_values(record: Any, key: str) -> None:
    """One row per field, with its working a selection away."""
    statuses = sorted({v.status for v in record.values.values()})
    with st.container(border=True):
        search_col, status_col = st.columns([2, 2], gap="medium")
        query = search_col.text_input(
            "Search fields", placeholder="field path, value, or citation",
            key=f"{key}.query",
        ).strip().lower()
        chosen = status_col.multiselect(
            "Status", statuses, default=[], key=f"{key}.statuses",
            placeholder="every status",
            help=" · ".join(f"{s}: {_STATUS_HELP[s]}" for s in statuses if s in _STATUS_HELP),
        )
        shown = column_chooser(VALUE_COLUMNS, key=f"{key}.values")

    rows = [_row(path, value, shown) for path, value in record.values.items()]
    visible = [
        row for row in rows
        if (not chosen or row["_status"] in chosen)
        and (not query or query in row["_search"])
    ]
    for row in visible:
        row.pop("_search", None)
        row.pop("_status", None)
    if not visible:
        st.caption("No fields match the current filters.")
        return

    st.caption(f"{len(visible)} fields.")
    table = st.dataframe(
        visible,
        width="stretch",
        hide_index=True,
        key=f"{key}.record_table",
        height=min(600, 40 + 35 * len(visible)),
        column_config=_RECORD_COLUMNS,
        on_select="rerun",
        selection_mode="single-row",
    )
    selected = getattr(table, "selection", {}).get("rows", [])
    for index in selected:
        path = visible[index]["field"]
        with st.container(border=True):
            st.markdown(f"**{path}**")
            _render_evidence(record, record.values[path])


def _row(path: str, value: Any, shown: list[str]) -> dict[str, Any]:
    """One field as a table row, with the text its filters search."""
    available = {
        "field": path,
        "required": "yes" if value.required else "",
        "status": STATUS_MARK.get(value.status, value.status),
        "assurance": GRADE_MARK.get(value.assurance, ""),
        "value": "—" if value.value is None else _flat(value.value),
        "support": value.support if value.support != "none" else "",
        "citation": value.citation or "",
        "reason": value.reason,
        "settled_by": value.settled_by,
    }
    return {
        **{name: available[name] for name in _COLUMN_ORDER
           if name not in VALUE_COLUMNS or name in shown},
        "_status": value.status,
        "_search": " ".join(
            str(part) for part in (path, value.value, value.citation, value.reason)
        ).lower(),
    }


def _render_evidence(record: Any, value: Any) -> None:
    """A field's working: every value its sources offered, and the facts behind them."""
    st.caption(value.reason or _STATUS_HELP.get(value.status, ""))
    if value.filled:
        st.markdown(
            f"**{_flat(value.value)}** — {value.support} from `{value.citation}` "
            f"· match {value.match} · assurance {value.assurance}"
        )
    others = [
        other for other in value.considered
        if not (value.filled and other.get("citation") == value.citation
                and other.get("value") == value.value)
    ]
    if others:
        st.markdown("**considered** — every other value its sources offered")
        st.dataframe(
            [
                {
                    "value": _flat(other.get("value")),
                    "citation": other.get("citation", "—"),
                    "support": other.get("support", "—"),
                    "assurance": other.get("assurance", "—"),
                    "why": other.get("why", ""),
                }
                for other in others
            ],
            width="stretch", hide_index=True,
        )

    facts = [e for e in record.evidence if e["id"] in set(value.evidence)]
    if facts:
        st.markdown("**Evidence**")
        st.dataframe(
            [
                {"citation": fact["citation"], "result": _flat(fact["result"], 200)}
                for fact in facts
            ],
            width="stretch", hide_index=True,
        )


def _flat(value: Any, width: int = 300) -> str:
    """A value on one line, cut to ``width`` — a table shows what it is, not all of it."""
    if value is None:
        return "—"
    text = " ".join(str(value).split())
    return text if len(text) <= width else text[: width - 1] + "…"

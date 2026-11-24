"""How a run went: how long it took and how many model calls it made, stage by stage;
where its record's fields ended, and how well backed; and what each stage came to.

Drawn rather than tabled, in three layers read top to bottom: two bars of the run — its
time and its model calls, each split by stage; two bars of the record — where every
field of the standard ended, and how well the answered ones are backed; and the stages
as a row of linked cards, each saying what it came to. Every part is numbered on its bar
when it fits and always in its legend, so no number is told by a colour alone, and
none is shown twice.

The Pipeline page shows it under a run it has just made, and saves the timing with the
run's results as ``<dataset>_run.json`` (:func:`metasource.result_files.run_metrics`); the
Result viewer reads that file back beside the record. Both draw it here, from the same
data, so a run and its download read the same.
"""

from __future__ import annotations

from typing import Any, NamedTuple, Optional

import altair as alt
import pandas as pd
import streamlit as st

from demo.components.marks import GRADE_MARK, STATUS_MARK
from demo.components.runner import duration

#: Each stage as the app names it, by the command that runs it.
STAGE_NAMES = {
    "resolve": "Catalog resolver", "route": "Field router", "extract": "Extraction",
    "external-lookup": "External lookup",
}

#: Each stage's colour, light to dark in the order they run: one blue, as the stages
#: are steps of one run, and a hue no other part of the summary uses. Steps 250 to 600
#: of one ramp, each clearing both the light and the dark surface.
STAGE_COLOURS = {
    "resolve": "#86b6ef", "route": "#3987e5", "extract": "#256abf",
    "external-lookup": "#184f95",
}

#: Where a field ended, in the order the bar stacks them: the answered first, the empty
#: last. Status colours — good for a value, serious and critical for what stands in its
#: way — a violet for several values, grey for nothing stated, and a lighter grey for
#: a field that does not apply. Checked for colour-blind separation between neighbours;
#: each is labelled with its mark besides.
STATUS_COLOURS = {
    "filled": "#0ca30c",
    "varies": "#6250d6",
    "conflict": "#ec835a",
    "invalid": "#d03b3b",
    "not_stated": "#8e8d86",
    "not_applicable": "#c3c2bb",
}

#: How well an answered field is backed, as the app's grade marks colour it (🟢 🟡 🟠).
GRADE_COLOURS = {"high": "#0ca30c", "medium": "#eda100", "low": "#d95926", "none": "#8e8d86"}

#: The chart surface, by theme: the 2px gap between a bar's segments is drawn in it.
_SURFACE = {"light": "#ffffff", "dark": "#0e1117"}

#: About how wide, in pixels, the wide and the narrow of a row's two bars are drawn, to
#: judge whether a part's number fits inside it.
_WIDE, _NARROW = 700, 460


class Part(NamedTuple):
    """One part of a bar: what it is, how much, its colour, and its number as written."""

    label: str
    amount: float
    colour: str
    shown: str


def render_run_metrics(metrics: Optional[dict[str, Any]], record: Any = None) -> None:
    """The run's time and model calls, where the record's fields ended and how well
    backed, and what each stage came to.

    ``metrics`` is the run's ``llm_calls`` in all, and its ``stages``, each with its
    ``seconds``, ``llm_calls`` and what it ``came_to``; ``None``, or a run that timed no
    stage, shows the record alone. A run that read no record shows the run alone.
    """
    stages = (metrics or {}).get("stages") or []
    if stages:
        _render_run(metrics or {}, stages)
    if record is not None:
        _render_fields(record)
    if stages:
        _render_stages(stages)


def _render_run(metrics: dict[str, Any], stages: list) -> None:
    """Two bars: the run's time, and its model calls, each split by stage."""
    took, made = st.columns([3, 2], gap="large")
    with took:
        _render_bar(
            f"Took {duration(sum(stage['seconds'] for stage in stages))}",
            [Part(_stage_name(stage), stage["seconds"], STAGE_COLOURS.get(stage["stage"], "#3987e5"),
                  duration(stage["seconds"])) for stage in stages],
            room=_WIDE,
        )
    with made:
        calls = metrics.get("llm_calls") or 0
        title = f"{calls} model call{'' if calls == 1 else 's'}"
        parts = [
            Part(_stage_name(stage), stage.get("llm_calls") or 0,
                 STAGE_COLOURS.get(stage["stage"], "#3987e5"), str(stage.get("llm_calls") or 0))
            for stage in stages if stage.get("llm_calls")
        ]
        if parts:
            _render_bar(title, parts, room=_NARROW)
        else:
            st.caption(title)
            st.caption("Every stage ran without a model.")


def _render_fields(record: Any) -> None:
    """Two bars: every field by where it ended, and the answered ones by how well
    they are backed."""
    coverage = record.coverage()
    total, answered = coverage["total"], coverage.get("answered", coverage["filled"])
    if not total:
        return
    ended, backed = st.columns([3, 2], gap="large")
    with ended:
        _render_bar(
            "Metadata fields",
            [Part(STATUS_MARK.get(s, s), coverage["by_status"][s], STATUS_COLOURS[s],
                  str(coverage["by_status"][s]))
             for s in STATUS_COLOURS if coverage["by_status"].get(s)],
            room=_WIDE,
        )
    with backed:
        if answered:
            _render_bar(
                "Assurance",
                [Part(GRADE_MARK.get(g, g).split(" ", 1)[-1], coverage["by_assurance"][g],
                      GRADE_COLOURS[g], str(coverage["by_assurance"][g]))
                 for g in GRADE_COLOURS if coverage["by_assurance"].get(g)],
                room=_NARROW,
            )
        else:
            st.caption("No field answered.")
        unlisted = coverage["by_status"].get("varies", 0) - coverage.get("varies", 0)
        if unlisted > 0:
            # A column holding more distinct values than are read, or a name a registry
            # holds several records for that differ: the field's reason says which.
            st.caption(f"{unlisted} varying field{'' if unlisted == 1 else 's'} not listed.")


def _render_bar(title: str, parts: list[Part], *, room: int) -> None:
    """A titled horizontal bar split into ``parts``, with its legend under it: a swatch
    beside each part's label and number, in the text's colour, so no part is told by
    its colour alone. A part's share is in its tooltip."""
    st.caption(title)
    st.altair_chart(_stacked_bar(parts, room=room), width="stretch")
    st.markdown(
        "<div style='display:flex;flex-wrap:wrap;gap:4px 16px;font-size:0.875rem;"
        "margin-top:-0.5rem;margin-bottom:1.25rem'>" + "".join(
            f"<span style='display:inline-flex;align-items:center;gap:6px'>"
            f"{_swatch(part.colour)}{part.label} · {part.shown}</span>"
            for part in parts
        ) + "</div>",
        unsafe_allow_html=True,
    )


def _swatch(colour: str) -> str:
    """A small square of ``colour``, beside the text it identifies."""
    return (f"<span style='width:10px;height:10px;border-radius:2px;background:{colour};"
            "display:inline-block;flex:none'></span>")


def _stacked_bar(parts: list[Part], *, room: int) -> alt.LayerChart:
    """One horizontal bar split into ``parts``, a 2px gap of the surface between them,
    each numbered inside, in whichever of white or ink reads on it, when its number
    fits in about ``room`` pixels' share."""
    total = sum(part.amount for part in parts) or 1
    rows, start = [], 0.0
    for i, part in enumerate(parts):
        share = part.amount / total
        rows.append({
            "part": part.label, "amount": part.amount, "shown": part.shown, "share": share,
            "order": i, "middle": start + part.amount / 2, "ink": _ink_on(part.colour),
            "labelled": share * room >= 7 * len(part.shown) + 12,
        })
        start += part.amount
    data = pd.DataFrame(rows)
    theme = getattr(st.context.theme, "type", None) or "light"
    x_scale = alt.Scale(domain=[0, total])
    bar = alt.Chart(data).mark_bar(
        size=22, stroke=_SURFACE.get(theme, _SURFACE["light"]), strokeWidth=2,
    ).encode(
        x=alt.X("amount:Q", stack="zero", axis=None, scale=x_scale),
        color=alt.Color(
            "part:N", legend=None,
            scale=alt.Scale(domain=list(data["part"]), range=[part.colour for part in parts]),
        ),
        order=alt.Order("order:Q"),
        tooltip=[alt.Tooltip("part:N", title=" "), alt.Tooltip("shown:N", title="how much"),
                 alt.Tooltip("share:Q", title="share", format=".0%")],
    )
    numbers = alt.Chart(data).transform_filter("datum.labelled").mark_text(
        fontSize=12, fontWeight=600,
    ).encode(
        x=alt.X("middle:Q", scale=x_scale, axis=None),
        text="shown:N",
        color=alt.Color("ink:N", scale=None, legend=None),
    )
    return alt.layer(bar, numbers).properties(height=28).configure_view(stroke=None)


def _ink_on(colour: str) -> str:
    """White or near-black, whichever contrasts more with ``colour`` (WCAG)."""
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    on_white = 1.05 / (luminance + 0.05)
    on_ink = (luminance + 0.05) / 0.06
    return "#ffffff" if on_white >= on_ink else "#111111"


def _stage_name(stage: dict[str, Any]) -> str:
    return STAGE_NAMES.get(stage["stage"], stage["stage"])


def _render_stages(stages: list) -> None:
    """The stages as linked cards, in the order they ran, each marked with its colour in
    the bars above and saying what it came to."""
    spec: list[float] = []
    for index in range(len(stages)):
        spec += [1.0] if index == 0 else [0.07, 1.0]
    columns = st.columns(spec, gap="small", vertical_alignment="top")
    for index, stage in enumerate(stages):
        if index:
            columns[2 * index - 1].markdown(
                "<div style='text-align:center;font-size:1.4rem;opacity:0.5;"
                "margin-top:1.1rem'>→</div>",
                unsafe_allow_html=True,
            )
        with columns[2 * index].container(border=True):
            st.markdown(
                "<div style='display:flex;align-items:center;gap:8px;font-weight:600'>"
                f"{_swatch(STAGE_COLOURS.get(stage['stage'], '#3987e5'))}"
                f"{_stage_name(stage)}</div>",
                unsafe_allow_html=True,
            )
            st.caption(stage.get("came_to") or "—")

"""Temporal analysis tools for row/column contexts."""

from typing import Dict, List

import pandas as pd

from metasource.context.base_context import TabularContext
from metasource.tools.base import ColumnArg, context_tool


def _coerce_datetime(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return series
    return pd.to_datetime(series, errors="coerce", format="mixed")


def _whole_period(results: List[Dict[str, str]]) -> Dict[str, str]:
    """The period several tables cover together: the earliest start, the latest end.

    ISO 8601 text orders as time does, as long as the tables give dates in one form.
    """
    return {"start": min(r["start"] for r in results), "end": max(r["end"] for r in results)}


@context_tool(
    requires=TabularContext, answers_field=True,
    column_args={"time_column": ColumnArg("the date or time each record was taken", "temporal")},
    combine=_whole_period,
)
def get_temporal_extent(
    ctx: TabularContext, resource: str, time_column: str
) -> Dict[str, str]:
    """The period a timestamp column covers: its first and last date, as ``start`` and
    ``end``.

    Dates, in ISO 8601, when every value falls at midnight; date and time otherwise.
    The result is the value a temporal-coverage field takes, so it is only that.
    """
    df = ctx.read_resource(resource)
    if time_column not in df.columns:
        raise ValueError(f"Column '{time_column}' not found in resource '{resource}'")

    valid = _coerce_datetime(df[time_column]).dropna()
    if len(valid) == 0:
        raise ValueError(f"No valid datetime values found in column '{time_column}'")

    dated = bool((valid == valid.dt.normalize()).all())
    start, end = valid.min(), valid.max()
    if dated:
        return {"start": start.date().isoformat(), "end": end.date().isoformat()}
    return {"start": start.isoformat(), "end": end.isoformat()}

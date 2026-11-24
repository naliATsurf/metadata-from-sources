"""Spatial analysis tools for row/column contexts."""

from typing import Dict, List

import pandas as pd

from metasource.context.base_context import TabularContext
from metasource.tools.base import ColumnArg, context_tool


def _bounds_warnings(min_lat, max_lat, min_lon, max_lon) -> List[str]:
    warnings = []
    if min_lat < -90 or max_lat > 90:
        warnings.append("Latitude values outside valid range [-90, 90]")
    if min_lon < -180 or max_lon > 180:
        warnings.append("Longitude values outside valid range [-180, 180]")
    return warnings


def _whole_box(results: List[Dict[str, float]]) -> Dict[str, float]:
    """The bounding box several tables cover together."""
    return {
        "min_lat": min(r["min_lat"] for r in results),
        "min_lon": min(r["min_lon"] for r in results),
        "max_lat": max(r["max_lat"] for r in results),
        "max_lon": max(r["max_lon"] for r in results),
    }


@context_tool(
    requires=TabularContext, answers_field=True,
    combine=_whole_box,
    column_args={
        "lat_column": ColumnArg("the latitude of each record, in decimal degrees", "numeric"),
        "lon_column": ColumnArg("the longitude of each record, in decimal degrees", "numeric"),
    },
)
def get_spatial_extent(
    ctx: TabularContext, resource: str, lat_column: str, lon_column: str
) -> Dict[str, float]:
    """The bounding box of separate latitude and longitude columns: ``min_lat``,
    ``min_lon``, ``max_lat`` and ``max_lon``, in decimal degrees.

    The result is the value a spatial-coverage field takes, so it is only that.
    Coordinates outside the valid range are not a bounding box, and raise.
    """
    df = ctx.read_resource(resource)
    for col in (lat_column, lon_column):
        if col not in df.columns:
            raise ValueError(f"Column '{col}' not found in resource '{resource}'")

    lat = pd.to_numeric(df[lat_column], errors="coerce").dropna()
    lon = pd.to_numeric(df[lon_column], errors="coerce").dropna()
    if len(lat) == 0 or len(lon) == 0:
        raise ValueError("No valid numeric coordinates found")

    warnings = _bounds_warnings(lat.min(), lat.max(), lon.min(), lon.max())
    if warnings:
        raise ValueError("; ".join(warnings))
    return {
        "min_lat": float(lat.min()),
        "min_lon": float(lon.min()),
        "max_lat": float(lat.max()),
        "max_lon": float(lon.max()),
    }

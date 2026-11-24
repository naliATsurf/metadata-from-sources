"""The value profile: a column's kind, read from a sample of its values, and the
cross-check a description must pass against it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import pandas as pd

from metasource import thresholds
from metasource.tools.tabular.detection import (
    detect_coordinate_values,
    detect_temporal_dtype,
)


# A float in [-90, 90] is *not* self-evidently a coordinate — fish mass, pH, and
# most small measures fit the range too. So the coordinate label requires the column
# *name* to agree (a latitude/longitude token, or a bare la/lo/x/y). Without a name
# signal the column is labelled "numeric" rather than mislabelled a coordinate. Either
# way the label is a kind, shown to the column matcher, and never a claim of meaning.
_COORDINATE_NAME = re.compile(r"lat|lon|coord|northing|easting", re.I)


def _looks_like_coordinate_name(name: Any) -> bool:
    n = str(name if name is not None else "").strip().lower()
    return bool(_COORDINATE_NAME.search(n)) or n in {"la", "lo", "x", "y"}


def _value_profile(series: pd.Series) -> Dict[str, Any]:
    """A light, recomputable profile of a column's values.

    ``min`` / ``max`` / ``integral`` are not scratch: they survive onto the resolved
    column (:func:`_value_range`, :func:`_value_integral`), so what is measured here
    bounds what the type-fit grade and the judges are able to judge on.
    """
    profile: Dict[str, Any] = {
        "numeric": False, "min": None, "max": None, "integral": None, "label": None,
        **_distinct(series),
    }
    if detect_temporal_dtype(series):
        profile["label"] = "temporal"
        return profile
    if pd.api.types.is_numeric_dtype(series):
        sample = series.dropna()
        if len(sample):
            profile["numeric"] = True
            profile["min"] = float(sample.min())
            profile["max"] = float(sample.max())
            # Whether the values are whole numbers, which dtype does not answer:
            # pandas stores an integer column containing NaN as float64, so a float
            # dtype is not evidence of a fractional quantity. Only the values are.
            profile["integral"] = bool((sample % 1 == 0).all())
        # Coordinate requires float values in range *and* a corroborating name
        # (see _looks_like_coordinate_name): integers and generically-named floats
        # (mass, pH) are not coordinates even when they fall in [-90, 90]. Even then a
        # single column cannot tell latitude from longitude, hence "medium" and a
        # description that says so; a dictionary link, when present, overrides it.
        coord = (
            pd.api.types.is_float_dtype(series)
            and detect_coordinate_values(series)
            and _looks_like_coordinate_name(series.name)
        )
        profile["label"] = "coordinate" if coord else "numeric"
        return profile
    nunique = profile["distinct_count"]
    if 0 < nunique <= max(20, len(series) // 10):
        profile["label"] = "categorical"
    return profile


def _distinct(series: pd.Series) -> Dict[str, Any]:
    """How many different values a column holds, and which, when they are few.

    What tells a column that *is* a field's value — one value repeated down every row —
    from one that varies, and so needs summarising before it can fill a single-valued
    field. Counted over the profiled rows, so a count is a lower bound on a longer table.
    """
    values = series.dropna()
    try:
        unique = sorted(values.unique())
    except TypeError:                      # mixed types do not order; keep first-seen order
        unique = list(values.unique())
    shown = None
    if len(unique) <= thresholds.current().catalog_distinct_values_max:
        shown = [f"{v:g}" if isinstance(v, float) else str(v) for v in unique]
    return {"distinct_count": len(unique), "distinct_values": shown}


def _cross_check(description: Optional[str], units: Optional[str], profile: Dict[str, Any]) -> List[str]:
    """Flag a claimed meaning/units that the values contradict."""
    if not profile.get("numeric"):
        return []
    lo, hi = profile["min"], profile["max"]
    text = f"{description or ''} {units or ''}".lower()
    conflicts: List[str] = []
    if "kelvin" in text and hi < 150:
        conflicts.append(f"claimed units Kelvin, but values {lo:g}–{hi:g} lie in the Celsius range")
    if "latitude" in text and (lo < -90 or hi > 90):
        conflicts.append(f"claimed latitude, but values {lo:g}–{hi:g} fall outside [-90, 90]")
    if "longitude" in text and (lo < -180 or hi > 180):
        conflicts.append(f"claimed longitude, but values {lo:g}–{hi:g} fall outside [-180, 180]")
    if ("percent" in text or (units or "").strip() == "%") and (lo < 0 or hi > 100):
        conflicts.append(f"claimed percentage, but values {lo:g}–{hi:g} fall outside [0, 100]")
    return conflicts

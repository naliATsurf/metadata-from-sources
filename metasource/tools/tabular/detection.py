"""
Column-detection heuristics: whether a column holds dates or times, and whether
its numbers fall in the range of coordinates. The catalog profiles columns with
them.

Kept separate from the tools themselves: these are ordinary functions, unit
testable without a context or a registry.
"""

from typing import Optional

import pandas as pd


def detect_temporal_dtype(series: pd.Series) -> Optional[str]:
    """Detect temporal data from dtype, or from parseable date strings."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime64"

    if pd.api.types.is_timedelta64_dtype(series):
        return "timedelta64"

    if series.dtype == object or str(series.dtype) == "string":
        sample = series.dropna().head(100)
        if len(sample) == 0:
            return None
        try:
            parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
            if parsed.notna().sum() / len(sample) > 0.8:
                return "datetime_string"
        except Exception:
            pass

    return None


def detect_coordinate_values(series: pd.Series) -> Optional[str]:
    """Detect if numeric values fall within coordinate ranges."""
    if not pd.api.types.is_numeric_dtype(series):
        return None

    sample = series.dropna()
    if len(sample) == 0:
        return None

    min_val, max_val = sample.min(), sample.max()

    if -90 <= min_val and max_val <= 90:
        return "possible_latitude"
    if -180 <= min_val and max_val <= 180:
        return "possible_longitude"
    return None

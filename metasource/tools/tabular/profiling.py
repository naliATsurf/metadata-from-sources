"""Field-level profiling tools for row/column contexts."""

from typing import Any, Dict, List

import pandas as pd

from metasource.context.base_context import TabularContext
from metasource.tools.base import ColumnArg, context_tool


def _every_name(results: List[List[str]]) -> List[str]:
    """Every table's column names, each once, in the order first met."""
    return list(dict.fromkeys(name for names in results for name in names))


@context_tool(requires=TabularContext, answers_field=True, combine=_every_name)
def get_field_names(ctx: TabularContext, resource: str = "") -> List[str]:
    """Get the field (column) names for a resource."""
    resource = resource or ctx.resources[0]
    return ctx.get_resource_info(resource).field_names


@context_tool(
    requires=TabularContext, answers_field=True,
    column_args={"column": ColumnArg(
        "the column whose different values are counted, such as a site, species or "
        "individual identifier"
    )},
)
def count_distinct_values(ctx: TabularContext, resource: str, column: str) -> int:
    """How many different values a column holds: the number of sites, species or
    individuals a table records, counted from the column that identifies them.

    Empty cells are not a value.
    """
    df = ctx.read_resource(resource, fields=[column])
    if column not in df.columns:
        raise ValueError(f"Column '{column}' not found in resource '{resource}'")
    return int(df[column].dropna().nunique())


@context_tool(requires=TabularContext)
def get_unique_values(
    ctx: TabularContext, resource: str, field: str, limit: int = 100
) -> List[Any]:
    """Get the unique values of a specific field in a resource."""
    return ctx.get_field_values(resource, field, limit=limit)


@context_tool(requires=TabularContext)
def get_distinct_rows(
    ctx: TabularContext, resource: str, fields: List[str], limit: int = 100
) -> List[Dict[str, Any]]:
    """Get the distinct combinations of values several fields of a resource take
    together, in the order the rows first hold them: each a mapping of the fields to its
    values, a missing value as null. A row missing all of them is no combination."""
    frame = ctx.read_resource(resource, fields=list(fields))[list(fields)]
    distinct = frame.drop_duplicates().dropna(how="all").head(limit)
    return [{name: _plain(value) for name, value in row.items()}
            for row in distinct.to_dict("records")]


def _plain(value: Any) -> Any:
    """A cell as plain Python: a missing value as ``None``, a numpy number as a number."""
    if value is None or (isinstance(value, float) and value != value):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value.item() if hasattr(value, "item") else value

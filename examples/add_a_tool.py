"""Example: add a tool that computes a field, and see it routed to and run.

A field's value is sometimes computed from the data rather than read: a count, a date
range, a bounding box. The tools that compute these ship with the library, and a new one
is a function with a decorator. This adds one, the range of a numeric column, routes a
schema's field to it and extracts the record::

    python examples/add_a_tool.py

What the decorator declares is all the wiring there is. ``answers_field=True`` offers the
tool to the tool matcher, and ``column_args`` says which columns it must be given, which
the column matcher then picks. Both matchers are written in code here, so the run needs
no model; ``build_judges()`` gives the model-backed ones.

The tool is registered when this script runs, for this process only.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from metasource.context.base_context import TabularContext
from metasource.pipelines import DEFAULT_BUNDLE, Judges, extract, resolve_directory, route
from metasource.router import ColumnMatcher, ToolMatcher, Verdict
from metasource.tools.base import ColumnArg, context_tool

#: A schema with the one field the tool computes.
SCHEMA = """\
name: elevations
fields:
  elevation_range:
    type: dict[str, float]
    description: The lowest and highest elevation of the sampling sites, in metres
"""


@context_tool(
    requires=TabularContext,             # what it can run on: a table
    answers_field=True,                  # its result is a metadata value
    column_args={                        # the columns it must be given
        "value_column": ColumnArg("the numbers whose range is asked for", "numeric"),
    },
)
def get_value_range(ctx: TabularContext, resource: str, value_column: str) -> dict:
    """The lowest and the highest value a numeric column holds, as ``min`` and ``max``."""
    values = ctx.read_resource(resource, fields=[value_column])[value_column].dropna()
    if values.empty:
        raise ValueError(f"{value_column} holds no number")
    return {"min": float(values.min()), "max": float(values.max())}


class RangeTools(ToolMatcher):
    """A tool matcher in code: a field asking for the lowest and highest of something is
    computed by ``get_value_range``. It sees the fields and the tools, never the data."""

    def match(self, *, fields, cards):
        verdicts = {}
        for field in fields:
            asks = "lowest and highest" in (field.description or "")
            verdicts[field.path] = (
                Verdict(choice=f"tool::{get_value_range.name}", confidence="high",
                        because="the field asks for the lowest and highest value")
                if asks else Verdict(choice=None, because="nothing to compute"))
        return verdicts


class ElevationColumn(ColumnMatcher):
    """A column matcher in code: the tool's ``value_column`` is the column whose meaning
    is elevation. It is asked the tool's arguments as lines of its own, ``field[arg]``."""

    def match(self, *, fields, cards):
        verdicts = {}
        for field in fields:
            card = next((card for card in cards if field.path.endswith("[value_column]")
                         and "elevation" in str(card.get("meaning", "")).lower()), None)
            verdicts[field.path] = (
                Verdict(choice=card["ref"], confidence="high",
                        because=f"{card['column']} is the sites' elevation")
                if card else Verdict(choice=None, because="the field is computed, not read"))
        return verdicts


def main() -> None:
    resolved = resolve_directory(DEFAULT_BUNDLE)
    with tempfile.TemporaryDirectory() as folder:
        schema = Path(folder) / "elevations.yaml"
        schema.write_text(SCHEMA)
        judges = Judges(tools=RangeTools(), columns=ElevationColumn())
        field_plan = route(resolved, str(schema), judges=judges)
        routing = field_plan.routings["elevation_range"]
        [run] = routing.candidates
        print(f"elevation_range is routed to {run.locator} on {run.resource}, "
              f"given {routing.tool_arguments[0]}")
        print(f"  why: {routing.reason_for(run, routing.tool_arguments[0])}")

        value = extract(field_plan, resolved, str(schema)).values["elevation_range"]
    print(f"\nThe record: {value.value} ({value.status}, {value.assurance})")
    print(f"  cited as {value.citation}")


if __name__ == "__main__":
    main()

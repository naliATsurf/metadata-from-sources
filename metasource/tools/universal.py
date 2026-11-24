"""
Modality-agnostic tools.

These ask only what the :class:`ExecutionContext` contract can answer, so they
work on every modality — tabular, text, and whatever comes next — without
modification.
"""

from metasource.context.base_context import ExecutionContext
from metasource.tools.base import context_tool


@context_tool(answers_field=True)
def get_item_count(ctx: ExecutionContext, resource: str = "") -> int:
    """Get the number of items in a resource: the row or record count for a table,
    the chunk count for a document."""
    resource = resource or ctx.resources[0]
    return ctx.get_resource_info(resource).item_count

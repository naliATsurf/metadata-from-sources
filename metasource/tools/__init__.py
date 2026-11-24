"""
Deterministic tools: computations over a context, such as a row count or an extent.

Tools are declared with :func:`~metasource.tools.base.context_tool`, which records the
context capability each one needs; a tool called on a context without it raises.

Importing this package registers every tool. List them with
:func:`~metasource.tools.base.all_tools`, or those whose result is a field's value
with :func:`~metasource.tools.base.field_answering_tools`.
"""

from metasource.tools import universal  # noqa: F401  (registers universal tools)
from metasource.tools import tabular  # noqa: F401  (registers tabular tools)
from metasource.tools import text  # noqa: F401  (registers document tools)

from metasource.tools.base import (
    ContextTool,
    all_tools,
    clear_registry,
    context_tool,
    field_answering_tools,
    get_context,
    register_context,
    tool_named,
)

__all__ = [
    "ContextTool",
    "all_tools",
    "clear_registry",
    "context_tool",
    "field_answering_tools",
    "get_context",
    "register_context",
    "tabular",
    "text",
    "tool_named",
    "universal",
]

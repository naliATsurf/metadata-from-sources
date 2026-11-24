"""
Tool registry and the ``@context_tool`` decorator.

A tool is a plain function over a context, declared with the *capability* it needs
from that context, not the context type it runs on::

    @context_tool(requires=TabularContext, answers_field=True)
    def get_field_names(ctx: TabularContext, resource: str = "") -> List[str]:
        ...

The decorator turns it into a :class:`ContextTool`, called with the key a context is
registered under rather than the context itself — ``get_field_names(key,
resource="obs")`` — so that one run's facts are cached and logged under its key:

``requires``
    The context capability class. A tool called on a context that is not an
    instance of it raises ``TypeError``, so a tabular tool serves CSV and SQLite
    alike and refuses a document.

``resource_scoped``
    Derived from the signature: does the tool accept a ``resource`` argument?
    Resource-scoped tools run once per target resource; the rest run once per
    context.

Tool bodies receive a resolved, type-checked context as their first argument and
raise on failure. Resolution, the capability check, the result cache and the evidence
log all live here rather than being restated in every tool body.
"""

from __future__ import annotations

import functools
import inspect
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Type

from metasource.context.base_context import ExecutionContext
from metasource.provenance import clear_evidence, record_evidence, record_reuse

# The argument the runner can always supply itself: the table a tool runs on. A
# field-answering tool declares every other required argument (column, lat_column,
# ...) in ``column_args``.
RUNNER_SUPPLIED_ARGS = frozenset({"resource"})

_TOOL_REGISTRY: List["ContextTool"] = []
_CONTEXT_REGISTRY: Dict[str, ExecutionContext] = {}

# Per-run memo of tool results: context_key -> {call signature -> (result, entry)}.
# Several fields can ask for the same call — the values of one column, the count of
# one table — which would otherwise re-run once per field. Tools are pure reads over a
# context that does not change within a run, so a result is safe to reuse. The
# captured evidence entry is memoized alongside so a cache hit can attribute its reuse
# to the fact. Cleared with the context.
_RESULT_CACHE: Dict[str, Dict[str, Any]] = {}


def _cache_signature(tool_name: str, resource: Optional[str], args: Dict[str, Any]) -> str:
    """Stable key for one tool invocation: same tool + resource + args ⇒ same result."""
    return f"{tool_name}|{resource}|{json.dumps(args, sort_keys=True, default=str)}"


# ---------------------------------------------------------------------------
# Context registry
#
# Tools take a ``context_key`` string rather than a context object, so that the
# results and the evidence of one run are kept under that run's key.
# ---------------------------------------------------------------------------


def register_context(key: str, context: ExecutionContext) -> str:
    """Register an ExecutionContext so tools can resolve it by key."""
    _CONTEXT_REGISTRY[key] = context
    return key


def get_context(key: str) -> ExecutionContext:
    """Resolve a registered ExecutionContext."""
    if key not in _CONTEXT_REGISTRY:
        raise KeyError(f"ExecutionContext '{key}' not found in registry")
    return _CONTEXT_REGISTRY[key]


def unregister_context(key: str) -> None:
    """Remove a single context and its captured evidence from the registries.

    The per-run teardown counterpart to :func:`register_context`: the owner of a
    run (:class:`metasource.extract.bundle.OpenBundle`) registers a context under a
    fresh key and unregisters it when the run ends, so contexts and their evidence do
    not accumulate across runs in a long-lived process.
    """
    _CONTEXT_REGISTRY.pop(key, None)
    _RESULT_CACHE.pop(key, None)
    clear_evidence(key)


def clear_registry() -> None:
    """Clear all registered ExecutionContexts, cached results, and evidence."""
    _CONTEXT_REGISTRY.clear()
    _RESULT_CACHE.clear()
    clear_evidence()


# ---------------------------------------------------------------------------
# The tool and its decorator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ColumnArg:
    """A column a field-answering tool must be given, and what that column must hold.

    ``holds`` is read by the column matcher, which picks the column. ``values`` is
    checked by code against the picked column's value profile: ``"temporal"`` (dates or
    times), ``"numeric"``, or ``"any"``.
    """

    holds: str
    values: str = "any"


class ContextTool:
    """A function over a context, called with the key the context is registered under.

    ``tool(context_key, **arguments)`` resolves the context, checks it has the
    capability the tool requires, and runs the function on it once per run: an
    identical call is served from the run's cache. Every result is recorded in the
    evidence log (:mod:`metasource.provenance`).
    """

    def __init__(
        self,
        func: Callable,
        *,
        requires: Type[ExecutionContext],
        answers_field: bool,
        column_args: Dict[str, ColumnArg],
        combine: Optional[Callable[[List[Any]], Any]],
    ):
        signature = inspect.signature(func, eval_str=True)
        if not signature.parameters:
            raise TypeError(f"{func.__name__} must take a context as its first argument")
        rest = list(signature.parameters.values())[1:]
        functools.update_wrapper(self, func)
        self.func = func
        self.name: str = func.__name__
        #: The docstring: what the tool computes, as the router and the app show it.
        self.description: str = (func.__doc__ or "").strip()
        self.requires = requires
        self.answers_field = answers_field
        self.column_args = column_args
        self.combine = combine
        #: What a caller gives the tool, the context aside.
        self.parameters: Dict[str, inspect.Parameter] = {p.name: p for p in rest}
        self.resource_scoped = "resource" in self.parameters
        self._arguments = signature.replace(parameters=rest)

    def __repr__(self) -> str:
        return f"<context tool {self.name}>"

    def __call__(self, context_key: str, **arguments: Any) -> Any:
        bound = self._arguments.bind(**arguments)
        bound.apply_defaults()
        arguments = dict(bound.arguments)

        ctx = get_context(context_key)
        if not isinstance(ctx, self.requires):
            raise TypeError(
                f"Tool '{self.name}' requires a {self.requires.__name__}, but "
                f"'{context_key}' is a {type(ctx).__name__} "
                f"({ctx.context_type.value} context)."
            )

        resource = arguments.get("resource")
        call_args = {k: v for k, v in arguments.items() if k != "resource"}
        signature = _cache_signature(self.name, resource, call_args)
        run_cache = _RESULT_CACHE.setdefault(context_key, {})

        # Cache hit: an identical call already ran this run. Skip re-execution and the
        # duplicate evidence record, but still note the reuse — this caller (another
        # field) relied on the fact, which is exactly the attribution that would
        # otherwise be lost to deduplication.
        if signature in run_cache:
            result, entry = run_cache[signature]
            record_reuse(entry)
            return result

        result = self.func(ctx, **arguments)

        # Provenance: capture the fact this tool just produced, keyed by the run's
        # context. Recording is a pure append and cannot alter the returned value. It
        # runs after the call so a raising tool records nothing, and only on a cache
        # miss so the log holds each distinct fact once. The entry is cached alongside
        # the result so later cache hits can attribute their reuse to it.
        entry = record_evidence(
            context_key=context_key,
            tool=self.name,
            resource=resource,
            args=call_args,
            result=result,
        )
        run_cache[signature] = (result, entry)
        return result


def context_tool(
    *,
    requires: Type[ExecutionContext] = ExecutionContext,
    answers_field: bool = False,
    column_args: Optional[Dict[str, ColumnArg]] = None,
    combine: Optional[Callable[[List[Any]], Any]] = None,
) -> Callable[[Callable], ContextTool]:
    """Register a context tool and declare the capability it needs.

    Args:
        requires: The context capability class the tool needs. Defaults to
            :class:`ExecutionContext`, meaning the tool works on any modality.
        answers_field: True when the tool's result *is* a metadata value (a row
            count, the column list, a date range), not an inspection aid. The field
            router offers these tools to its tool matcher, so a field is bound to a
            tool by the tool's declared purpose, not a per-standard keyword table.
        column_args: For a field-answering tool, every required argument the runner
            cannot supply, as a :class:`ColumnArg`. The router asks its column
            matcher for each, so the tool can then run without a model choosing its
            arguments. Declared rather than guessed from names, and checked here: a
            field-answering tool with an undeclared argument fails at import.
        combine: For a field-answering tool, how the results of one run per table
            make the one value of a dataset whose data is split across tables: the
            union of their column names, the earliest start and latest end. A tool
            without it has no such value — row counts of different tables are not
            parts of one count — and its runs that differ are reported as varying.
    """
    column_args = dict(column_args or {})

    def decorator(func: Callable) -> ContextTool:
        tool = ContextTool(
            func, requires=requires, answers_field=answers_field,
            column_args=column_args, combine=combine,
        )
        if answers_field:
            _check_column_args(tool)
        _TOOL_REGISTRY.append(tool)
        return tool

    return decorator


def _check_column_args(tool: ContextTool) -> None:
    """A field-answering tool declares exactly the arguments a model would otherwise pick."""
    needed = {
        name for name, parameter in tool.parameters.items()
        if parameter.default is inspect.Parameter.empty
    } - RUNNER_SUPPLIED_ARGS
    if needed != set(tool.column_args):
        raise TypeError(
            f"field-answering tool {tool.name!r} must declare column_args for exactly "
            f"{sorted(needed)}; declared {sorted(tool.column_args)}"
        )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def all_tools() -> List[ContextTool]:
    """Every registered tool, regardless of context."""
    # Importing the package registers every tool, so a caller need not import it first.
    import metasource.tools  # noqa: F401

    return list(_TOOL_REGISTRY)


def field_answering_tools() -> List[ContextTool]:
    """Every tool whose result is directly a field value (see ``answers_field``)."""
    return [tool for tool in all_tools() if tool.answers_field]


def tool_named(name: str) -> Optional[ContextTool]:
    """The registered tool called ``name``, or ``None`` if there is none."""
    return next((tool for tool in all_tools() if tool.name == name), None)

"""Run-scoped evidence log for provenance tracing.

Every tool invocation is a *fact produced about a context*: a row count, an extent,
a column's values, a quote. To trace where a metadata value came from, those facts
must be captured at the moment they are produced, addressably, so a record can cite
them and a reader can replay them.

This module is that log. It is filled at the single tool boundary in
:mod:`metasource.tools.base` — every tool funnels through there, so one capture site
instruments every tool with no per-tool code. External lookup records the replies of
the registries it asks here too.

Design notes
============

- **Keyed by ``context_key``.** Each run registers its context under a fresh key, so
  evidence is namespaced per run without the log needing to know about run
  boundaries. ``get_evidence(key)`` returns just that run's facts.
- **Captured after the call succeeds.** A tool that raises produced no fact, so it
  records nothing.
- **Not in the data path.** Recording is an append; nothing here can change a tool's
  return value.

The captured entry is deliberately the raw ``(tool, resource, args, result)``: enough
to cite (``describe``), and to *replay* — re-invoke the same tool with the same args
and check the value still follows. Tabular evidence is a reproducible computation,
not a quotation, which is what makes it the most verifiable kind.

Each entry also carries ``used_by``: the stage and the field of each use, in order. A
fact is produced once but may be used for several fields (one column's values, read
for two of them); deduplication would erase who asked, so the uses are a list rather
than a single value. See ``Caller`` and ``attributed_to`` below.
"""

from __future__ import annotations

import contextvars
import itertools
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional


_counter = itertools.count(1)
_LEDGER: Dict[str, List["EvidenceEntry"]] = {}


# ---------------------------------------------------------------------------
# Who used a fact — the stage, and the field it was used for
#
# A fact is deduplicated by (tool, resource, args): several fields may ask for it,
# but it is produced once. So the use cannot live on the fact as a single value — it
# is a *list of uses*. The current caller is carried in a contextvar rather than
# passed through every tool's arguments: a stage enters an ``attributed_to`` scope
# around the tools it fires for a field, and the capture site reads the scope on
# production and on every cache hit, so one fact records every field that used it.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Caller:
    """The stage firing tools right now, and the field it fires them for."""

    stage: str                      # "extraction" | "external_lookup"
    field: Optional[str] = None     # the field's path in the standard

    def as_use(self, *, cached: bool) -> Dict[str, Any]:
        return {"stage": self.stage, "field": self.field, "cached": cached}


_UNKNOWN_USE = {"stage": "unknown", "field": None}

_current_caller: contextvars.ContextVar[Optional[Caller]] = contextvars.ContextVar(
    "current_caller", default=None
)


@contextmanager
def attributed_to(caller: Caller) -> Iterator[None]:
    """Scope in which tool calls are attributed to ``caller``."""
    token = _current_caller.set(caller)
    try:
        yield
    finally:
        _current_caller.reset(token)


def current_caller() -> Optional[Caller]:
    """The caller tools are currently being fired on behalf of, if any."""
    return _current_caller.get()


def _use_of(caller: Optional[Caller], *, cached: bool) -> Dict[str, Any]:
    """A usage record for the current caller, or an 'unknown' one outside a scope."""
    if caller is None:
        return {**_UNKNOWN_USE, "cached": cached}
    return caller.as_use(cached=cached)


@dataclass
class EvidenceEntry:
    """One captured tool invocation: a fact produced about a context."""

    id: str
    context_key: str
    tool: str
    resource: Optional[str]
    args: Dict[str, Any] = field(default_factory=dict)
    result: Any = None
    # Every use of this fact, in order. The first is the producer (cached=False);
    # the rest are cache hits (cached=True) — the same fact reused for another
    # field without re-running the tool.
    used_by: List[Dict[str, Any]] = field(default_factory=list)

    def add_use(self, caller: Optional["Caller"], *, cached: bool) -> None:
        """Record that ``caller`` relied on this fact; ``cached`` if served from cache."""
        self.used_by.append(_use_of(caller, cached=cached))

    def describe(self) -> str:
        """Human/LLM-facing citation, e.g. ``get_temporal_extent(measurements, {'time_column': 'date'})``."""
        inside = []
        if self.resource:
            inside.append(self.resource)
        if self.args:
            inside.append(str(self.args))
        return f"{self.tool}({', '.join(inside)})"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "context_key": self.context_key,
            "tool": self.tool,
            "resource": self.resource,
            "args": self.args,
            "result": self.result,
            "citation": self.describe(),
            "used_by": self.used_by,
        }


def record_evidence(
    *,
    context_key: str,
    tool: str,
    resource: Optional[str],
    args: Dict[str, Any],
    result: Any,
) -> "EvidenceEntry":
    """Append a captured invocation to the evidence log and return the entry.

    The call that produced the fact is itself its first use, attributed to
    whichever caller scope is active (see :func:`attributed_to`).
    """
    entry = EvidenceEntry(
        id=f"ev_{next(_counter):06d}",
        context_key=context_key,
        tool=tool,
        resource=resource,
        args=dict(args),
        result=result,
    )
    entry.add_use(current_caller(), cached=False)
    _LEDGER.setdefault(context_key, []).append(entry)
    return entry


def record_reuse(entry: "EvidenceEntry") -> None:
    """Note that the current caller reused an already-captured fact (a cache hit)."""
    entry.add_use(current_caller(), cached=True)


def get_evidence(context_key: str) -> List[EvidenceEntry]:
    """Every fact captured for one run's context, in the order produced."""
    return list(_LEDGER.get(context_key, []))


def clear_evidence(context_key: Optional[str] = None) -> None:
    """Drop evidence for one context, or all of it when ``context_key`` is None."""
    if context_key is None:
        _LEDGER.clear()
    else:
        _LEDGER.pop(context_key, None)

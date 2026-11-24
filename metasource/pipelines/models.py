"""Build the model-backed roles a stage runs with — or none, and stay deterministic.

Every role in :mod:`metasource.llm_roles` takes one dependency: a callable ``prompt -> text``.
This module turns a role's configured model, temperature and endpoint
(:mod:`metasource.config`) into that callable, each role on its own, and groups the roles
each stage needs:
:class:`Readers` for catalog resolution, :class:`Judges` for field routing, and
:class:`Arbitration` for extraction, whose model only settles what code could not.

Nothing here prints. A caller that wants to watch the traffic passes ``log``, told of
each call twice (:class:`ModelCall`): when it is sent, and when it has its answer or its
error — which is how the CLI's ``--debug`` and the app's Debug show prompts without a
console reaching into a pipeline. Calls a role makes at once finish in any order, so the
two reports of one call share its ``id``, and a log keeps each call's prompt and answer
together by it.

A call that fails stops the run (:class:`ModelCallFailed`). A role that went on without
its answer would read on the artifact as a role that weighed the evidence and found
nothing, and when the endpoint cannot be reached every call fails: the run would finish
looking complete, with nothing a model decided in it.

The model is built lazily, only when a stage actually asks for one, so the whole
deterministic path runs with no model client loaded and no endpoint configured.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from metasource import cancel
from metasource.config import LLMSettings, create_llm, llm_settings, named_endpoint
from metasource.extract.arbiter import Arbiter, ByAssurance, LLMArbiter
from metasource.external_lookup.terms import LLMTermChooser, NoChooser, TermChooser
from metasource.llm_roles import role
from metasource.router.catalog import (
    CachedProseReader,
    ClaimArbiter,
    ClaimComparer,
    LLMClaimArbiter,
    LLMClaimComparer,
    LLMProseReader,
    ProseReader,
)
from metasource.router.column_matcher import ColumnMatcher, LLMColumnMatcher
from metasource.router.passage_reader import LLMPassageReader, PassageReader
from metasource.router.tool_matcher import LLMToolMatcher, ToolMatcher

REPO = Path(__file__).resolve().parents[2]

#: Where the tool matcher keeps its answers. They depend only on the standard, the tool
#: set and the model, so they hold across bundles; delete the directory to ask again.
TOOL_MATCH_CACHE = REPO / ".cache" / "tool_matcher"

@dataclass(frozen=True)
class ModelCall:
    """One model call, as a log is told of it: once when it is sent, and once when it
    has its answer or its error."""

    #: Which call this is, the same in both reports: calls made at once report in any
    #: order. Unique in the process, not numbered from one for a run.
    id: int
    role: str                       # the key of the role making it: ``passage_reader``
    prompt: str
    response: Optional[str] = None
    error: Optional[str] = None

    @property
    def done(self) -> bool:
        """Has the call its answer, or its error?"""
        return self.response is not None or self.error is not None


#: What a ``log`` callback is handed: each call, when sent and when done.
Log = Callable[[ModelCall], None]

#: The ids of the calls: ``next`` on it is atomic, so threads making calls at once
#: never share one.
_call_ids = itertools.count(1)

#: The model each role runs, by role key; a role left out runs on its configured one.
Models = Mapping[str, LLMSettings]


@dataclass(frozen=True)
class Readers:
    """The roles catalog resolution may run with, and a label naming them."""

    prose: Optional[ProseReader] = None
    comparer: Optional[ClaimComparer] = None
    arbiter: Optional[ClaimArbiter] = None
    label: str = "off"


@dataclass(frozen=True)
class Judges:
    """The judges field routing may run with, and a label naming them."""

    tools: Optional[ToolMatcher] = None
    columns: Optional[ColumnMatcher] = None
    passages: Optional[PassageReader] = None
    label: str = "off"


@dataclass(frozen=True)
class Arbitration:
    """How extraction settles values that disagree, and a label naming it.

    Never absent: without a model it is :class:`~metasource.extract.ByAssurance`, which
    settles what code can and leaves the rest in conflict.
    """

    arbiter: Arbiter = field(default_factory=ByAssurance)
    label: str = "by assurance (no model)"


@dataclass(frozen=True)
class TermChoosing:
    """How the external lookup decides which ontology term a value means, when no term
    is written as it is, and a label naming it.

    Never absent: without a model it is :class:`~metasource.external_lookup.terms.NoChooser`,
    which links exact matches only and lists the candidates of the rest.
    """

    chooser: TermChooser = field(default_factory=NoChooser)
    label: str = "exact matches only (no model)"


class ModelCallFailed(RuntimeError):
    """A role's call to its model failed, after the client's own retries: the endpoint
    could not be reached, refused the key, or does not serve the model."""


def invoker(
    key: str,
    *,
    models: Optional[Models] = None,
    log: Optional[Log] = None,
) -> tuple[Callable[[str], str], LLMSettings]:
    """A ``prompt -> text`` callable on the model of the role ``key``, and the settings
    behind it: ``models[key]`` when given, else the role's configuration.

    ``log`` is told of every call when it is sent and when it has its reply, or the error
    of a call that fails. A failed call raises :class:`ModelCallFailed`, naming the role
    and its model.

    Every call passes :func:`metasource.cancel.check` first, so a run inside a
    :func:`~metasource.cancel.cancel_on` block stops between calls rather than at the
    end. Outside one that costs a context-variable read.
    """
    settings = (models or {}).get(key) or llm_settings(key)
    chat = create_llm(settings.model, named_endpoint(settings.endpoint), settings.temperature)

    def invoke(prompt: str) -> str:
        # The checkpoint that matters: a run spends nearly all its time waiting for
        # these, so a stop asked for during one takes effect before the next.
        cancel.check()
        call = ModelCall(next(_call_ids), key, prompt)
        if log is not None:
            log(call)
        try:
            text = chat.invoke(prompt).content
        except Exception as error:            # noqa: BLE001 — any failure stops the run
            if log is not None:
                log(replace(call, error=repr(error)))
            raise ModelCallFailed(
                f"the {role(key).title.lower()}'s call to {settings.describe()} failed: "
                f"{error!r}"
            ) from error
        if log is not None:
            log(replace(call, response=text))
        return text

    return invoke, settings


def models_label(used: Mapping[str, LLMSettings]) -> str:
    """The models a stage ran, for output that records it: one name when every role ran
    the same model, else each role's."""
    described = {key: settings.describe() for key, settings in used.items()}
    if len(set(described.values())) == 1:
        return next(iter(described.values()))
    return "; ".join(f"{role(key).title.lower()} {text}" for key, text in described.items())


def build_readers(
    *,
    enabled: bool = True,
    models: Optional[Models] = None,
    log: Optional[Log] = None,
) -> Readers:
    """The catalog resolver's roles: a prose reader, a claim comparer and a claim
    arbiter, each on its model.

    The reader is wrapped in :class:`~metasource.router.catalog.CachedProseReader`, so a passage
    is read once across the bundle's tables. ``enabled=False`` returns none of them, and
    the resolver runs its deterministic tiers alone.
    """
    if not enabled:
        return Readers()
    read, reader = invoker("prose_reader", models=models, log=log)
    compare, comparer = invoker("claim_comparer", models=models, log=log)
    settle, arbiter = invoker("claim_arbiter", models=models, log=log)
    label = "llm " + models_label(
        {"prose_reader": reader, "claim_comparer": comparer, "claim_arbiter": arbiter}
    )
    return Readers(
        CachedProseReader(LLMProseReader(read)), LLMClaimComparer(compare),
        LLMClaimArbiter(settle), label + (" (debug)" if log else ""),
    )


def build_judges(
    *,
    enabled: bool = True,
    batch: bool = True,
    workers: int = 1,
    refresh_tool_cache: bool = False,
    models: Optional[Models] = None,
    log: Optional[Log] = None,
) -> Judges:
    """The router's three judges, each on its own model, or none of them.

    They are switched on together, since the tool matcher's tools run on what the
    column matcher picks, and share how their calls are issued: ``batch=False`` asks
    about one field per call — the comparison worth running against a labeled sheet —
    and ``workers`` issues calls concurrently.
    """
    if not enabled:
        return Judges()
    match_tools, tools = invoker("tool_matcher", models=models, log=log)
    match_columns, columns = invoker("column_matcher", models=models, log=log)
    read_passages, passages = invoker("passage_reader", models=models, log=log)
    options: dict[str, Any] = {"batch": batch, "max_workers": workers}
    detail = "per-field" if not batch else "grouped"
    if workers > 1:
        detail += f", {workers} at a time"
    if refresh_tool_cache:
        detail += ", tool cache refreshed"
    if log:
        detail += ", debug"
    return Judges(
        tools=LLMToolMatcher(
            match_tools, **options, cache_dir=TOOL_MATCH_CACHE, model=tools.describe(),
            refresh=refresh_tool_cache,
        ),
        columns=LLMColumnMatcher(match_columns, **options),
        passages=LLMPassageReader(read_passages, **options),
        label=models_label({
            "tool_matcher": tools, "column_matcher": columns, "passage_reader": passages,
        }) + f" ({detail})",
    )


def build_arbiter(
    *,
    enabled: bool = True,
    models: Optional[Models] = None,
    log: Optional[Log] = None,
) -> Arbitration:
    """Extraction's one role: settle the fields code left in conflict.

    ``enabled=False`` returns the code alone, and the whole extraction stays
    deterministic — at the cost of leaving every real disagreement in conflict.
    """
    if not enabled:
        return Arbitration()
    invoke, settings = invoker("arbiter", models=models, log=log)
    return Arbitration(
        arbiter=LLMArbiter(invoke),
        label=f"{settings.describe()}" + (" (debug)" if log else ""),
    )


def build_term_chooser(
    *,
    enabled: bool = True,
    models: Optional[Models] = None,
    log: Optional[Log] = None,
) -> TermChoosing:
    """The external lookup's one role: choose the ontology term a value means.

    ``enabled=False`` returns the code alone: only a term whose label or synonym is
    written as the value is linked.
    """
    if not enabled:
        return TermChoosing()
    invoke, settings = invoker("term_chooser", models=models, log=log)
    return TermChoosing(
        chooser=LLMTermChooser(invoke),
        label=f"{settings.describe()}" + (" (debug)" if log else ""),
    )

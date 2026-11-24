"""The field-driven path end to end: a bundle directory → a metadata record.

    resolve_directory  →  route  →  extract  →  external lookup

Composed from the stages, which stay callable on their own: this is the convenience for
a caller that wants the whole path, not a layer that owns anything of its own. Stop
after the resolution for described columns, after the routing for coverage, after the
extraction for what the files say; the external lookup adds what registries say.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Dict, List, Optional

from metasource.extract import MetadataRecord
from metasource.external_lookup import ExternalLookups, final_record
from metasource.pipelines.catalog import DEFAULT_BUNDLE, resolve_directory
from metasource.pipelines.external_lookup import look_up
from metasource.pipelines.extraction import extract
from metasource.pipelines.models import Arbitration, Judges, Readers, TermChoosing
from metasource.pipelines.routing import DEFAULT_STANDARD, route
from metasource.router import FieldPlan, ResolvedBundle


@dataclass(frozen=True)
class FieldDrivenRun:
    """Everything one pass produced, for a caller that renders it itself.

    ``extracted`` is the extraction's record, ``None`` for a pass that stopped after
    routing — which is every run of the ``route`` command, and any run asked for the
    routing alone. ``lookups`` is what the external lookup found, ``None`` when it did
    not run. :attr:`record` is the final record the two make. ``seconds`` is how long
    each stage took, by the command that runs it: ``resolve``, ``route``, ``extract``,
    ``external-lookup`` — for the stages this pass ran. ``llm_calls`` is how many model
    calls each made, keyed the same way, when the caller counted them.
    """

    resolved: ResolvedBundle
    field_plan: FieldPlan
    standard: str
    extracted: Optional[MetadataRecord] = None
    seconds: Dict[str, float] = field(default_factory=dict)
    llm_calls: Dict[str, int] = field(default_factory=dict)
    lookups: Optional[ExternalLookups] = None

    @cached_property
    def record(self) -> Optional[MetadataRecord]:
        """The final record: what the files say, with what the registries added — the
        product of the run. ``None`` when nothing was extracted."""
        return final_record(self.extracted, self.lookups) if self.extracted else None


def run(
    bundle: Path = DEFAULT_BUNDLE,
    standard: str = DEFAULT_STANDARD,
    *,
    dictionaries: Optional[List[str]] = None,
    documents: Optional[List[str]] = None,
    searched: Optional[List[Path]] = None,
    candidates: int = 5,
    readers: Optional[Readers] = None,
    judges: Optional[Judges] = None,
    arbitration: Optional[Arbitration] = None,
    extracting: bool = True,
    lookups: bool = False,
    choosing: Optional[TermChoosing] = None,
) -> FieldDrivenRun:
    """Resolve the bundle, route the standard over it, and extract the record.

    ``dictionaries`` and ``documents`` narrow what the *resolver* reads, by filename;
    ``searched`` narrows which of the resolution's documents the *router* reads, as
    paths. ``readers``, ``judges`` and ``arbitration`` are the model-backed roles each
    stage runs with (:mod:`metasource.pipelines.models`); without them the whole path
    is deterministic, and extraction refuses the routing.

    ``extracting=False`` stops after the routing. Extraction refuses a routing no
    judge decided, so a run with ``judges`` off either stops here or raises
    :class:`~metasource.extract.UnjudgedRouting`; which of the two is the caller's to
    say, not this function's to guess. ``lookups`` runs the external lookup after
    extraction: the public registries the standard names are asked about the record,
    which contacts them; ``choosing`` decides which ontology term a value means.
    """
    seconds: Dict[str, float] = {}
    started = time.monotonic()
    resolved = resolve_directory(
        bundle, dictionaries=dictionaries, documents=documents, readers=readers
    )
    seconds["resolve"], started = time.monotonic() - started, time.monotonic()
    field_plan = route(
        resolved, standard, candidates=candidates, judges=judges, documents=searched
    )
    seconds["route"], started = time.monotonic() - started, time.monotonic()
    record = found = None
    if extracting:
        record = extract(field_plan, resolved, standard,
                         arbiter=(arbitration or Arbitration()).arbiter)
        seconds["extract"], started = time.monotonic() - started, time.monotonic()
        if lookups:
            found = look_up(record, standard, chooser=(choosing or TermChoosing()).chooser)
            seconds["external-lookup"] = time.monotonic() - started
    return FieldDrivenRun(resolved, field_plan, standard, record, seconds, lookups=found)

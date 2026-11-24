"""Asking registries about a record's values: each query once, in tiers.

A lookup's query is the value the record gives a field — the field itself, when its own
value is linked, or the field another takes a part of the entry of. The registries are
asked in tiers: each value of every registry of the first tier, and of the next tier's
only when none of them holds a record giving what is wanted, or could be asked.
Registries of one tier are equals: where they agree they corroborate, and where they
differ nothing ranks one above the other. Each query is asked once a run, of one
edition of a registry, and each answer is recorded in the evidence ledger as a tool
call is — the registry, the query and the edition asked, and the records it gave — so a
value cites the registry, the query and the record.

The rules are extraction's own:

- **No value unless every query was answered.** Of three species, one no registry
  holds, the genera of the other two are not given as if they were all: nothing is
  given, and the reason names the name not found, and where it was looked for.
- **A name that matches several records is never resolved to one.** Where they give the
  same value — two records in one genus — that is the value. Where they differ, a
  field taking one value varies over theirs; a field taking several is given none and
  said to vary, since its list would hold values no one name gives.
- **A lookup is graded no higher than the value it starts from.** Its match is the
  assurance of the value it was asked about; its support is ``looked_up``.
- **A lookup not made says so.** With nothing to look up, or every registry out of
  reach, nothing is given, and the reason says the lookup was not made, and why.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from metasource.extract.arbiter import same_value
from metasource.extract.record import FieldValue
from metasource.extract.rules import as_text, holds_many
from metasource.extract.values import LOOKED_UP, SourceValue
from metasource.provenance import EvidenceEntry, record_evidence, record_reuse
from metasource.registries import (
    REGISTRIES,
    Answer,
    Edition,
    LinkedEntry,
    Lookup,
    RegistryClient,
    RegistryUnavailable,
    registry_title,
    tiers_named,
)
from metasource.standards import FieldSpec

#: The name a lookup is recorded under in the evidence ledger, as a tool's is.
LOOK_UP = "look_up"


class Lookups:
    """The registries one run may ask, each query asked once.

    Every answer is recorded under ``key`` in the evidence ledger; the same query asked
    again — for another field taking another part of the same record — reuses that
    entry. A registry that could not be reached is not asked again in the run.
    ``today`` dates the run's lookups.
    """

    def __init__(self, registries: Mapping[str, RegistryClient], key: str, *,
                 today: Callable[[], datetime.date] = datetime.date.today):
        self._registries = dict(registries)
        self._key = key
        #: The day the run asked: what an entry of a registry keeping no releases is as of.
        self.day = today().isoformat()
        self._asked: Dict[Tuple[str, str], Tuple[Answer, Edition, EvidenceEntry]] = {}
        self._unreachable: Dict[str, str] = {}

    def ask(self, registry: str, query: str) -> Tuple[Answer, Edition, str]:
        """What ``registry`` holds for ``query``, the edition it answered from, and the
        ledger id of the answer.

        :raises ~metasource.registries.RegistryUnavailable: if the registry could not be
            asked, now or earlier in the run.
        """
        if registry in self._unreachable:
            raise RegistryUnavailable(self._unreachable[registry])
        asked = self._asked.get((registry, query))
        if asked is not None:
            record_reuse(asked[2])
            return asked[0], asked[1], asked[2].id
        client = self._registries.get(registry)
        if client is None:
            raise RegistryUnavailable(f"this run was given no client for {registry!r}")
        try:
            edition = client.edition()
            answer = client.look_up(query)
        except RegistryUnavailable as error:
            self._unreachable[registry] = str(error)
            raise
        entry = record_evidence(
            context_key=self._key, tool=LOOK_UP, resource=registry,
            args={"query": query, "edition": edition.key},
            result={"edition": edition.to_dict(), **answer.to_dict()},
        )
        self._asked[(registry, query)] = (answer, edition, entry)
        return answer, edition, entry.id


@dataclass
class LookedUp:
    """What the registries gave for one lookup, before it is typed."""

    sources: List[SourceValue] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    #: Whether the registries were asked at all: not with nothing to look up, or every
    #: registry out of reach.
    made: bool = True
    #: Why the values vary over what no list can hold — a name matching records that
    #: differ, for a field taking several values. Empty when they do not.
    unlisted: str = ""
    #: Why the registries are in conflict, when registries of one tier give different
    #: values and their answers cannot be told apart by registry. Empty when they are not.
    conflict: str = ""
    #: The entries each value is, by the value as :func:`same_value` writes it: a
    #: genus's own entry, not the species'.
    identifiers: Dict[Any, List[LinkedEntry]] = field(default_factory=dict)
    #: Each record the answers given hold, as :func:`entry_of` writes it.
    entries: List[Dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _Found:
    """One name's answer: the registry and edition that gave it, its ledger id, and the
    values its records give."""

    answer: Answer
    named: str                  # the registry and its edition: ``Catalogue of Life COL26.10``
    evidence: str
    parts: List[str]
    registry: str = ""          # the registry's name in a standard
    edition: Optional[Edition] = None


def read_lookup(
    spec: FieldSpec, lookup: Lookup, given: Optional[FieldValue], lookups: Lookups,
) -> LookedUp:
    """Ask ``lookup``'s registries about ``given``, the value the record gives the field
    it asks about, for the part ``lookup.take`` of each record — for the field ``spec``.

    Each name is asked of every registry of the first tier, and of the next tier's only
    when none of them holds a record giving the part, or could be asked. A name that
    matches several records has its answer: the next tier is not asked to choose.
    Registries of one tier are equals: where they agree they corroborate, and where they
    differ nothing ranks one above the other.
    """
    titles = tiers_named(lookup.tiers)
    queries = queries_of(given.value) if given is not None and given.answered else []
    if not queries:
        return LookedUp(made=False, notes=[
            f"the lookup in {titles} was not made: {lookup.source} has no value to look up"
        ])

    answers: List[List[_Found]] = []       # per query, the registries of its tier that answered
    missing: List[str] = []
    unreachable: Dict[str, str] = {}
    for query in queries:
        found, why = _tier_answer(lookups, lookup, query, unreachable)
        if found:
            answers.append(found)
        else:
            missing.append(f"{query!r} " + ", and ".join(why))
    if missing and set(unreachable) == set(lookup.registries):
        return LookedUp(made=False, notes=[
            f"the lookup in {titles} could not be made: " + "; ".join(unreachable.values())
        ])
    if missing:
        return LookedUp(notes=missing)

    found = [item for items in answers for item in items]
    links = _links(found, lookup.take, lookups.day)
    entries = [entry_of(item.registry, item.named, item.answer.query, record)
               for item in found for record in item.answer.records]
    several = [
        f"{item.answer.query!r} matches {_records(item.answer)} in {item.named}, whose "
        f"{lookup.take} differs: {', '.join(item.parts)}"
        for item in found if len(item.parts) > 1
    ]
    if several and holds_many(spec):
        return LookedUp(unlisted="; ".join(several) + "; the lookup does not choose one",
                        identifiers=links, entries=entries)
    differing = [
        f"{items[0].answer.query!r}: " + "; ".join(
            f"{item.named} gives {', '.join(item.parts)}" for item in items)
        for items in answers if len({_same(item.parts) for item in items}) > 1
    ]
    match = given.assurance
    registries = list(dict.fromkeys(item.registry for item in found))
    if all({item.registry for item in items} == set(registries) for items in answers):
        # Every registry answered every name: each is a source, and they corroborate or
        # conflict as any two sources do.
        sources = [
            _source(spec, lookup, [item for item in found if item.registry == registry], match)
            for registry in registries
        ]
        return LookedUp(sources, [f"registries of one tier differ: {'; '.join(differing)}"]
                        if differing else [], identifiers=links, entries=entries)
    if differing:
        return LookedUp(conflict=(
            f"registries of one tier differ, and nothing ranks one above the other: "
            f"{'; '.join(differing)}"
        ), identifiers=links, entries=entries)
    return LookedUp([_source(spec, lookup, found, match)], identifiers=links, entries=entries)


def entry_of(registry: str, named: str, query: str, record: Any) -> Dict[str, str]:
    """A record a registry gave, as the lookups file lists it: the query it answered,
    where, its id and link, its name, and its status — with the name it is a synonym of."""
    return {
        "query": query, "registry": named, "id": record.id,
        "identifier": entry_link(registry, record.id), "name": record.name,
        "status": record.status, "accepted": record.accepted,
    }


def entry_link(registry: str, identifier: str) -> str:
    """The link to a registry's entry, or the id itself for a registry not registered."""
    client = REGISTRIES.get(registry)
    return client.link(identifier) if client is not None and identifier else identifier


def _links(found: List["_Found"], take: str, day: str) -> Dict[Any, List[LinkedEntry]]:
    """Each value the answers give, as :func:`same_value` writes it, with the entry it is
    in each registry that gives it, looked up on ``day``."""
    links: Dict[Any, List[LinkedEntry]] = {}
    for item in found:
        client = REGISTRIES.get(item.registry)
        for record in item.answer.records:
            part, identifier = record.parts.get(take), record.ids.get(take)
            if not (part and identifier and client and item.edition):
                continue
            listed = links.setdefault(same_value(part), [])
            entry = client.linked(
                identifier, part, item.edition, authorship=record.authorship.get(take, ""),
                # The record's status is its own name's, not a rank's above it.
                status=record.status if identifier == record.id else "", looked_up=day)
            if all(other.uri != entry.uri for other in listed):
                listed.append(entry)
    return links


def _source(spec: FieldSpec, lookup: Lookup, found: List["_Found"], match: str) -> SourceValue:
    """The values the answers ``found`` give, as one source."""
    by_value: Dict[str, List[str]] = {}      # each value, and the answers that gave it
    for item in found:
        for part in item.parts:
            by_value.setdefault(part, []).append(item.evidence)
    values = tuple(by_value)
    return SourceValue(
        citation=_by_registry(found, lambda item: (
            f"{item.answer.query} ({', '.join(r.id for r in item.answer.records)})")),
        values=values,
        support=LOOKED_UP,
        evidence=tuple(dict.fromkeys(item.evidence for item in found)),
        # A field taking several takes them all; one taking one varies over them.
        distinct=holds_many(spec) or len(values) > 1,
        context=f"the {lookup.take} of {lookup.source}'s value: " + _by_registry(
            found, lambda item: f"{item.answer.query} → {', '.join(item.parts)}"),
        match=match,
        # Each value cites the answers that gave it, not every query asked.
        value_evidence=tuple(tuple(dict.fromkeys(ids)) for ids in by_value.values()),
    )


def _same(parts: List[str]) -> frozenset:
    """What two registries' values for one name must share to agree."""
    return frozenset(same_value(part) for part in parts)


def _tier_answer(
    lookups: Lookups, lookup: Lookup, query: str, unreachable: Dict[str, str],
) -> Tuple[List["_Found"], List[str]]:
    """``query``'s answers from the first tier of the lookup's registries in which any
    gives the part — every registry of that tier that does — or none, and why each
    registry did not. ``unreachable`` collects the registries that could not be asked,
    with why."""
    why: List[str] = []
    for tier in lookup.tiers:
        found: List[_Found] = []
        for registry in tier:
            title = registry_title(registry)
            try:
                answer, edition, identifier = lookups.ask(registry, query)
            except RegistryUnavailable as error:
                unreachable[registry] = str(error)
                why.append(f"could not be asked of {title}: {error}")
                continue
            named = f"{title} {edition.label}"
            parts = list(dict.fromkeys(
                record.parts[lookup.take] for record in answer.records
                if record.parts.get(lookup.take)
            ))
            if parts:
                found.append(_Found(answer, named, identifier, parts, registry, edition))
            else:
                why.append(
                    f"matches {_records(answer)} in {named}, which gives no {lookup.take}"
                    if answer.records else f"matches no record in {named}"
                )
        if found:
            return found, why
    return [], why


def _by_registry(found: List["_Found"], written) -> str:
    """The answers, each as ``written`` writes it, under the registry that gave them:
    ``Catalogue of Life COL26.10: A (x), B (y); NCBI Taxonomy updated 2026-10-23: C (z)``."""
    groups: Dict[str, List[str]] = {}
    for item in found:
        groups.setdefault(item.named, []).append(written(item))
    return "; ".join(f"{named}: {', '.join(items)}" for named, items in groups.items())


def queries_of(value: Any) -> List[str]:
    """The queries a value makes: each of a list's items, or the value; each once."""
    items = value if isinstance(value, (list, tuple, set, frozenset)) else [value]
    return list(dict.fromkeys(text for item in items if (text := as_text(item).strip())))


def _records(answer: Answer) -> str:
    """``2 records (5VCQ, 5VCR)``, or ``record C5LSS``."""
    ids = [record.id for record in answer.records]
    return f"record {ids[0]}" if len(ids) == 1 else f"{len(ids)} records ({', '.join(ids)})"

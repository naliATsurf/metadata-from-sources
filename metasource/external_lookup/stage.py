"""The stage: a record's values, asked of the registries its standard names.

For each field the standard looks up, in the standard's order:

1. **Link.** A field whose own value is looked up (``lookup: true``) is asked about as
   the record states it, for the entry it names. One entry: the value is linked to it,
   and its note says how the registry writes the name, or what it is a synonym of.
   Several: none is chosen.
2. **Fill.** A field taking a part of another's entry (``lookup: {from, take}``) the
   record leaves empty is given that part, with the link to the part's own entry.
3. **Check.** One the record does state is compared with that part: the ``same``, or
   ``differs`` — kept as the record states it, and flagged.

The record is not changed: what the registries said is the stage's own artifact
(:class:`~metasource.external_lookup.result.ExternalLookups`), and the final record joins
the two (:func:`~metasource.external_lookup.final.final_record`).
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from metasource.extract.arbiter import ByAssurance, Candidate, same_value
from metasource.extract.record import (
    CONFLICT,
    INVALID,
    NOT_STATED,
    VARIES,
    FieldValue,
    MetadataRecord,
    not_taken,
)
from metasource.extract.rules import as_text, holds_many, to_field_type
from metasource.external_lookup.lookups import LookedUp, Lookups, read_lookup
from metasource.external_lookup.terms import NoChooser, TermChooser, link_terms
from metasource.external_lookup.result import (
    ADDED,
    CONFIRMED,
    DIFFERS,
    LINKED,
    NOT_FOUND,
    NOT_MADE,
    SEVERAL,
    ExternalLookups,
    LookedUpField,
)
from metasource.provenance import Caller, attributed_to, clear_evidence, get_evidence
from metasource.registries import LinkedEntry, Lookup, RegistryClient, tiers_named
from metasource.standards import FieldSpec, read_standard
from metasource.vocabularies import Ols


def look_up_record(
    record: MetadataRecord,
    registries: Mapping[str, RegistryClient],
    standard: Optional[str] = None,
    *,
    ols: Optional[Ols] = None,
    chooser: Optional[TermChooser] = None,
    today: Callable[[], datetime.date] = datetime.date.today,
) -> ExternalLookups:
    """Ask the registries, and OLS, about every field of ``record`` its standard looks up.

    ``registries`` are the clients a run asks (:func:`~metasource.registries.open_registries`),
    each answering from one edition. ``ols`` searches the vocabularies a field's values
    are linked to, and ``chooser`` decides which term a value means when none is written
    as it is (:mod:`metasource.external_lookup.terms`); without one, only exact matches
    are linked. ``standard`` is the record's own unless given — a standard file moved
    since the record was made, say. ``today`` dates the entries the values are linked to.
    """
    specs = read_standard(standard or record.standard).fields
    key = f"external_lookup_{uuid.uuid4().hex[:8]}"
    lookups = Lookups(registries, key, today=today)
    fields: Dict[str, LookedUpField] = {}
    try:
        for spec in specs:
            if spec.lookup is not None:
                with attributed_to(Caller(stage="external_lookup", field=spec.path)):
                    fields[spec.path] = _look_up(spec, record, lookups)
        linked = [spec for spec in specs if spec.vocabulary is not None]
        if linked:
            fields.update(link_terms(linked, record, ols or Ols(), chooser or NoChooser(), key,
                                     lookups.day))
        evidence = [entry.to_dict() for entry in get_evidence(key)]
    finally:
        clear_evidence(key)
    ordered = {spec.path: fields[spec.path] for spec in specs if spec.path in fields}
    return ExternalLookups(record.standard, ordered, evidence)


def _look_up(spec: FieldSpec, record: MetadataRecord, lookups: Lookups) -> LookedUpField:
    """One field: asked about, and compared with what the record states."""
    lookup = spec.lookup
    # A value linked is the entry it names: the entry's name, asked about the value itself.
    asked = Lookup(lookup.tiers, spec.path, "name") if lookup.links else lookup
    stated = record.values.get(spec.path)
    read = read_lookup(spec, asked, record.values.get(asked.source), lookups)
    found = _found(spec, read)
    outcome, note = _outcome(lookup, read, found, stated)
    return LookedUpField(
        field=spec.path, outcome=outcome, note=note, source=asked.source, take=lookup.take,
        registries=tiers_named(lookup.tiers),
        stated=stated.value if stated is not None and stated.answered else None,
        found=found,
        identifier=_identifiers(found.value, read) if outcome in (LINKED, ADDED, CONFIRMED) else [],
        entries=read.entries,
    )


def _found(spec: FieldSpec, read: LookedUp) -> FieldValue:
    """What the registries give the field, typed and settled as extraction settles a
    field's sources: registries that agree corroborate, and ones that differ conflict."""
    if read.conflict:
        return FieldValue(spec.path, status=CONFLICT, reason=read.conflict)
    if read.unlisted:
        return FieldValue(spec.path, status=VARIES, reason=read.unlisted)
    candidates: List[Candidate] = []
    rejected: List[Dict[str, Any]] = []
    for source in read.sources:
        # A field taking several takes them all; one taking one is offered each.
        for raw in [list(source.values)] if holds_many(spec) else list(source.values):
            typed, why = to_field_type(spec, raw)
            if why is not None:
                rejected.append({"value": raw, "citation": source.citation, "why": why})
                continue
            candidates.append(Candidate(
                value=typed, citation=source.citation, support=source.support,
                evidence=source.evidence_for(raw), match=source.match or "none",
                context=source.context,
            ))
    if not candidates:
        return FieldValue(
            spec.path, status=INVALID if rejected else NOT_STATED,
            considered=not_taken(rejected),
            reason="; ".join(read.notes + [r["why"] for r in rejected]),
        )
    [settlement] = ByAssurance().settle_all(disputes=[(spec, candidates)])
    value = FieldValue.settled(
        spec.path, status=settlement.status, chosen=settlement.chosen,
        reason=settlement.reason, considered=settlement.considered,
        match=candidates[0].match, settled_by=settlement.by, verdict=settlement.verdict,
    )
    value.considered += not_taken(rejected)
    if read.notes:
        value.reason = "; ".join(filter(None, [value.reason, *read.notes]))
    return value


def _outcome(
    lookup: Lookup, read: LookedUp, found: FieldValue, stated: Optional[FieldValue],
) -> Tuple[str, str]:
    """What the registries' answer came to for the field, and what that rests on."""
    if not read.made:
        return NOT_MADE, "; ".join(read.notes)
    if lookup.links and (several := _several(read.entries)):
        return SEVERAL, f"{several}; none is chosen"
    if not found.answered:
        return (SEVERAL if found.status in (VARIES, CONFLICT) else NOT_FOUND), found.reason
    if lookup.links:
        return LINKED, _as_registered(read.entries)
    if stated is None or not stated.answered:
        return ADDED, ""
    if same_value(stated.value) == same_value(found.value):
        return CONFIRMED, ""
    return DIFFERS, f"{found.citation} gives {as_text(found.value)}"


def _several(entries: List[Dict[str, str]]) -> str:
    """The values that name several entries in one registry, said; empty when none does."""
    by_query: Dict[Tuple[str, str], List[str]] = {}
    for entry in entries:
        by_query.setdefault((entry["query"], entry["registry"]), []).append(entry["id"])
    return "; ".join(
        f"{query!r} names {len(ids)} entries in {registry} ({', '.join(ids)})"
        for (query, registry), ids in by_query.items() if len(ids) > 1
    )


def _as_registered(entries: List[Dict[str, str]]) -> str:
    """How the registries hold the values linked, where it is worth saying: a name they
    write otherwise, and a synonym, with the name they accept."""
    said = []
    for entry in entries:
        if same_value(entry["name"]) != same_value(entry["query"]):
            said.append(f"{entry['registry']} writes {entry['query']!r} as {entry['name']!r}")
        if entry.get("accepted"):
            said.append(f"{entry['registry']} holds {entry['name']!r} as a synonym of "
                        f"{entry['accepted']!r}")
    return "; ".join(dict.fromkeys(said))


def _identifiers(value: Any, read: LookedUp) -> List[LinkedEntry]:
    """The entries ``value`` is — each of a list's items in turn — each once."""
    items = value if isinstance(value, list) else [value]
    entries = [entry for item in items for entry in read.identifiers.get(same_value(item), [])]
    return list({entry.uri: entry for entry in entries}.values())

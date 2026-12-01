"""Extraction: a routed field plan, read into a record that cites its evidence.

The last stage of the field-driven path, and the smallest, because the choosing
happened upstream::

    resolve  →  route  →  extract  →  record

Routing decided where every field is answered and, for a document field, which
sentences state it and what value they give. Extraction does not route again: a field
is read **only** from the sources its routing names. What is left per field is to read
them (:mod:`metasource.extract.values`), type and grade what comes back
(:mod:`metasource.extract.rules`), and settle any disagreement
(:mod:`metasource.extract.arbiter`). None of it calls a model.

**It refuses an unjudged routing.** Without judges the router's pick is BM25's rank 1,
which on a labeled bundle answered 88% of a schema whose true answerable rate was 24%
— it routes ``temperature`` to Fulton's condition factor at high assurance. Routing
that confidently wrong is not a plan to extract from; reading values out of it would
produce a record whose every claim carries a citation and whose claims are wrong,
which is worse than no record at all. So :func:`extract_fields` stops, and says so.

**It refuses files changed since the catalog was made.** The catalog, the routing made
from it and the plan's quotes all describe the files as they were then. A file changed
since makes all three stale — a quote's offsets may hold another sentence, a column
other values, a new sentence state the field — and none of that is the routing's fault,
so it is not graded as if it were: :func:`extract_fields` stops before reading, names
the file, and says to resolve and route again.

**Two sources are not merged.** Where the router left a column and a tool side by
side, or the sentences a document states the field in beside the data's answer, both
are read and the disagreement is settled where disagreements belong
(:mod:`metasource.extract.arbiter`) rather than quietly by whichever was read first.

**Nothing outside the deposit is asked.** A field the schema looks up in a public
registry is read from the files like any other; the registries are asked after
extraction, about the record (:mod:`metasource.external_lookup`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from metasource.extract.applicability import apply_rules
from metasource.extract.repeating import group_records
from metasource.extract.arbiter import Arbiter, ByAssurance, Candidate, Settlement, same_value
from metasource.extract.bundle import OpenBundle, open_bundle
from metasource.router.judge import rank_of
from metasource.extract.record import (
    CONFLICT,
    INVALID,
    NOT_APPLICABLE,
    NOT_STATED,
    VARIES,
    FieldValue,
    MetadataRecord,
    gaps_of,
    not_taken,
)
from metasource.extract.rules import (
    as_text,
    holds_many,
    quoted_source,
    takes_text,
    to_field_type,
)
from metasource.extract.values import (
    COMPUTED,
    INTERPRETED,
    QuotedValue,
    SourceValue,
    read_columns,
    read_described,
    read_stated,
    run_tools,
)
from metasource import cancel
from metasource.provenance import Caller, attributed_to
from metasource.router import FieldPlan, FieldRouting, ResolvedBundle
from metasource.router.bundle import changed_files
from metasource.schemas import FieldSpec, Schema, read_schema


class UnjudgedRouting(ValueError):
    """Raised when a field plan was routed without judges. See the module docstring."""


class FilesChanged(ValueError):
    """Raised when a file the catalog was resolved from has changed since, or is gone.
    See the module docstring."""


class PlanWithoutValues(ValueError):
    """Raised for a plan routed before the passage reader read each field's value.

    Its document fields carry the sentences that state them but not the value, which
    extraction no longer reads itself; routing again gives them one.
    """


@dataclass
class _Gathered:
    """Everything one field's sources gave, before any of it is typed or chosen."""

    sources: List[SourceValue] = field(default_factory=list)
    quoted: List[QuotedValue] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def extract_fields(
    field_plan: FieldPlan,
    resolved: ResolvedBundle,
    schema: str,
    *,
    arbiter: Optional[Arbiter] = None,
) -> MetadataRecord:
    """Read every routed field of ``schema`` out of ``resolved``, into a record.

    ``arbiter`` settles sources that disagree; the default takes the best-backed value
    and declines a tie.

    :raises FilesChanged: if a file ``resolved`` was made from has changed since.
    :raises UnjudgedRouting: if ``field_plan`` was routed without judges.
    :raises PlanWithoutValues: if ``field_plan`` was routed before the passage reader
        read values.
    :raises ValueError: if ``schema`` is not the schema the plan was routed for.
    """
    _check_files(resolved)
    if not field_plan.judged:
        raise UnjudgedRouting(
            "This field plan was routed without judges, so each field's source is "
            "BM25's rank 1 — a ranking with no reject rule, which answers fields the "
            "bundle cannot answer. Route again with the router's LLM roles on "
            "(`metasource route --llm`), then extract."
        )
    _check_values(field_plan)
    read = _schema_for(schema, field_plan)
    specs = list(read.fields)
    arbiter = arbiter or ByAssurance()

    # Everything happens while the bundle is open: the ledger the values cite lives
    # for the duration of the run and is released with the contexts, so the evidence
    # is collected here rather than looked up again afterwards.
    with open_bundle(resolved) as opened:
        values = _read(specs, field_plan.routings, opened, arbiter)
        for spec in specs:
            values[spec.path].required = spec.required
            values[spec.path].group = spec.group
        apply_rules(specs, values)
        # A repeating property's fields leave ``values`` for its records.
        repeating = read.repeating
        records = (group_records(specs, values, field_plan.routings, opened, repeating,
                                 field_plan.described, arbiter)
                   if repeating else {})
        evidence = _cited([*values.values(),
                           *(value for group in records.values() for value in group.values())],
                          opened)

    return MetadataRecord(
        schema=schema,
        values=values,
        records=records,
        evidence=evidence,
        gaps=gaps_of(values, records),
    )


def _check_files(resolved: ResolvedBundle) -> None:
    """Refuse files that changed since the catalog was made, or are gone, by name."""
    changed = changed_files(resolved.fingerprints)
    if changed:
        named = ", ".join(path.name for path in changed[:3]) + (
            f" and {len(changed) - 3} more" if len(changed) > 3 else "")
        raise FilesChanged(
            f"{named} changed since the catalog and this plan were made from "
            f"{'it' if len(changed) == 1 else 'them'}: resolve and route the folder "
            "again, then extract."
        )


def _check_values(field_plan: FieldPlan) -> None:
    """Refuse a plan whose document fields a passage reader decided, but carry no values.

    A plan saved before the passage reader read values would otherwise extract with
    every document field empty, and a record saying the documents state nothing.
    """
    stale = [
        path for path, routing in field_plan.routings.items()
        if field_plan.passages_read and routing.status == "routed"
        and routing.lead is not None and routing.lead.kind == "quoted_span"
        and not routing.passage_values
    ]
    if stale:
        named = ", ".join(stale[:3]) + (f" and {len(stale) - 3} more" if len(stale) > 3 else "")
        raise PlanWithoutValues(
            f"This field plan was routed before the passage reader read each field's "
            f"value: its document fields ({named}) carry the sentences that state them, "
            "but no value. Route it again (`metasource route --llm`), then extract."
        )


def _schema_for(schema: str, field_plan: FieldPlan) -> Schema:
    """The schema, checked to be the one the plan was routed for.

    A plan routed for one schema and extracted against another would fill fields
    that were never routed and silently drop the ones that were, so the mismatch is
    an error rather than an empty record.
    """
    read = read_schema(schema)
    if read.schema_name != field_plan.schema_name:
        raise ValueError(
            f"This field plan was routed for {field_plan.schema_name}, not for "
            f"{schema!r} ({read.schema_name}). Extract it against the schema it "
            "was routed for, or route it again."
        )
    return read


def _read(
    specs: Sequence[FieldSpec],
    routings: Mapping[str, FieldRouting],
    opened: OpenBundle,
    arbiter: Arbiter,
) -> Dict[str, FieldValue]:
    """Read, weigh and settle ``specs``."""
    gathered = {spec.path: _gather(spec, routings.get(spec.path), opened) for spec in specs}
    weighed = {
        spec.path: _weigh(spec, routings.get(spec.path), gathered[spec.path]) for spec in specs
    }
    # Every field the evidence leaves to decide goes to the arbiter at once, so one that
    # asks a model asks about all of them in one call.
    disputed = [spec for spec in specs if weighed[spec.path].value is None]
    settlements = arbiter.settle_all(
        disputes=[(spec, weighed[spec.path].candidates) for spec in disputed]
    )
    for spec, settlement in zip(disputed, settlements):
        weighed[spec.path].value = _settled(spec, weighed[spec.path], settlement)
    values = {spec.path: weighed[spec.path].value for spec in specs}
    _denied(values, gathered)
    return values


# ---------------------------------------------------------------------------
# Reading — every source the routing names, and nothing else
# ---------------------------------------------------------------------------


def _gather(
    spec: FieldSpec,
    routing: Optional[FieldRouting],
    opened: OpenBundle,
) -> _Gathered:
    """Read every source this field's routing names, whichever leads.

    A routing can name several: the router keeps a column beside a tool when they were
    chosen from different views of the bundle, and the sentences the documents state
    the field in beside either — or a column's description, for a field asking about
    the column. All are read, because a disagreement can only be settled by seeing it.
    """
    cancel.check()
    out = _Gathered()
    if routing is None or routing.status != "routed":
        return out

    kinds = {candidate.kind for candidate in routing.candidates}
    with attributed_to(Caller(stage="extraction", field=spec.path)):
        if "tool" in kinds:
            read, notes = run_tools(routing, opened)
            out.sources += read
            out.notes += notes
        if "computed_column" in kinds:
            read, notes = read_columns(routing, opened)
            out.sources += read
            out.notes += notes
        if "column_description" in kinds:
            quoted, notes = read_described(routing, opened)
            out.quoted += quoted
            out.notes += notes
        if "quoted_span" in kinds:
            quoted, notes = read_stated(routing, opened)
            out.quoted += quoted
            out.notes += notes
    return out


# ---------------------------------------------------------------------------
# Deciding — type, grade, settle
# ---------------------------------------------------------------------------


def _raw(
    spec: FieldSpec, source: SourceValue, *, against_documents: bool = False,
    held: frozenset = frozenset(),
) -> List[Any]:
    """The values one source offers this field, before they are typed.

    Arity is decided here and only here: a column's distinct values are several
    values of the *column*, and what they mean for the *field* depends on whether it
    holds one or many.

    A passage giving a list for a field that takes one number or date states several
    values, as a column holding several does — two treatment levels, say. A text field
    takes a list as its items, written out — keywords are one answer — unless the data
    holds each of them as a value of its own (``held``, as :func:`same_value` writes
    them): a sentence naming the two photoperiods a column holds states those two, not a
    third value that lists them.

    A column read to its cap states no value. ``against_documents`` — a value the
    documents state for the field — its values read are still the data's side of that
    disagreement, for a field taking one; a field taking many would be offered a list
    cut short, which nobody should choose.
    """
    if not source.distinct:
        # A tool that found nothing returns None: no value, not one that is null.
        if not source.values or source.values[0] is None:
            return []
        value = source.values[0]
        listed = (
            source.support != COMPUTED and isinstance(value, (list, tuple, set))
            and not holds_many(spec)
        )
        stated_several = listed and (not takes_text(spec) or _all_held(value, held))
        return list(value) if stated_several else [value]
    if source.total is not None:
        return list(source.values) if against_documents and not holds_many(spec) else []
    if not source.values:
        return []
    return [list(source.values)] if holds_many(spec) else list(source.values)


def _all_held(items: Any, held: frozenset) -> bool:
    """Is every item one of the values the data holds, written as text?"""
    return bool(items) and all(same_value(as_text(item)) in held for item in items)


@dataclass
class _Weighed:
    """One field's candidates, typed and graded, waiting for the arbiter — or its value
    already, when there is nothing to settle."""

    value: Optional[FieldValue] = None
    candidates: List[Candidate] = field(default_factory=list)
    rejected: List[Dict[str, Any]] = field(default_factory=list)
    match: str = "none"
    notes: List[str] = field(default_factory=list)


def _weigh(spec: FieldSpec, routing: Optional[FieldRouting], gathered: _Gathered) -> _Weighed:
    """Everything read for one field, typed and graded; settled already if nothing is
    left to decide."""
    if routing is None:
        return _Weighed(FieldValue(spec.path, reason="this field is not in the routing"))
    if routing.status != "routed":
        return _Weighed(FieldValue(
            spec.path, status=NOT_STATED,
            reason=routing.why_unanswered() or "nothing in the bundle answers this field",
        ))
    # Each source has its own match: the routing's grade of its candidates for the
    # data's, how sure the passage reader was for a value read in a passage. The field's
    # grade stands in for a source the routing did not grade.
    match = routing.match
    stated = [quoted_source(q, spec) for q in gathered.quoted if not q.not_applicable]
    denials = [q for q in gathered.quoted if q.not_applicable]
    sources = list(gathered.sources) + stated

    # What the data holds, as text: a list the documents state for a text field states
    # these values, rather than one more, when it lists them (see _raw).
    held = frozenset(
        same_value(as_text(raw))
        for source in gathered.sources
        for raw in _raw(spec, source, against_documents=bool(stated))
    ) if takes_text(spec) else frozenset()

    candidates: List[Candidate] = []
    rejected: List[Dict[str, Any]] = []
    for source in sources:
        for raw in _raw(spec, source, against_documents=bool(stated), held=held):
            typed, why = to_field_type(spec, raw)
            if why is not None:
                rejected.append({"value": raw, "citation": source.citation, "why": why})
                continue
            candidates.append(Candidate(
                value=typed, citation=source.citation, support=source.support,
                evidence=source.evidence_for(raw), match=source.match or match,
                context=source.context, inexact_quotes=source.inexact_quotes,
            ))

    candidates, guesses = _set_aside_guesses(spec, candidates)
    if not candidates and not rejected and denials:
        # A source says the field does not apply, and none states a value: the field is
        # not applicable, cited to the sentences that say so.
        return _Weighed(_not_applicable(spec, denials))
    if not candidates and guesses:
        # What the files give is a guess, and a registry fills the field: it is left
        # for the registry, the guesses kept, not taken.
        return _Weighed(FieldValue(
            spec.path, status=NOT_STATED, match=match,
            considered=not_taken(guesses + rejected), reason=_guessed(spec, guesses),
        ))
    rejected = rejected + guesses
    if not candidates and rejected:
        return _Weighed(FieldValue(
            spec.path, status=INVALID, match=match, considered=not_taken(rejected),
            reason="; ".join(dict.fromkeys(r["why"] for r in rejected)),
        ))
    capped = [source.citation for source in gathered.sources if source.total is not None]
    if capped and holds_many(spec) and any(c.support != COMPUTED for c in candidates):
        # The documents state a list, and the data holds more values than were read to
        # weigh it against: a disagreement no one can settle from a list cut short.
        return _Weighed(FieldValue(
            spec.path, status=CONFLICT, match=match,
            considered=not_taken([c.to_dict() for c in candidates] + rejected),
            reason=(
                f"the documents state a value, and {'; '.join(capped)} holds more "
                "distinct values than are read to weigh it against"
            ),
        ))
    if not candidates and capped:
        # A column read to its cap states no value, but it is not silent either: it
        # varies, and saying so is what puts it in the record's gaps.
        return _Weighed(FieldValue(
            spec.path, status=VARIES, match=match,
            reason="; ".join(note for note in gathered.notes if note),
        ))
    return _Weighed(
        candidates=candidates, rejected=rejected, match=match,
        notes=[note for note in gathered.notes if note],
    )


def _set_aside_guesses(
    spec: FieldSpec, candidates: List[Candidate],
) -> Tuple[List[Candidate], List[Dict[str, Any]]]:
    """For a field a registry fills (``fill_from``), the values the files write, and
    each the files do not, set aside: a value read from a sentence that does not write
    it is what a model names from what it knows — a species' family from its name — and
    is no reason to keep the files' value over the registry's. The guesses are kept,
    each with why it was not taken, so they can be read back. Any other field keeps
    every value: its rewording of a quote is often fair, and graded ``low``."""
    if spec.lookup is None or not spec.lookup.take:
        return candidates, []
    why = f"not written in the files; {spec.lookup.source}'s registry entry fills this field"
    return ([c for c in candidates if c.support != INTERPRETED],
            [{**c.to_dict(), "why": why} for c in candidates if c.support == INTERPRETED])


def _guessed(spec: FieldSpec, guesses: List[Dict[str, Any]]) -> str:
    """Why a field whose only values are guesses is not stated."""
    said = ", ".join(dict.fromkeys(repr(as_text(guess["value"])) for guess in guesses))
    return (f"the files do not write it: {said} is read from a sentence that does not "
            f"write it, so the field is left for {spec.lookup.source}'s registry entry")


def _not_applicable(spec: FieldSpec, denials: List[QuotedValue]) -> FieldValue:
    """The field, not applicable as the sentences ``denials`` quote say: cited to them,
    the passage reader's reason its own."""
    quotes = [quote for denial in denials for quote in denial.quotes]
    why = "; ".join(dict.fromkeys(denial.because for denial in denials if denial.because))
    return FieldValue(
        spec.path, status=NOT_APPLICABLE,
        reason="not applicable, as a source says" + (f": {why}" if why else ""),
        evidence=[quote.evidence for quote in quotes if quote.evidence],
        citation="; ".join(quote.cited for quote in quotes),
        match=max((denial.confidence for denial in denials), key=rank_of, default="none"),
    )


def _denied(values: Dict[str, FieldValue], gathered: Dict[str, _Gathered]) -> None:
    """A field with a value although a source says it does not apply keeps its value,
    and its reason says which source said so."""
    for path, value in values.items():
        denials = [q for q in gathered[path].quoted if q.not_applicable]
        if denials and value.status != NOT_APPLICABLE:
            said = "a source says it does not apply: " + "; ".join(
                quote.cited for denial in denials for quote in denial.quotes)
            value.reason = f"{value.reason}; {said}" if value.reason else said


def _settled(spec: FieldSpec, weighed: _Weighed, settlement: Settlement) -> FieldValue:
    """One field of the record: its candidates as the arbiter settled them."""
    value = FieldValue.settled(
        spec.path, status=settlement.status, chosen=settlement.chosen,
        reason=settlement.reason, considered=settlement.considered, match=weighed.match,
        settled_by=settlement.by, verdict=settlement.verdict,
    )
    value.considered += not_taken(weighed.rejected)
    if weighed.notes and not value.filled:
        value.reason = "; ".join(filter(None, [value.reason, *weighed.notes]))
    if value.status == NOT_STATED and not value.reason:
        value.reason = "its routed source holds no value"
    return value


def _cited(values: List[FieldValue], opened: OpenBundle) -> List[Dict[str, Any]]:
    """The ledger entries the record's values cite, in the order they were produced."""
    wanted = {
        identifier
        for value in values
        for identifier in list(value.evidence)
        + [i for c in value.considered for i in (c.get("evidence") or [])]
    }
    return [entry.to_dict() for entry in opened.evidence() if entry.id in wanted]

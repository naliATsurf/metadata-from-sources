"""Linking a value to an ontology term: the exact match, and the term chooser.

A value is searched for in OLS (:class:`~metasource.vocabularies.Ols`), which returns
candidate terms ranked by a score that does not decide: right and wrong terms score
alike. So which candidate the value means is decided here:

- **A label or synonym written as the value is** (:func:`exact`) — one such candidate —
  is the term, graded high (``looked_up``).
- **Otherwise a model chooses** (:class:`LLMTermChooser`, the *term chooser*): shown the
  field — its description and its note — and each value's candidates with their labels,
  synonyms and definitions, it names the one the value means, or none. All values of a
  run go in one call. Code referees the answer: a choice must be a candidate the value
  was shown, and one made with low confidence is not acted on. A term it chooses is
  graded medium (``classified``), and every candidate is kept with it, so a person can
  check the choice.
- **Without a model**, nothing beyond an exact match is linked, and the candidates are
  listed.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from metasource.extract.arbiter import same_value
from metasource.extract.record import FILLED, NOT_STATED, VARIES, FieldValue, MetadataRecord
from metasource.extract.rules import SUPPORT_GRADE
from metasource.extract.values import CLASSIFIED, LOOKED_UP
from metasource.external_lookup.lookups import queries_of
from metasource.external_lookup.result import (
    LINKED, NOT_FOUND, NOT_MADE, SEVERAL, LookedUpField,
)
from metasource.provenance import (
    Caller, attributed_to, get_evidence, record_evidence, record_reuse,
)
from metasource.registries import Edition, LinkedEntry, RegistryUnavailable
from metasource.standards import FieldSpec
from metasource.router.judge import (
    FIELD_GUIDANCE, confidence_of, field_line, json_object, weaker,
)
from metasource.vocabularies import Ols, Term, TermSearch

#: The name a term search is recorded under in the evidence ledger, as a tool's is.
SEARCH_TERMS = "search_terms"

#: What the term chooser is asked, all values at once.
PROMPT = (
    "You link values of metadata fields to the ontology terms they name. For each value "
    "you are shown the field it fills — what the field asks for, and any note from the "
    "standard's authors — the ontology, and the candidate terms a search of it found, "
    "each with its id, label, synonyms and definition.\n\n"
    "Choose the candidate that names what the value means, as the field uses it: a "
    "symbol or an abbreviation names the term it stands for, \"°C\" degree Celsius. If no "
    "candidate does — each is broader or narrower than the value, another kind of thing, "
    "or nothing close — answer \"none\". The search ranks candidates by likeness, not by "
    "meaning: a candidate is not right for being first. A wrong term is far worse than "
    "none.\n\n"
    'Return ONE JSON object mapping each value\'s id to {{"choice": "<a candidate\'s id>"'
    '|"none", "because": <why>, "confidence": "high"|"medium"|"low"}}. No prose outside '
    "the JSON, no code fence.\n\n"
    + FIELD_GUIDANCE
    + "VALUES:\n{values}\n"
)


@dataclass(frozen=True)
class TermAsk:
    """One value to link: the field it fills, the vocabulary, and what the search found."""

    spec: FieldSpec
    value: str
    vocabulary: str          # as the standard names it: ENVO
    search: TermSearch


@dataclass(frozen=True)
class Choice:
    """What became of one value: the term it is linked to, or none, and why."""

    term: Optional[Term] = None
    #: ``exact`` — a label or synonym written alike; ``chosen`` — the term chooser's,
    #: acted on; ``none`` — it named none; ``unsure`` — its choice was not acted on;
    #: ``unasked`` — no model to choose.
    how: str = "unasked"
    because: str = ""
    confidence: str = ""


def exact(value: str, terms: Sequence[Term]) -> Optional[Term]:
    """The one candidate whose label or a synonym is ``value``, written alike; ``None``
    for none, or for several."""
    spelled = same_value(value)
    matches = [term for term in terms
               if spelled in {same_value(name) for name in (term.label, *term.synonyms)}]
    return matches[0] if len(matches) == 1 else None


class TermChooser(ABC):
    """Chooses, for each value, the candidate term it means, or none."""

    @abstractmethod
    def choose_all(self, asks: Sequence[TermAsk]) -> List[Choice]:
        """A choice for every ask, aligned with ``asks``."""


class NoChooser(TermChooser):
    """No model: nothing beyond an exact match is linked."""

    def choose_all(self, asks: Sequence[TermAsk]) -> List[Choice]:
        return [Choice() for _ in asks]


class LLMTermChooser(TermChooser):
    """The term chooser: a model shown each value's candidates, in one call.

    ``invoke`` is the only dependency: a callable ``prompt -> model text``. A reply that
    is not JSON chooses nothing, and says so; a call that raises stops the run.
    """

    def __init__(self, invoke: Callable[[str], str]):
        self._invoke = invoke

    def choose_all(self, asks: Sequence[TermAsk]) -> List[Choice]:
        if not asks:
            return []
        reply = json_object(self._invoke(prompt_for(asks)))
        if reply is None:
            return [Choice(how="unsure", because="the term chooser's reply was not JSON")
                    for _ in asks]
        return [_refereed(ask, reply.get(f"v{index}"))
                for index, ask in enumerate(asks, 1)]


def prompt_for(asks: Sequence[TermAsk]) -> str:
    """The term chooser's prompt: each value with its field and its candidates, each
    value by an id ``v1``, each candidate by ``t1``…"""
    blocks = []
    for index, ask in enumerate(asks, 1):
        lines = [f"v{index}: {ask.value!r}, in {ask.vocabulary}", field_line(ask.spec)]
        for number, term in enumerate(ask.search.terms, 1):
            named = f"    t{number}: {term.label} ({term.curie})"
            if term.synonyms:
                named += f"; synonyms: {', '.join(term.synonyms)}"
            if term.definition:
                named += f"; definition: {term.definition}"
            lines.append(named)
        blocks.append("\n".join(lines))
    return PROMPT.format(values="\n\n".join(blocks))


def _refereed(ask: TermAsk, answer: object) -> Choice:
    """One value's answer, checked: a candidate it was shown, chosen with more than low
    confidence; else nothing acted on, and why."""
    if not isinstance(answer, dict):
        return Choice(how="unsure", because="the term chooser gave no answer for it")
    because = " ".join(str(answer.get("because") or "").split())
    confidence = confidence_of(answer.get("confidence"))
    choice = str(answer.get("choice") or "").strip()
    if choice.lower() == "none":
        return Choice(how="none", because=because, confidence=confidence)
    shown: Dict[str, Term] = {f"t{n}": term for n, term in enumerate(ask.search.terms, 1)}
    if choice not in shown:
        return Choice(how="unsure", confidence=confidence,
                      because=f"the term chooser chose {choice!r}, not a candidate shown")
    if confidence == "low":
        return Choice(how="unsure", confidence=confidence,
                      because=f"the term chooser chose {shown[choice].label} with low "
                              f"confidence: {because}")
    return Choice(term=shown[choice], how="chosen", because=because, confidence=confidence)


# ---------------------------------------------------------------------------
# Linking the values of the fields that link to a vocabulary
# ---------------------------------------------------------------------------


@dataclass
class _Searched:
    """One value of a field: what the search found, in which release, and its ledger id —
    or why it could not be searched — and what became of it."""

    value: str
    search: Optional[TermSearch] = None
    edition: Optional[Edition] = None
    evidence: str = ""
    problem: str = ""
    choice: Choice = field(default_factory=Choice)


def link_terms(
    specs: Sequence[FieldSpec], record: MetadataRecord, ols: Ols, chooser: TermChooser,
    key: str, day: str = "",
) -> Dict[str, LookedUpField]:
    """Link the values ``record`` gives each of ``specs`` to the terms of its vocabulary:
    each value searched for once a run, and recorded under ``key``; a term written as the
    value taken; the rest left to ``chooser``, all at once. ``day`` dates the links."""
    asked: Dict[Tuple[str, str, str], _Searched] = {}
    per_field: Dict[str, List[_Searched]] = {}
    for spec in specs:
        stated = record.values.get(spec.path)
        values = queries_of(stated.value) if stated is not None and stated.answered else []
        with attributed_to(Caller(stage="external_lookup", field=spec.path)):
            per_field[spec.path] = [_search(ols, spec, value, key, asked) for value in values]

    asks: List[TermAsk] = []
    waiting: List[_Searched] = []
    for spec in specs:
        for item in per_field[spec.path]:
            if item.search is None:
                continue
            term = exact(item.value, item.search.terms)
            if term is not None:
                item.choice = Choice(term=term, how="exact")
            elif not item.search.terms:
                item.choice = Choice(how="none", because="the search found no term")
            else:
                asks.append(TermAsk(spec, item.value, spec.vocabulary.name, item.search))
                waiting.append(item)
    for item, choice in zip(waiting, chooser.choose_all(asks)):
        item.choice = choice
    return {spec.path: _linked(spec, record, per_field[spec.path], day) for spec in specs}


def _search(ols: Ols, spec: FieldSpec, value: str, key: str,
            asked: Dict[Tuple[str, str, str], _Searched]) -> _Searched:
    """``value`` searched for in the field's vocabulary, once a run: a value two fields
    give is one search, and one record of it."""
    link = spec.vocabulary
    seen = asked.get((link.ontology, link.under, value))
    if seen is not None:
        if seen.evidence:
            for entry in get_evidence(key):
                if entry.id == seen.evidence:
                    record_reuse(entry)
        return _Searched(seen.value, seen.search, seen.edition, seen.evidence, seen.problem)
    try:
        edition = ols.edition(link.ontology)
        search = ols.search(link.ontology, value, link.under)
    except RegistryUnavailable as error:
        found = _Searched(value, problem=str(error))
    else:
        entry = record_evidence(
            context_key=key, tool=SEARCH_TERMS, resource=f"ols:{link.ontology}",
            args={"query": value, "under": link.under, "edition": edition.key},
            result={"edition": edition.to_dict(), **search.to_dict()},
        )
        found = _Searched(value, search, edition, entry.id)
    asked[(link.ontology, link.under, value)] = found
    return _Searched(found.value, found.search, found.edition, found.evidence, found.problem)


def _linked(spec: FieldSpec, record: MetadataRecord, items: List[_Searched],
            day: str = "") -> LookedUpField:
    """What became of a field's values: each linked to a term, or why not, with every
    candidate kept."""
    link = spec.vocabulary
    stated = record.values.get(spec.path)
    base: Dict[str, Any] = dict(
        field=spec.path, source=spec.path, take="",
        registries=f"{link.name}" + (f" under {link.under}" if link.under else "") + " (OLS)",
        stated=stated.value if stated is not None and stated.answered else None,
        entries=[_entry(item, term) for item in items if item.search
                 for term in item.search.terms],
    )
    if not items:
        return LookedUpField(outcome=NOT_MADE, found=FieldValue(spec.path), note=(
            f"the link to {link.name} was not made: {spec.path} has no value to link"), **base)
    if all(item.search is None for item in items):
        return LookedUpField(outcome=NOT_MADE, found=FieldValue(spec.path), note=(
            f"the link to {link.name} could not be made: {items[0].problem}"), **base)
    unlinked = [item for item in items if item.choice.term is None]
    if unlinked:
        named_none = all(item.search is not None and item.choice.how == "none"
                         for item in unlinked)
        note = "; ".join(f"{item.value!r}: {_why_not(item)}" for item in unlinked)
        return LookedUpField(outcome=NOT_FOUND if named_none else SEVERAL, note=note,
                             found=FieldValue(spec.path, status=NOT_STATED, reason=note),
                             **base)
    terms = [item.choice.term for item in items]
    support = CLASSIFIED if any(item.choice.how == "chosen" for item in items) else LOOKED_UP
    match = stated.assurance
    many = isinstance(stated.value, list)
    found = FieldValue(
        spec.path,
        value=[term.label for term in terms] if many else terms[0].label,
        status=stated.status if many and stated.status in (FILLED, VARIES) else FILLED,
        citation="; ".join(f"{item.edition.label}: {item.choice.term.label} "
                           f"({item.choice.term.curie})" for item in items),
        evidence=[item.evidence for item in items if item.evidence],
        match=match, support=support, assurance=weaker(match, SUPPORT_GRADE[support]),
    )
    return LookedUpField(
        outcome=LINKED, found=found,
        identifier=[_entry_linked(link.name, item, day) for item in items],
        note="; ".join(f"{item.value!r} → {item.choice.term.label} ({item.choice.term.curie}), "
                       + _how(item) for item in items), **base,
    )


def _entry_linked(vocabulary: str, item: _Searched, day: str) -> LinkedEntry:
    """The term a value was linked to, as a record keeps it: by its IRI, which an
    ontology keeps for a term even once it is obsolete, and the release it was found in."""
    term = item.choice.term
    return LinkedEntry(
        registry=vocabulary, id=term.curie, curie=term.curie, uri=term.iri, name=term.label,
        release=item.edition.label if item.edition else "", looked_up=day,
    )


def _how(item: _Searched) -> str:
    if item.choice.how == "exact":
        return "its label or a synonym"
    return (f"chosen by the term chooser from {len(item.search.terms)} candidates"
            + (f": {item.choice.because}" if item.choice.because else ""))


def _why_not(item: _Searched) -> str:
    if item.search is None:
        return f"could not be searched: {item.problem}"
    count = f"{len(item.search.terms)} candidate{'' if len(item.search.terms) == 1 else 's'}"
    if item.choice.how == "none":
        return ("no candidate names it" + (f" ({count})" if item.search.terms else "")
                + (f": {item.choice.because}" if item.choice.because else ""))
    if item.choice.how == "unsure":
        return f"{item.choice.because}; {count} kept"
    return f"{count}, and no model to choose among them"


def _entry(item: _Searched, term: Term) -> Dict[str, Any]:
    """A candidate term, as the lookups file lists it, with whether it was taken."""
    return {
        "query": item.value, "registry": item.edition.label if item.edition else "",
        "id": term.curie, "identifier": term.iri, "name": term.label,
        "status": "chosen" if item.choice.term is not None and item.choice.term.iri == term.iri
        else "", "accepted": "", "score": term.score, "found_by": "+".join(term.found_by),
        "definition": term.definition,
    }

"""Choosing between values the evidence does not agree on — the one open seam.

Everything else in extraction is a reading or a rule. This is the one place where
something must be *decided*: two sources give a field two different values, and only
one can go in the record.

**The seam is the point.** :class:`ByAssurance` settles in code: values that say the
same thing agree, and otherwise the strongest evidence wins. What it cannot settle —
two values equally backed — it leaves ``conflict``, and those are the only fields
worth anyone's judgement. :class:`LLMArbiter` is that judgement from a model: it runs
:class:`ByAssurance` first and asks about the conflicts alone, all of them in one call.
An arbiter is handed every candidate with its value, its citation, its evidence, its
grade and what its source is, which is what any judge needs:

- **a model**, :class:`LLMArbiter` — a model proposes, code disposes.
- **a person.** The ultimate arbiter: a reviewer shown the candidates and their
  citations, whose choice is recorded as the reason. The values a run leaves in
  ``conflict`` are precisely the queue such a review would work through.

Any of them plugs in here without anything above or below changing, because what an
arbiter returns is a :class:`Settlement` — a choice, a status and a reason — and never
a value of its own.

**Assurance can decline.** When the strongest grade is shared by more than one value,
assurance has nothing left to choose with, and inventing a tie-break (source order,
whichever was read first) would dress a coin flip as a decision. The field comes back
``conflict``, null, with every candidate kept. That is the honest answer, and it is
also the work item a debate or a reviewer picks up.

**Nor does it rank the data over the documents.** A column is matched on its name and
the catalog's description, and the documentation is what says what was measured: when
the two disagree, one of them is wrong about the field, and a grade — how recomputable
a value is, how literally it was quoted — does not say which. The field is
``conflict``, and goes to whoever can read both.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from metasource import cancel, thresholds
from metasource.extract.rules import as_text
from metasource.extract.rules import assurance as graded
from metasource.extract.values import COMPUTED, _hashable
from metasource.router.judge import FIELD_GUIDANCE, confidence_of, field_line, json_object, rank_of
from metasource.schemas import FieldSpec


@dataclass(frozen=True)
class Candidate:
    """One value a field's evidence offers, and how well it is backed."""

    value: Any
    citation: str                   # where it came from
    support: str                    # computed | quoted | interpreted
    evidence: Tuple[str, ...]       # the ledger ids it was read from
    match: str                      # is this the right source? the routing's, or the reader's
    #: What its source is — the sentences, the column and its meaning, the tool — for
    #: an arbiter that reads. Not part of the record: the evidence is, in full.
    context: str = field(default="", compare=False)
    #: Each of its quotes in its passage only loosely, not exactly: the ledger id of the
    #: read, and the words the reader quoted, so a reader can compare the two.
    inexact_quotes: Tuple[Tuple[str, str], ...] = field(default=(), compare=False)

    @property
    def assurance(self) -> str:
        """The weaker of the match and the support — how far this value is backed."""
        return graded(self.match, self.support)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "citation": self.citation,
            "support": self.support,
            "evidence": list(self.evidence),
            "match": self.match,
            "assurance": self.assurance,
            # Only a value with a quote that is not exact says so.
            **({"inexact_quotes": dict(self.inexact_quotes)} if self.inexact_quotes else {}),
        }


@dataclass(frozen=True)
class Settlement:
    """What an arbiter concluded about a field's candidates."""

    status: str                                 # filled | varies | conflict
    chosen: Optional[Candidate] = None
    reason: str = ""
    #: Every candidate, chosen or not — what the record keeps so the decision can be
    #: read back, and what a later arbiter would be handed again.
    considered: Tuple[Candidate, ...] = ()
    #: Who decided, when it was not code: ``"arbiter"`` for a model's decision, so a
    #: reader can find every value a model chose and check it.
    by: str = ""
    #: The arbiter's verdict when it settled the field: ``choose`` (one value answers
    #: it), ``same`` (the values name one thing) or ``several`` (all true at once).
    #: Empty when code settled the field, or the arbiter's answer was not acted on.
    verdict: str = ""


#: One field's dispute: what it asks for, and the values its evidence offers.
Dispute = Tuple[FieldSpec, Sequence[Candidate]]


class Arbiter:
    """The seam: settle a field's candidates into one value, or decline to.

    :meth:`settle` is one field. :meth:`settle_all` is what extraction calls, with every
    field at once, so an arbiter that asks a model can ask about them together; by
    default it settles them one by one.
    """

    def settle(self, *, spec: FieldSpec, candidates: Sequence[Candidate]) -> Settlement:
        raise NotImplementedError

    def settle_all(self, *, disputes: Sequence[Dispute]) -> List[Settlement]:
        """Settle every field, aligned with ``disputes``."""
        return [self.settle(spec=spec, candidates=candidates) for spec, candidates in disputes]


class ByAssurance(Arbiter):
    """The strongest evidence wins; a tie is not settled.

    In order:

    1. **The same value corroborates.** Two sources saying ``CC BY 4.0`` are not a
       disagreement, and neither are ``CC BY 4.0`` and ``cc-by 4.0``, or two lists of
       the same items in another order (:func:`same_value`): the value is filled,
       credited to the better-backed of them.
    2. **Sources giving the same several values corroborate the variation.** A column
       holding two photoperiods and a sentence naming the same two agree: the field
       ``varies``, over those values, and nothing is in dispute.
    3. **The data and the documents that disagree are a ``conflict``** — see the
       module docstring. Whatever the data holds, one value or several, a document
       stating another is a question about the match, not about grades.
    4. **One source, several values, is variation, not disagreement.** A column
       holding two treatment levels does not state one of them, and nothing
       distinguishes them to choose by. The field ``varies``.
    5. **Sources that disagree are ranked by assurance**, and the strongest is taken.
    6. **A tie at the top is a ``conflict``** — see the module docstring.
    """

    def settle(self, *, spec: FieldSpec, candidates: Sequence[Candidate]) -> Settlement:
        if not candidates:
            # No reason given: whatever the reading ran into says more than this can,
            # and the extractor has it.
            return Settlement(status="not_stated")

        best = best_per_value(candidates)
        both = _data_and_documents(candidates)
        if len(best) == 1:
            only = best[0]
            corroborating = len({c.citation for c in candidates})
            return Settlement(
                status="filled", chosen=only, considered=tuple(candidates),
                reason=(
                    f"the same value from {corroborating} sources"
                    + (": the data and the documents" if both else "")
                    if corroborating > 1 else ""
                ),
            )
        agreeing = _agreeing_sources(candidates)
        if agreeing:
            return Settlement(
                status="varies", considered=tuple(candidates),
                reason=(
                    f"{agreeing} sources give the same {len(best)} values"
                    + (" — the data and the documents" if both else "")
                    + "; the field takes one"
                ),
            )
        if both:
            return Settlement(
                status="conflict", considered=tuple(candidates),
                reason=(
                    "the data and the documents give different values; a grade says how "
                    "far each is backed, not which source is right about the field"
                ),
            )

        sources = {c.citation for c in candidates}
        if len(sources) == 1:
            return Settlement(
                status="varies", considered=tuple(candidates),
                reason=(
                    f"{next(iter(sources))} holds {len(best)} values; the field takes one"
                ),
            )

        ranked = sorted(best, key=lambda c: rank_of(c.assurance), reverse=True)
        top = [c for c in ranked if c.assurance == ranked[0].assurance]
        if len(top) > 1:
            return Settlement(
                status="conflict", considered=tuple(candidates),
                reason=(
                    f"{len(top)} sources give different values, all at {ranked[0].assurance} "
                    "assurance; nothing distinguishes them"
                ),
            )
        return Settlement(
            status="filled", chosen=ranked[0], considered=tuple(candidates),
            reason=(
                f"chosen over {len(ranked) - 1} other value(s) by assurance "
                f"({ranked[0].assurance} from {ranked[0].citation})"
            ),
        )


def same_value(value: Any) -> Any:
    """What two values must share to be the same value, written differently.

    Text compares without case, spacing, hyphens, underscores or a closing full stop —
    ``CC-BY 4.0.`` is ``CC BY 4.0``, and ``16L: 8D`` is ``16L:8D``, since a space beside
    punctuation separates nothing — and nothing more, so ``1.5`` and ``15`` stay two
    values. A list compares as the set of its items, a dict item by item.
    """
    if isinstance(value, str):
        text = re.sub(r"[\s_\-–—]+", " ", value.casefold())
        text = re.sub(r" ?([^\w ]) ?", r"\1", text).strip()
        return text.rstrip(".").strip()
    if isinstance(value, (list, tuple, set, frozenset)):
        return frozenset(_hashable(same_value(item)) for item in value)
    if isinstance(value, dict):
        return frozenset((key, _hashable(same_value(item))) for key, item in value.items())
    return _hashable(value)


def _data_and_documents(candidates: Sequence[Candidate]) -> bool:
    """Do these values come from both the data and the documents?

    A tool's result or a column's value is ``computed``; a value read in a document is
    ``quoted`` or ``interpreted``.
    """
    return len({candidate.support == COMPUTED for candidate in candidates}) == 2


def _agreeing_sources(candidates: Sequence[Candidate]) -> int:
    """How many sources there are when every one gives the same several values; else 0."""
    held: Dict[str, Set[Any]] = {}
    for candidate in candidates:
        held.setdefault(candidate.citation, set()).add(same_value(candidate.value))
    given = list(held.values())
    agree = len(given) > 1 and len(given[0]) > 1 and all(g == given[0] for g in given)
    return len(given) if agree else 0


def best_per_value(candidates: Sequence[Candidate]) -> List[Candidate]:
    """One candidate per distinct value, in the order the values first appear: the
    best-backed of the ones giving it."""
    best: Dict[Any, Candidate] = {}
    for candidate in candidates:
        key = same_value(candidate.value)
        held = best.get(key)
        if held is None or rank_of(candidate.assurance) > rank_of(held.assurance):
            best[key] = candidate
    return list(best.values())


# ---------------------------------------------------------------------------
# A model, for what code could not settle
# ---------------------------------------------------------------------------

#: The decisions an arbiter's model may return, each with what it makes of the field.
DECISIONS = ("choose", "same", "several", "undecided")

#: How much of a source's context a prompt shows: enough for a sentence or a column's
#: meaning, without one long passage crowding out the rest of the call.
_CONTEXT_CHARS = 600

#: How many of one source's values a prompt lists: enough to show what they are, without
#: a column of measurements crowding out the rest of the call.
_VALUES_PER_SOURCE = 8

PROMPT = (
    "You settle metadata fields whose sources disagree. For each field you are shown "
    "what it asks for and each of its sources — a column or a tool computed from the "
    "data, or sentences in the documentation — with the values it gave.\n\n"
    "Answer each field with one decision:\n"
    '- "choose": one value answers the field, and the others are wrong or answer a '
    "different question. Give its id.\n"
    '- "same": the values name one thing in different words — another spelling, an '
    "abbreviation, a synonym, a full name and a short one. Give the id of the one "
    "written best: the most formal and complete, a full name over a short one.\n"
    '- "several": the values are different things, all true at once — the data holds '
    "more than one, such as two settings a study compared — so the field has no single "
    "value.\n"
    '- "undecided": what is shown does not tell which is right.\n\n'
    'Values that refer to one thing are "same", never "several", however differently '
    "they are written.\n\n"
    "When the data and the documentation disagree, one of them may answer a different "
    "question: a column of an outcome measured where the field asks for the setting it "
    "was measured in, or a sentence about another quantity. Choose the value that answers the field as "
    "it is described.\n\n"
    "Values listed together under one source are all held by it — the settings a "
    "study compared, the tables of one study — so none of them is a rival to the others: never choose "
    "one of them. If they are the field's values, answer \"several\".\n\n"
    "Judge only from what is shown, not from anything you know about the dataset. A "
    'wrong choice is far worse than "undecided".\n\n'
    'Return ONE JSON object mapping each field name to {{"decision": '
    '"choose"|"same"|"several"|"undecided", "id": "<the value\'s id, for choose or '
    'same>", "because": <why>, "confidence": "high"|"medium"|"low"}}. No prose outside '
    "the JSON, no code fence.\n\n"
    + FIELD_GUIDANCE
    + "FIELDS:\n{fields}\n"
)


class LLMArbiter(Arbiter):
    """Settle in code, then ask a model about what is left — all in one call.

    :class:`ByAssurance` (or ``fallback``) settles every field first, so a value two
    sources agree on, or one source backs better, never reaches the model. What it
    asks about, in one prompt split only past ``extract_arbiter_call_max_chars``, with
    each distinct value and the sentences, column or tool it came from:

    - every field in ``conflict`` — which value answers it, that they are the same, or
      that the field holds several. That includes the data and the documents
      disagreeing, however many values the data holds: a few of a column's values are
      listed, with how many more and their range;
    - a field that ``varies`` because one source holds a few values (at most
      ``extract_arbiter_variants_max``) — whether they are one value written
      differently, and only that. They are values the data holds, not rival answers,
      so a choice between them is not acted on.

    ``invoke`` is the only dependency: a callable ``prompt -> model text``. The answer is
    refereed: a decision must be one of :data:`DECISIONS`, a chosen id one the field was
    shown, and a ``low``-confidence choice is not acted on. Whatever is not acted on —
    including a reply that is not JSON — leaves the field in ``conflict``, and its reason
    says why. A call that raises stops the run.
    """

    def __init__(self, invoke: Callable[[str], str], *, fallback: Optional[Arbiter] = None):
        self._invoke = invoke
        self._fallback = fallback or ByAssurance()

    def settle(self, *, spec: FieldSpec, candidates: Sequence[Candidate]) -> Settlement:
        return self.settle_all(disputes=[(spec, candidates)])[0]

    def settle_all(self, *, disputes: Sequence[Dispute]) -> List[Settlement]:
        settled = self._fallback.settle_all(disputes=disputes)
        open_ = [
            i for i, settlement in enumerate(settled)
            if settlement.status == "conflict" or _one_spelling_to_check(settlement)
        ]
        if not open_:
            return settled
        asked = [
            _asked(disputes[i][0], disputes[i][1], varies=settled[i].status == "varies")
            for i in open_
        ]
        answers: Dict[str, Any] = {}
        budget = thresholds.current().extract_arbiter_call_max_chars
        for group in _packed(asked, budget):
            answers.update(self._ask(group))
        for i, item in zip(open_, asked):
            settled[i] = _ruling(answers.get(item.spec.path), item, settled[i])
        return settled

    def _ask(self, group: List["_Asked"]) -> Dict[str, Any]:
        """One call for these fields: each field's answer, or why there is none."""
        prompt = PROMPT.format(fields="".join(_lines(item) for item in group))
        cancel.check()
        data = json_object(self._invoke(prompt))
        if data is None:
            return {item.spec.path: _NoAnswer("the arbiter's reply was not JSON") for item in group}
        return {item.spec.path: data.get(item.spec.path) for item in group}


def _one_spelling_to_check(settlement: Settlement) -> bool:
    """Does this field vary because one source holds a few values — few enough that they
    may be one value written differently?"""
    if settlement.status != "varies":
        return False
    sources = {candidate.citation for candidate in settlement.considered}
    values = best_per_value(settlement.considered)
    return len(sources) == 1 and 1 < len(values) <= thresholds.current().extract_arbiter_variants_max


@dataclass(frozen=True)
class _Source:
    """One source of a field's values, as the arbiter is shown it."""

    citation: str
    support: str
    context: str
    shown: Tuple[int, ...]                       # the values listed, as indexes
    unlisted: int = 0                            # how many more it gives
    bounds: Optional[Tuple[Any, Any]] = None     # the least and greatest, if numbers


@dataclass(frozen=True)
class _Asked:
    """One field put to the arbiter: its distinct values, each source with the values it
    gave, and whether they vary — the data holding several — rather than conflict."""

    spec: FieldSpec
    values: List[Candidate]
    sources: List[_Source]
    varies: bool = False

    @property
    def shown(self) -> Dict[str, Candidate]:
        """Every value the prompt lists, by the id the model answers with."""
        listed = sorted({index for source in self.sources for index in source.shown})
        return {_label(index): self.values[index] for index in listed}


def _asked(spec: FieldSpec, candidates: Sequence[Candidate], varies: bool) -> _Asked:
    """A field's dispute as the arbiter is asked it: each distinct value once, listed
    under every source that gave it.

    A source giving more than :data:`_VALUES_PER_SOURCE` values — a column of
    measurements beside a sentence — lists its first ones and says how many more, with
    their range when they are numbers. A value another source gives too is always
    listed, since that agreement is what the arbiter weighs.
    """
    values = best_per_value(candidates)
    position = {same_value(candidate.value): index for index, candidate in enumerate(values)}
    given: Dict[str, List[int]] = {}
    first: Dict[str, Candidate] = {}
    for candidate in candidates:
        first.setdefault(candidate.citation, candidate)
        indexes = given.setdefault(candidate.citation, [])
        index = position[same_value(candidate.value)]
        if index not in indexes:
            indexes.append(index)
    sources_of = Counter(index for indexes in given.values() for index in indexes)
    sources = []
    for citation, indexes in given.items():
        shown = tuple(
            index for n, index in enumerate(indexes)
            if n < _VALUES_PER_SOURCE or sources_of[index] > 1
        )
        unlisted = len(indexes) - len(shown)
        sources.append(_Source(
            citation=citation, support=first[citation].support,
            context=first[citation].context, shown=shown, unlisted=unlisted,
            bounds=_bounds([values[index].value for index in indexes]) if unlisted else None,
        ))
    return _Asked(spec, values, sources, varies)


def _held_with_others(item: _Asked) -> Set[str]:
    """The ids of the values a source gives along with others, which a choice may not
    single out: a column's treatment levels are not rival answers."""
    return {
        _label(index)
        for source in item.sources
        if len(source.shown) + source.unlisted > 1
        for index in source.shown
    }


def _bounds(values: Sequence[Any]) -> Optional[Tuple[Any, Any]]:
    """The least and the greatest of ``values``, when every one is a number."""
    if not values or not all(
        isinstance(value, (int, float)) and not isinstance(value, bool) for value in values
    ):
        return None
    return min(values), max(values)


@dataclass(frozen=True)
class _NoAnswer:
    """Why a field got no answer from the model at all."""

    why: str


def _label(index: int) -> str:
    """How a value is referred to in the prompt and in the answer."""
    return f"v{index + 1}"


def _id_named(named: Any, shown: Dict[str, Candidate]) -> str:
    """The id of the value the arbiter named: the id it gave; or, where it wrote the
    value itself rather than its id, the id of the one value shown written so
    (:func:`same_value`). Anything else is returned as given, an id of nothing shown."""
    label = str(named or "").strip()
    if label in shown:
        return label
    written = same_value(label.strip("'\""))
    alike = [key for key, candidate in shown.items()
             if same_value(as_text(candidate.value)) == written]
    return alike[0] if len(alike) == 1 else label


def _lines(item: _Asked) -> str:
    """One field as the arbiter sees it: what it asks, and each source with its values."""
    spec = item.spec
    lines = [field_line(spec)]
    if item.varies:
        lines.append(
            "    (one source holds all these values, so they are not rivals: answer "
            '"same" if they name one thing in different words, else "several"; never '
            '"choose")'
        )
    for source in item.sources:
        context = " ".join((source.context or "").split())
        if len(context) > _CONTEXT_CHARS:
            context = context[:_CONTEXT_CHARS - 1] + "…"
        lines.append(f"    from {source.citation} ({source.support})"
                     + (f": {context}" if context else ""))
        listed = ", ".join(
            f"[{_label(index)}] {as_text(item.values[index].value)!r}" for index in source.shown
        )
        if source.unlisted:
            listed += f", … and {source.unlisted} more"
            if source.bounds:
                least, greatest = source.bounds
                listed += f", from {as_text(least)} to {as_text(greatest)}"
        lines.append(f"        {listed}")
    return "\n".join(lines) + "\n"


def _packed(asked: List[_Asked], budget: int) -> List[List[_Asked]]:
    """Group fields into calls of at most ``budget`` characters; a field longer than the
    budget on its own still gets a call of its own."""
    groups: List[List[_Asked]] = []
    current: List[_Asked] = []
    size = 0
    for item in asked:
        cost = len(_lines(item))
        if current and size + cost > budget:
            groups.append(current)
            current, size = [], 0
        current.append(item)
        size += cost
    if current:
        groups.append(current)
    return groups


def _ruling(answer: Any, item: _Asked, settled: Settlement) -> Settlement:
    """What the model's answer makes of one field, refereed against what it was shown.

    A field left as it was keeps its status — ``conflict``, or ``varies`` — with the
    arbiter's reason added.
    """
    shown = item.shown
    count = len(item.values)

    def unsettled(why: str) -> Settlement:
        return Settlement(status=settled.status, considered=settled.considered,
                          reason="; ".join(filter(None, [settled.reason, why])))

    if isinstance(answer, _NoAnswer):
        return unsettled(answer.why)
    if not isinstance(answer, dict):
        return unsettled("the arbiter did not answer for this field")
    decision = str(answer.get("decision") or "").strip().lower()
    because = str(answer.get("because") or "").strip()
    confidence = confidence_of(answer.get("confidence"))
    if decision not in DECISIONS or decision == "undecided":
        return unsettled(f"the arbiter could not decide: {because}" if because
                         else "the arbiter could not decide")
    if confidence == "low":
        return unsettled(f"the arbiter leaned to {decision!r} but was not sure: {because}")
    label = _id_named(answer.get("id"), shown)
    chosen = shown.get(label)
    if decision == "choose" and label in _held_with_others(item):
        return unsettled(f"the arbiter chose {as_text(chosen.value)!r}, but it is one of "
                         "several values a source holds, not a rival to the others")
    if decision == "several":
        if item.varies:
            return unsettled(f"the arbiter judged them several values: {because}")
        return Settlement(
            status="varies", considered=settled.considered, by="arbiter", verdict=decision,
            reason=f"the arbiter judged the {count} values all true at once: {because}",
        )
    if chosen is None:
        return unsettled(f"the arbiter named {answer.get('id')!r}, which it was not shown")
    reason = (
        f"the arbiter chose it over {count - 1} other value(s): {because}"
        if decision == "choose"
        else f"the arbiter judged the {count} values the same: {because}"
    )
    return Settlement(status="filled", chosen=chosen, considered=settled.considered,
                      reason=reason, by="arbiter", verdict=decision)

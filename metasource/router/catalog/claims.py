"""Comparing claims, and settling a contested column: which differently worded
candidates state the same meaning, and which of a column's claims says what it holds.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


from metasource import thresholds
from metasource.router.judge import confidence_of
from metasource.router.catalog.columns import ResolvedColumn, _read_key
from metasource.router.catalog.evidence import (
    _Candidate,
    _ColumnEvidence,
    _TableEvidence,
    _norm,
)
from metasource.router.catalog.prose import _extract_json_object


@dataclass(frozen=True)
class Claim:
    """What one or more candidates say a column means, as a comparer sees it.

    ``quote`` is the sentence or row the claim was taken from, when there is one, so a
    comparer can judge the claim in context rather than on a short noun phrase.
    """

    description: Optional[str]
    units: Optional[str]
    quote: Optional[str] = None


class ClaimComparer:
    """The seam: group a column's claims into those that state the same meaning.

    Agreement and disagreement in :func:`_decide` follow these groups: a candidate in
    the chosen claim's group corroborates it, and one in another group contests it.
    This base class groups on exact wording (case and surrounding space aside), which
    reads "fish mass" and "the mass of the fish" as a disagreement; an LLM comparer
    (:class:`LLMClaimComparer`) overrides :meth:`group_many` to judge meaning.
    """

    def group(self, *, column: str, claims: Sequence[Claim]) -> List[int]:
        """One group label per claim, aligned with ``claims``; equal labels agree."""
        labels: Dict[Tuple[str, str], int] = {}
        return [labels.setdefault((_norm(c.description), _norm(c.units)), len(labels)) for c in claims]

    def group_many(self, *, requests: Sequence[Tuple[str, Sequence[Claim]]]) -> List[List[int]]:
        """Group every ``(column, claims)`` request; one label list per request.

        Default: loop :meth:`group`. A batched backend answers all of them at once.
        """
        return [self.group(column=column, claims=claims) for column, claims in requests]


# The contract handed to the model: same meaning only, no partial credit, and an
# explicit partition we can check.
CLAIM_COMPARER_PROMPT = (
    "You compare what different sources say a dataset column means. Each COLUMN below "
    "has numbered CLAIMS: a description, units, and the text the claim was taken from.\n"
    "Group the claims that state the same meaning: the same quantity or attribute, in "
    "the same or equivalent units (EUR and euros are equivalent; euros and cents are "
    "not). A claim that is merely related, broader, or narrower is a different meaning "
    "— 'date' is not 'date of delivery', 'parcel weight' is not 'parcel length'. When "
    "unsure, "
    "keep claims apart.\n"
    'Return ONE JSON object mapping each column id to a list of groups, each group a '
    'list of claim numbers, every claim in exactly one group, e.g. {{"c1": [[1, 3], [2]]}}. '
    "No prose, no code fence.\n\n"
    "COLUMNS:\n{columns}\n"
)


def _labels_from_partition(groups: Any, count: int) -> Optional[List[int]]:
    """Turn a model's groups of 1-based claim numbers into labels, or ``None`` if the
    groups are not a partition of exactly ``1..count``."""
    if not isinstance(groups, list):
        return None
    labels: List[Optional[int]] = [None] * count
    for label, members in enumerate(groups):
        if not isinstance(members, list):
            return None
        for number in members:
            if isinstance(number, bool) or not isinstance(number, int):
                return None
            if not 1 <= number <= count or labels[number - 1] is not None:
                return None
            labels[number - 1] = label
    if any(label is None for label in labels):
        return None
    return [label for label in labels if label is not None]


class LLMClaimComparer(ClaimComparer):
    """LLM-backed comparer — judges whether differently worded claims mean the same.

    Every column with differing claims in a bundle is compared in **one** call. The
    model only groups claims; grounding and the value profile still decide which claim
    is chosen and how far it is trusted. A garbled reply, or an answer for a column that
    is not a partition of its claims, falls back to exact wording for that column — in
    doubt, differing claims stay a disagreement and never become corroboration. A call
    that raises stops the run.

    ``invoke`` is a callable ``prompt -> model text``; adapt a chat model with
    :meth:`from_chat_model`.
    """

    def __init__(self, invoke: Callable[[str], str]) -> None:
        self._invoke = invoke

    @classmethod
    def from_chat_model(cls, model: Any) -> "LLMClaimComparer":
        """Adapt a chat model exposing ``.invoke(prompt) -> message.content``."""
        return cls(lambda prompt: model.invoke(prompt).content)

    def group_many(self, *, requests: Sequence[Tuple[str, Sequence[Claim]]]) -> List[List[int]]:
        if not requests:
            return []
        payload = {
            f"c{i}": {
                "column": column,
                "claims": {
                    str(j): {"description": c.description, "units": c.units, "text": c.quote}
                    for j, c in enumerate(claims, 1)
                },
            }
            for i, (column, claims) in enumerate(requests, 1)
        }
        prompt = CLAIM_COMPARER_PROMPT.format(
            columns=json.dumps(payload, indent=1, ensure_ascii=False)
        )
        data = _extract_json_object(self._invoke(prompt)) or {}
        out: List[List[int]] = []
        for i, (column, claims) in enumerate(requests, 1):
            labels = _labels_from_partition(data.get(f"c{i}"), len(claims))
            out.append(labels if labels is not None else self.group(column=column, claims=claims))
        return out


def _claims_of(candidates: Sequence[_Candidate]) -> Tuple[List[Claim], List[int]]:
    """The distinct claims among ``candidates`` by exact wording, and per candidate the
    index of its claim. A claim carries the first quote any of its candidates has."""
    claims: List[Claim] = []
    index: List[int] = []
    position: Dict[Tuple[str, str], int] = {}
    for c in candidates:
        key = (_norm(c.description), _norm(c.units))
        if key not in position:
            position[key] = len(claims)
            claims.append(Claim(c.description, c.units, c.quote))
        elif claims[position[key]].quote is None and c.quote:
            claims[position[key]] = Claim(c.description, c.units, c.quote)
        index.append(position[key])
    return claims, index


def _compare_claims(tables: List[_TableEvidence], comparer: ClaimComparer) -> None:
    """Group every column's claims by meaning, in one pass over the bundle, in place.

    Only a column whose candidates differ in wording needs comparing; the rest keep
    their exact grouping and cost nothing. A column name that recurs across tables with
    the same claims is compared once.
    """
    pending: Dict[Tuple[str, Tuple[Claim, ...]], List[Tuple[_ColumnEvidence, List[int]]]] = {}
    for t in tables:
        for col in t.columns:
            claims, index = _claims_of(col.candidates)
            col.groups = index
            if len(claims) > 1:
                pending.setdefault((_read_key(col.name), tuple(claims)), []).append((col, index))
    if not pending:
        return
    keys = list(pending)
    answers = comparer.group_many(
        requests=[(pending[key][0][0].name, list(key[1])) for key in keys]
    )
    for key, labels in zip(keys, answers):
        if len(labels) != len(key[1]):
            continue                       # a malformed answer keeps exact wording
        for col, index in pending[key]:
            col.groups = [labels[i] for i in index]


# ---------------------------------------------------------------------------
# Settling a contested column: which of its claims says what it holds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Ruling:
    """What an arbiter made of a contested column: the number of the claim it takes, or
    ``None``, and why."""

    claim: Optional[int]
    reason: str = ""


class ClaimArbiter:
    """The seam: settle each contested column to one of its claims, or decline to.

    A column reaches it only when the evidence could not settle it: its claims differ,
    equally backed — the same tier, none refuted by its values, every quote found or
    none. Code has nothing left to choose with, and a tie-break invented from source
    order would dress a coin flip as a decision, so this default declines them all and
    each stays contested, every claim kept. :class:`LLMClaimArbiter` asks a model, about
    all of them in one call. A reviewer is the other arbiter: the contested columns are
    the queue a review works through.
    """

    def settle_many(self, *, columns: Sequence[ResolvedColumn]) -> List[Ruling]:
        """One ruling per contested column, aligned with ``columns``."""
        return [Ruling(None) for _ in columns]


#: The decisions the arbiter's model may return.
ARBITER_DECISIONS = ("choose", "same", "undecided")


#: How much of a quote a prompt shows: enough for the sentence, without one long
#: passage crowding out the other columns of the call.
_ARBITER_QUOTE_CHARS = 400


#: How many of the sources stating one claim a prompt quotes.
_ARBITER_SOURCES_PER_CLAIM = 2


CLAIM_ARBITER_PROMPT = (
    "You settle what a dataset column holds when the sources describing it disagree. "
    "Each COLUMN below has its name, its table, what its values look like, and the "
    "CLAIMS its sources make about it, numbered, each with the text it was taken "
    "from.\n\n"
    "Answer each column with one decision:\n"
    '- "choose": one claim says what the column holds, and the others are wrong or '
    "describe something else — a related quantity, a result computed from it, a "
    "quantity of another table. Give its number.\n"
    '- "same": the claims describe one quantity in different words. Give the number of '
    "the one that says it best: the most specific and complete.\n"
    '- "undecided": what is shown does not tell which is right.\n\n'
    "Check each claim against the column's name, units and values: values of 0.0001 to "
    "0.0003 are not a parcel's weight in kilograms. A sentence that defines a "
    "measurement, as a "
    "methods section does, says more about a column than one reporting a result.\n\n"
    "Judge only from what is shown, not from anything you know about the dataset. A "
    'wrong choice is far worse than "undecided".\n\n'
    'Return ONE JSON object mapping each column id to {{"decision": '
    '"choose"|"same"|"undecided", "claim": <the claim\'s number, for choose or same>, '
    '"because": <why>, "confidence": "high"|"medium"|"low"}}. No prose outside the '
    "JSON, no code fence.\n\n"
    "COLUMNS:\n{columns}\n"
)


class LLMClaimArbiter(ClaimArbiter):
    """Ask a model which claim each contested column holds — all of them in one call.

    Each column is shown with its name, table, dtype and values, and each of its claims
    once, with the sources stating it and their quotes; the call is split only past
    ``catalog_arbiter_call_max_chars``. The answer is refereed: a decision must be one of
    :data:`ARBITER_DECISIONS`, a claim one the column was shown, and a ``low``-confidence
    answer is not acted on. Whatever is not acted on — a reply that is not JSON
    included — leaves the column contested, saying why. A call that raises stops the
    run. ``invoke`` is the only dependency: a callable ``prompt -> model text``.
    """

    def __init__(self, invoke: Callable[[str], str]) -> None:
        self._invoke = invoke

    @classmethod
    def from_chat_model(cls, model: Any) -> "LLMClaimArbiter":
        """Adapt a chat model exposing ``.invoke(prompt) -> message.content``."""
        return cls(lambda prompt: model.invoke(prompt).content)

    def settle_many(self, *, columns: Sequence[ResolvedColumn]) -> List[Ruling]:
        asked = [(f"c{index + 1}", column) for index, column in enumerate(columns)]
        answers: Dict[str, Any] = {}
        budget = thresholds.current().catalog_arbiter_call_max_chars
        for group in _packed_columns(asked, budget):
            prompt = CLAIM_ARBITER_PROMPT.format(
                columns="".join(_arbiter_lines(ref, column) for ref, column in group)
            )
            data = _extract_json_object(self._invoke(prompt))
            for ref, _ in group:
                answers[ref] = data.get(ref) if data is not None else _NOT_JSON
        return [_ruling(answers.get(ref), column) for ref, column in asked]


#: Stands for the answer of a call whose reply was not JSON.
_NOT_JSON = object()


def _arbiter_lines(ref: str, column: ResolvedColumn) -> str:
    """One contested column as the arbiter sees it: what its values are, then each claim
    once, with the sources stating it."""
    values = []
    if column.value_range:
        low, high = column.value_range
        values.append(f"values {low:g} to {high:g}" + (", whole numbers" if column.value_integral else ""))
    if column.distinct_values:
        values.append("its only values: " + ", ".join(repr(v) for v in column.distinct_values))
    lines = [f"{ref}: column {column.name!r} of table {column.resource!r}, {column.dtype}"
             + (f"; {'; '.join(values)}" if values else "")]
    by_claim: Dict[Any, List[Dict[str, Any]]] = {}
    for claim in column.contending:
        by_claim.setdefault(claim.get("claim"), []).append(claim)
    for number, sources in by_claim.items():
        first = sources[0]
        units = f" [{first['units']}]" if first.get("units") else ""
        note = f" (units {first['units_note']})" if first.get("units_note") else ""
        lines.append(f"  claim {number}: {first.get('description') or '(no description)'}{units}{note}")
        for source in sources[:_ARBITER_SOURCES_PER_CLAIM]:
            quote = " ".join((source.get("quote") or "").split())
            if len(quote) > _ARBITER_QUOTE_CHARS:
                quote = quote[:_ARBITER_QUOTE_CHARS - 1] + "…"
            lines.append(f"    from {source.get('evidence')} ({source.get('method')})"
                         + (f": {quote!r}" if quote else ""))
        if len(sources) > _ARBITER_SOURCES_PER_CLAIM:
            lines.append(f"    and {len(sources) - _ARBITER_SOURCES_PER_CLAIM} more sources")
    return "\n".join(lines) + "\n"


def _packed_columns(
    asked: List[Tuple[str, ResolvedColumn]], budget: int
) -> List[List[Tuple[str, ResolvedColumn]]]:
    """Group columns into calls of at most ``budget`` characters; a column longer than
    the budget on its own still gets a call of its own."""
    groups: List[List[Tuple[str, ResolvedColumn]]] = []
    size = 0
    for item in asked:
        cost = len(_arbiter_lines(*item))
        if groups and groups[-1] and size + cost <= budget:
            groups[-1].append(item)
            size += cost
        else:
            groups.append([item])
            size = cost
    return groups


def _ruling(answer: Any, column: ResolvedColumn) -> Ruling:
    """What the model's answer makes of one column, refereed against what it was shown."""
    if answer is _NOT_JSON:
        return Ruling(None, "the arbiter's reply was not JSON")
    if not isinstance(answer, dict):
        return Ruling(None, "the arbiter did not answer for this column")
    decision = str(answer.get("decision") or "").strip().lower()
    because = str(answer.get("because") or "").strip()
    if decision not in ARBITER_DECISIONS or decision == "undecided":
        return Ruling(None, "the arbiter could not decide" + (f": {because}" if because else ""))
    shown = {claim.get("claim") for claim in column.contending}
    try:
        number = int(answer.get("claim"))
    except (TypeError, ValueError):
        number = None
    if number not in shown:
        return Ruling(None, f"the arbiter named claim {answer.get('claim')!r}, which it was not shown")
    if confidence_of(answer.get("confidence")) == "low":
        return Ruling(None, f"the arbiter leaned to claim {number} but was not sure: {because}")
    if decision == "same":
        return Ruling(number, f"the arbiter judged the claims the same, best said by claim {number}: {because}")
    return Ruling(number, f"the arbiter chose claim {number}: {because}")

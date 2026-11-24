"""Deciding: the one meaning a column takes from its candidates, by assurance
tier, with the value profile as referee.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


from metasource.router.judge import rank_of
from metasource.router.catalog.columns import CONTESTED, ResolvedColumn
from metasource.router.catalog.evidence import _Candidate, _ColumnEvidence, _TIER_RANK
from metasource.router.catalog.value_profile import _cross_check
from metasource.router.catalog.claims import Ruling, _claims_of


def _value_range(profile: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """The numeric span the profile measured, when there is one.

    Kept on the resolved column because a *reader* judging whether a column answers
    a field needs the numbers, not just the name: "Fulton's condition factor" and
    "temperature" are indistinguishable by name and obvious once you see 0.89-1.22.
    """
    lo, hi = profile.get("min"), profile.get("max")
    return (lo, hi) if profile.get("numeric") and lo is not None and hi is not None else None


def _value_integral(profile: Dict[str, Any]) -> Optional[bool]:
    """Whether a numeric column's values are whole numbers, when it has any."""
    return profile.get("integral") if profile.get("numeric") else None


def _distinct_fields(profile: Dict[str, Any]) -> Dict[str, Any]:
    """The profile's distinct count and values, as :class:`ResolvedColumn` fields."""
    return {
        "distinct_count": profile.get("distinct_count"),
        "distinct_values": profile.get("distinct_values"),
    }


def _same_text(a: Optional[str], b: Optional[str]) -> bool:
    """Whether two quotes are the same text, spacing and case aside."""
    return bool(a and b) and " ".join(a.split()).lower() == " ".join(b.split()).lower()


def _decide(
    resource: str, column: _ColumnEvidence, ruling: Optional[Ruling] = None
) -> ResolvedColumn:
    """Choose among candidates: top tier wins, the value profile referees conflicts, a
    found quote beats an unconfirmed one, and a tie none of them settles is left
    contested — unless ``ruling``, an arbiter's, takes one of the claims in it."""
    name, dtype, profile, candidates = column.name, column.dtype, column.profile, column.candidates
    label = profile.get("label")
    if not candidates:
        # Abstain — nothing describes this column and its values cannot name it.
        # "Unresolved" is a first-class outcome; a fabricated label is worse.
        return ResolvedColumn(
            resource=resource, name=name, dtype=dtype, value_label=label,
            value_range=_value_range(profile), value_integral=_value_integral(profile),
            **_distinct_fields(profile),
        )

    top_rank = max(_TIER_RANK[c.method] for c in candidates)
    top = [c for c in candidates if _TIER_RANK[c.method] == top_rank]
    groups = column.groups if column.groups is not None else _claims_of(candidates)[1]
    group_of = {id(c): g for c, g in zip(candidates, groups)}
    claim_of = _claim_numbers(candidates, group_of)

    def refuted(c: _Candidate) -> List[str]:
        return _cross_check(c.description, c.units, profile)

    def unconfirmed(c: _Candidate) -> bool:
        """A read whose supporting quote could not be found in its source."""
        return c.unconfirmed is not None

    # The value profile is the referee: prefer candidates the values don't refute.
    # Among those, a read whose quote was found beats one whose quote was not. Claims
    # still differing after that are equally backed, and the column is contested:
    # choosing by source order, or by how many sources say it, would dress a coin flip
    # as a decision.
    consistent = [c for c in top if not refuted(c)]
    pool = consistent or top
    backed = [c for c in pool if not unconfirmed(c)] or pool
    arbitrated = None
    if len({group_of[id(c)] for c in backed}) > 1:
        if ruling is None or ruling.claim not in {claim_of[id(c)] for c in backed}:
            return _contested(resource, column, top, pool, backed, claim_of, refuted, ruling)
        backed = [c for c in backed if claim_of[id(c)] == ruling.claim]
        arbitrated = ruling.reason
    # The candidates left state one meaning: its best-graded wording is taken.
    chosen = max(backed, key=lambda c: rank_of(c.confidence))

    # Corroboration is the positive counterpart of a conflict: any source, any tier,
    # that makes the same claim as the chosen one — the same group, as the claim
    # comparer judged meaning. Its citations are recorded so provenance can show who
    # confirmed the resolution. Two kinds of agreement support nothing and do not
    # count: a read with unconfirmed evidence, and a read quoting the very same
    # sentence as the chosen read (a README copied into a longer document states a
    # meaning once, not twice). Codebook entries are exempt from the second: a row or
    # glossary entry is the claim itself, so two sources agreeing quote the same text.
    def agrees(c: _Candidate) -> bool:
        return group_of[id(c)] == group_of[id(chosen)]

    def copied(c: _Candidate) -> bool:
        return c.method == chosen.method == "prose_read" and _same_text(c.quote, chosen.quote)

    corroborators = [
        c for c in candidates
        if c is not chosen and agrees(c) and not unconfirmed(c) and not copied(c)
    ]
    corroborated_by = [c.evidence for c in corroborators]

    # Conflicts are disagreements: with the column's values, or between sources. A quote
    # not found disagrees with nothing; it is the claim's own note (link_unconfirmed).
    conflicts: List[str] = list(refuted(chosen))   # the chosen claim's own value conflicts
    for c in top:                                  # a same-tier claim the values rejected
        if c is not chosen:
            conflicts += [f"{c.summary()}: {msg}" for msg in refuted(c)]

    differing = len({group_of[id(c)] for c in pool}) > 1   # an unconfirmed read differs
    if differing:
        conflicts.append(_disagreement(pool))

    if refuted(chosen):
        confidence = "low"                 # the chosen claim is contradicted by the data
    elif unconfirmed(chosen):
        confidence = "low"                 # its evidence was not found; other reads cannot vouch for it
    elif any(c is not chosen and refuted(c) for c in top):
        confidence = "medium"              # the values adjudicated a same-tier conflict
    elif differing:
        confidence = "medium"              # a found quote, or an arbiter, outweighed the rest
    elif corroborators:
        confidence = "high"                # another source makes the same claim — corroborated
    else:
        confidence = chosen.confidence     # a single source, at its tier's base

    def not_counted(c: _Candidate) -> Optional[str]:
        """Why a claim stating the chosen meaning does not corroborate it, if it does not."""
        if unconfirmed(c):
            return "quote not found"
        if copied(c):
            return "same text quoted"
        return None

    # Each claim not taken says whether it states the chosen meaning, and — when it does
    # but is no corroborator — why, so a reader can tell agreement that does not count
    # from disagreement.
    alternatives = []
    for c in candidates:
        if c is chosen:
            continue
        agreement: Dict[str, Any] = {"agrees": agrees(c)}
        if agrees(c) and (reason := not_counted(c)):
            agreement["not_counted"] = reason
        alternatives.append({**c.to_dict(), "claim": claim_of[id(c)], **agreement})
    return ResolvedColumn(
        resource=resource, name=name, dtype=dtype,
        description=chosen.description, units=chosen.units, units_note=chosen.units_note,
        link_method=chosen.method, link_confidence=confidence, arbiter_reason=arbitrated,
        link_evidence=chosen.evidence, link_quote=chosen.quote,
        link_unconfirmed=chosen.unconfirmed, link_inexact_quote=chosen.inexact_quote,
        value_label=label,
        value_range=_value_range(profile), value_integral=_value_integral(profile),
        **_distinct_fields(profile),
        conflicts=conflicts, corroborated_by=corroborated_by, alternatives=alternatives,
    )


def _disagreement(pool: Sequence[_Candidate]) -> str:
    """The conflict naming the claims a column's sources make."""
    return "sources disagree: " + "; ".join(sorted(c.summary() for c in pool))


def _claim_numbers(candidates: Sequence[_Candidate], group_of: Dict[int, int]) -> Dict[int, int]:
    """Per candidate, the number of the meaning it states, counted from 1 in the order
    the meanings first appear: candidates with one number agree."""
    numbers: Dict[int, int] = {}
    for c in candidates:
        numbers.setdefault(group_of[id(c)], len(numbers) + 1)
    return {id(c): numbers[group_of[id(c)]] for c in candidates}


def _contested(
    resource: str,
    column: _ColumnEvidence,
    top: Sequence[_Candidate],
    pool: Sequence[_Candidate],
    backed: Sequence[_Candidate],
    claim_of: Dict[int, int],
    refuted: Callable[[_Candidate], List[str]],
    ruling: Optional[Ruling],
) -> ResolvedColumn:
    """A column whose sources disagree, equally backed: no meaning is taken, and every
    claim is kept, numbered by meaning, for an arbiter or a reviewer to settle.

    ``contending`` marks the claims still in contention — not refuted by the values, not
    of a lower tier, not an unconfirmed read beside a confirmed one — which are the only
    ones an arbiter may take.
    """
    profile = column.profile
    conflicts = [f"{c.summary()}: {msg}" for c in top for msg in refuted(c)]
    conflicts.append(_disagreement(pool))
    if ruling is not None and ruling.reason:
        conflicts.append(ruling.reason)
    contending = {id(c) for c in backed}
    return ResolvedColumn(
        resource=resource, name=column.name, dtype=column.dtype,
        link_method=CONTESTED, value_label=profile.get("label"),
        value_range=_value_range(profile), value_integral=_value_integral(profile),
        **_distinct_fields(profile),
        conflicts=conflicts,
        alternatives=[
            {**c.to_dict(), "claim": claim_of[id(c)], "contending": id(c) in contending}
            for c in column.candidates
        ],
    )

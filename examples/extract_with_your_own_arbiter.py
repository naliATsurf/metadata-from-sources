"""Example: extract a record, and settle its disagreements your own way.

Extraction has exactly one decision in it. Everything else is a reading or a rule: run
the tool the router bound, read the column it matched, re-read the sentence it located,
check the value against the field's type. The decision is what to do when two sources
give a field two different values — and that is a seam
(:class:`~metasource.extract.arbiter.Arbiter`), because "the best-backed value wins" is
a policy, not a law.

This routes the test bundle with a judge written in code, extracts it twice, and shows
the difference the arbiter makes::

    python examples/extract_with_your_own_arbiter.py

``ByAssurance`` is what ships: it takes the strongest evidence and, when the strongest
is shared, declines — the field comes back ``conflict`` with every candidate kept.
``AskTheReviewer`` below is the other shape the seam is built for: a person is shown
the candidates with their citations and their choice is recorded as the reason. A
debate between models plugs in at the same place and sees the same thing.

No model, no key, no call.
"""

from __future__ import annotations

from metasource.extract import Arbiter, Settlement
from metasource.pipelines import (
    DEFAULT_BUNDLE,
    DEFAULT_STANDARD,
    Judges,
    extract,
    resolve_directory,
    route,
)
from metasource.router import ColumnMatcher, Verdict

STANDARD = DEFAULT_STANDARD


class OneColumnEach(ColumnMatcher):
    """A judge that is code: it matches two fields to the columns the codebook explains.

    Deliberately small. What matters is that it is a *judge* — extraction refuses a
    routing no judge decided, because without one each field's source is the top
    lexical match and nothing rejected the rest.
    """

    #: field path -> the column name that answers it, in this bundle.
    PICKS = {"sampling_phase": "phase", "taxa_recorded": "taxon"}

    def match(self, *, fields, cards):
        verdicts = {}
        for field in fields:
            column = self.PICKS.get(field.path)
            hit = next(
                (card for card in cards if column and card["ref"].endswith(f"::{column}")),
                None,
            )
            verdicts[field.path] = (
                Verdict(choice=hit["ref"], because=f"the {column} column",
                        confidence="high")
                if hit else Verdict(choice=None, because="no column answers that")
            )
        return verdicts


class AskTheReviewer(Arbiter):
    """The ultimate arbiter: a person, shown the candidates and their citations.

    Here the "person" is a fixed answer so the example runs unattended. In earnest,
    ``choose`` is a prompt, a form, or a queue somebody works through — and whichever it
    is, the choice is recorded as the reason, so the record says a human settled it.
    """

    def __init__(self, choose=None) -> None:
        self.asked = []
        self._choose = choose or (lambda spec, candidates: candidates[0])

    def settle(self, *, spec, candidates) -> Settlement:
        if len(candidates) < 2:
            # Nothing to arbitrate. A seam that answered here would be deciding what
            # the evidence already says.
            return Settlement(
                status="filled" if candidates else "not_stated",
                chosen=candidates[0] if candidates else None,
                considered=tuple(candidates),
            )
        self.asked.append(spec.path)
        print(f"  {spec.path}: {len(candidates)} values to choose between")
        for candidate in candidates:
            print(f"    {candidate.value!r:<30} {candidate.citation} "
                  f"({candidate.support}, {candidate.assurance})")
        chosen = self._choose(spec, list(candidates))
        return Settlement(
            status="filled", chosen=chosen, considered=tuple(candidates),
            reason=f"a reviewer chose {chosen.citation}",
        )


def show(record, title: str) -> None:
    """The record, minus the fields nothing in the bundle states."""
    if title:
        print(f"\n{title}")
    for path, value in record.values.items():
        if value.status != "not_stated":
            print(f"  {path:<20} {value.status:<9} {str(value.value)[:30]:<32} "
                  f"{value.assurance:<7} {value.citation or '—'}")
    print(f"  gaps: {[gap.field for gap in record.gaps] or 'none'}")


def main() -> None:
    resolved = resolve_directory(DEFAULT_BUNDLE)
    field_plan = route(resolved, STANDARD, judges=Judges(columns=OneColumnEach()))
    coverage = field_plan.coverage()
    print(f"{DEFAULT_BUNDLE.name}: {coverage['routed']}/{coverage['total']} fields routed, "
          f"by source type {coverage['by_source_type']}")

    shipped = extract(field_plan, resolved, STANDARD)
    show(shipped, "With the arbiter that ships — the best-backed value wins:")
    print("  `sampling_phase` is routed to a column holding two phases. One source, two "
          "values,\n  and nothing to choose between them: assurance declines, and the "
          "field varies.")

    print("\nWith a reviewer as the arbiter — the same candidates, a different policy:")
    reviewer = AskTheReviewer()
    show(extract(field_plan, resolved, STANDARD, arbiter=reviewer), "")
    print(f"\n  The reviewer was asked about {len(reviewer.asked)} field(s), and what "
          "they chose is the record's reason.\n  A debate between models plugs in at the "
          "same seam and is handed the same candidates.")

    stated_in_prose = next(
        (path for path, r in field_plan.routings.items()
         if r.lead is not None and r.lead.kind == "quoted_span"), None
    )
    print(f"\n  `{stated_in_prose}` routed to a passage, but no judge read it, so no "
          "sentence was quoted:\n  "
          f"{shipped.values[stated_in_prose].reason}")


if __name__ == "__main__":
    main()

"""Whether a field applies to the dataset, by the standard's rules, and what a field that
does not apply comes to.

A field empty because nothing states it, and one empty because it cannot apply, are two
findings: the first is a gap someone could still fill, the second has nothing to find. A
standard says when a field applies (``applies_when``): the respirometry chamber's
fields, when the trait is a metabolic rate. The rule is decided by fields whose values
are listed, so a value either is one of the rule's or is not.

The rules are read once every field is, on the values the record holds:

- **A rule that fails** makes an empty field ``not_applicable``, with the rule and the
  value that failed it as its reason.
- **A value stated anyway is kept.** The rule, or the value deciding it, may be wrong;
  the evidence is not erased. The field says that the standard did not expect it.
- **A rule that cannot be decided** — its deciding field empty, or unsettled — changes
  nothing: whether the field applies is not known, so it is read as any other.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from metasource.extract.arbiter import same_value
from metasource.extract.record import NOT_APPLICABLE, FieldValue
from metasource.extract.rules import as_text
from metasource.standards import FieldSpec
from metasource.standards import rule_text


def apply_rules(specs: Sequence[FieldSpec], values: Dict[str, FieldValue]) -> None:
    """Mark each field of ``values`` a rule of its spec says does not apply: an empty one
    ``not_applicable``, one with a value kept, its reason saying the standard did not
    expect it."""
    for spec in specs:
        failed = failing(spec, values)
        if failed is None:
            continue
        decider, held = failed
        value = values[spec.path]
        if value.status == NOT_APPLICABLE:
            continue                # a source said so already, and its quote stays
        expected = rule_text(spec.applies_when)
        if value.answered or value.considered:
            said = (f"the standard applies it only when {expected}, but {decider} is {held}, "
                    "and a source states it")
            value.reason = f"{value.reason}; {said}" if value.reason else said
            continue
        values[spec.path] = FieldValue(
            spec.path, required=value.required, group=value.group, status=NOT_APPLICABLE,
            reason=f"not applicable: {decider} is {held}; the standard applies it when "
                   f"{expected}",
        )


def failing(spec: FieldSpec, values: Dict[str, FieldValue]) -> Optional[Tuple[str, str]]:
    """The first condition of the field's rule that the record's values fail, as the
    deciding field and the value it holds; ``None`` when every condition holds, or one
    that does not hold cannot be decided — its field empty or unsettled."""
    for decider, wanted in spec.applies_when:
        held = values.get(decider)
        if held is None or not held.answered:
            continue
        items = held.value if isinstance(held.value, list) else [held.value]
        if not any(_same(item, option) for item in items for option in wanted):
            return decider, ", ".join(as_text(item) for item in items)
    return None


#: What a field's rule came to on a record's values: it holds, it fails, or a field
#: deciding it is empty, so it is not decided.
APPLIES, FAILS, UNDECIDED = "applies", "fails", "undecided"


def decision(spec: FieldSpec, values: Dict[str, FieldValue]) -> Optional[Tuple[str, str, str]]:
    """What the field's rule came to on ``values``: ``(APPLIES, "", "")``; ``(FAILS,
    decider, value it holds)``; or ``(UNDECIDED, decider, "")``, the first deciding field
    left empty. ``None`` for a field with no rule."""
    if not spec.applies_when:
        return None
    failed = failing(spec, values)
    if failed is not None:
        return FAILS, failed[0], failed[1]
    for decider, _ in spec.applies_when:
        held = values.get(decider)
        if held is None or not held.answered:
            return UNDECIDED, decider, ""
    return APPLIES, "", ""


def _same(value: Any, option: Any) -> bool:
    if isinstance(option, bool) or isinstance(value, bool):
        return value is option
    return same_value(value) == same_value(option)



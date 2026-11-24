"""What the record says when the evidence is not clean.

Three rules, and none of them ever fills a value the evidence does not give. They are
here, together and small, because they are the whole difference between a record and a
plausible one.

**Arity** (:func:`holds_many`). A column holds values; a field asks for one, or for
many. A single-valued field whose column holds three values is not answered by the
first of them — it *varies*, and the record says so with all three kept. A field that
holds many takes them all. A dictionary is one structured value, not many: a bounding
box is an answer, not four.

**Type** (:func:`to_field_type`). A value must fit the field, and Pydantic is what
decides: ``"21.5"`` becomes ``21.5`` for a float field, and a word that cannot become
a number makes the field *invalid* — null, with the raw value kept — rather than
silently becoming a string. Before Pydantic sees it, a value is *written* the way the
field takes it, which loses nothing: a text field takes a count as ``"36"``, a date as
``"2021-06-03"``, a list as its items and a tool's dict as its keys and values
(:func:`as_text`); a list field takes a lone value as a list of one. Nothing is ever
read *out* of text: a number with its units, or a sentence, stays text.

**Support** (:data:`SUPPORT_GRADE`, :func:`support_of`). How a value follows from its
evidence, which is a different question from whether its source was the right one:

============  ======  ====================================================
computed      high    the value is a tool's result or a column's one value
quoted        high    the value appears as written in its located quotes
interpreted   low     the passage reader converted it — "four weeks" to ``28``
looked_up     high    the value is the part a registry's record gives
classified    medium  a term of the field's vocabulary its quotes mean, not
                      state as written: "eggs per female" → ``fecundity``
assumed       low     the value the standard gives a record found in the
                      data until a source states one: a test condition
============  ======  ====================================================

A classified value is between the two: code checks that it is a term the field takes,
but not that the sentence means it, which the passage reader judged.

A computed value can be recomputed from the data, a quoted one re-read from the file at
its offsets, and a looked-up one asked of the same edition of its registry again: each
is checked against its source as it stands, so each is high. An interpreted value is the reader's conversion, which nothing checks — "four
weeks" may be 28 days or a month — so it is low, however sure the reader was. And a
correct-looking value from a doubtful source stays doubtful: the routing's match and
the support are two hops, and a field is graded by the weaker (:func:`assurance`).
"""

from __future__ import annotations

import datetime
import types
from typing import Any, Optional, Sequence, Tuple, Union, get_args, get_origin

from pydantic import ConfigDict, TypeAdapter, ValidationError

from metasource.extract.values import (
    ASSUMED, CLASSIFIED, COMPUTED, INTERPRETED, LOOKED_UP, QUOTED, QuotedValue, SourceValue,
)
from metasource.router.judge import contains, weaker
from metasource.standards import FieldSpec

#: What each kind of support is worth, on the confidence scale the router grades in.
SUPPORT_GRADE = {
    COMPUTED: "high", QUOTED: "high", INTERPRETED: "low", LOOKED_UP: "high",
    CLASSIFIED: "medium", ASSUMED: "low", "none": "none",
}

#: Container origins that mean "several values of this field", as against a ``dict``,
#: which is one structured value.
_MANY = (list, set, frozenset, tuple)


def _leaf(annotation: Any) -> Any:
    """``X`` for ``Optional[X]``; a wider union is left alone, as the walker leaves it."""
    if get_origin(annotation) in (Union, types.UnionType):
        rest = [a for a in get_args(annotation) if a is not type(None)]
        if len(rest) == 1:
            return rest[0]
    return annotation


def holds_many(spec: FieldSpec) -> bool:
    """Does this field take several values, rather than one?"""
    return get_origin(_leaf(spec.annotation)) in _MANY


def takes_text(spec: FieldSpec) -> bool:
    """Does this field take text — which takes a list as its items, written out?"""
    return _leaf(spec.annotation) is str


def to_field_type(spec: FieldSpec, value: Any) -> Tuple[Any, Optional[str]]:
    """Convert ``value`` to the field's type, or say why it cannot be.

    Returns ``(converted, None)`` or ``(None, reason)``. A spec carrying no annotation
    — one built by hand rather than walked from a schema — converts nothing and
    accepts the value as it is. ``None`` is no value, whatever the field's type: a
    read that came back empty does not fill an optional field with null.
    """
    if value is None:
        return None, "the source gave no value"
    if spec.annotation is None:
        return value, None
    try:
        written = _written_for(_leaf(spec.annotation), value)
        typed = _adapter(spec.annotation).validate_python(written)
    except ValidationError as error:
        first = error.errors()[0]
        return None, f"{value!r} is not {spec.type}: {first.get('msg', 'invalid')}"
    if not spec.values:
        return typed, None
    items = typed if isinstance(typed, list) else [typed]
    terms = [term_of(spec, item) for item in items]
    outside = [item for item, term in zip(items, terms) if term is None]
    if outside:
        return None, (f"{', '.join(repr(item) for item in outside)} is not one of the values "
                      f"the field takes: {', '.join(spec.terms)}")
    return (terms if isinstance(typed, list) else terms[0]), None


def term_of(spec: FieldSpec, value: Any) -> Optional[str]:
    """The term of the field's vocabulary ``value`` is, written as the standard writes it
    — ``Pop measure`` is ``pop_measure`` — or ``None`` when it is none of them."""
    from metasource.extract.arbiter import same_value     # the arbiter imports this module

    spelled = same_value(as_text(value))
    return next((term for term in spec.terms if same_value(term) == spelled), None)


def _adapter(annotation: Any) -> TypeAdapter:
    """Pydantic's converter for a field's type. Numbers become text where text is
    wanted, inside a list or a dict too, since writing ``36`` as ``"36"`` loses nothing."""
    return TypeAdapter(annotation, config=ConfigDict(coerce_numbers_to_str=True))


def _written_for(wanted: Any, value: Any) -> Any:
    """``value`` written the way a field of type ``wanted`` takes it, losing nothing.

    Text for a text field (:func:`as_text`); a list of one for a list field given one
    value, its items written for the item type. Anything else is left for Pydantic.
    """
    if wanted is str:
        return as_text(value)
    if get_origin(wanted) in _MANY:
        items = value if isinstance(value, (list, tuple, set, frozenset)) else [value]
        item_type = (get_args(wanted) or (Any,))[0]
        return [_written_for(item_type, item) for item in items]
    return value


def as_text(value: Any) -> str:
    """A value as text, losing nothing: the form a text field takes it in.

    A whole number read as a float is written without its ``.0``, a date or time in
    ISO 8601 (a time at midnight as its date), a list as its items and a dict as its
    keys and values, so a tool's bounding box reads ``min_lat: 53.2, …``.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime.datetime):
        at_midnight = value.time() == datetime.time() and value.tzinfo is None
        return value.date().isoformat() if at_midnight else value.isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, dict):
        return ", ".join(f"{key}: {as_text(item)}" for key, item in value.items())
    if isinstance(value, (list, tuple, set, frozenset)):
        return ", ".join(as_text(item) for item in value)
    return str(value)


def support_of(value: Any, quotes: Sequence[str], spec: Optional[FieldSpec] = None) -> str:
    """Whether a value read from quotes is in them as written, or was interpreted — or,
    for a field with a vocabulary, classified: a term of it the quotes mean.

    A list is quoted when every item is in one of the quotes, since a list stated across
    two sentences cites both. A whole number read as ``12.0`` is as written in "12 °C".
    """
    items = list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]
    found = bool(items) and all(
        any(contains(quote, written) for quote in quotes for written in _as_written(item))
        for item in items
    )
    if found:
        return QUOTED
    if spec is not None and spec.values and all(term_of(spec, item) for item in items):
        return CLASSIFIED
    return INTERPRETED


def quoted_source(quoted: QuotedValue, spec: FieldSpec) -> SourceValue:
    """A value read in quoted words — a passage's, or a column's description's — as a
    source: cited to its quotes and graded by them; a term of the field's vocabulary
    they mean but do not state is classified."""
    sentences = " ".join(f'"{" ".join(quote.text.split())}"' for quote in quoted.quotes)
    return SourceValue(
        citation="; ".join(quote.cited for quote in quoted.quotes),
        values=(quoted.value,),
        support=support_of(quoted.value, [quote.text for quote in quoted.quotes], spec),
        evidence=tuple(quote.evidence for quote in quoted.quotes if quote.evidence),
        context=f"read in {sentences}"
        + (f" ({quoted.reader}: {quoted.because})" if quoted.because else ""),
        match=quoted.confidence,
        inexact_quotes=tuple((quote.evidence, quote.quoted) for quote in quoted.quotes
                             if not quote.exact and quote.evidence),
    )


def _as_written(item: Any) -> Tuple[str, ...]:
    """The ways a value can appear in a sentence."""
    if isinstance(item, float) and item.is_integer():
        return (str(item), str(int(item)))
    return (str(item),)


def assurance(match: str, support: str) -> str:
    """A value's grade: the weaker of the router's match and this value's support.

    Two hops, as the router itself grades: being sure a sentence answers the field
    says nothing about having read it right, and reading a sentence perfectly says
    nothing about it being the right sentence.
    """
    return weaker(match, SUPPORT_GRADE.get(support, "none"))

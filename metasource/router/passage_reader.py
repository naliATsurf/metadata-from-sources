"""The passage reader, a judge: read a passage for the fields it states, and their values.

Deciding whether a document answers a field is a *reading* problem. The question is
not which of several candidates holds a quantity but whether this text states a
value, what it is, and where — and the sentence that states it is the evidence. So a
passage is read once, for every field it is read for, and each answer gives the value
and quotes every sentence that states it. Locating those quotes
(:func:`~metasource.router.quotes.locate_quote`, in the router) is what turns
"somewhere in this 20 000-character passage" into citations a verifier can check by
reading.

**The answer lists only the fields the passage states.** Most fields are not stated in
a given passage, and a model writes its answer a word at a time: an answer listing every
field, each not stated with a reason why, spent most of the call writing text nothing
used. A field left out is one the passage does not state.

**The value is read here, not later.** This is the one call that sees the passage, so
it is the one that can read "It was kept at 12 °C" with the sentence before it in
view. Extraction takes the value from the routing and checks it against the quotes:
a value not found in them as written is graded *interpreted*, the lowest support.

The referee is stricter than the column matcher's because here there is something
to check against. An answer is grounded only if **every** quote is found in the
passage — otherwise one real sentence would vouch for invented ones — and an answer
that is not grounded is kept but capped at ``low``, the grading catalog resolution applies to a
prose read whose quote does not appear in its source.

**A repeating property's records are read as wholes.** Read one field at a time, a
passage naming three test temperatures and two photoperiods gives three values and two,
and which went together is lost. So a passage that states a field of a property that
repeats (``repeats``) is read once more, for that property alone: each record it
describes as one object, every value in it with its quote (:meth:`PassageReader.
read_records`). Refereed as a value is, a value with no quote dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from metasource import thresholds
from metasource.context.base_context import EvidenceRef
from metasource.router.quotes import locate_quote
from metasource.router.judge import (
    Verdict,
    ask,
    candidate_ref,
    confidence_of,
    dispatch,
    FIELD_GUIDANCE,
    field_lines,
    in_groups,
)
from metasource.schemas import FieldSpec


def passage_card(candidate: EvidenceRef, text: str) -> Dict[str, Any]:
    """A retrieved passage as the reader sees it: its ref, and its full text."""
    return {"ref": candidate_ref(candidate), "text": text}


#: The fields one passage is read for, and the passage.
Request = Tuple[Sequence[FieldSpec], Dict[str, Any]]


@dataclass(frozen=True)
class RecordRequest:
    """A passage, read for the records it describes of one property that repeats."""

    group: str                       # the property's path: method/condition
    description: str                 # its definition, as the schema gives it
    identified_by: Tuple[str, ...]   # the fields that tell its records apart
    fields: Sequence[FieldSpec]      # every field of it
    passage: Dict[str, Any]


#: One record a passage describes: each field it gives, as the verdict of a reading.
Described = Dict[str, Verdict]


class PassageReader:
    """The seam: read one passage for the fields it states, and for none of the rest.

    :meth:`read` is one passage; :meth:`read_many` is what the router calls, and
    returns one result per request *in request order*, because the same field is
    read against several passages and the router decides between them.
    """

    def read(
        self, *, fields: Sequence[FieldSpec], passage: Dict[str, Any]
    ) -> Dict[str, Verdict]:
        raise NotImplementedError

    def read_many(self, *, requests: Sequence[Request]) -> List[Dict[str, Verdict]]:
        """Read every request, aligned with ``requests``. Default: loop :meth:`read`."""
        return [self.read(fields=fields, passage=passage) for fields, passage in requests]

    def read_records(self, *, request: RecordRequest) -> List[Described]:
        """The records the passage describes of the property, each the verdicts of the
        fields it gives. Default: none — a reader that does not read records."""
        return []

    def read_records_many(self, *, requests: Sequence[RecordRequest]) -> List[List[Described]]:
        """Read every request, aligned with ``requests``. Default: loop
        :meth:`read_records`."""
        return [self.read_records(request=request) for request in requests]


#: What both prompts say of what the model knows: it is not in the passage. Models fill a
#: field with what they know of a thing a sentence names, quoting that sentence. The
#: example is from a subject no schema here has, as every prompt's is
#: (``tests/test_llm_roles.py``): one from the schema measured would tell the model what
#: to do for that schema alone.
ONLY_THE_PASSAGE = (
    "Give only what the passage says. What you know about the things it names is not in "
    "the passage: a sentence that names a car model does not state its maker or its "
    "engine. The value must be in the sentence you quote, written there or said in "
    "other words (\"€12\" says euros); when it is not, leave the field out.\n\n"
)


PROMPT = (
    "You read a passage from a dataset's documentation and decide, for each metadata "
    "field, whether the passage states the value that field asks for.\n\n"
    "A field is stated only if the passage gives *the value the field asks for*. "
    "Mentioning a related topic is not enough, and neither is a value of a different "
    "quantity: a field wanting the price a product was sold at is not answered by the "
    "price it was bought in at.\n\n"
    "Most fields are not stated in any given passage. Leaving a field out of your "
    "answer is the normal, expected outcome — a wrong answer is far worse than none.\n\n"
    "A field the passage says does not apply to this study — the thing it asks about "
    "was not done or does not exist: \"no discount was offered\" for a discount rate — "
    "is answered not_applicable=true, with the sentence that "
    "says so quoted. Only when the passage says so: a field it is silent on is left "
    "out.\n\n"
    "Quote the sentence that states the value, copied exactly from its first word to "
    'its last — never shortened, never with "..." in it. Only if the passage states the '
    "value again in another sentence, quote that one too.\n\n"
    "Give the value in the field's type, read from the sentences you quote: the bare "
    "value, not a sentence about it. A str field takes the phrase that states it, "
    "without the words around it; an int or float field takes a number; a list field "
    "takes a list; a dict field takes an object.\n\n"
    + ONLY_THE_PASSAGE
    + "Return ONE JSON object with an entry for each field the passage states, or says "
    "does not apply, and for no other field: a field left out is one the passage does "
    "not state, and {{}} is the answer for a passage that states none. Each entry maps "
    'the field name to {{"value": <the value, or null when the field does not apply>, '
    '"quotes": [<the sentence(s) that state it, or that it does not apply>], '
    '"not_applicable": true|false, "because": <what in the quoted sentence states it>, '
    '"confidence": "high"|"medium"|"low"}}. No prose outside the JSON, no code '
    "fence.\n\n"
    # The passage precedes the fields so that calls over one passage share a prefix.
    'PASSAGE ({ref}):\n"""\n{text}\n"""\n\n'
    + FIELD_GUIDANCE
    + "FIELDS:\n{fields}\n"
)


RECORDS_PROMPT = (
    "You read a passage from a dataset's documentation for what it describes of one "
    "property of the study: {group} — {description}\n\n"
    "A study can have several of these, and the values of one belong together: list "
    "each one the passage describes as one record, with the values the passage gives "
    "for it. Records are told apart by {identified_by}: two prices tested are two "
    "records. A value the passage states for all of them goes in each.\n\n"
    "Give a field in a record only when the passage states its value for that record, "
    "and leave every other field out. Most passages describe none: an empty list is the "
    "normal answer, and a record the passage does not describe is far worse than "
    "none.\n\n"
    "Quote the sentence that states each value, copied exactly from its first word to "
    'its last — never shortened, never with "..." in it.\n\n'
    "Give each value in the field's type, read from the sentence you quote: the bare "
    "value, not a sentence about it. A str field takes the phrase that states it, "
    "without the words around it; an int or float field takes a number.\n\n"
    + ONLY_THE_PASSAGE
    + 'Return ONE JSON object {{"records": [{{"<field>": {{"value": <the value>, '
    '"quote": "<the sentence that states it>"}}, ...}}, ...], "because": <why>, '
    '"confidence": "high"|"medium"|"low"}}. No prose outside the JSON, no code fence.\n\n'
    'PASSAGE ({ref}):\n"""\n{text}\n"""\n\n'
    + FIELD_GUIDANCE
    + "FIELDS:\n{fields}\n"
)


class LLMPassageReader(PassageReader):
    """LLM-backed reader — abstention first-class.

    ``invoke`` is the only dependency: a callable ``prompt -> model text``. A passage
    is read for at most ``max_fields`` fields per call, or one with ``batch=False``;
    ``max_workers`` issues the calls concurrently.
    """

    def __init__(
        self,
        invoke: Callable[[str], str],
        *,
        batch: bool = True,
        max_workers: int = 1,
        max_fields: Optional[int] = None,
    ) -> None:
        self._invoke = invoke
        self._batch = batch
        self._max_workers = max(1, max_workers)
        self._max_fields = max_fields
        self._cache: Dict[str, dict] = {}

    def read(
        self, *, fields: Sequence[FieldSpec], passage: Dict[str, Any]
    ) -> Dict[str, Verdict]:
        """One call: these fields against this passage."""
        if not fields:
            return {}
        prompt = PROMPT.format(
            ref=passage["ref"], text=passage.get("text", ""), fields=field_lines(fields)
        )
        if prompt not in self._cache:
            self._cache[prompt] = ask(self._invoke, prompt)
        data = self._cache[prompt]
        return {f.path: _referee(data.get(f.path), passage) for f in fields}

    def read_many(self, *, requests: Sequence[Request]) -> List[Dict[str, Verdict]]:
        limit = self._max_fields or thresholds.current().router_max_fields_per_call
        per_call = limit if self._batch else 1
        calls = [
            (index, group, passage)
            for index, (fields, passage) in enumerate(requests)
            for group in in_groups(list(fields), per_call)
        ]
        results = dispatch(
            lambda call: self.read(fields=call[1], passage=call[2]),
            calls, self._max_workers,
        )
        merged: List[Dict[str, Verdict]] = [{} for _ in requests]
        for (index, _, _), result in zip(calls, results):
            merged[index].update(result)
        return merged

    def read_records(self, *, request: RecordRequest) -> List[Described]:
        """One call: the property's records in the passage, every field of it asked at
        once, since a record's values are read together or not at all."""
        if not request.fields:
            return []
        prompt = RECORDS_PROMPT.format(
            group=request.group.replace("/", " › "), description=request.description,
            identified_by=", ".join(request.identified_by), ref=request.passage["ref"],
            text=request.passage.get("text", ""), fields=field_lines(request.fields),
        )
        if prompt not in self._cache:
            self._cache[prompt] = ask(self._invoke, prompt)
        return _referee_records(self._cache[prompt], request)

    def read_records_many(self, *, requests: Sequence[RecordRequest]) -> List[List[Described]]:
        return dispatch(lambda request: self.read_records(request=request),
                        list(requests), self._max_workers)


def _referee(data: Any, passage: Dict[str, Any]) -> Verdict:
    """Validate one field's answer against the passage the call showed.

    An answer with no quote, or with a quote not found in the passage, is not grounded:
    either is kept, capped at ``low``, and marked where it is shown — *no quote given*,
    *quote not found*. Extraction takes no value from a sentence that is not there, so
    kept, such an answer only records what the model said: often a value it named from
    what it knows, a species' family, worth keeping to study. A lone ``"quote"`` string
    — the older reply shape — is read as a list of one.

    The value is kept as given, or ``None`` when there is none: whether the passage
    states the field is the routing's question, and a stated field with no value still
    routes. Whether the value fits the field's type, and how far the quotes support
    it, extraction decides.

    A field the passage says does not apply is answered as one it states, its quotes
    the sentences that say so, and no value: grounded and graded the same way, since
    "not applicable" is a claim the quotes must bear out as much as a value is.

    The answer lists only the fields the passage states or says do not apply, so a
    field left out (``data`` is ``None``) is one it does not state. An entry is a
    statement unless it says otherwise: ``"stated": false`` — the older reply shape,
    which listed every field — or ``"not_applicable": true``.
    """
    if data is None:
        return Verdict(choice=None)
    if not isinstance(data, dict):
        return Verdict(choice=None, because="no usable answer from the passage reader")
    because = str(data.get("because") or "").strip()
    applies_not = _flag(data, "not_applicable", default=False)
    stated = _flag(data, "stated", default=not applies_not)
    denied = not stated and applies_not
    if not stated and not denied:
        return Verdict(choice=None, because=because)
    quotes = _quotes(data)
    text = passage.get("text", "")
    grounded = bool(quotes) and all(locate_quote(quote, text) is not None for quote in quotes)
    confidence = confidence_of(data.get("confidence")) if grounded else "low"
    if denied and not quotes:
        # "Not applicable" with no sentence to show for it is silence, not a finding.
        return Verdict(choice=None, because=because)
    value = None if denied else data.get("value")
    if isinstance(value, str) and not value.strip():
        value = None
    return Verdict(
        choice=passage["ref"], because=because, quotes=quotes,
        confidence=confidence, grounded=grounded, value=value, not_applicable=denied,
    )


def _flag(data: Dict[str, Any], key: str, *, default: bool) -> bool:
    """A yes/no an answer gives, as ``true`` or ``"yes"``; ``default`` when it gives none."""
    return str(data.get(key, default)).strip().lower() in ("true", "yes")


def _quotes(data: Dict[str, Any]) -> Tuple[str, ...]:
    """The sentences an answer quotes, each once: its ``quotes``, or the lone ``quote``
    string of the older reply shape."""
    raw = data.get("quotes", data.get("quote"))
    raw = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    return tuple(dict.fromkeys(q for q in (str(item or "").strip() for item in raw) if q))


def _referee_records(data: Any, request: RecordRequest) -> List[Described]:
    """Each record the answer lists, refereed as a value read for a field is.

    A value with no quote has nothing to cite and is dropped, and so is one for a field
    the property does not have; one whose quote is not in the passage is kept, capped
    at ``low``. A record left with no value is no record.
    """
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        return []
    known = {spec.path for spec in request.fields}
    because = str(data.get("because") or "").strip()
    confidence = confidence_of(data.get("confidence"))
    text = request.passage.get("text", "")
    records: List[Described] = []
    for listed in data["records"]:
        record: Described = {}
        for path, given in (listed.items() if isinstance(listed, dict) else ()):
            if path not in known or not isinstance(given, dict):
                continue
            value, quotes = given.get("value"), _quotes(given)
            if value is None or (isinstance(value, str) and not value.strip()) or not quotes:
                continue
            grounded = all(locate_quote(quote, text) is not None for quote in quotes)
            record[path] = Verdict(
                choice=request.passage["ref"], because=because, quotes=quotes,
                confidence=confidence if grounded else "low", grounded=grounded, value=value,
            )
        if record:
            records.append(record)
    return records

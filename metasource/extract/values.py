"""Reading each routed source for what it holds — and nothing else.

Routing already decided *where* a field is answered. This module goes there and
reads, once per source, through the tool layer, so that every value in a record is
the return of a recorded call:

============  ==================================================================
tool          the tool the router bound, run once per argument set it bound, the
              runs on several tables made one value where the tool says how
column        the column's distinct values, read in full rather than sampled, in
              every table the matched column group spans
document      the value the passage reader read, with the sentences it quoted
              read from the file by offset and recorded — for a field the data
              answers too, as well as one only they state
description   the value the column matcher read in what the catalog says a column
              is, with the words that say it read from their source and recorded:
              a document's sentence by offset, a data dictionary's row by its key
============  ==================================================================

Nothing here decides what a field's value *is*. A column that holds three values
hands over three; which of them the field takes — one, all, or none because it
varies — is decided by :mod:`metasource.extract.rules` and
:mod:`metasource.extract.arbiter`, with the field's type. What this module owns is the
reading and its evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from metasource import thresholds
from metasource.extract.bundle import OpenBundle
from metasource.provenance import get_evidence
from metasource.router import FieldRouting
from metasource.router.judge import TOOL_PREFIX

if TYPE_CHECKING:
    from metasource.router import StatedValue

#: How a value is backed by its evidence, strongest first. See
#: :data:`~metasource.extract.rules.SUPPORT_GRADE` for what each is worth.
COMPUTED, QUOTED, INTERPRETED = "computed", "quoted", "interpreted"

#: A value a public registry gave for another field's value
#: (:mod:`metasource.extract.lookups`).
LOOKED_UP = "looked_up"

#: A term of the field's controlled vocabulary the passage reader mapped its sentences
#: to — one they mean, not one they state as written.
CLASSIFIED = "classified"

#: The value the schema gives a record found in the data, until a source states
#: another (``records_from_data``): the phase of a condition measurements were taken
#: under, a test. Nothing in the files says it.
ASSUMED = "assumed"


@dataclass(frozen=True)
class SourceValue:
    """What one source gave for a field, before it is typed, graded or chosen.

    ``values`` holds *several* values only for a column read, where they are the
    column's distinct values and the field's arity decides what they mean. A tool
    result or a value read out of a quote is one value whatever its shape — a list of
    column names is one answer — so ``distinct`` is False and ``values`` holds exactly
    it.
    """

    citation: str                   # a tool call, ``table::column``, resource#start-end,
                                    # or the registry and what it was asked
    values: Tuple[Any, ...]
    support: str                    # computed | quoted | interpreted | looked_up
    evidence: Tuple[str, ...]       # the ledger ids this reading produced
    distinct: bool = False          # are these the distinct values of a column?
    #: How many the column holds, when more than the cap: ``values`` is then the first of
    #: them read, which no field takes as its value but a disagreement still shows.
    total: Optional[int] = None
    #: What the source is, for whoever settles a disagreement: the sentences a value was
    #: read in, the column and what it means, or the tool and what it ran on.
    context: str = ""
    #: Is this the right source for the field? For the data's, the weakest grade the
    #: routing gave its candidates — a column in each table, a tool's runs; for a value
    #: read in a passage, how sure the passage reader was that it states the field.
    #: ``None`` when the routing graded none, and the field's grade is taken.
    match: Optional[str] = None
    #: The ledger ids each of ``values`` came from, aligned with them, for a source whose
    #: values come from different reads — a lookup's, each from the query that gave it.
    #: Empty when every value came from all of ``evidence``.
    value_evidence: Tuple[Tuple[str, ...], ...] = ()
    #: Each quote of a value read in a passage that is in it only loosely, not exactly:
    #: the ledger id of its read, and the words the reader quoted.
    inexact_quotes: Tuple[Tuple[str, str], ...] = ()

    def evidence_for(self, value: Any) -> Tuple[str, ...]:
        """The ledger ids ``value`` came from."""
        for held, evidence in zip(self.values, self.value_evidence):
            if held == value:
                return evidence
        return self.evidence


@dataclass(frozen=True)
class Quote:
    """One located sentence, or a data dictionary's row, read from the file it was
    quoted from."""

    citation: str                   # resource#start-end, or a dictionary's row
    text: str                       # the sentence, or the row, as the file holds it
    evidence: str                   # the ledger id of the read
    page: str = ""                  # ``page 4`` in a PDF; empty in a text file
    #: The words the reader quoted, and whether they are the file's own characters:
    #: a quote found only once case, spacing or what is not a letter or digit is set
    #: aside is not exact (:func:`~metasource.router.quotes.locate_quote`).
    quoted: str = ""
    exact: bool = True

    @property
    def cited(self) -> str:
        """The citation as a record gives it: with the page, so a person can find the
        sentence in the PDF the offsets are into the text of; and, for a quote that is
        not exact, saying so, since that is all a final record keeps of it."""
        notes = ", ".join(filter(None, [self.page, "" if self.exact else NOT_EXACT]))
        return f"{self.citation} ({notes})" if notes else self.citation


#: What a citation says of a quote found in its file only loosely.
NOT_EXACT = "not exact"


#: Who read a value in the words quoted for it: the passage reader, in a document's
#: passage; or the column matcher, in what the catalog says a column is.
PASSAGE_READER, COLUMN_MATCHER = "the passage reader", "the column matcher"


@dataclass(frozen=True)
class QuotedValue:
    """A value read in quoted words, and the quotes behind it as the file holds them;
    or, ``not_applicable``, the quotes saying the field does not apply, and no value."""

    value: Any
    quotes: Tuple[Quote, ...]
    because: str = ""               # the reader's reason for reading it so
    confidence: str = "none"        # the reader's, that the words state the field
    not_applicable: bool = False
    reader: str = PASSAGE_READER    # who read it: PASSAGE_READER or COLUMN_MATCHER


def _fired(key: str, before: int, tool: str, resource: Optional[str], args: Dict[str, Any]):
    """The ledger ids one call produced — or, on a repeat, the fact it reused.

    The tool layer memoizes a call within a run, so the second identical call appends
    no entry. Citing the entry it reused is the truthful answer: the value did come
    from that fact.
    """
    entries = get_evidence(key)
    fresh = entries[before:]
    if fresh:
        return tuple(entry.id for entry in fresh)
    return tuple(
        entry.id
        for entry in entries
        if entry.tool == tool and entry.resource == resource and entry.args == args
    )


def _call(key: str, tool, arguments: Dict[str, Any]) -> Tuple[Any, Tuple[str, ...], str]:
    """Invoke ``tool`` and return its result, the evidence it produced, and its citation."""
    before = len(get_evidence(key))
    result = tool(key, **arguments)
    resource = arguments.get("resource")
    args = {name: value for name, value in arguments.items() if name != "resource"}
    ids = _fired(key, before, tool.name, resource, args)
    inside = [part for part in (resource, str(args) if args else "") if part]
    return result, ids, f"{tool.name}({', '.join(inside)})"


def run_tools(routing: FieldRouting, opened: OpenBundle) -> Tuple[List[SourceValue], List[str]]:
    """Run the tool the router bound, once per argument set, over the bundle's tables.

    The router bound the arguments with the catalog in view and recorded them on the
    routing; extraction supplies nothing of its own, so a tool run here is the run the
    plan describes. A result is graded ``computed``: it is the return of a call anyone
    can make again.

    The runs are **one source**: the same computation on each table the router bound.
    Runs that agree give their value once. Runs that differ give the dataset's value
    when the tool says how its results combine (the earliest start, the latest end),
    and otherwise each table's, as the distinct values of one source — so a field
    taking one value *varies* rather than having sources in conflict.
    """
    from metasource.tools.base import tool_named

    name = (routing.tool_choice or "").removeprefix(TOOL_PREFIX)
    tool = tool_named(name)
    key = opened.tables_key
    if tool is None or not tool.answers_field:
        return [], [
            f"the plan names the tool {name!r}, which is not registered"
            if name else "the routing has tool candidates but names no tool"
        ]
    if opened.tables is None:
        return [], ["the bundle has no tables to run the tool on"]

    results: List[Any] = []
    citations: List[str] = []
    evidence: List[str] = []
    notes: List[str] = []
    for arguments in routing.tool_arguments or [{}]:
        try:
            result, ids, citation = _call(key, tool, dict(arguments))
        except Exception as error:                    # noqa: BLE001 — a failed read is a gap
            notes.append(f"{name} failed: {error}")
            continue
        results.append(result)
        citations.append(citation)
        evidence += ids
    if not results:
        return [], notes

    match = weakest([c for c in routing.candidates if c.kind == "tool"])
    tables = [arguments.get("resource") for arguments in routing.tool_arguments or [{}]]
    context = f"the tool {name}, computed from the data" + (
        f" of {', '.join(t for t in tables if t)}" if any(tables) else ""
    ) + (f": {tool.description.splitlines()[0]}" if tool.description else "")
    distinct = list({_hashable(result): result for result in results}.values())
    combine = tool.combine
    if len(distinct) == 1 or (combine is not None and not notes):
        value = distinct[0] if len(distinct) == 1 else combine(results)
        return [SourceValue("; ".join(citations), (value,), COMPUTED, tuple(evidence),
                            context=context, match=match)], notes
    return [SourceValue("; ".join(citations), tuple(distinct), COMPUTED, tuple(evidence),
                        distinct=True, context=context, match=match)], notes


def _hashable(value: Any) -> Any:
    """A hashable stand-in for a value, so values group by equality whatever their type."""
    try:
        hash(value)
    except TypeError:
        return repr(value)
    return value


def read_columns(
    routing: FieldRouting, opened: OpenBundle
) -> Tuple[List[SourceValue], List[str]]:
    """Read the routed column's distinct values in full, in every table it is in.

    A full read, not the catalog's sampled profile: the profile exists to *describe* a
    column, and describing it from a sample is enough, but a value written into a
    record must be the column's, not the first thousand rows'.

    The routing's columns are **one source**: the column group the matcher picked, one
    variable in each table that holds it, so their values are read together. A field
    holding many takes them all; a field holding one takes the value only if every
    table gives the same one. The read is capped (``extract_column_distinct_max``) — a
    column with more distinct values than that states no single value, and listing
    them would be reporting data as metadata. The values read up to it are kept on the
    source all the same, as the data's side of a disagreement with a value the
    documents state; a field never takes them.
    """
    from metasource.tools.tabular.profiling import get_unique_values

    if opened.tables is None:
        return [], ["the bundle has no tables to read the column from"]
    columns = [c for c in routing.candidates if c.kind == "computed_column"]
    cap = thresholds.current().extract_column_distinct_max

    values: Dict[Any, Any] = {}
    citations: List[str] = []
    evidence: List[str] = []
    notes: List[str] = []
    for candidate in columns:
        arguments = {
            "resource": candidate.resource, "field": candidate.locator, "limit": cap + 1
        }
        try:
            read, ids, _ = _call(opened.tables_key, get_unique_values, arguments)
        except Exception as error:                    # noqa: BLE001 — a failed read is a gap
            notes.append(f"{candidate.resource}::{candidate.locator} could not be read: {error}")
            continue
        citations.append(f"{candidate.resource}::{candidate.locator}")
        evidence += ids
        for value in read:
            values.setdefault(_hashable(value), value)
    if not citations:
        return [], notes

    citation = "; ".join(citations)
    context = _column_context(columns, opened)
    match = weakest(columns)
    if len(values) > cap:
        notes.append(f"{citation} holds more than {cap} distinct values")
        return [SourceValue(citation, tuple(values.values()), COMPUTED, tuple(evidence),
                            distinct=True, total=len(values), match=match,
                            context=f"{context} — more than {cap} distinct values")], notes
    return [SourceValue(citation, tuple(values.values()), COMPUTED, tuple(evidence),
                        distinct=True, context=context, match=match)], notes


def weakest(candidates: List[Any]) -> Optional[str]:
    """The weakest grade the routing gave ``candidates``, which are one source — a
    column in each table, a tool's runs; ``None`` when it graded none."""
    from metasource.router.judge import rank_of

    grades = [candidate.match for candidate in candidates if candidate.match]
    return min(grades, key=rank_of) if grades else None


def _column_context(columns: List[Any], opened: OpenBundle) -> str:
    """The column as the catalog describes it: its name, its tables, what it means."""
    names = list(dict.fromkeys(c.locator for c in columns))
    tables = list(dict.fromkeys(c.resource for c in columns))
    described = opened.catalog.find(columns[0].locator, columns[0].resource) if (
        opened.catalog is not None and columns
    ) else None
    meaning = ""
    if described is not None and described.description:
        meaning = f": {described.description}" + (
            f" ({described.units})" if described.units else ""
        )
    elif described is not None and described.contested_claims:
        meaning = ": its sources disagree on what it means — " + " or ".join(
            repr(claim) for claim in described.contested_claims
        )
    return f"the values of column {', '.join(names)} in {', '.join(tables)}{meaning}"


def _span_of(citation: str) -> Optional[Tuple[str, int, int]]:
    """``resource#start-end`` as its three parts, or ``None`` if it is not one."""
    resource, _, span = citation.rpartition("#")
    start, _, end = span.partition("-")
    if not resource or not start.isdigit() or not end.isdigit():
        return None
    return resource, int(start), int(end)


def read_stated(
    routing: FieldRouting, opened: OpenBundle
) -> Tuple[List[QuotedValue], List[str]]:
    """Each value the passage reader read, with its quotes read from the file.

    The router located each sentence the reader quoted in the passage the reader was
    shown, so a citation holds that sentence for as long as the file is unchanged —
    which extraction checks of every file before it reads (:func:`~metasource.extract.
    extract.extract_fields`). Reading the sentence by its offsets is what records it: the
    read is a recorded call, so the record keeps the sentence in its evidence beside the
    value that cites it, rather than as a string carried over from the plan.

    A quote the router could not locate has no offsets and is not read. A value left
    with no quote is not read either — there is nothing to cite it to — and neither is a
    passage the reader said states the field without giving a value. The notes say
    which.
    """
    if opened.documents is None:
        return [], ["the bundle has no documents to read the quotes from"]
    if not routing.passage_values:
        # A passage with no reading: what a routing looks like when the passage reader
        # did not run, a BM25 hit rather than an answer.
        return [], [
            "the routing names a passage, but no passage reader read it; route again "
            "with the passage reader on"
        ]
    return read_quoted(routing.passage_values, opened)


def read_quoted(
    values: Sequence["StatedValue"], opened: OpenBundle
) -> Tuple[List[QuotedValue], List[str]]:
    """Each of ``values``, read in a passage, with its quotes read from the file — a
    field's (:func:`read_stated`), or a record's a passage describes."""
    if opened.documents is None:
        return [], ["the bundle has no documents to read the quotes from"]
    return _read_statements(values, opened, PASSAGE_READER)


def read_described(
    routing: FieldRouting, opened: OpenBundle
) -> Tuple[List[QuotedValue], List[str]]:
    """The value the column matcher read in a column's description, with the words that
    describe the column read from where the catalog read them: a document's sentence by
    its offsets, as a quote is, and a data dictionary's row by its key
    (:func:`~metasource.tools.tabular.rows.read_row`). Each read is a recorded call, so
    the value cites the source that states it, not the catalog that repeats it.

    A description the catalog cites no source for — a unit read from the column's name —
    has nothing to read, and the value is not taken; the notes say so.
    """
    return _read_statements(routing.description_values, opened, COLUMN_MATCHER)


def _read_statements(
    values: Sequence["StatedValue"], opened: OpenBundle, reader: str
) -> Tuple[List[QuotedValue], List[str]]:
    """Each of ``values`` with the words cited for it read from the files, as ``reader``
    read it: a value none of whose citations can be read is not taken."""
    read: List[QuotedValue] = []
    notes: List[str] = []
    for stated in values:
        if stated.value is None and not stated.not_applicable:
            notes.append(_NO_VALUE[reader])
            continue
        quotes: List[Quote] = []
        for index, citation in enumerate(stated.citations):
            if not citation:
                continue
            quote, note = _read_cited(citation, opened)
            if quote is None:
                notes.append(note)
                continue
            quotes.append(replace(
                quote, quoted=stated.quotes[index] if index < len(stated.quotes) else "",
                exact=stated.is_exact(index),
            ))
        if quotes:
            read.append(QuotedValue(stated.value, tuple(quotes), stated.because,
                                    stated.confidence, stated.not_applicable, reader))
        elif not any(stated.citations):
            said = ("that it does not apply" if stated.not_applicable
                    else f"{stated.value!r}")
            notes.append(_UNCITED[reader].format(said=said))
    return read, list(dict.fromkeys(notes))


#: Why a statement has no value to read, and why one has nothing to cite, by its reader.
_NO_VALUE = {
    PASSAGE_READER: "a passage states this field, but the passage reader gave no value",
    COLUMN_MATCHER: "a column's description states this field, but the column matcher "
                    "gave no value",
}
_UNCITED = {
    PASSAGE_READER: "the passage reader read {said}, but the sentence it quoted is not in "
                    "the passage as written, so it has nothing to cite",
    COLUMN_MATCHER: "the column matcher read {said} in a column's description, but the "
                    "catalog cites no source for that description, so it has nothing to "
                    "cite",
}


def _read_cited(citation: str, opened: OpenBundle) -> Tuple[Optional[Quote], str]:
    """The words ``citation`` cites, read through a recorded call — a document's span
    (``readme#120-180``) or a data dictionary's row (``codebook row 'dev_time'``) — or
    why they could not be read."""
    from metasource.context.pdf_text import page_label
    from metasource.router.catalog import row_cited
    from metasource.tools.tabular.rows import read_row
    from metasource.tools.text import read_span

    span = _span_of(citation)
    if span is not None:
        if opened.documents is None:
            return None, "the bundle has no documents to read the quotes from"
        resource, start, end = span
        try:
            text, evidence, _ = _call(
                opened.documents_key, read_span,
                {"resource": resource, "start": start, "end": end},
            )
        except Exception as error:                    # noqa: BLE001 — a failed read is a gap
            return None, f"{citation} could not be read: {error}"
        pages = opened.documents.pages_of(resource, start, end)
        return Quote(citation, text, evidence[0] if evidence else "",
                     page_label(pages) if pages else ""), ""
    row = row_cited(citation)
    if row is not None:
        if opened.codebooks is None:
            return None, "the bundle has no data dictionary to read the row from"
        resource, key = row
        try:
            cells, evidence, _ = _call(
                opened.codebooks_key, read_row, {"resource": resource, "key": key},
            )
        except Exception as error:                    # noqa: BLE001 — a failed read is a gap
            return None, f"{citation} could not be read: {error}"
        text = "; ".join(f"{name}: {value}" for name, value in cells.items())
        return Quote(citation, text, evidence[0] if evidence else ""), ""
    return None, f"{citation} is not a readable span or row"

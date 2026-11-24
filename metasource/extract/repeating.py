"""A repeating property's records: found in the data and in the documents, each filled as
a whole.

A study has several conditions, each a temperature, a photoperiod and a food that belong
together. Read one field at a time, each varies over its values, and which went with
which is lost. So a property the standard declares to repeat (``repeats``) is filled per
record, once every field is read:

- **Records found in the data.** Of the property's fields that extraction read from
  columns, the table holding most of those that identify a record (``identified_by``)
  is read once more, for the distinct combinations of their columns: a record per
  combination, so a pair the study did not test is no record. Every other field the
  table holds a column for is read within its record's rows. The read is recorded, and
  each value cites it.
- **Records the documents describe.** The passage reader lists the records each passage
  stating a field of the property describes, every value with its quote
  (:class:`~metasource.router.route.DescribedRecord`). Two giving the same identifying
  values are one record; one giving none is no record — its values are the property's,
  read for its fields.
- **The same record, in both.** A described record is one found in the data when every
  identifying field both give holds the same value, and they give one at least; one
  giving fewer — the tests, at no temperature in particular — is each record it agrees
  with. Its values join the record's, and a field given by both is settled as any field
  is (:mod:`metasource.extract.arbiter`): the same value corroborates, another is a
  conflict.
- **What a record found in the data takes** (``records_from_data``): a condition
  measurements were taken under is a test. The standard says so, not a file, so it is
  ``assumed``, graded low, and a source stating the field replaces it. It counts in
  matching: "acclimated at 15 °C" is not the test at 15 °C but a record of its own.
  Documents that describe records of the assumed kind as well tell the phases apart, so
  a record found in the data that none of those matches takes a described record that
  agrees with it on all else: its phase, stated, over the one assumed.
- **Records of their own.** A described record matching none found in the data is a
  record the documents alone describe: an acclimation no measurement was taken in.
- **Shared values.** What extraction read for the property's fields that no record
  holds: stated for the property, not tied to one record.

More combinations than a field's distinct values are read for is the data, not a
design: no record is made from it, and the note says why.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from metasource import thresholds
from metasource.extract.arbiter import Arbiter, ByAssurance, Candidate, same_value
from metasource.extract.bundle import OpenBundle
from metasource.extract.record import (
    FILLED,
    INVALID,
    NOT_STATED,
    FieldValue,
    GroupRecords,
    not_taken,
)
from metasource.extract.rules import assurance, holds_many, quoted_source, to_field_type
from metasource.extract.values import ASSUMED, COMPUTED, _call, read_quoted
from metasource.router import DescribedRecord, FieldRouting
from metasource.standards import FieldSpec, RepeatingGroup

#: Most rows of combinations read for a property's records: the identifying columns'
#: combinations with those of every other column the table holds for the property.
ROWS_READ = 10_000

#: Where a record was found: the data's rows, a document's description, or both.
DATA, DOCUMENTS = "data", "documents"


@dataclass
class _Record:
    """A record being filled: what each field's sources give, and where it was found."""

    sources: List[str]
    #: Each identifying field it gives, as read: what records are matched on.
    identity: Dict[str, Any] = field(default_factory=dict)
    #: The identifying fields whose value the standard assumes, rather than a source.
    assumed: Set[str] = field(default_factory=set)
    candidates: Dict[str, List[Candidate]] = field(default_factory=dict)
    rejected: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    #: What a field holds when no source gives it a value: what the standard assumes,
    #: or nothing, and why.
    fallback: Dict[str, FieldValue] = field(default_factory=dict)

    def offer(self, spec: FieldSpec, raw: Any, citation: str, **graded: Any) -> None:
        """A value a source gives the field, typed — or why it cannot be."""
        typed, why = to_field_type(spec, raw)
        if why is not None:
            self.rejected.setdefault(spec.path, []).append(
                {"value": raw, "citation": citation, "why": why})
        else:
            self.candidates.setdefault(spec.path, []).append(
                Candidate(value=typed, citation=citation, **graded))

    def identify(self, group: RepeatingGroup) -> None:
        """Its identity: each identifying field its sources give one value."""
        for path in group.identified_by:
            given = {same_value(c.value): c.value for c in self.candidates.get(path, [])}
            if len(given) == 1:
                self.identity[path] = next(iter(given.values()))
                self.assumed.discard(path)

    def join(self, other: "_Record") -> None:
        """Take ``other``'s values: the same record, found again."""
        for path, offered in other.candidates.items():
            self.candidates.setdefault(path, []).extend(offered)
        for path, offered in other.rejected.items():
            self.rejected.setdefault(path, []).extend(offered)
        self.sources += [source for source in other.sources if source not in self.sources]


def group_records(
    specs: Sequence[FieldSpec],
    values: Dict[str, FieldValue],
    routings: Mapping[str, FieldRouting],
    opened: OpenBundle,
    repeating: Mapping[str, RepeatingGroup],
    described: Optional[Mapping[str, Sequence[DescribedRecord]]] = None,
    arbiter: Optional[Arbiter] = None,
) -> Dict[str, GroupRecords]:
    """Each repeating property's records, its fields taken out of ``values``.

    ``described`` holds the records the documents describe, by property, as routing
    read them; ``arbiter`` settles a record's field its sources disagree on.
    """
    arbiter = arbiter or ByAssurance()
    found: Dict[str, GroupRecords] = {}
    for path, group in repeating.items():
        members = [spec for spec in specs if spec.record_group == path]
        if not members:
            continue
        read = {spec.path: values.pop(spec.path) for spec in members if spec.path in values}
        found[path] = _records(group, members, read, routings, opened,
                               (described or {}).get(path, ()), arbiter)
    return found


def _records(group: RepeatingGroup, members: List[FieldSpec], read: Dict[str, FieldValue],
             routings: Mapping[str, FieldRouting], opened: OpenBundle,
             described: Sequence[DescribedRecord], arbiter: Arbiter) -> GroupRecords:
    """The property's records, found in the data and in the documents and matched, each
    filled; and the values of its fields no record holds, shared."""
    data, found_in, columns, note = _from_data(group, members, routings, opened)
    told = _from_documents(group, members, described, opened)
    records = data + _match(data, told, group)
    if not records:
        return GroupRecords(group.path, shared=read, note=note)
    held = {path for record in records for path, offered in record.candidates.items()
            if offered}
    # What the sources said of the property's fields no record holds, a value or
    # anything else to show — not a field they are silent on: each record says that of
    # itself.
    shared = {path: value for path, value in read.items()
              if path not in columns and path not in held
              and (value.answered or value.considered or value.status != NOT_STATED)}
    return GroupRecords(group.path, found_in=found_in,
                        records=_filled(group, members, records, routings, arbiter),
                        shared=shared, note=note,
                        sources=[list(record.sources) for record in records])


# ---------------------------------------------------------------------------
# Finding the records
# ---------------------------------------------------------------------------


def _from_data(
    group: RepeatingGroup, members: List[FieldSpec], routings: Mapping[str, FieldRouting],
    opened: OpenBundle,
) -> Tuple[List[_Record], str, Set[str], str]:
    """The records the data holds — one per combination of the identifying columns of
    the table holding most of them — where, the fields read from its columns, and why
    there are none, when there are none."""
    mapped = {spec.path: _columns(routings.get(spec.path)) for spec in members}
    identifying = [path for path in group.identified_by if mapped.get(path)]
    if not identifying or opened.tables is None:
        return [], "", set(), "no column of the data holds a field that identifies a record"
    votes = Counter(resource for path in identifying for resource, _ in mapped[path])
    table = votes.most_common(1)[0][0]
    columns = {path: next(column for resource, column in found if resource == table)
               for path, found in mapped.items() if any(r == table for r, _ in found)}
    keys = [path for path in group.identified_by if path in columns]
    from metasource.tools.tabular.profiling import get_distinct_rows

    try:
        rows, ids, _ = _call(opened.tables_key, get_distinct_rows, {
            "resource": table, "fields": list(dict.fromkeys(columns.values())),
            "limit": ROWS_READ})
    except Exception as error:                        # noqa: BLE001 — a failed read is a gap
        return [], "", set(), f"{table} could not be read for records: {error}"
    combinations: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
    for row in rows:
        if any(row[columns[path]] is not None for path in keys):
            combinations.setdefault(
                tuple(same_value(row[columns[path]]) for path in keys), []).append(row)
    cap = thresholds.current().extract_column_distinct_max
    found_in = f"{table}: {' × '.join(columns[path] for path in keys)}"
    if len(combinations) > cap:
        return [], "", set(columns), (
            f"{found_in} holds more than {cap} combinations: the data, not a design, so "
            "no record is made from it")
    records = []
    for within in combinations.values():
        record = _Record([DATA])
        for spec in members:
            base = dict(required=spec.required, group=spec.group)
            if spec.path in columns:
                citation = f"{table}::{columns[spec.path]}"
                _read_column(record, spec, within, columns[spec.path], citation, ids,
                             _match_of(routings.get(spec.path), table, columns[spec.path]))
                record.fallback[spec.path] = FieldValue(
                    spec.path, **base, status=NOT_STATED, citation=citation,
                    reason=f"the record's rows hold no value in {citation}")
            elif spec.path in group.records_from_data:
                record.assumed.add(spec.path)
                record.identity[spec.path] = group.records_from_data[spec.path]
                record.fallback[spec.path] = FieldValue(
                    spec.path, **base, value=group.records_from_data[spec.path],
                    status=FILLED, support=ASSUMED, match="high",
                    assurance=assurance("high", ASSUMED),
                    citation=f"the standard: a record found in {table}",
                    reason="a record found in the data, which the standard takes this to "
                           "be until a source states otherwise",
                )
            else:
                record.fallback[spec.path] = FieldValue(
                    spec.path, **base, status=NOT_STATED,
                    reason=f"{table} holds no column for it")
        record.identify(group)
        records.append(record)
    return records, found_in, set(columns), ""


def _read_column(record: _Record, spec: FieldSpec, rows: List[Dict[str, Any]], column: str,
                 citation: str, ids: Tuple[str, ...], match: Optional[str]) -> None:
    """The values the field's column holds in the record's rows, offered to it: each, or
    the list of them for a field taking several."""
    distinct: Dict[Any, Any] = {}
    for row in rows:
        if row.get(column) is not None:
            distinct.setdefault(same_value(row[column]), row[column])
    if not distinct:
        return
    raws = [list(distinct.values())] if holds_many(spec) else list(distinct.values())
    for raw in raws:
        record.offer(spec, raw, citation, support=COMPUTED, evidence=tuple(ids),
                     match=match or "none", context=f"{citation}, in the record's rows")


def _from_documents(group: RepeatingGroup, members: List[FieldSpec],
                    described: Sequence[DescribedRecord], opened: OpenBundle) -> List[_Record]:
    """The records the documents describe, each value read with its quotes; two giving
    the same identifying values one record, and one giving none no record."""
    specs = {spec.path: spec for spec in members}
    records: List[_Record] = []
    for told in described:
        record = _Record([DOCUMENTS])
        for path, stated in told.values.items():
            spec = specs.get(path)
            quoted, _ = read_quoted([stated], opened) if spec is not None else ([], [])
            for value in quoted:
                source = quoted_source(value, spec)
                given = source.values[0]
                raws = (list(given) if isinstance(given, (list, tuple)) and not holds_many(spec)
                        else [given])
                for raw in raws:
                    record.offer(spec, raw, source.citation, support=source.support,
                                 evidence=source.evidence, match=source.match or "none",
                                 context=source.context, inexact_quotes=source.inexact_quotes)
        record.identify(group)
        if not record.identity:
            continue
        same = next((other for other in records if other.identity.keys() == record.identity.keys()
                     and all(_same(other.identity[path], value)
                             for path, value in record.identity.items())), None)
        if same is not None:
            same.join(record)
        else:
            records.append(record)
    for record in records:
        for spec in members:
            record.fallback[spec.path] = FieldValue(
                spec.path, required=spec.required, group=spec.group, status=NOT_STATED,
                reason="the passage describing the record does not state it")
    return records


# ---------------------------------------------------------------------------
# Matching them
# ---------------------------------------------------------------------------


def _match(data: List[_Record], told: List[_Record], group: RepeatingGroup) -> List[_Record]:
    """Join each described record to the records found in the data it agrees with, and
    return those it agrees with none of: records of their own.

    Documents that describe a record of the kind the standard assumes tell the phases
    apart; then a record found in the data that no described record agrees with takes
    those that agree with it on all but what the standard assumes.
    """
    joins: List[Tuple[_Record, _Record]] = []
    matched: Set[int] = set()
    for index, record in enumerate(told):
        for found in data:
            if _agree(record, found):
                joins.append((found, record))
                matched.add(index)
    tells = any(path in record.identity and _same(record.identity[path], value)
                for record in told for path, value in group.records_from_data.items())
    if tells:
        joined = {id(found) for found, _ in joins}
        left = [index for index in range(len(told)) if index not in matched]
        for found in data:
            if id(found) in joined or not found.assumed:
                continue
            for index in left:
                if _agree(told[index], found, ignore=found.assumed):
                    joins.append((found, told[index]))
                    matched.add(index)
    for found, record in joins:
        found.join(record)
    return [record for index, record in enumerate(told) if index not in matched]


def _agree(told: _Record, found: _Record, ignore: Set[str] = frozenset()) -> bool:
    """Does a described record agree with one found in the data: an identifying field
    both give, at least, and every one the same value?"""
    both = [path for path in told.identity if path in found.identity and path not in ignore]
    return bool(both) and all(_same(told.identity[path], found.identity[path]) for path in both)


def _same(first: Any, second: Any) -> bool:
    """Do two values of an identifying field name the same record? Written alike
    (:func:`same_value`), or text giving the same numbers in the same order where one is
    numbers alone: ``12L:12D`` and ``12:12``."""
    if same_value(first) == same_value(second):
        return True
    if not (isinstance(first, str) and isinstance(second, str)):
        return False
    numbers = [re.findall(r"\d+(?:\.\d+)?", text) for text in (first, second)]
    bare = any(not re.search(r"[^\W\d_]", text) for text in (first, second))
    return bare and bool(numbers[0]) and [float(n) for n in numbers[0]] == [
        float(n) for n in numbers[1]]


# ---------------------------------------------------------------------------
# Filling them
# ---------------------------------------------------------------------------


def _filled(group: RepeatingGroup, members: List[FieldSpec], records: List[_Record],
            routings: Mapping[str, FieldRouting], arbiter: Arbiter) -> List[Dict[str, FieldValue]]:
    """Each record's fields: what its sources give, settled as any field's are — each
    asked as ``condition[2].temperature``, so an arbiter that reads tells them apart —
    else what it holds without them."""
    disputes, at = [], []
    for number, record in enumerate(records, 1):
        for spec in members:
            if record.candidates.get(spec.path):
                disputes.append((replace(spec, path=f"{group.name}[{number}].{spec.path}"),
                                 record.candidates[spec.path]))
                at.append((number - 1, spec.path))
    settled = dict(zip(at, arbiter.settle_all(disputes=disputes))) if disputes else {}
    filled = []
    for index, record in enumerate(records):
        values: Dict[str, FieldValue] = {}
        for spec in members:
            routing = routings.get(spec.path)
            match = routing.match if routing is not None else "none"
            rejected = record.rejected.get(spec.path, [])
            settlement = settled.get((index, spec.path))
            if settlement is not None:
                value = FieldValue.settled(
                    spec.path, status=settlement.status, chosen=settlement.chosen,
                    reason=settlement.reason, considered=settlement.considered, match=match,
                    settled_by=settlement.by, verdict=settlement.verdict)
                value.considered += not_taken(rejected)
            elif rejected:
                value = FieldValue(
                    spec.path, status=INVALID, match=match, considered=not_taken(rejected),
                    reason="; ".join(dict.fromkeys(entry["why"] for entry in rejected)))
            else:
                value = record.fallback.get(spec.path) or FieldValue(spec.path, status=NOT_STATED)
            value.required, value.group = spec.required, spec.group
            values[spec.path] = value
        filled.append(values)
    return filled


def _columns(routing: Optional[FieldRouting]) -> List[Tuple[str, str]]:
    """The columns a field was routed to, as ``(table, column)``."""
    if routing is None or routing.status != "routed":
        return []
    return [(candidate.resource, str(candidate.locator)) for candidate in routing.candidates
            if candidate.kind == "computed_column"]


def _match_of(routing: Optional[FieldRouting], table: str, column: str) -> Optional[str]:
    """How sure the routing was that this column answers the field."""
    for candidate in (routing.candidates if routing is not None else []):
        if candidate.kind == "computed_column" and (candidate.resource, str(candidate.locator)) == (table, column):
            return candidate.match or routing.match
    return routing.match if routing is not None else None

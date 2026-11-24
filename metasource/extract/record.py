"""The artifact extraction produces: a record in which every value cites its evidence.

A metadata record here is not a dictionary of values. A value on its own cannot be
checked, and a field left empty cannot be told apart from a field nobody looked for.
So each field carries what it is, how it got there and how far it is backed
(:class:`FieldValue`), the record keeps the evidence those values cite
(:class:`MetadataRecord`), and what is *missing* is stated as plainly as what is
present (:attr:`MetadataRecord.gaps`). The routing the values were extracted from is not
copied in: it is the field plan, saved on its own.

The plain mapping is still one method away (:meth:`MetadataRecord.metadata`) — it is
what a catalogue is handed. What the record adds is everything needed to disagree
with it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from metasource.extract.arbiter import Candidate, best_per_value, same_value
from metasource.old_saved_files import upgrade_field_value, upgrade_record
from metasource.registries.base import LinkedEntry
from metasource.router.judge import rank_of

#: What a field's value came to. A ``filled`` field has its value; one that ``varies``
#: has the several values its sources give, each once, as a list. A field that is
#: ``not_applicable`` does not apply to the dataset, by the standard's own rule
#: (``applies_when``), and nothing states it: it has no value to find, and is no gap.
FILLED, NOT_STATED, VARIES, CONFLICT, INVALID, NOT_APPLICABLE = (
    "filled", "not_stated", "varies", "conflict", "invalid", "not_applicable"
)

#: What each value a field's sources gave is to the record (``considered[i]["role"]``):
#: the one it cites — for a field that varies, one per value it holds — another source
#: giving the same value, or a value it does not hold.
CHOSEN, SAME, NOT_TAKEN = "chosen", "same", "not_taken"

#: Statuses that leave a field without its one value, with something to show for it.
#: Each is a gap — a varying field only when its values could not all be listed — and
#: so is a required field with no value, whatever its status.
UNSETTLED = (VARIES, CONFLICT, INVALID)


@dataclass
class FieldValue:
    """One field of the record: its value, and everything needed to check it."""

    field: str
    #: Whether the standard requires the field: an empty required field is a gap.
    required: bool = False
    #: The property the standard groups the field under, if any.
    group: Optional[str] = None
    value: Any = None
    status: str = NOT_STATED
    reason: str = ""                                  # why, when it is not filled
    evidence: List[str] = field(default_factory=list)  # the ledger ids the value came from
    citation: Optional[str] = None                     # the tool call, column or quote span
    match: str = "none"        # is this the right source? the routing's, or the reader's
    support: str = "none"      # computed | quoted | interpreted: how the value follows
    assurance: str = "none"    # the weaker of the two
    #: Every value the evidence offered, chosen or not. One entry when the field was
    #: filled outright; several when sources varied, disagreed, or corroborated.
    considered: List[Dict[str, Any]] = field(default_factory=list)
    #: ``"arbiter"`` when a model settled the field's disagreement; empty when code did,
    #: or nothing was in dispute.
    settled_by: str = ""
    #: The arbiter's verdict when it settled the field: ``choose``, ``same`` or
    #: ``several``. Empty otherwise.
    verdict: str = ""
    #: The registry entries the value is, when an external lookup found them
    #: (:mod:`metasource.external_lookup`): one per value, or per registry giving it.
    identifier: List[LinkedEntry] = field(default_factory=list)
    #: What the external lookup came to for the field — ``linked``, ``added``,
    #: ``confirmed``, ``differs``, ``several``, ``not_found``, ``not_made`` — and what it said. Empty
    #: when the field was not looked up.
    lookup: str = ""
    lookup_note: str = ""

    @property
    def filled(self) -> bool:
        return self.status == FILLED

    @property
    def answered(self) -> bool:
        """Whether the record holds what the sources say: one value, or the several a
        varying field's sources give."""
        return self.filled or (self.status == VARIES and self.value is not None)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field": self.field,
            "required": self.required,
            "group": self.group,
            "value": self.value,
            "status": self.status,
            "reason": self.reason,
            "evidence": list(self.evidence),
            "citation": self.citation,
            "match": self.match,
            "support": self.support,
            "assurance": self.assurance,
            "considered": list(self.considered),
            "settled_by": self.settled_by,
            "verdict": self.verdict,
            # Only a field an external lookup reached says what it came to.
            **({"identifier": [entry.to_dict() for entry in self.identifier]}
               if self.identifier else {}),
            **({"lookup": self.lookup, "lookup_note": self.lookup_note}
               if self.lookup else {}),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FieldValue":
        """A field value read back; one an older version saved, in the current shape
        (:func:`~metasource.old_saved_files.upgrade_field_value`)."""
        data = upgrade_field_value(data)
        return cls(
            field=data["field"],
            required=bool(data.get("required", False)),
            group=data.get("group"),
            value=data.get("value"),
            status=data.get("status", NOT_STATED),
            reason=data.get("reason", ""),
            evidence=list(data.get("evidence") or []),
            citation=data.get("citation"),
            match=data.get("match", "none"),
            support=data.get("support", "none"),
            assurance=data.get("assurance", "none"),
            considered=list(data.get("considered") or []),
            settled_by=data.get("settled_by", ""),
            verdict=data.get("verdict", ""),
            identifier=[LinkedEntry.from_dict(e) for e in data.get("identifier") or []],
            lookup=data.get("lookup", ""),
            lookup_note=data.get("lookup_note", ""),
        )

    @classmethod
    def settled(
        cls,
        path: str,
        *,
        status: str,
        chosen: Optional[Candidate],
        reason: str,
        considered: tuple,
        match: str,
        settled_by: str = "",
        verdict: str = "",
    ) -> "FieldValue":
        """A field value from what an arbiter settled, filled or not.

        Each value considered says what it is to the record (:data:`CHOSEN`, :data:`SAME`,
        :data:`NOT_TAKEN`): the chosen one, any written the same — or all, when the
        arbiter judged them one thing — and the rest.
        """
        if status == VARIES and considered:
            return cls.varying(path, reason=reason, considered=considered,
                               settled_by=settled_by, verdict=verdict)
        return cls(
            field=path,
            value=chosen.value if chosen else None,
            status=status,
            reason=reason,
            evidence=list(chosen.evidence) if chosen else [],
            citation=chosen.citation if chosen else None,
            match=chosen.match if chosen else match,
            support=chosen.support if chosen else "none",
            assurance=chosen.assurance if chosen else "none",
            considered=[
                {**c.to_dict(), "role": _role(c, chosen, same=verdict == "same")}
                for c in considered
            ],
            settled_by=settled_by,
            verdict=verdict,
        )

    @classmethod
    def varying(
        cls, path: str, *, reason: str, considered: tuple, settled_by: str,
        verdict: str = "",
    ) -> "FieldValue":
        """A field whose sources give several values: each value once, in the order
        they were found, every source cited, and graded by the least-backed of them —
        the record holds them all, so it is as sure of them as of the weakest."""
        distinct = best_per_value(considered)
        weakest = min(distinct, key=lambda c: rank_of(c.assurance))
        cited = [id(c) for c in distinct]
        return cls(
            field=path,
            value=[c.value for c in distinct],
            status=VARIES,
            reason=reason,
            evidence=list(dict.fromkeys(e for c in distinct for e in c.evidence)),
            citation="; ".join(dict.fromkeys(c.citation for c in distinct)),
            match=weakest.match,
            support=weakest.support,
            assurance=weakest.assurance,
            # Each value held is credited to its best-backed source; the others giving it
            # are the same value.
            considered=[
                {**c.to_dict(), "role": CHOSEN if id(c) in cited else SAME}
                for c in considered
            ],
            settled_by=settled_by,
            verdict=verdict,
        )


def _role(candidate: Candidate, chosen: Optional[Candidate], *, same: bool) -> str:
    """What one value considered is to a field holding ``chosen``: chosen, the same value
    — written alike, or judged one thing by the arbiter (``same``) — or not taken."""
    if chosen is None:
        return NOT_TAKEN
    if candidate is chosen:
        return CHOSEN
    if same or same_value(candidate.value) == same_value(chosen.value):
        return SAME
    return NOT_TAKEN


def not_taken(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Values considered that the record holds none of: a value that cannot be the
    field's type, or every value of a field in conflict."""
    return [{**entry, "role": NOT_TAKEN} for entry in entries]


@dataclass(frozen=True)
class Gap:
    """A field the record could not fill, and what stands in the way."""

    field: str
    why: str

    def to_dict(self) -> Dict[str, str]:
        return {"field": self.field, "why": self.why}


@dataclass
class GroupRecords:
    """A repeating property's records — a study's conditions — each the values of its
    fields that belong together; where the records were found; and the values the
    sources give for the property without saying which record they belong to."""

    group: str                      # the property's path: method/condition
    #: Where the records were found: ``growth: temp × light``; empty for none found.
    found_in: str = ""
    records: List[Dict[str, FieldValue]] = field(default_factory=list)
    #: Values stated for the property, not for one record: a food the text names.
    shared: Dict[str, FieldValue] = field(default_factory=dict)
    #: Why no record was found in the data, when none was: too many combinations, no
    #: table.
    note: str = ""
    #: Where each record was found, aligned with ``records``: ``["data"]``,
    #: ``["documents"]``, or both.
    sources: List[List[str]] = field(default_factory=list)

    @property
    def name(self) -> str:
        """The property's own name, the last of its path: a record's metadata key."""
        return self.group.split("/")[-1]

    def values(self) -> List[FieldValue]:
        """Every value it holds: each record's, then the shared."""
        return [value for record in self.records for value in record.values()] + list(
            self.shared.values())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "found_in": self.found_in,
            "records": [{path: value.to_dict() for path, value in record.items()}
                        for record in self.records],
            "sources": [list(sources) for sources in self.sources],
            "shared": {path: value.to_dict() for path, value in self.shared.items()},
            **({"note": self.note} if self.note else {}),
        }

    @classmethod
    def from_dict(cls, group: str, data: Dict[str, Any]) -> "GroupRecords":
        return cls(
            group=group, found_in=data.get("found_in", ""),
            records=[{path: FieldValue.from_dict(value) for path, value in record.items()}
                     for record in data.get("records") or []],
            shared={path: FieldValue.from_dict(value)
                    for path, value in (data.get("shared") or {}).items()},
            note=data.get("note", ""),
            sources=[list(sources) for sources in data.get("sources") or []],
        )


def gaps_of(values: Dict[str, FieldValue],
            records: Optional[Dict[str, "GroupRecords"]] = None) -> List[Gap]:
    """What a record could not say: every required field left empty, and every field
    whose evidence did not settle.

    Rule 4, and the reason the record is not validated against the standard's model:
    a validator would reject the record and push toward filling the gap, when the
    gap *is* the finding. In the first labeled bundle two required fields — a DOI and
    a measurement date — are stated nowhere in it.
    """
    gaps: List[Gap] = []
    # A repeating property's shared values are its fields as any field is; each record
    # is a field of its own per record — ``condition[2].temperature`` — its required
    # fields gaps where neither it nor the shared values hold one.
    for group in (records or {}).values():
        values = {**values, **group.shared}
        for number, record in enumerate(group.records, 1):
            for path, value in record.items():
                shared = group.shared.get(path)
                if (value.required and not value.answered
                        and value.status != NOT_APPLICABLE
                        and not (shared is not None and shared.answered)):
                    gaps.append(Gap(f"{group.name}[{number}].{path}",
                                    f"required by the standard, and {value.reason or 'the record holds none'}"))
    for path, value in values.items():
        if value.status == NOT_APPLICABLE:
            continue
        if value.status in UNSETTLED and not value.answered:
            gaps.append(Gap(path, f"{value.status}: {value.reason}"))
        elif value.required and not value.answered:
            gaps.append(Gap(
                path, f"required by the standard, and {value.reason or 'nothing states it'}",
            ))
    return gaps


@dataclass
class MetadataRecord:
    """A filled metadata standard, with the evidence behind it."""

    standard: str
    values: Dict[str, FieldValue] = field(default_factory=dict)
    #: Each repeating property's records, by its path (:class:`GroupRecords`): its fields
    #: are there, not in ``values``.
    records: Dict[str, GroupRecords] = field(default_factory=dict)
    #: The ledger entries the values cite, as dicts — the facts, with the calls that
    #: produced them, kept beside the record rather than left in a process that ended.
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    #: Required fields without a value, and every field that conflicted, could not be
    #: typed, or varied over more values than could be listed. Deliberately not an
    #: exception: the record is *not* validated
    #: against the standard's model, which would reject it and push toward filling the
    #: gap with something plausible.
    gaps: List[Gap] = field(default_factory=list)

    def metadata(self) -> Dict[str, Any]:
        """The plain mapping — the record as a catalogue takes it: each filled field's
        value, and each varying field's values, as a list; each repeating property as a
        list of its records, each its fields' values, and a value stated for it, not a
        record, as a field."""
        plain = {path: v.value for path, v in self.values.items() if v.answered}
        for group in self.records.values():
            plain.update({path: v.value for path, v in group.shared.items() if v.answered})
            listed = [{path: v.value for path, v in record.items() if v.answered}
                      for record in group.records]
            if any(listed):
                plain[group.name] = listed
        return plain

    def coverage(self) -> Dict[str, Any]:
        """How much of the standard was answered — filled with one value, or varying
        over several — and how well backed."""
        by_status: Dict[str, int] = {}
        by_assurance: Dict[str, int] = {}
        counted = [*self.values.values(),
                   *(value for group in self.records.values() for value in group.shared.values())]
        for value in counted:
            by_status[value.status] = by_status.get(value.status, 0) + 1
            if value.answered:
                by_assurance[value.assurance] = by_assurance.get(value.assurance, 0) + 1
        filled = by_status.get(FILLED, 0)
        answered = sum(1 for value in counted if value.answered)
        return {
            "total": len(counted),
            "filled": filled,
            "varies": answered - filled,
            "answered": answered,
            "gaps": len(self.gaps),
            "by_status": by_status,
            "by_assurance": by_assurance,
            # How many records each repeating property holds; their values are counted
            # there, not above, so a study's six conditions are not six times each field.
            **({"records": {group.name: len(group.records) for group in self.records.values()}}
               if self.records else {}),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "standard": self.standard,
            "values": {path: v.to_dict() for path, v in self.values.items()},
            **({"records": {path: group.to_dict() for path, group in self.records.items()}}
               if self.records else {}),
            "gaps": [gap.to_dict() for gap in self.gaps],
            "coverage": self.coverage(),
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MetadataRecord":
        """A record read back; one an older version saved, in the current shape
        (:func:`~metasource.old_saved_files.upgrade_record`)."""
        data = upgrade_record(data)
        return cls(
            standard=data["standard"],
            values={
                path: FieldValue.from_dict(value)
                for path, value in (data.get("values") or {}).items()
            },
            records={path: GroupRecords.from_dict(path, group)
                     for path, group in (data.get("records") or {}).items()},
            evidence=list(data.get("evidence") or []),
            gaps=[Gap(g["field"], g["why"]) for g in (data.get("gaps") or [])],
        )

    def save(self, path: Path) -> Path:
        """Write this record as JSON, for a later :meth:`load`."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1, default=str))
        return path

    @classmethod
    def load(cls, path: Path) -> "MetadataRecord":
        return cls.from_dict(json.loads(Path(path).read_text()))

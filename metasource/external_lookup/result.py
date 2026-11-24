"""The artifact external lookup produces: what the registries said about a record.

One entry per field the standard looks up (:class:`LookedUpField`): what the record
states, what the registries give, the links to the entries that is, and what the two
came to (:data:`OUTCOMES`). The record itself is not copied in, nor changed: it is the
extraction's, saved on its own. The final record joins the two
(:func:`~metasource.external_lookup.final.final_record`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from metasource.extract.record import FieldValue
from metasource.old_saved_files import upgrade_looked_up_field, upgrade_lookups
from metasource.registries.base import LinkedEntry

#: What a lookup came to for a field:
#:
#: - ``linked`` — the field's own value is an entry, now linked to it;
#: - ``added`` — the record left the field empty, and the registries give it;
#: - ``confirmed`` — the record states what the registries give;
#: - ``differs`` — the record states something else, kept and flagged;
#: - ``several`` — several entries, or registries giving different values: none chosen;
#: - ``not_found`` — no registry holds an entry giving it;
#: - ``not_made`` — nothing to look up, or no registry could be reached.
LINKED, ADDED, CONFIRMED, DIFFERS, SEVERAL, NOT_FOUND, NOT_MADE = (
    "linked", "added", "confirmed", "differs", "several", "not_found", "not_made"
)
OUTCOMES = (LINKED, ADDED, CONFIRMED, DIFFERS, SEVERAL, NOT_FOUND, NOT_MADE)

@dataclass
class LookedUpField:
    """One field the standard looks up: what the record states, what the registries
    give, and what the two came to."""

    field: str
    outcome: str
    #: What the outcome rests on, in a sentence: the registry's name for a linked value,
    #: the value it gives for one that differs, why nothing was found.
    note: str = ""
    #: The field whose value was asked about — the field itself, for one whose own value
    #: is linked — and the part of the entry it takes.
    source: str = ""
    take: str = ""
    #: The registries, tier by tier, as people write them.
    registries: str = ""
    #: The record's value for the field, as extraction left it; ``None`` when empty.
    stated: Any = None
    #: What the registries give the field, as a field value: its value, citation,
    #: grade, and every value the registries offered.
    found: FieldValue = field(default_factory=lambda: FieldValue(""))
    #: The entries the value is, for ``linked``, ``added`` and ``confirmed``.
    identifier: List[LinkedEntry] = field(default_factory=list)
    #: Each record the registries gave: the query, where, its id, link, name and status.
    entries: List[Dict[str, str]] = field(default_factory=list)

    @property
    def links_own_value(self) -> bool:
        return self.source == self.field

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field": self.field,
            "outcome": self.outcome,
            "note": self.note,
            "from": self.source,
            "take": self.take,
            "registries": self.registries,
            "stated": self.stated,
            "identifier": [entry.to_dict() for entry in self.identifier],
            "found": self.found.to_dict(),
            "entries": list(self.entries),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LookedUpField":
        """A field's lookup read back; one an older version saved, in the current shape
        (:func:`~metasource.old_saved_files.upgrade_looked_up_field`)."""
        data = upgrade_looked_up_field(data)
        return cls(
            field=data["field"],
            outcome=data.get("outcome", NOT_MADE),
            note=data.get("note", ""),
            source=data.get("from", ""),
            take=data.get("take", ""),
            registries=data.get("registries", ""),
            stated=data.get("stated"),
            found=FieldValue.from_dict(data.get("found") or {"field": data["field"]}),
            identifier=[LinkedEntry.from_dict(e) for e in data.get("identifier") or []],
            entries=list(data.get("entries") or []),
        )


@dataclass
class ExternalLookups:
    """What the registries said about one record, field by field, with the evidence."""

    standard: str
    fields: Dict[str, LookedUpField] = field(default_factory=dict)
    #: The ledger entries of the lookups made: each registry asked, the query, the
    #: edition, and the records it gave.
    evidence: List[Dict[str, Any]] = field(default_factory=list)

    def coverage(self) -> Dict[str, Any]:
        """How many fields were looked up, and what each came to."""
        by_outcome: Dict[str, int] = {}
        for looked in self.fields.values():
            by_outcome[looked.outcome] = by_outcome.get(looked.outcome, 0) + 1
        return {"looked_up": len(self.fields),
                "by_outcome": {o: by_outcome[o] for o in OUTCOMES if o in by_outcome}}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "standard": self.standard,
            "coverage": self.coverage(),
            "fields": {path: looked.to_dict() for path, looked in self.fields.items()},
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExternalLookups":
        data = upgrade_lookups(data)
        return cls(
            standard=data["standard"],
            fields={path: LookedUpField.from_dict(looked)
                    for path, looked in (data.get("fields") or {}).items()},
            evidence=list(data.get("evidence") or []),
        )

    def save(self, path: Path) -> Path:
        """Write these lookups as JSON, for a later :meth:`load`."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1, default=str))
        return path

    @classmethod
    def load(cls, path: Path) -> "ExternalLookups":
        return cls.from_dict(json.loads(Path(path).read_text()))


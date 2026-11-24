"""The final record: what the files say, with what the registries added.

The product a run hands over. Each field is the extracted record's, unless the external
lookup added it: then it is the registries' value, cited to them. Each field the lookup
reached says what it came to and carries the links to the entries its value is. What
it holds is each field's outcome only: the values considered and the evidence behind
them stay in the stage files — the extracted record and the lookups — so the final
record is not a second copy of either.

A run without lookups has a final record too: the extracted record's outcomes, so the
product is the same file whichever stages ran.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Dict, Optional

from metasource.extract.record import FieldValue, MetadataRecord, gaps_of
from metasource.external_lookup.result import ADDED, CONFIRMED, LINKED, ExternalLookups


def final_record(
    extracted: MetadataRecord, lookups: Optional[ExternalLookups] = None,
) -> MetadataRecord:
    """``extracted``, with what ``lookups`` found for its fields, each field's outcome
    only; its gaps are what is left once the registries added theirs."""
    values: Dict[str, FieldValue] = {}
    for path, value in extracted.values.items():
        final = replace(value, considered=[], evidence=[])
        looked = lookups.fields.get(path) if lookups is not None else None
        if looked is not None:
            if looked.outcome == ADDED:
                final = replace(looked.found, field=path, required=value.required,
                                group=value.group, considered=[], evidence=[])
            final.identifier = (list(looked.identifier)
                                if looked.outcome in (LINKED, ADDED, CONFIRMED) else [])
            final.lookup, final.lookup_note = looked.outcome, looked.note
        values[path] = final
    # A repeating property's records are extraction's alone: no field of a record is
    # looked up, so each is carried over, its outcomes only.
    records = {
        path: replace(group,
                      records=[{name: _outcome(value) for name, value in record.items()}
                               for record in group.records],
                      shared={name: _outcome(value) for name, value in group.shared.items()})
        for path, group in extracted.records.items()
    }
    return MetadataRecord(extracted.standard, values, records=records, evidence=[],
                          gaps=gaps_of(values, records))


def _outcome(value: FieldValue) -> FieldValue:
    """A field's outcome, without the values considered and the evidence behind it."""
    return replace(value, considered=[], evidence=[])

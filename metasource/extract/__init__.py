"""Extraction: a routed field plan, read into a record that cites its evidence.

The third stage of the field-driven path. Routing decided *where* every field is
answered; this reads those sources and nothing else, so a value in the record can
always be traced back to the call or the sentence it came from.

The layers, in the order a field passes through them:

=========================================  =====================================================
:mod:`~metasource.extract.bundle`          open the bundle's tables and documents for tools
:mod:`~metasource.extract.values`          read each routed source: run the tool, read the
                                           column, record the sentences a value was read in
:mod:`~metasource.extract.rules`           arity, type and support — what the record says when
                                           the evidence is not clean
:mod:`~metasource.extract.arbiter`         settle sources that disagree, in code, then by a
                                           model for what code could not; the open seam
:mod:`~metasource.extract.record`          the artifact: values, evidence, gaps, routing
=========================================  =====================================================

The one reading that needs a model, a value stated in prose, is done by the router's
passage reader, which has the passage in view. The one model extraction may run is the
arbiter's, and only for values code could not settle. The one service outside the
deposit it asks nothing: public registries are asked after it, about the record
(:mod:`metasource.external_lookup`).

Three things it will not do. It will not read files that changed since the catalog
was made (:class:`~metasource.extract.extract.FilesChanged`), it will not extract from a
routing no judge decided (:class:`~metasource.extract.extract.UnjudgedRouting`), and it
will not fill a field
the evidence does not fill: a field nothing states, a field whose column holds several
values, a field whose sources disagree and a value that cannot be its type all end up
null. A required field left null, and every field that varies, conflicts or cannot be
its type, is kept in the record's :attr:`~metasource.extract.record.MetadataRecord.gaps`
with what stands in the way.
"""

from metasource.extract.arbiter import (
    Arbiter,
    ByAssurance,
    Candidate,
    LLMArbiter,
    Settlement,
    same_value,
)
from metasource.extract.bundle import OpenBundle, open_bundle
from metasource.extract.extract import (
    FilesChanged, PlanWithoutValues, UnjudgedRouting, extract_fields,
)
from metasource.extract.record import FieldValue, Gap, MetadataRecord, gaps_of
from metasource.extract.rules import SUPPORT_GRADE, assurance, holds_many, support_of, to_field_type
from metasource.extract.values import (
    CLASSIFIED, COMPUTED, INTERPRETED, LOOKED_UP, QUOTED, Quote, QuotedValue, SourceValue,
)

__all__ = [
    "Arbiter",
    "ByAssurance",
    "CLASSIFIED",
    "COMPUTED",
    "Candidate",
    "FieldValue",
    "FilesChanged",
    "Gap",
    "gaps_of",
    "INTERPRETED",
    "LLMArbiter",
    "LOOKED_UP",
    "MetadataRecord",
    "OpenBundle",
    "PlanWithoutValues",
    "QUOTED",
    "Quote",
    "QuotedValue",
    "SUPPORT_GRADE",
    "Settlement",
    "SourceValue",
    "UnjudgedRouting",
    "assurance",
    "extract_fields",
    "holds_many",
    "open_bundle",
    "same_value",
    "support_of",
    "to_field_type",
]

"""Field-driven routing (see docs/development/notes/routing-sources.md).

Fills a metadata standard field by field: take the standard's fields
(:func:`~metasource.standards.read_standard`), route each to the source that can answer
it, then extract from those candidates only. This package holds the modality-agnostic
router machinery; the sources it routes over are :class:`~metasource.context.Searchable`
contexts.

The layers, in the order a field passes through them:

========================================  ======================================================
:mod:`~metasource.router.catalog`         resolve each column's meaning from the bundle
:mod:`~metasource.router.route`           route each field to its source
:mod:`~metasource.router.type_fit`        grade whether type and units fit the field
:mod:`~metasource.router.tool_matcher`    judge: decide which fields a tool computes
:mod:`~metasource.router.column_matcher`  judge: match fields and tool arguments to columns
:mod:`~metasource.router.passage_reader`  judge: read passages for the fields they state
========================================  ======================================================

Type fit and the judges exist because ranking alone over-answers: BM25's only reject
rule is a non-empty score. Type fit is deterministic but blunt, so it only lowers
confidence and never removes a candidate; a judge is a model and may be wrong, so its
every answer is
refereed by code.
"""

from metasource.router.catalog import (
    CachedProseReader,
    Catalog,
    Claim,
    ClaimArbiter,
    ClaimComparer,
    LLMClaimArbiter,
    LLMClaimComparer,
    LLMProseReader,
    ProseReader,
    ReadResult,
    ResolvedColumn,
    Ruling,
    looks_like_dictionary,
    resolve_bundle,
    resolve_catalog,
)
from metasource.router.bundle import NONE, Bundle, ResolvedBundle, discover_bundle, select
from metasource.router.display import (
    catalog_conflicts,
    catalog_overview,
    catalog_summary,
    render_catalog,
)
from metasource.router.column_matcher import (
    ColumnGroup,
    ColumnMatcher,
    LLMColumnMatcher,
    merge_columns,
)
from metasource.router.judge import Verdict, candidate_ref
from metasource.router.passage_reader import LLMPassageReader, PassageReader
from metasource.router.route import (
    DescribedRecord,
    FieldPlan,
    FieldRouting,
    StatedValue,
    route_fields,
)
from metasource.router.tool_matcher import LLMToolMatcher, ToolMatcher
from metasource.router.type_fit import argument_mismatch, mismatch, mismatches, variations

__all__ = [
    "NONE",
    "Bundle",
    "ResolvedBundle",
    "discover_bundle",
    "select",
    "CachedProseReader",
    "Catalog",
    "DescribedRecord",
    "FieldPlan",
    "FieldRouting",
    "StatedValue",
    "ColumnGroup",
    "ColumnMatcher",
    "LLMColumnMatcher",
    "LLMPassageReader",
    "LLMToolMatcher",
    "PassageReader",
    "ToolMatcher",
    "merge_columns",
    "Claim",
    "ClaimArbiter",
    "ClaimComparer",
    "LLMClaimArbiter",
    "LLMClaimComparer",
    "LLMProseReader",
    "ProseReader",
    "ReadResult",
    "ResolvedColumn",
    "Ruling",
    "Verdict",
    "candidate_ref",
    "catalog_conflicts",
    "catalog_overview",
    "catalog_summary",
    "looks_like_dictionary",
    "render_catalog",
    "resolve_bundle",
    "resolve_catalog",
    "route_fields",
    "argument_mismatch",
    "mismatch",
    "mismatches",
    "variations",
]

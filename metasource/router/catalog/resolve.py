"""Resolution: gather every candidate for every column of a bundle, read what the
codebooks leave unresolved, compare and decide.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple


from metasource.context.base_context import (
    ExecutionContext,
    TabularContext,
)
from metasource.context.text_context import TextContext
from metasource import thresholds
from metasource.router.licence import is_licence_file
from metasource.router.catalog.columns import (
    CONTESTED,
    Catalog,
    ResolvedColumn,
    _match_key,
    _read_key,
)
from metasource.router.catalog.evidence import (
    _Candidate,
    _ColumnEvidence,
    _DocResource,
    _TableEvidence,
    _doc_resources,
    _split_by_passages,
)
from metasource.router.catalog.dictionaries import (
    _as_dictionary,
    _as_text_codebook,
    _codebook_candidates,
)
from metasource.router.catalog.prose import (
    ProseReader,
    _batch_prose_reads,
    _read_candidate,
)
from metasource.router.catalog.value_profile import _value_profile
from metasource.router.catalog.claims import (
    ClaimArbiter,
    ClaimComparer,
    _compare_claims,
)
from metasource.router.catalog.decide import _decide


def _gather_table(
    target: TabularContext,
    resource: str,
    sources: List[ExecutionContext],
    vocabulary: Optional[List[str]] = None,
) -> _TableEvidence:
    """Gather one table's candidates from the deterministic tiers only (codebook tables
    and text codebooks) — no reader. The reader pass adds candidates afterwards,
    and only to the columns this leaves without any (:func:`_read_residuals`).

    ``vocabulary`` is the set of column names a source is judged against when deciding
    whether it is a codebook, table or text. It defaults to this table's own columns;
    :func:`resolve_bundle` passes the whole bundle's columns instead, so **one codebook
    describing every table is recognised at each of them**. Without that, a bundle-wide
    codebook is mostly *other* tables' names from any single table's point of view and
    falls under the key precision floor.
    """
    resource = resource or target.resources[0]
    info = target.get_resource_info(resource)
    frame = target.read_resource(resource, limit=thresholds.current().catalog_profile_sample)

    vocabulary = vocabulary or info.field_names
    docs = [src for src in sources if isinstance(src, TextContext)]
    dictionaries = [
        d
        for d in (
            *(_as_dictionary(src, vocabulary) for src in sources if isinstance(src, TabularContext)),
            *(_as_text_codebook(doc, r, vocabulary) for doc in docs for r in doc.resources),
        )
        if d is not None
    ]

    columns: List[_ColumnEvidence] = []
    for f in info.fields:
        profile = _value_profile(frame[f.name]) if f.name in frame.columns else {"numeric": False}
        columns.append(_ColumnEvidence(
            f.name, f.dtype, profile,
            _codebook_candidates(f.name, dictionaries),
        ))
    return _TableEvidence(resource, columns, docs)


def _read_all(
    residual: List[Tuple[str, str]], sources: List[_DocResource], reader: ProseReader
) -> Dict[str, List[_Candidate]]:
    """Read-all path: **skip retrieval**, read every passage of each file for *all*
    residual columns, one call per passage.

    Retrieval by column token fails on narrative that never uses the literal name
    ("oxygen debt" for ``EPOC``, "the fish's mass" for ``mass``). For a file with few
    enough passages this is unnecessary and harmful: give the reader all of the text
    and the full column list, and a column is read even if its name never appears
    verbatim. A README fits one passage, so it costs one call.

    ``sources`` are the files that individually qualify (:func:`_split_by_passages`), so
    a long neighbour in the same bundle does not drag them onto the localized path.
    """
    out: Dict[str, List[_Candidate]] = {}
    for source in sources:
        for start, text in source.passages():
            results = reader.read_many(columns=residual, chunk=text)
            for name, result in results.items():
                out.setdefault(name, []).append(
                    _read_candidate(result, name, source.resource, start, text)
                )
    return out


def _localized_reads(
    residual: List[Tuple[str, str]], sources: List[_DocResource], reader: ProseReader
) -> Dict[str, List[_Candidate]]:
    """Long-doc path: **localize** each column's definition, then read only those spans.

    A manuscript cannot be handed to the reader whole (cost, and the definition is a
    needle in many pages), so the definition must be found first. Today this is token
    BM25 retrieval (:func:`_batch_prose_reads`), its hits packed into a few passages —
    cheap, but it misses a definition phrased without the column's literal name.

    Deferred (sketch): a stronger localizer for a manuscript —
      * embedding retrieval with the query expanded by dtype and the value profile, so a
        column whose name never appears verbatim is still placed;
      * a heading-aware pass (the markdown chunker already carries section headings) to
        prefer a "Variables"/"Methods" section;
      * optionally a cheap first LLM pass over section headings to route columns to
        sections before the (expensive) read.
    Until then the token retriever is the honest, limited stand-in.
    """
    # TODO(long-doc): embedding/heading localization + query expansion; see docstring.
    return _batch_prose_reads(residual, sources, reader)


def _read_residuals(
    tables: List[_TableEvidence], docs: List[TextContext], reader: ProseReader
) -> None:
    """Run ``reader`` **only on the columns the deterministic tiers left without a
    candidate**, once for the whole bundle, and add the reads to ``tables`` in place.

    Residual gating keeps an expensive reader off columns a codebook or glossary already
    resolved. The bundle-level hoist unions every table's residual columns (deduped by
    name — a prose read depends on the name and the docs, not the table) into a single
    pass, so a document is read once for the whole bundle.

    The read path is chosen **per file**, not per bundle: each file with few enough
    passages is read **in full** (:func:`_read_all`, no retrieval, so a column whose name
    never appears verbatim is still read), and only the files that are genuinely long
    are **localized** (:func:`_localized_reads`). Both sets contribute, so a README
    sitting beside a manuscript keeps the high-recall path it qualifies for. The reads become
    the column's only candidates (it had none, by definition), its value profile still
    refereeing them when the column is decided.
    """
    residual: List[Tuple[str, str]] = []
    seen: set = set()
    for t in tables:
        for col in t.columns:
            # Dedupe on the *normalized* name. The same variable is spelled
            # differently from table to table ('nitrate' / 'Nitrate ' / 'ID' / 'id'),
            # and a document defines it once — so reading each spelling separately
            # both wastes calls and leaves the odd spelling unresolved.
            key = _read_key(col.name)
            if not col.candidates and key not in seen:
                seen.add(key)
                residual.append((_match_key(col.name), col.dtype))
    if not residual:
        return
    # A licence file describes no column (:mod:`metasource.router.licence`).
    read_all, localize = _split_by_passages(
        [source for source in _doc_resources(docs) if not is_licence_file(source.resource)]
    )
    # Full reads, then localized ones: the order claims are listed in, which decides
    # nothing. Keyed on the normalized name, so a read reaches every spelling.
    by_key: Dict[str, List[_Candidate]] = {}
    for name, candidates in (
        *_read_all(residual, read_all, reader).items(),
        *_localized_reads(residual, localize, reader).items(),
    ):
        by_key.setdefault(_read_key(name), []).extend(candidates)
    for t in tables:
        for col in t.columns:
            if not col.candidates:
                col.candidates = list(by_key.get(_read_key(col.name), ()))


def resolve_catalog(
    target: TabularContext,
    resource: str = "",
    sources: Optional[List[ExecutionContext]] = None,
    prose_reader: Optional[ProseReader] = None,
    claim_comparer: Optional[ClaimComparer] = None,
    claim_arbiter: Optional[ClaimArbiter] = None,
) -> Catalog:
    """Enrich ``target``'s columns with meanings harvested from ``sources``.

    ``sources`` are the other resources in the bundle — data dictionaries and
    description documents — each auto-classified: a tabular source that keys the
    target's columns is parsed as a dictionary; a text source's glossaries that key
    them are parsed as a text codebook. The target's own values are profiled, which
    claims no meaning but cross-checks every link that is made. An optional ``prose_reader`` reads the still-unresolved columns
    (residual gating; see :func:`_read_residuals`). An optional ``claim_comparer``
    decides which differently worded claims about a column mean the same; without
    one, only identical wording agrees. An optional ``claim_arbiter`` settles the
    columns left contested; without one they stay contested.
    """
    table = _gather_table(target, resource, sources or [])
    return Catalog(
        resource=table.resource,
        columns=_resolve_tables(
            [table], table.docs, prose_reader, claim_comparer, claim_arbiter
        ),
    )


def resolve_bundle(
    targets: List[TabularContext],
    sources: Optional[List[ExecutionContext]] = None,
    prose_reader: Optional[ProseReader] = None,
    claim_comparer: Optional[ClaimComparer] = None,
    claim_arbiter: Optional[ClaimArbiter] = None,
) -> Catalog:
    """Resolve several data tables into one catalog spanning all their columns.

    A real repository is many tables — the fields of one schema are answered by
    columns in *different* tables (a dataset table, a measurement table, a taxonomy
    table). This resolves each target's columns deterministically (described from
    ``sources`` — codebooks and documents — and cross-checked against its own values),
    then, if a ``prose_reader`` is given, reads **all tables' residual columns in one
    hoisted pass** before concatenating into a single catalog. Because every
    :class:`ResolvedColumn` keeps its ``resource``, the router ranks a field against
    every table's columns at once and the compiler groups extraction by table.

    The auxiliary ``sources`` (codebooks, documents) are offered to *every* target, so
    a shared codebook resolves the columns it covers wherever they live. A column
    name may legitimately occur in two tables; each is resolved on its own values, so
    lookups that need to disambiguate use :meth:`Catalog.find` with the resource.
    """
    sources = sources or []
    # A codebook for the bundle is judged against the bundle's columns, not each
    # table's — see _gather_table.
    vocabulary = [
        name
        for t in targets
        for name in t.get_resource_info(t.resources[0]).field_names
    ]
    tables = [_gather_table(t, "", sources, vocabulary) for t in targets]
    docs = [src for src in sources if isinstance(src, TextContext)]
    resource = targets[0].resources[0] if targets else ""
    return Catalog(
        resource=resource,
        columns=_resolve_tables(tables, docs, prose_reader, claim_comparer, claim_arbiter),
    )


def _resolve_tables(
    tables: List[_TableEvidence],
    docs: List[TextContext],
    reader: Optional[ProseReader],
    comparer: Optional[ClaimComparer],
    arbiter: Optional[ClaimArbiter] = None,
) -> List[ResolvedColumn]:
    """Read the residual columns, compare every column's claims, decide each, then put
    the columns left contested to the arbiter.

    Reading, comparing and arbitrating are each one hoisted pass over the whole bundle,
    so an LLM behind any of them is called per passage or once, never per column or
    per table.
    """
    if reader is not None:
        _read_residuals(tables, docs, reader)
    _compare_claims(tables, comparer or ClaimComparer())
    evidence = [(t.resource, col) for t in tables for col in t.columns]
    decided = [_decide(resource, col) for resource, col in evidence]
    contested = [i for i, column in enumerate(decided) if column.link_method == CONTESTED]
    if arbiter is not None and contested:
        rulings = arbiter.settle_many(columns=[decided[i] for i in contested])
        for i, ruling in zip(contested, rulings):
            decided[i] = _decide(*evidence[i], ruling)
    return decided

"""Opening a resolved bundle so its values can be read — through the tool layer.

Routing reads the bundle by searching it: the catalog for columns, the documents for
passages. Extraction reads it for *values*, and a value must be traceable to the call
that produced it, so everything extraction reads goes through a tool
(:mod:`metasource.tools`) and lands in the evidence ledger
(:mod:`metasource.provenance`).

A tool reaches its source through a registered context key, and a bundle is two kinds
of source at once: tables and documents. The executor's one-context assumption is
exactly what made this impossible before — a bundle opened as tables had no documents
to quote and one opened as documents had no columns to read. So :func:`open_bundle`
registers **both**, under keys of their own, and hands back the pair.

Its codebooks are opened too, apart from the tables: a value read in a column's
description is cited to the data dictionary's row that states it, and read from there
(:func:`~metasource.tools.tabular.rows.read_row`), while a tool computing a field from
the data runs on the data's tables and no others.

The keys are fresh per run and released at the end, so two runs in one process share
neither a result cache nor an evidence ledger.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator, List, Optional

from metasource.context import TextContext, create_context
from metasource.context.base_context import TabularContext
from metasource.provenance import EvidenceEntry, get_evidence
from metasource.router import Catalog, ResolvedBundle
from metasource.tools.base import register_context, unregister_context


@dataclass(frozen=True)
class OpenBundle:
    """A bundle's tables and documents, both registered for tools.

    ``tables``, ``documents`` and ``codebooks`` are ``None`` when the bundle has none —
    a resolution routed with ``--search-doc none`` carries no documents, and a field
    routed to a quote in one of them then has nothing to read. ``catalog`` is what the
    resolution says each column means.
    """

    tables: Optional[TabularContext]
    documents: Optional[TextContext]
    tables_key: str
    documents_key: str
    catalog: Optional[Catalog] = None
    #: The data dictionaries the catalog was resolved against, when there are any.
    codebooks: Optional[TabularContext] = None
    codebooks_key: str = ""

    def evidence(self) -> List[EvidenceEntry]:
        """Every fact the run has produced, read from every context, in the order
        produced."""
        return (get_evidence(self.tables_key) + get_evidence(self.documents_key)
                + (get_evidence(self.codebooks_key) if self.codebooks_key else []))


@contextmanager
def open_bundle(resolved: ResolvedBundle) -> Iterator[OpenBundle]:
    """Open ``resolved``'s tables and documents for the duration of a block.

    Resources are named by file stem in both contexts, which is the name the catalog
    records for a column's table and the router records for a quote's document — so a
    routing's ``resource`` names a resource here without translation.
    """
    run = uuid.uuid4().hex[:8]
    tables_key, documents_key = f"extract_tables_{run}", f"extract_docs_{run}"
    codebooks_key = f"extract_codebooks_{run}"

    tables: Optional[Any] = None
    documents: Optional[Any] = None
    codebooks: Optional[Any] = None
    if resolved.tables:
        tables = create_context(
            {path.stem: str(path) for path in resolved.tables}, name="tables"
        )
        register_context(tables_key, tables)
    if resolved.documents:
        documents = TextContext(
            {path.stem: str(path) for path in resolved.documents}, name="documents"
        )
        register_context(documents_key, documents)
    if resolved.codebooks:
        codebooks = create_context(
            {path.stem: str(path) for path in resolved.codebooks}, name="codebooks"
        )
        register_context(codebooks_key, codebooks)

    try:
        yield OpenBundle(tables, documents, tables_key, documents_key, resolved.catalog,
                         codebooks, codebooks_key)
    finally:
        unregister_context(tables_key)
        unregister_context(documents_key)
        unregister_context(codebooks_key)

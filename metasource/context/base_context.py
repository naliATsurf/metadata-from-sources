"""
ExecutionContext Base Classes and Models.

This module defines the abstract base class for all execution contexts and
common data models used across the system.

The ExecutionContext abstraction is one interface to a dataset's files, whatever
they hold: tables (CSV, SQLite, spreadsheets) or documents (plain text, Markdown,
PDF).

The class hierarchy separates the universal contract from modality-specific
data access:

- ``ExecutionContext``: what every source can answer — which resources exist,
  and their basic properties (``ResourceInfo``).
- ``TabularContext``: adds row/column access (``read_resource`` returning a
  ``pd.DataFrame``). Implemented by CSV and SQLite contexts.
- ``TextContext`` (see ``text_context.py``): adds document access
  (``read_text``, ``iter_chunks``, ``search``).

Tools that need a specific access style gate on the subclass
(``isinstance(ctx, TabularContext)``) rather than assuming every context is
tabular.
"""

import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd


class ContextType(str, Enum):
    """Enumeration of supported execution context types."""

    SINGLE_CSV = "single_csv"
    MULTI_CSV = "multi_csv"
    TEXT = "text"
    SQLITE = "sqlite"
    UNKNOWN = "unknown"


@dataclass
class FieldInfo:
    """Information about a single field within a resource."""

    name: str
    dtype: str
    nullable: bool = True
    is_primary_key: bool = False
    is_foreign_key: bool = False
    foreign_key_reference: Optional[str] = None  # "resource.field" format
    description: Optional[str] = None
    sample_values: List[Any] = field(default_factory=list)


@dataclass
class ResourceInfo:
    """
    Modality-agnostic information about a single resource.

    Holds only what every source can report. Modality-specific metadata lives
    on subclasses (:class:`TabularResourceInfo`, :class:`TextResourceInfo`).
    """

    name: str
    item_count: Optional[int] = None  # rows, chunks, records, ...
    location: Optional[str] = None  # for file-based or URL-based resources
    size_in_bytes: Optional[int] = None
    description: Optional[str] = None


@dataclass
class TabularResourceInfo(ResourceInfo):
    """Resource metadata for row/column sources (CSV, SQLite)."""

    fields: List[FieldInfo] = field(default_factory=list)
    primary_key: Optional[Union[str, List[str]]] = None

    @property
    def field_names(self) -> List[str]:
        return [f.name for f in self.fields]


@dataclass
class TextResourceInfo(ResourceInfo):
    """Resource metadata for free-text documents (plain text, Markdown)."""

    char_count: Optional[int] = None
    word_count: Optional[int] = None
    line_count: Optional[int] = None
    language: Optional[str] = None
    encoding: Optional[str] = None


class ExecutionContext(ABC):
    """
    Abstract base class for all execution contexts.

    Holds only the modality-agnostic contract: resource inventory and resource
    metadata. Data access methods live on modality-specific subclasses such as
    :class:`TabularContext`.
    """

    def __init__(self, name: str = "context", description: Optional[str] = None):
        self._name = name
        self._description = description
        self._resource_cache: Dict[str, ResourceInfo] = {}

    @property
    @abstractmethod
    def context_type(self) -> ContextType:
        """Return the type of this context."""
        pass

    @property
    @abstractmethod
    def resources(self) -> List[str]:
        """Return list of resource names in this context."""
        pass

    @abstractmethod
    def _load_resource_info(self, resource: str) -> ResourceInfo:
        """Load metadata for a specific resource."""
        pass

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> Optional[str]:
        return self._description

    def get_resource_info(self, resource: str) -> ResourceInfo:
        if resource not in self.resources:
            raise ValueError(
                f"Resource '{resource}' not found. Available: {self.resources}"
            )

        if resource not in self._resource_cache:
            self._resource_cache[resource] = self._load_resource_info(resource)

        return self._resource_cache[resource]

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"name='{self.name}', "
            f"resources={self.resources}, "
            f"context_type='{self.context_type.value}')"
        )

    def __str__(self) -> str:
        resource_info = (
            f"{len(self.resources)} resource(s)"
            if len(self.resources) != 1
            else self.resources[0]
        )
        return f"{self.name} ({self.context_type.value}: {resource_info})"


# ---------------------------------------------------------------------------
# Searchable — the capability the field-driven router routes over
#
# See docs/development/notes/routing-sources.md. Search returns *pointers*, not
# values: a column a computation then runs on (tabular), or a span an extractor
# then quotes (text). Ranking is BM25 over the candidate documents (columns or
# chunks) — a strong, deterministic, dependency-free lexical baseline. It is the
# seam a dense/embedding scorer replaces for the narrative fields (planned in
# docs/development/plans/semantic-search.md); staying lexical keeps the results replayable, which the
# assurance grade depends on.
# ---------------------------------------------------------------------------


@dataclass
class EvidenceRef:
    """A candidate location that could answer a field's query.

    ``kind`` carries the assurance distinction — ``computed_column`` >
    ``verified_span`` > ``quoted_span`` — and ``locator`` is a column name
    (tabular) or a ``(start, end)`` char span (text).

    ``match`` is set once the router has graded the candidate as a source for a field:
    is it the right source? high | medium | low | none. A search result has none.

    ``matched_terms`` are the query's words the candidate shares, which ``score`` was
    computed from: why a word search ranked it. Empty for one no search ranked.
    """

    resource: str
    locator: Any
    kind: str
    snippet: str
    score: float
    match: str = ""
    matched_terms: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "resource": self.resource,
            "locator": self.locator,
            "kind": self.kind,
            "snippet": self.snippet,
            "score": round(self.score, 4),
        }
        if self.match:
            out["match"] = self.match
        if self.matched_terms:
            out["matched_terms"] = list(self.matched_terms)
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EvidenceRef":
        """Rebuild a ref from :meth:`to_dict`'s output.

        A span locator is a ``(start, end)`` tuple that JSON stores as a list; it is
        restored as a tuple, because the span is compared and hashed as one wherever
        a candidate is deduplicated.
        """
        locator = data["locator"]
        if isinstance(locator, list) and len(locator) == 2:
            locator = tuple(locator)
        return cls(
            resource=data["resource"],
            locator=locator,
            kind=data["kind"],
            snippet=data.get("snippet", ""),
            score=float(data.get("score") or 0.0),
            match=data.get("match", ""),
            matched_terms=tuple(data.get("matched_terms") or ()),
        )


_TOKEN_RE = re.compile(r"[a-z0-9]+")

# A small English stop list. It is the noise gate on the query side: a field
# description is a sentence ("How the data was collected"), and without this a
# chunk matching only "the"/"for" would surface. Kept deliberately small; the
# real discrimination comes from BM25's idf.
_STOPWORDS = frozenset(
    """a an and are as at be been by for from had has have in into is it its of on
    or over per that the their then there these this those to under was were what
    when where which who will with within you your our we they he she""".split()
)


def tokenize(text: str) -> List[str]:
    """Lowercase alphanumeric tokens."""
    return _TOKEN_RE.findall((text or "").lower())


def content_terms(query: str) -> List[str]:
    """Query tokens with stop words removed — the terms worth matching on."""
    return [t for t in tokenize(query) if t not in _STOPWORDS]


def bm25_scores(
    query_terms: List[str],
    docs: List[List[str]],
    k1: float = 1.5,
    b: float = 0.75,
) -> List[float]:
    """Okapi BM25 score of each tokenized document against the query.

    Rewards rare, discriminative terms (idf) and term frequency, normalized for
    document length. Deterministic and dependency-free. A document sharing no
    query term scores 0 — which is how an opaque column (``la``) against a
    semantic query (``latitude``) abstains, the semantic gap catalog resolution
    closes. Returned scores are aligned with ``docs``.
    """
    n = len(docs)
    query_set = set(query_terms)
    if n == 0 or not query_set:
        return [0.0] * n

    counters = [Counter(d) for d in docs]
    lengths = [len(d) for d in docs]
    avgdl = sum(lengths) / n or 1.0

    df: Dict[str, int] = {}
    for counter in counters:
        for term in counter:
            df[term] = df.get(term, 0) + 1

    scores: List[float] = []
    for counter, length in zip(counters, lengths):
        score = 0.0
        for term in query_set:
            freq = counter.get(term, 0)
            if not freq:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * (freq * (k1 + 1)) / (
                freq + k1 * (1 - b + b * length / avgdl)
            )
        scores.append(score)
    return scores


class Searchable(ExecutionContext):
    """Capability: locate candidate evidence for a query.

    A context is ``Searchable`` when it can rank its own contents against a
    field's information need and return :class:`EvidenceRef` pointers. Each
    modality implements it differently — a table matches the query against its
    column catalog, a document against its text — but tools gate on the one
    capability (``requires=Searchable``), so the router routes over any modality
    without branching. Ranked and fuzzy by design: ``search`` may return
    nothing, which is the signal that a field has no source here.
    """

    @abstractmethod
    def search(self, query: str, resource: str = "", k: int = 5) -> List[EvidenceRef]:
        """Return up to ``k`` candidate refs for ``query``, best score first."""
        pass


class TabularContext(Searchable):
    """
    Abstract base class for row/column-oriented execution contexts.

    Adds DataFrame-based access on top of the universal contract. CSV and
    SQLite contexts implement this; tools that operate on columns (a column's
    values, a date range, a bounding box) require it. As a
    :class:`Searchable`, it also ranks its columns against a query
    (:meth:`search`).
    """

    @abstractmethod
    def read_resource(
        self,
        resource: str,
        fields: Optional[List[str]] = None,
        limit: Optional[int] = None,
        **kwargs,
    ) -> pd.DataFrame:
        """Read a resource into a pandas DataFrame."""
        pass

    def get_field_values(
        self, resource: str, field: str, limit: Optional[int] = None
    ) -> List[Any]:
        df = self.read_resource(resource, fields=[field])
        values = df[field].dropna().unique().tolist()
        if limit:
            return values[:limit]
        return values

    def search(self, query: str, resource: str = "", k: int = 5) -> List[EvidenceRef]:
        """Rank columns against the query over the identifier catalog.

        Works for any query, not a fixed set of field types: score each column's
        name (plus any description and sample values) against the query terms and
        return the top matches as ``computed_column`` refs — pointers a computation
        tool then runs on. Opaque names score low here by construction; catalog resolution
        enriches the catalog before this runs.
        """
        query_terms = content_terms(query)
        targets = [resource] if resource else self.resources

        # Each column is a document: its name plus any description and samples.
        columns = []  # (resource, FieldInfo, doc_terms)
        for res in targets:
            info = self.get_resource_info(res)
            for f in getattr(info, "fields", []):
                doc_terms = tokenize(f.name)
                if f.description:
                    doc_terms += tokenize(f.description)
                doc_terms += tokenize(" ".join(str(v) for v in f.sample_values[:5]))
                columns.append((res, f, doc_terms))

        scores = bm25_scores(query_terms, [doc for _, _, doc in columns])
        refs: List[EvidenceRef] = []
        for (res, f, _), score in zip(columns, scores):
            if score > 0:
                samples = ", ".join(str(v) for v in f.sample_values[:3])
                refs.append(
                    EvidenceRef(
                        resource=res,
                        locator=f.name,
                        kind="computed_column",
                        snippet=f"{f.name} ({f.dtype})"
                        + (f" e.g. {samples}" if samples else ""),
                        score=score,
                    )
                )
        refs.sort(key=lambda r: r.score, reverse=True)
        return refs[:k]

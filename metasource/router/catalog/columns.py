"""A column as catalog resolution resolves it, and the catalog of a bundle's columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


from metasource.old_saved_files import upgrade_column
from metasource.context.base_context import (
    EvidenceRef,
    bm25_scores,
    content_terms,
    tokenize,
)


# A source is a data dictionary when one of its columns keys the schema's columns:
# its values are *mostly* schema names (precision) and *unique* (a key has one row
# per column). Precision, not recall, lets a partial codebook through on the rows
# it covers rather than discarding it wholesale; uniqueness rejects a row-scale
# data table whose cells are repeated observations (a constant or high-cardinality
# column can't masquerade as a key). Together they need no coverage threshold.
# Both numbers are in metasource/thresholds.py, as is the size of the row sample a value
# profile is computed from: we sample, never scan the whole table — approximate stats
# are enough for a prior and for the refutation cross-check, and this keeps resolution
# doc-scale.

_DESC_NAME_RE = re.compile(r"desc|label|meaning|definition|name|title", re.I)


_UNIT_NAME_RE = re.compile(r"unit", re.I)


_NOTE_NAME_RE = re.compile(r"note|comment|remark", re.I)


def _match_key(name: Any) -> str:
    """A column name normalized for *matching* — surrounding whitespace stripped.

    Real CSV headers carry stray spaces (``'Nitrate '``); matching on the raw name
    would miss its codebook row or glossary definition. Only *matching* uses this —
    :attr:`ResolvedColumn.name` keeps the true header so the executor's locator still
    addresses the actual DataFrame column.
    """
    return str(name).strip()


def _read_key(name: Any) -> str:
    """A column name normalized for *cross-table* identity — trimmed and case-folded.

    Two tables spelling one variable ``ID`` and ``id`` are asking about the same thing,
    and a document defines it once. Used to dedupe the reader's work and to fan a single
    read back out to every table that has the column.
    """
    return _match_key(name).lower()


#: The two outcomes that take no meaning: nothing describes the column, or its sources
#: describe it differently and nothing in the evidence settles which is right.
UNRESOLVED, CONTESTED = "none", "contested"


@dataclass(frozen=True)
class ResolvedColumn:
    """One column after symbol linking: what it means, on what evidence, and what
    shape its values are.

    The last of those resolves nothing — ``value_range``, ``value_integral`` and the
    distinct values are published for the layers above, which judge whether a column
    answers a *field* rather than describe what the column is.
    """

    resource: str
    name: str
    dtype: str
    description: Optional[str] = None       # resolved human meaning
    units: Optional[str] = None
    #: Where the units are, when not in the quote: a reader may take them from the
    #: column's name, or from nowhere the evidence shows.
    units_note: Optional[str] = None
    # structured_dictionary | text_codebook | prose_read | contested | none
    link_method: str = "none"
    link_confidence: str = "none"          # high | medium | low | none
    #: Why the claim was taken, when its sources disagreed and an arbiter chose it.
    arbiter_reason: Optional[str] = None
    link_evidence: Optional[str] = None    # citation for the interpretation
    link_quote: Optional[str] = None       # the cited text itself, when there is one
    #: Why the claim taken is unconfirmed, when it is: a read whose quote is not in its
    #: source as written. Not a conflict — nothing disagrees with it — but its grade is
    #: ``low``, since nothing vouches for it.
    link_unconfirmed: Optional[str] = None
    #: The reader's own words, when its quote is in the source only loosely — found once
    #: case, spacing or what is not a letter or digit is set aside — and so not exact:
    #: ``link_quote`` is what the source says.
    link_inexact_quote: Optional[str] = None
    value_label: Optional[str] = None      # the values' kind: coordinate | temporal | numeric | categorical
    value_range: Optional[Tuple[float, float]] = None   # (min, max) for a numeric column
    value_integral: Optional[bool] = None  # numeric column whose values are all whole
    distinct_count: Optional[int] = None   # different values in the profiled rows
    distinct_values: Optional[List[str]] = None  # those values, when there are few
    conflicts: List[str] = field(default_factory=list)
    corroborated_by: List[str] = field(default_factory=list)  # citations of agreeing sources
    # The candidates not taken: every one, when the column is contested. Each carries
    # ``claim``, a number shared by the candidates that state the same meaning, and on a
    # contested column ``contending``: whether it is still in contention. Beside a claim
    # taken, each carries ``agrees``: whether it states the same meaning; and one that
    # agrees but does not corroborate it, ``not_counted``: why — "quote not found", or
    # "same text quoted" (the text the claim taken quotes, so one statement, not two).
    alternatives: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        """Whether a meaning was taken: something described the column, and its sources
        did not disagree beyond what the evidence settles."""
        return self.link_method not in (UNRESOLVED, CONTESTED)

    @property
    def contested_claims(self) -> List[str]:
        """What the sources of a contested column claim, one line per meaning:
        ``investment per offspring [g]``. Empty when the column is not contested."""
        if self.link_method != CONTESTED:
            return []
        claims: Dict[Any, str] = {}
        for claim in self.contending:
            units = f" [{claim['units']}]" if claim.get("units") else ""
            claims.setdefault(claim.get("claim"), f"{claim.get('description') or ''}{units}".strip())
        return list(claims.values())

    @property
    def contending(self) -> List[Dict[str, Any]]:
        """The claims of a contested column still in contention: none refuted by its
        values, of a lower tier, or an unconfirmed read beside a confirmed one."""
        if self.link_method != CONTESTED:
            return []
        return [claim for claim in self.alternatives if claim.get("contending", True)]

    def document(self) -> str:
        """The text the enriched catalog search ranks this column on."""
        parts = [self.name, self.description or "", self.units or "", self.value_label or ""]
        return " ".join(p for p in (*parts, *self.contested_claims) if p)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "resource": self.resource,
            "name": self.name,
            "dtype": self.dtype,
            "description": self.description,
            "units": self.units,
            "units_note": self.units_note,
            "link_method": self.link_method,
            "link_confidence": self.link_confidence,
            "arbiter_reason": self.arbiter_reason,
            "link_evidence": self.link_evidence,
            "link_quote": self.link_quote,
            "link_unconfirmed": self.link_unconfirmed,
            "link_inexact_quote": self.link_inexact_quote,
            "value_label": self.value_label,
            "value_range": list(self.value_range) if self.value_range else None,
            "value_integral": self.value_integral,
            "distinct_count": self.distinct_count,
            "distinct_values": self.distinct_values,
            "conflicts": self.conflicts,
            "corroborated_by": self.corroborated_by,
            "alternatives": self.alternatives,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResolvedColumn":
        """Rebuild a column from :meth:`to_dict`'s output; one an older version saved, in
        the current shape (:func:`~metasource.old_saved_files.upgrade_column`)."""
        data = upgrade_column(data)
        value_range = data.get("value_range")
        return cls(**{
            **data,
            "value_range": tuple(value_range) if value_range else None,
            "conflicts": list(data.get("conflicts") or []),
            "corroborated_by": list(data.get("corroborated_by") or []),
            "alternatives": list(data.get("alternatives") or []),
        })


@dataclass
class Catalog:
    """The enriched column catalog the router routes over."""

    resource: str
    columns: List[ResolvedColumn]

    def get(self, name: str) -> Optional[ResolvedColumn]:
        return next((c for c in self.columns if c.name == name), None)

    def find(self, name: str, resource: Optional[str] = None) -> Optional[ResolvedColumn]:
        """Look a column up by name, optionally disambiguated by resource.

        With a multi-table catalog the same column name can occur in two tables, so
        matching on name alone (:meth:`get`) is ambiguous. Callers that hold the
        resource (a routed candidate does) should pass it.
        """
        return next(
            (
                c
                for c in self.columns
                if c.name == name and (resource is None or c.resource == resource)
            ),
            None,
        )

    @property
    def conflicts(self) -> List[str]:
        return [f"{c.name}: {msg}" for c in self.columns for msg in c.conflicts]

    def search(self, query: str, k: int = 5) -> List[EvidenceRef]:
        """Rank the *resolved* columns against the query.

        Same BM25 ranking as :meth:`TabularContext.search`, but over the enriched
        documents — so a query for "latitude" now reaches column ``la`` through
        its resolved description, closing the semantic gap.
        """
        query_terms = content_terms(query)
        docs = [tokenize(c.document()) for c in self.columns]
        scores = bm25_scores(query_terms, docs)
        refs = [
            EvidenceRef(
                resource=c.resource,
                locator=c.name,
                kind="computed_column",
                snippet=f"{c.name}: {c.description or c.value_label or c.dtype}"
                + (f" [{c.link_confidence}]" if c.resolved else ""),
                score=score,
            )
            for c, score in zip(self.columns, scores)
            if score > 0
        ]
        refs.sort(key=lambda r: r.score, reverse=True)
        return refs[:k]

    def to_dict(self) -> Dict[str, Any]:
        return {"resource": self.resource, "columns": [c.to_dict() for c in self.columns]}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Catalog":
        """Rebuild a catalog from :meth:`to_dict`'s output, so a resolution made once
        can be routed later, elsewhere, without resolving again."""
        return cls(
            resource=data["resource"],
            columns=[ResolvedColumn.from_dict(c) for c in data["columns"]],
        )

"""What a column's resolution is decided on: the candidate meanings each source
gives, gathered per column and per table, and the documents they are read from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple


from metasource.context.text_context import TextChunk, TextContext
from metasource import thresholds


def pack_contiguous(chunks: Sequence[TextChunk], limit: int) -> List[List[TextChunk]]:
    """Group *consecutive* chunks into runs whose text fits ``limit`` characters.

    Consecutive, so the document text from a run's first chunk to the end of its last is
    the passage exactly, and a quote located inside it keeps a true document offset. A
    chunk over the limit is a run on its own: a chunk is never split, since it is what
    offsets point into.
    """
    runs: List[List[TextChunk]] = []
    current: List[TextChunk] = []
    size = 0
    for chunk in chunks:
        if current and size + len(chunk.text) > limit:
            runs.append(current)
            current, size = [], 0
        current.append(chunk)
        size += len(chunk.text)
    if current:
        runs.append(current)
    return runs



@dataclass
class _ColumnEvidence:
    """Everything proposed for one column, before a resolution is decided.

    ``groups`` labels each candidate with the meaning it states, aligned with
    ``candidates``: two candidates with the same label make the same claim. It is set by
    :func:`_compare_claims`; ``None`` means exact wording decides.
    """

    name: str
    dtype: str
    profile: Dict[str, Any]
    candidates: List[_Candidate]
    groups: Optional[List[int]] = None


@dataclass
class _TableEvidence:
    """One table's columns with their candidates, and the documents offered to it."""

    resource: str
    columns: List[_ColumnEvidence]
    docs: List[TextContext]


# A README/codebook is small enough to hand to a reader whole; past
# A document is read passage by passage while it makes at most
# `catalog_read_all_max_passages` (metasource/thresholds.py) passages; past that it is a
# manuscript and is *localized* before reading (see _read_residuals).


@dataclass(frozen=True)
class _DocResource:
    """One document *file* — the unit the read-path decision is made on.

    A :class:`TextContext` can hold several resources, and the choice between
    reading whole and localizing belongs to each file on its own: a bundle is
    routinely a short README next to a long manuscript, and the README should not
    be localized just because the manuscript is in the same folder.
    """

    doc: TextContext
    resource: str

    def text(self) -> str:
        return self.doc.read_text(self.resource)

    def chunks(self) -> List[TextChunk]:
        return list(self.doc.iter_chunks(self.resource))

    def passages(self) -> List[Tuple[int, str]]:
        """The file as contiguous passages of up to ``catalog_passage_max_chars``: (offset, text)."""
        text = self.text()
        runs = pack_contiguous(self.chunks(), thresholds.current().catalog_passage_max_chars)
        return [
            (run[0].start_offset, text[run[0].start_offset : run[-1].start_offset + len(run[-1].text)])
            for run in runs
        ]


def _doc_resources(docs: List[TextContext]) -> List[_DocResource]:
    return [_DocResource(doc, r) for doc in docs for r in doc.resources]


def _split_by_passages(
    sources: List[_DocResource],
) -> Tuple[List[_DocResource], List[_DocResource]]:
    """Partition into (few enough passages to read them all, too many: localize first)."""
    limit = thresholds.current().catalog_read_all_max_passages
    read_all, localize = [], []
    for source in sources:
        (read_all if len(source.passages()) <= limit else localize).append(source)
    return read_all, localize


# Assurance tiers, most authoritative first. A text codebook sits below a codebook table:
# both are accepted on the same structural evidence, but a parse of free text can split
# an entry wrongly where a cell cannot, so the table wins a disagreement and the text
# can only corroborate it. A prose read shares the text codebook's rank; under residual
# gating the two never compete for one column (a read only reaches a column no codebook
# answered), so they share a rank.
_TIER_RANK = {
    "structured_dictionary": 3,
    "text_codebook": 2,
    "prose_read": 2,
}


@dataclass(frozen=True)
class _Candidate:
    """One proposed resolution for a column, from one source."""

    description: Optional[str]
    units: Optional[str]
    method: str
    confidence: str          # the tier's base confidence
    evidence: str
    quote: Optional[str] = None   # the cited text, for candidates that quote a document
    unconfirmed: Optional[str] = None   # why its evidence is unconfirmed, when it is
    units_note: Optional[str] = None   # where its units are, when not in its quote
    #: The reader's own words, when its quote is in the text only loosely, not exactly.
    inexact_quote: Optional[str] = None

    def summary(self) -> str:
        return f"{self.method} '{self.description or self.units or '?'}'"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "description": self.description, "units": self.units,
            "units_note": self.units_note,
            "method": self.method, "confidence": self.confidence,
            "evidence": self.evidence, "quote": self.quote, "unconfirmed": self.unconfirmed,
            "inexact_quote": self.inexact_quote,
        }


def _norm(text: Optional[str]) -> str:
    return (text or "").strip().lower()

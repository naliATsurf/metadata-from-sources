"""Prose reading: meanings a document states outside any codebook, read by an
optional model and grounded in the text it quotes.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


from metasource.context.base_context import (
    bm25_scores,
    content_terms,
    tokenize,
)
from metasource.context.text_context import TextChunk
from metasource import thresholds
from metasource.router.quotes import locate_quote
from metasource.router.catalog.columns import _match_key
from metasource.router.catalog.evidence import _Candidate, _DocResource


# A text codebook covers a README that lists its columns. Everything else a document
# says about a column — a Methods paragraph, a parenthetical ``body mass (mass)``, a
# definition by equation — is narrative, and reading narrative takes a reader. This
# tier hands a document (or, for a manuscript, its most relevant chunks) to a pluggable
# `ProseReader` — in practice :class:`LLMProseReader` — and grounds what comes back
# against the verbatim quote the reader cites:
#
#   1. **Localize** — a short file goes whole; a long one is BM25-ranked chunk by chunk
#      on the column token, so the definition is found in a 20-page manuscript and
#      only the retrieved chunks are read, not the whole document.
#   2. **Read** — the reader returns a description, units, and its supporting quote,
#      or omits the column; abstention is first-class.
#
# It emits `_Candidate(method="prose_read")`. The reader is opt-in
# (`resolve_catalog(..., prose_reader=...)`); passing none skips it entirely.
#
# **Residual gating + bundle hoist.** The reader runs only on columns the deterministic
# tiers left *unresolved* (`link_method == "none"`) — it fills genuine gaps rather than
# re-reading a line a codebook, table or text, already answered (reading the same line
# two ways is not independent corroboration). Across a multi-table bundle, every
# table's residual columns are unioned into a **single** `_batch_prose_reads` pass over
# the shared docs (`_read_residuals`), so a definition chunk is read once for the whole
# bundle, not once per table. Together these bound an expensive reader's cost to the
# genuinely-opaque tail, read in one hoisted pass.
#
# **Call shape (packed + cached).** Within that pass a naive per-(column, chunk) loop
# is the worst pattern for an LLM: one round-trip per column per chunk. One call per
# retrieved chunk is not much better — a 34k-character README retrieved 19 distinct
# paragraphs for 23 columns, 19 calls sending as much text as the whole file. So the
# retrieved chunks are **packed** in document order into passages of up to
# `catalog_passage_max_chars`, and the reader is called **once per passage** over every column
# that retrieved a chunk in it (`ProseReader.read_many`). Cost scales with the *text
# retrieved*, not with chunk or column count. `CachedProseReader` memoizes by
# (column, passage) — negatives included — so re-runs are free.


@dataclass(frozen=True)
class ReadResult:
    """What a :class:`ProseReader` extracts from a localized chunk.

    ``quote`` is the *verbatim* sentence the reader based its answer on. When present it
    is located back in the source to turn a document-level citation into a real quoted
    span (``resource#start-end``) — the provenance a later verify pass re-checks.
    """

    description: str
    units: Optional[str] = None
    confidence: str = "medium"      # a reader may temper this; capped at its tier's base
    quote: Optional[str] = None     # verbatim supporting sentence, for an offset-located span


class ProseReader:
    """The seam: read a meaning for a column out of one retrieved ``chunk``.

    Two entrypoints. :meth:`read` handles one column; :meth:`read_many` handles all
    columns that retrieved a given chunk in a single shot — the batched path the
    resolver actually calls. Implement whichever fits the backend: a cheap
    per-column reader implements ``read`` and inherits the default ``read_many`` that
    loops it; a batched backend (an LLM answering many columns per chunk) overrides
    ``read_many``. Return ``None`` / omit a column to
    abstain. Retrieval, caching, and :func:`_decide` are all external, so any reader
    plugs in identically.
    """

    def read(self, *, column: str, dtype: str, chunk: str) -> Optional[ReadResult]:
        raise NotImplementedError

    def read_many(
        self, *, columns: List[Tuple[str, str]], chunk: str
    ) -> Dict[str, ReadResult]:
        """Read every ``(column, dtype)`` against one chunk; keyed by column name.

        Default: loop :meth:`read`. A batched backend overrides this to answer all
        columns for the chunk in one call. Columns that abstain are simply absent.
        """
        out: Dict[str, ReadResult] = {}
        for name, dtype in columns:
            result = self.read(column=name, dtype=dtype, chunk=chunk)
            if result is not None:
                out[name] = result
        return out


class CachedProseReader(ProseReader):
    """Memoize a reader by (column, dtype, chunk) so a span is read at most once.

    Wraps any :class:`ProseReader`. The cache key hashes the chunk text, so the same
    passage retrieved by several columns, re-seen across tables of a bundle (the same
    instance is threaded through every ``resolve_catalog``), or hit on a re-run costs
    nothing. **Negatives are cached too** — an abstention is a result worth not
    recomputing, which matters most for an LLM backend. Keep one instance alive across
    the bundle to share its cache.
    """

    def __init__(self, inner: ProseReader) -> None:
        self._inner = inner
        self._cache: Dict[Tuple[str, str, str], Optional[ReadResult]] = {}

    def read(self, *, column: str, dtype: str, chunk: str) -> Optional[ReadResult]:
        return self.read_many(columns=[(column, dtype)], chunk=chunk).get(column)

    def read_many(
        self, *, columns: List[Tuple[str, str]], chunk: str
    ) -> Dict[str, ReadResult]:
        digest = hashlib.sha1(chunk.encode("utf-8")).hexdigest()
        out: Dict[str, ReadResult] = {}
        misses: List[Tuple[str, str]] = []
        for name, dtype in columns:
            key = (name, dtype, digest)
            if key in self._cache:
                cached = self._cache[key]
                if cached is not None:
                    out[name] = cached
            else:
                misses.append((name, dtype))
        if misses:
            fresh = self._inner.read_many(columns=misses, chunk=chunk)
            for name, dtype in misses:
                result = fresh.get(name)
                self._cache[(name, dtype, digest)] = result   # cache the abstention too
                if result is not None:
                    out[name] = result
        return out


# The extraction contract handed to the model: define only what the passage states,
# omit the rest (abstention is first-class), return strict JSON we can parse.
PROSE_READER_PROMPT = (
    "You extract a data dictionary from documentation. You are given a PASSAGE and a "
    "list of COLUMN names from a dataset's tables. For every column the passage "
    "*explicitly* describes, return its meaning, unit, and the supporting sentence; omit "
    "any column the passage does not describe — never guess.\n"
    'Return ONE JSON object mapping column name to {{"description": <concise noun '
    'phrase>, "units": <unit string or null>, "quote": <the exact sentence from the '
    "PASSAGE that defines this column, copied verbatim>}}. No prose, no code fence.\n\n"
    "COLUMNS: {columns}\n\nPASSAGE:\n\"\"\"\n{passage}\n\"\"\"\n"
)


#: What a model writes when it answers but has nothing to say: that the passage does not
#: describe the column, or that there are no units. It is read as no answer.
_NO_ANSWER = re.compile(
    r"n/?a|none|null|nil|unknown|unspecified|not applicable|-+|\?+"
    r"|(?:not|never) (?:\w+ )?(?:described|defined|stated|specified|mentioned|given|"
    r"provided|reported|explained|available)\b.*"
    r"|no (?:\w+ )?(?:description|definition|information|units?)\b.*",
    re.I,
)


def _says_nothing(text: str) -> bool:
    """Whether a reader's description or units says there is none."""
    return not text.strip() or bool(_NO_ANSWER.fullmatch(text.strip().rstrip(".")))


def _extract_json_object(text: Any) -> Optional[dict]:
    """Best-effort parse of a single JSON object from an LLM response (tolerates a
    surrounding code fence or stray prose)."""
    if not isinstance(text, str):
        return None
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


class LLMProseReader(ProseReader):
    """LLM-backed reader — reads what a document says about a column in *narrative*.

    Where a text codebook needs a glossary's structure, this reads plain sentences
    ("Mass is the fish mass in grams") by asking a model. It overrides the
    **batched** entrypoint so every column handed to a passage is defined in one call —
    one round-trip per passage, not per column.

    ``invoke`` is the only dependency: a callable ``prompt -> model text``. That keeps
    this free of any specific SDK and trivially testable with a stub; adapt a chat model
    with :meth:`from_chat_model`. Abstention is first-class (a column the model omits is
    simply absent, as is one it answers with "not described"; units of "null" are no
    units), a malformed reply abstains, a call that raises stops the run, and the
    value profile still referees each claim downstream in :func:`_decide` — a read the
    data refutes is flagged, not trusted. Wrap in :class:`CachedProseReader` to read a
    passage once across a bundle.
    """

    def __init__(self, invoke: Callable[[str], str]) -> None:
        self._invoke = invoke

    @classmethod
    def from_chat_model(cls, model: Any) -> "LLMProseReader":
        """Adapt a chat model exposing ``.invoke(prompt) -> message.content`` (a
        LangChain chat model) into a reader."""
        return cls(lambda prompt: model.invoke(prompt).content)

    def read_many(
        self, *, columns: List[Tuple[str, str]], chunk: str
    ) -> Dict[str, ReadResult]:
        if not columns:
            return {}
        # Present trimmed names to the model; map its answers back to the true headers.
        by_norm = {_match_key(name): name for name, _ in columns}
        prompt = PROSE_READER_PROMPT.format(columns=json.dumps(sorted(by_norm)), passage=chunk)
        data = _extract_json_object(self._invoke(prompt))
        if not data:                        # a garbled reply abstains
            return {}
        out: Dict[str, ReadResult] = {}
        for key, val in data.items():
            name = by_norm.get(_match_key(str(key)))
            if name is None or not isinstance(val, dict):
                continue
            desc = val.get("description")
            if not isinstance(desc, str) or _says_nothing(desc):
                continue                    # no description → treated as abstention
            units = val.get("units")
            units = units.strip() if isinstance(units, str) and not _says_nothing(units) else None
            quote = val.get("quote")
            quote = quote.strip() if isinstance(quote, str) and quote.strip() else None
            out[name] = ReadResult(desc.strip(), units, "medium", quote)
        return out


def _grounding_grade(column: str, description: str, quote: str) -> str:
    """Grade a *located* read by how well its own quote supports it.

    ``high`` when the quote both mentions the column (relevance) and carries the
    description's content words (support); ``medium`` otherwise (a real sentence, but a
    weaker link). This is deterministic verify-*lite*: it confirms provenance and lexical
    support, not semantic entailment — the entailment check is the M5 ``verified`` rung.
    """
    q = quote.lower()
    token_present = _match_key(column).lower() in q
    desc_words = [w for w in re.findall(r"[a-z0-9]+", (description or "").lower()) if len(w) > 2]
    supported = (
        bool(desc_words)
        and sum(w in q for w in desc_words) / len(desc_words)
        >= thresholds.current().catalog_grounding_support
    )
    return "high" if (token_present and supported) else "medium"


def _ground_read(
    result: "ReadResult", column: str, resource: str, base_offset: int, text: str
) -> Tuple[str, str, Optional[str], Optional[str], Optional[str]]:
    """Verify a read against its own quote and grade it → (evidence, confidence,
    unconfirmed, quote, inexact quote).

    The quote returned is the text *as located in the document*, not as the model
    reproduced it, so a caller can show the supporting sentence beside its citation
    without re-reading the source. The model's own words are returned too when they are
    not exactly that text, so a reader can compare the two.

    The LLM proposes the evidence (a verbatim sentence); locating it here *disposes* of
    it. A located quote yields a real span citation and a grounding grade; a quote that
    is absent or paraphrased yields the coarse citation, ``low`` confidence, and a note
    that its evidence is unconfirmed — the read may still be right; nothing disagrees.
    """
    located = locate_quote(result.quote, text)
    if located is None:
        why = "quote not found as written" if result.quote else "no quote given"
        return f"{resource}#{base_offset}", "low", why, None, None
    start, end, exact = located
    evidence = f"{resource}#{base_offset + start}-{base_offset + end}"
    quote = text[start:end]
    return (evidence, _grounding_grade(column, result.description, quote), None, quote,
            None if exact else result.quote)


#: Units a sentence may spell out rather than write as a symbol: each symbol, and the
#: word for it.
_UNIT_WORDS = {
    "g": "gram", "kg": "kilogram", "mg": "milligram", "µg": "microgram", "ug": "microgram",
    "m": "met(?:er|re)", "cm": "centimet(?:er|re)", "mm": "millimet(?:er|re)",
    "km": "kilomet(?:er|re)", "µm": "micro(?:met(?:er|re)|n)", "um": "micro(?:met(?:er|re)|n)",
    "l": "lit(?:er|re)", "ml": "millilit(?:er|re)",
    "°c": "(?:degrees? )?celsius|degrees? c", "c": "(?:degrees? )?celsius|degrees? c",
    "k": "kelvin",
    "s": "second", "sec": "second", "min": "minute", "h": "hour", "hr": "hour", "d": "day",
    "%": "per ?cent",
}


def _units_stated(units: str, text: str) -> bool:
    """Whether ``text`` states ``units``: as written (``g`` in ``mass (g)``, or in
    ``15g``), or spelled out (``grams`` for ``g``, ``g`` for ``grams``)."""
    said, text = units.strip().lower(), text.lower()
    forms = {re.escape(said)}
    for symbol, word in _UNIT_WORDS.items():
        if said == symbol or re.fullmatch(rf"(?:{word})s?", said):
            forms |= {re.escape(symbol), rf"(?:{word})s?"}
    # Not inside a word, nor after a full stop: the g of "e.g." is not grams.
    return any(re.search(rf"(?<![^\W\d_])(?<!\.){form}(?!\w)", text) for form in forms)


def _read_candidate(
    result: "ReadResult", column: str, resource: str, base_offset: int, text: str
) -> _Candidate:
    """A read, grounded in ``text``, as a ``prose_read`` candidate.

    A reader may give units its quote does not state, taking them from the column's name
    (``Body weight (g)``) or from nowhere. They are kept, with a note of where they are,
    so they are never shown as if the sentence said them; units in neither the quote nor
    the name grade the read no higher than ``medium``.
    """
    evidence, confidence, unconfirmed, quote, inexact_quote = _ground_read(
        result, column, resource, base_offset, text)
    units_note = None
    if quote and result.units and not _units_stated(result.units, quote):
        if _units_stated(result.units, column):
            units_note = "from the column name, not the quote"
        else:
            units_note = "not in the quote"
            confidence = "medium" if confidence == "high" else confidence
    return _Candidate(
        result.description, result.units, "prose_read", confidence, evidence, quote,
        unconfirmed, units_note, inexact_quote,
    )


# Chunks retrieved per column before reading (`catalog_prose_read_k`: enough to survive
# a mis-ranked top hit, small enough to stay doc-scale) and the most text handed to the
# reader in one localized call (`catalog_passage_max_chars`) are in metasource/thresholds.py.
# Retrieved chunks are packed into passages up to that size, so a manuscript costs calls
# in proportion to the text retrieved, not to its column count.

# Between packed chunks. They need not be adjacent in the document, so a blank line
# keeps one from running into the next.
_PASSAGE_SEPARATOR = "\n\n"


def _pack_passages(indices: List[int], chunks: List[TextChunk]) -> List[List[int]]:
    """Group chunk ``indices``, in order, into runs whose joined text fits the budget.

    A chunk longer than ``catalog_passage_max_chars`` is a passage on its own. It is not
    split: a chunk is the span a citation's offsets point into.
    """
    limit = thresholds.current().catalog_passage_max_chars
    passages: List[List[int]] = []
    current: List[int] = []
    size = 0
    for i in indices:
        added = len(chunks[i].text) + (len(_PASSAGE_SEPARATOR) if current else 0)
        if current and size + added > limit:
            passages.append(current)
            current, added = [], len(chunks[i].text)
            size = 0
        current.append(i)
        size += added
    if current:
        passages.append(current)
    return passages


def _batch_prose_reads(
    fields: List[Tuple[str, str]],
    sources: List[_DocResource],
    reader: ProseReader,
    *,
    k: Optional[int] = None,
) -> Dict[str, List[_Candidate]]:
    """Retrieve each column's top-``k`` chunks, then read them **packed into passages**.

    Retrieval is per column (BM25 over every chunk of every document by the column
    token). Reading is not: the distinct retrieved chunks are packed, in document
    order, into passages of up to ``catalog_passage_max_chars``
    (:func:`_pack_passages`), and each passage is read once over every column that
    retrieved a chunk in it (:meth:`ProseReader.read_many`). An expensive backend pays
    per retrieved text, not per chunk or per column, and a column is read at most once
    per passage.

    A read is grounded in the chunk its quote is found in — the column's own retrieved
    chunks first, in rank order — so a citation's offsets stay offsets into the
    document. A quote found in none of them (paraphrased, or spanning two packed
    chunks) is cited to the column's best-ranked chunk in the passage, unconfirmed.

    Returns, per column, its ``prose_read`` candidates ordered by the best retrieval
    rank each passage held for it.
    """
    # Chunk once per document and reuse the tokenization across every column's query.
    chunks: List[TextChunk] = [c for source in sources for c in source.chunks()]
    if not chunks:
        return {}
    tokenized = [tokenize(c.text) for c in chunks]

    if k is None:
        k = thresholds.current().catalog_prose_read_k
    # Per column: its top-k chunk indices, best first.
    ranked_for: Dict[str, List[int]] = {}
    for name, _ in fields:
        query = content_terms(name)
        if not query:                  # opaque/stopword-only names (``la``) can't retrieve
            continue
        scores = bm25_scores(query, tokenized)
        top = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: scores[i], reverse=True)[:k]
        if top:
            ranked_for[name] = top

    # Chunks are pooled source by source, in order, so sorting indices is document order.
    retrieved = sorted({i for top in ranked_for.values() for i in top})
    found: Dict[str, List[Tuple[int, _Candidate]]] = {}
    for members in _pack_passages(retrieved, chunks):
        inside = set(members)
        columns = [(name, dtype) for name, dtype in fields if inside.intersection(ranked_for.get(name, ()))]
        passage = _PASSAGE_SEPARATOR.join(chunks[i].text for i in members)
        results = reader.read_many(columns=columns, chunk=passage)
        for name, _ in columns:
            result = results.get(name)
            if not result:
                continue
            own = [i for i in ranked_for[name] if i in inside]
            home = next(
                (chunks[i] for i in own + [i for i in members if i not in own]
                 if locate_quote(result.quote, chunks[i].text) is not None),
                chunks[own[0]],
            )
            candidate = _read_candidate(result, name, home.resource, home.start_offset, home.text)
            found.setdefault(name, []).append((ranked_for[name].index(own[0]), candidate))

    return {
        name: [candidate for _, candidate in sorted(reads, key=lambda read: read[0])]
        for name, reads in found.items()
    }

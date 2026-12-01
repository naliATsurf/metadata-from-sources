"""Catalog resolution (symbol linking): what each column of a bundle means.

The schema router matches a field's query against a table's *column catalog*. Real
datasets defeat that: a latitude column named ``la``, a random code. No embedding
turns ``la`` into "latitude" — the signal is not there. But it usually *is*
elsewhere in the bundle: a codebook row ``la | Latitude | decimal degrees``, or a
README line. So this is a **missing-context problem**, and the fix is to import
the missing context into the catalog *before* routing.

:func:`resolve_catalog` turns each opaque column into a *described* column by
harvesting explanations from the other resources. It does **not** stop at the
first hit: it gathers *every* candidate resolution for a column — from every
codebook and every prose *read* — then chooses among them by assurance tier, with the
value profile as referee for conflicts:

1. **structured dictionary** (``structured_dictionary``) — a codebook *table* keyed by
   column name;
2. **text codebook** (``text_codebook``) — the same thing written in a document: a run
   of glossary entries (``pH – acclimation pH; nitrate – nominal nitrate (mg/L); …``)
   whose terms are the table's column names. Accepted on that structure, never on a
   separator — ``AAS = MO2max − MO2standard`` has the ``=`` of ``la = latitude`` — and
   ranked below a table, because a parse of text is less certain than a parse of cells;
3. **prose read** (``prose_read``) — a meaning read out of narrative by an optional
   pluggable :class:`ProseReader` (in practice :class:`LLMProseReader`). Opt-in: pass
   ``prose_reader=``, or the tier simply does not run. It sees only columns the
   deterministic tiers left unresolved (residual gating), so it fills gaps rather than
   re-reading an entry a codebook already gave.

The values make no claim of their own. A column of parseable dates is *a* date — the
collection date, the date of a quality check, a date of birth — and a pair of
coordinate-like floats does not say which is latitude; neither says what the column
*means*. So a column only its values describe is left unresolved, and is one the
reader is asked about.

Sources that **agree** raise confidence and are recorded in ``corroborated_by``
(the citations that confirm the resolution — the positive counterpart of a
conflict); sources that **disagree** are surfaced in ``conflicts`` with the losing
candidates kept in ``alternatives``. Each claim kept there says whether it agrees with
the claim taken, and one that agrees without corroborating it says why: its quote was
not found, or it quotes the same text, which states the meaning once, not twice. Nothing is decided by list order, or by how many
sources say a thing: when the tier, the values and the quotes leave claims that differ,
the column is **contested** (``link_method="contested"``) — no meaning is taken, and
every claim is kept for an arbiter or a reviewer. Whether two
differently worded claims agree is a judgment of meaning, made by a pluggable
:class:`ClaimComparer`: the default agrees only on identical wording, and
:class:`LLMClaimComparer` groups every column's claims by meaning in one call per
bundle (``claim_comparer=``). The comparer only groups; value refutation and grounding
still decide what is chosen and how far it is trusted.

**The value profile is a referee, not a guesser.** It labels a column's kind —
coordinate, temporal, numeric, categorical — but a kind is not a meaning: "numeric,
[0.3, 8.7]" names nothing, and neither does "temporal". An undescribed column
*abstains* (``link_method="none"``) rather than borrow a meaningless label.
"Unresolved" is a first-class, honest outcome. What the profile *is* reliable for
is **refutation**: a codebook that says ``tmp`` is Kelvin while the values are
4–22 is flagged — the profile need not know what ``tmp`` is to know it is not
Kelvin. That is the two-hop grounding (the *value* is computed; the
*interpretation* is a cited claim the values then discipline).

The profile is also **published**, not merely consumed here. ``value_range`` and
``value_integral`` survive onto the resolved column because the layer above needs
them to judge a *candidate*: the type-fit grade (:mod:`metasource.router.type_fit`) marks down a
field wanting whole days from a column running 0.89-1.22, and the column matcher
(:mod:`metasource.router.column_matcher`) puts the numbers in front of a model because "Fulton's
condition factor" and "temperature" are indistinguishable by name and obvious by
value. The profile still cannot *name* a column — that is the abstention above —
but what shape its values are, its kind among them, is a fact worth carrying forward.

**Choosing a reader.** The reader is opt-in, and whether to pass one depends on how
the bundle *states* its meanings, not on how large it is:

- **none** — the bundle's codebooks, as tables or as glossaries in its README, resolve
  everything they cover. There is nothing for a reader to do in a bundle with no
  explanatory prose.
- :class:`LLMProseReader` — the meanings are stated in narrative ("Mass records its
  mass in grams", "body mass (mass)", a Methods paragraph), where there is no codebook
  structure to parse. The only tier that reads those, and the only one that costs a
  model call.

A reader only ever sees columns the deterministic tiers left unresolved (residual
gating), so adding one cannot overturn a resolution a codebook already made — it can
only fill gaps. Wrap it in :class:`CachedProseReader` and a passage is read once
across the whole bundle.

**Document length changes the pipeline shape.** Each file is split into contiguous
passages of up to ``catalog_passage_max_chars``, and the decision is made **per file** —
a bundle is routinely a short README beside a long manuscript, and they take different
paths in the same run:

- **at most** ``catalog_read_all_max_passages`` **passages** — the read-all path
  (:func:`_read_all`): no retrieval at all. Every passage goes to the reader with every
  residual column; a README is one passage, so one call. A column whose name never
  appears verbatim is still read.
- **more** — the localized path (:func:`_localized_reads`): BM25 retrieval first
  places each column in the top ``catalog_prose_read_k`` chunks, and only those spans are
  read, packed into passages of up to ``catalog_passage_max_chars``. One call per passage.

The field router's passage reader follows the same rule (``router_read_all_max_passages``).

The localized path degrades the reader *silently*, for a reason worth stating
plainly: **localization is lexical, and the whole reason to reach for a reader is
that the prose is not.** There a column is read only if token overlap found its
passage, so precisely the narrative an LLM reader exists for ("oxygen debt" for
``EPOC``, "the fish's mass" for ``mass``) is what localization misses. Recall falls
and nothing errors. Splitting per file contains the damage to the files that
actually earn it; the stronger localizer the long path wants — embedding retrieval,
heading-aware sectioning — is sketched in :func:`_localized_reads` and not built.

Scale note: this is **doc-scale, not row-scale**. Value profiles are computed from
a *sample* of the data (never a full scan), and only the small description sources
are read in whole. A million-row data table is sampled, never indexed.

The modules, in the order a resolution uses them:

- :mod:`~metasource.router.catalog.columns` — a resolved column, and the catalog of them;
- :mod:`~metasource.router.catalog.evidence` — the candidates a column is decided on;
- :mod:`~metasource.router.catalog.dictionaries` — codebook tables and text codebooks;
- :mod:`~metasource.router.catalog.prose` — the optional prose reader;
- :mod:`~metasource.router.catalog.value_profile` — what a column's values show;
- :mod:`~metasource.router.catalog.claims` — comparing claims, settling a contested column;
- :mod:`~metasource.router.catalog.decide` — the one meaning a column takes;
- :mod:`~metasource.router.catalog.resolve` — :func:`resolve_catalog` and
  :func:`resolve_bundle`, which run them.
"""

from metasource.router.catalog.claims import (
    Claim,
    ClaimArbiter,
    ClaimComparer,
    LLMClaimArbiter,
    LLMClaimComparer,
    Ruling,
)
from metasource.router.catalog.columns import (
    CONTESTED,
    UNRESOLVED,
    Catalog,
    ResolvedColumn,
)
from metasource.router.catalog.dictionaries import looks_like_dictionary, row_citation, row_cited
from metasource.router.catalog.evidence import pack_contiguous
from metasource.router.catalog.prose import (
    CachedProseReader,
    LLMProseReader,
    ProseReader,
    ReadResult,
)
from metasource.router.catalog.resolve import resolve_bundle, resolve_catalog

__all__ = [
    "CONTESTED",
    "CachedProseReader",
    "Catalog",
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
    "UNRESOLVED",
    "looks_like_dictionary",
    "pack_contiguous",
    "resolve_bundle",
    "resolve_catalog",
    "row_citation",
    "row_cited",
]

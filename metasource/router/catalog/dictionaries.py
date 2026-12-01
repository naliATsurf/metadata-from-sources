"""Codebooks: a data dictionary kept as a table, or a glossary written in a
document, read into the meanings they give the table's columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pandas as pd

from metasource.context.base_context import (
    TabularContext,
)
from metasource.context.text_context import TextContext
from metasource import thresholds
from metasource.router.catalog.columns import (
    _DESC_NAME_RE,
    _NOTE_NAME_RE,
    _UNIT_NAME_RE,
    _match_key,
    _read_key,
)
from metasource.router.catalog.evidence import _Candidate


#: A data dictionary's row, as a citation: ``codebook row 'dev_time'``.
_ROW_CITED = re.compile(r"^(?P<resource>.+?) row '(?P<key>.*)'$", re.DOTALL)


def row_citation(resource: str, key: str) -> str:
    """The citation of a data dictionary's row: the dictionary, and the key of the row —
    the name of the column it describes."""
    return f"{resource} row '{key}'"


def row_cited(citation: str) -> Optional[Tuple[str, str]]:
    """The dictionary and the key a :func:`row_citation` names; ``None`` for any other
    citation."""
    found = _ROW_CITED.match(citation)
    return (found["resource"], found["key"]) if found else None


@dataclass(frozen=True)
class _Entry:
    """One codebook entry: what a source says a column name means, and where it says it."""

    key: str
    description: Optional[str]
    units: Optional[str]
    evidence: str       # citation: ``resource row 'key'`` or ``resource#start-end``
    quote: str          # the entry as the source states it


@dataclass
class _Dictionary:
    """A recognised codebook: column name (``_read_key``) -> its entry.

    Two kinds, told apart by ``method``: a codebook *table* (``structured_dictionary``)
    and a glossary written in text (``text_codebook``). Both are keyed on the table's
    column names and accepted only on structure; they differ in how much the parse can be
    trusted, so each carries the base ``confidence`` its candidates start at.
    """

    resource: str
    method: str
    confidence: str
    by_name: Dict[str, _Entry]


def _pick_column(df: pd.DataFrame, pattern: re.Pattern, exclude: str) -> Optional[str]:
    for col in df.columns:
        if col != exclude and pattern.search(str(col)):
            return col
    return None


def _as_dictionary(src: TabularContext, target_columns: List[str]) -> Optional[_Dictionary]:
    """Recognise ``src`` as a data dictionary for ``target_columns``, if it is one.

    A tabular resource is a dictionary when one of its columns' values covers most
    of the target's column names (the *key* column). The best-matching description,
    units, and notes columns supply the payload.
    """
    target_set = {_match_key(c).lower() for c in target_columns}
    if not target_set:
        return None

    for resource in src.resources:
        df = src.read_resource(resource)
        # The key column is the one whose values best *are* the table's column
        # names — ranked by how many it matches, then how pure it is.
        best_key, best_matches, best_precision, best_uniqueness = None, 0, 0.0, 0.0
        for col in df.columns:
            nonnull = df[col].dropna()
            values = {str(v).strip().lower() for v in nonnull}
            matches = len(target_set & values)
            if matches == 0 or len(nonnull) == 0:
                continue
            precision = matches / len(values)          # how much of the column is names
            uniqueness = len(values) / len(nonnull)    # a key has one row per value
            if (matches, precision) > (best_matches, best_precision):
                best_key = col
                best_matches, best_precision, best_uniqueness = matches, precision, uniqueness

        # Accept only a key column that is mostly the table's column names and (near-)unique.
        # Precision lets a partial codebook through; uniqueness keeps a row-scale
        # data table — repeated observations — from being read as a codebook.
        if (
            best_key is None
            or best_precision < thresholds.current().catalog_dictionary_key_precision
            or best_uniqueness < thresholds.current().catalog_dictionary_key_uniqueness
        ):
            continue

        desc_col = _pick_column(df, _DESC_NAME_RE, best_key)
        unit_col = _pick_column(df, _UNIT_NAME_RE, best_key)
        note_col = _pick_column(df, _NOTE_NAME_RE, best_key)

        by_name: Dict[str, _Entry] = {}
        for _, row in df.iterrows():
            key = str(row[best_key]).strip()
            if not key:
                continue
            description, units = _cell(row, desc_col), _cell(row, unit_col)
            by_name[_read_key(key)] = _Entry(
                key, description, units, row_citation(resource, key),
                _dictionary_quote(key, description, units, _cell(row, note_col)),
            )
        return _Dictionary(resource, "structured_dictionary", "high", by_name)
    return None


def _dictionary_quote(
    key: str, description: Optional[str], units: Optional[str], notes: Optional[str]
) -> str:
    """Render a codebook row as the text it states.

    A dictionary citation addresses a row; this is what that row says, so the row can
    be shown beside its citation exactly as a prose quote is. It also surfaces the
    ``notes`` column, which is otherwise parsed and never seen.
    """
    quote = key
    if description:
        quote += f" — {description}"
    if units:
        quote += f" [{units}]"
    if notes:
        quote += f" ({notes})"
    return quote


def _cell(row: pd.Series, col: Optional[str]) -> Optional[str]:
    if col is None:
        return None
    val = row[col]
    if pd.isna(val):
        return None
    text = str(val).strip()
    return text or None


# ---------------------------------------------------------------------------
# Text-codebook linking (a glossary written in a document)
# ---------------------------------------------------------------------------
#
# A README often carries its codebook as text: ``pH – acclimation pH; nitrate – nominal
# nitrate treatment concentration (mg/L); tank – replicate tank ID; …``. A separator alone
# says nothing — ``AAS = MO2max − MO2standard`` in a manuscript has the same ``=`` as
# ``la = latitude`` — so no single ``term <sep> text`` match is taken as a definition.
# What makes the README a codebook is **structure**, the same evidence `_as_dictionary`
# accepts a table on: a *run* of adjacent entries whose terms are, mostly, the table's
# own column names. An isolated match is left to the prose reader, which reads narrative
# and equations for what they are.
#
# Each entry must also be *shaped* like a definition — balanced brackets, no arithmetic,
# no dangling conjunction — so an equation sitting beside a glossary cannot join its run.
# An accepted run becomes a `_Dictionary` with method ``text_codebook``: keyed and
# decided exactly like a codebook table, one rank below it, because a parse of free text
# is less certain than a parse of cells.

# How many adjacent entries make a run a glossary rather than a coincidence (two
# ``X = …`` side by side is ordinary in a Methods section; three is a list), and how long
# a definition may be before it is a paragraph that happened to follow a separator, are
# `catalog_text_codebook_min_entries` and `catalog_text_definition_max_chars` in
# metasource/thresholds.py.

# A term: a bare identifier, optionally quoted/emphasised, optionally followed by its
# units in parentheses (``SGR (%/day) – specific growth rate``).
_TERM_TOKEN = r"[A-Za-z_][A-Za-z0-9_]*"


_TERM_WRAP = r"[`'\"*]{0,2}"


# ``:`` or ``=`` (spaces optional), or a dash — hyphen, en, em — with whitespace on both
# sides, so a hyphen inside a compound (``tank-level``, ``post-exercise``) never separates.
# A line break may follow the separator: wrapped glossaries break right after it.
_ENTRY_SEP = r"(?:[ \t]*[:=][ \t]*(?:\n[ \t]*)?|[ \t]+[–—-](?:[ \t]+|[ \t]*\n[ \t]*))"


# Where a definition stops, short of the next entry: a ``;``, a paragraph break, a line
# break into a list item or into a heading-like line (``Tab 2 – EPOC``), or a sentence end.
_ENTRY_END = re.compile(
    r";|\n[ \t]*\n|\n(?=[ \t]*(?:[-*•#>|]|\d+[.)][ \t]))|\n(?=[^\n;]*?\s[–—-]\s)"
    r"|\.(?=\s+[A-Z]|\s*\Z)"
)


# What may sit between two entries of one run: delimiters and list markers, nothing else.
_RUN_GAP = re.compile(r"(?:[\s;,.|>*•–—-]|\d+[.)])*")


_ARITHMETIC = re.compile(r"[=−×÷<>≤≥]")


_SPACED_DASH = re.compile(r"\s[–—-]\s")


_DANGLING_WORD = re.compile(r"\b(?:and|or|of|the|a|an|to|in|on|at|by|for|with|from|as|than)$")


_TRAILING_UNITS = re.compile(r"\s*(?:\(\(([^()]{1,24})\)\)|\(([^()]{1,24})\))\s*$")


def _split_trailing_units(text: str) -> Tuple[str, Optional[str]]:
    """Peel a trailing parenthetical: ``fish mass (g)`` -> (``fish mass``, ``g``).

    A doubled one (``((mg O2 kg-1 h-1))``, as real READMEs write it) is peeled whole.
    """
    m = _TRAILING_UNITS.search(text)
    if m:
        return text[: m.start()].strip(), (m.group(1) or m.group(2)).strip()
    return text.strip(), None


def _is_definition(text: str) -> bool:
    """Whether ``text`` reads as a glossary definition rather than a formula or a fragment.

    Rejects what a separator match picks up when it is not a glossary: arithmetic
    (``MO2max − MO2standard``), unbalanced brackets (the tail of a parenthetical the
    match started inside), a spaced dash (a heading or a further entry the delimiters
    did not split), and a dangling function word (a phrase cut off mid-sentence).
    """
    if not text or len(text) > thresholds.current().catalog_text_definition_max_chars:
        return False
    if text.count("(") != text.count(")") or text.count("[") != text.count("]"):
        return False
    if _ARITHMETIC.search(text) or _SPACED_DASH.search(text) or _DANGLING_WORD.search(text):
        return False
    return bool(re.match(r"[A-Za-z(]", text))


def _term_pattern(vocabulary: List[str]) -> re.Pattern:
    """The entry-head pattern: ``term [ (units) ] <sep>``.

    Any bare identifier can be a term, so a run's key precision can be measured against
    the table's column names; vocabulary names that are not bare identifiers (``body mass``,
    ``O2.sat``) are added verbatim so they can head an entry too.
    """
    irregular = sorted(
        {_match_key(v) for v in vocabulary if _match_key(v) and not re.fullmatch(_TERM_TOKEN, _match_key(v))},
        key=len, reverse=True,
    )
    term = "|".join([*(re.escape(v) for v in irregular), _TERM_TOKEN])
    return re.compile(
        rf"(?<![A-Za-z0-9_]){_TERM_WRAP}(?P<term>{term}){_TERM_WRAP}"
        rf"(?:[ \t]*\((?P<units>[^()\n]{{1,24}})\))?{_ENTRY_SEP}",
        re.IGNORECASE,
    )


def _as_text_codebook(
    doc: TextContext, resource: str, target_columns: List[str]
) -> Optional[_Dictionary]:
    """Recognise the glossaries in one document as a codebook for ``target_columns``.

    Parses every ``term <sep> definition`` entry, groups adjacent well-formed entries
    into runs, and keeps a run only when it has at least ``catalog_text_codebook_min_entries``
    entries and ``catalog_dictionary_key_precision`` of its terms are target column names — the
    precision rule a codebook table is held to. A malformed entry ends a run. An entry
    that says nothing — its definition only restates the term (``p50 – p50``) — still
    counts toward its run's structure but is not recorded, so the column stays open for
    the reader. Where a term is defined more than once, its first informative entry
    stands.
    """
    vocabulary = {_read_key(c) for c in target_columns if _match_key(c)}
    if not vocabulary:
        return None
    text = doc.read_text(resource)
    heads = list(_term_pattern(target_columns).finditer(text))

    # Parse: each definition runs from its separator to the first stop or the next head.
    parsed: List[Tuple[int, int, Optional[_Entry]]] = []   # (head start, entry end, entry)
    for i, head in enumerate(heads):
        limit = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        region = text[head.end():limit]
        stop = _ENTRY_END.search(region)
        raw = region[: stop.start()] if stop else region
        end = head.end() + len(raw.rstrip())
        definition = " ".join(raw.split()).rstrip(".;, ")
        entry = None
        if _is_definition(definition):
            key = _match_key(head.group("term"))
            description, units = _split_trailing_units(definition)
            units = units or (head.group("units") or "").strip() or None
            if _read_key(description) == _read_key(key):
                description = ""               # restates the term: no meaning, at most units
            entry = _Entry(
                key, description or None, units,
                f"{resource}#{head.start()}-{end}", text[head.start():end],
            )
        parsed.append((head.start(), end, entry))

    # Group into runs of adjacent well-formed entries.
    runs: List[List[_Entry]] = []
    current: List[_Entry] = []
    previous_end: Optional[int] = None
    for start, end, entry in parsed:
        adjacent = previous_end is not None and _RUN_GAP.fullmatch(text[previous_end:start])
        if entry is None or not adjacent:
            if current:
                runs.append(current)
            current = []
        if entry is not None:
            current.append(entry)
        previous_end = end if entry is not None else None
    if current:
        runs.append(current)

    by_name: Dict[str, _Entry] = {}
    for run in runs:
        keyed = sum(_read_key(e.key) in vocabulary for e in run)
        limits = thresholds.current()
        if (
            len(run) < limits.catalog_text_codebook_min_entries
            or keyed / len(run) < limits.catalog_dictionary_key_precision
        ):
            continue
        for e in run:
            if e.description or e.units:
                by_name.setdefault(_read_key(e.key), e)
    if not by_name:
        return None
    return _Dictionary(resource, "text_codebook", "medium", by_name)


def looks_like_dictionary(source: TabularContext, columns: List[str]) -> bool:
    """True when ``source`` is recognisable as a data dictionary for ``columns``.

    The resolver already detects a dictionary structurally — a column whose values
    *are* the data's column names. This exposes that test so a caller partitioning a
    bundle can ask rather than depend on a filename convention.
    """
    return _as_dictionary(source, columns) is not None


def _codebook_candidates(name, dictionaries) -> List[_Candidate]:
    """What the codebooks propose for one column.

    ``dictionaries`` are the recognised codebooks, table and text alike; each proposes
    at its own method and base confidence. The column's values propose nothing: they
    can tell a date from a number, not which date it is. The reader tier is added
    later, and only to a column this leaves empty (:func:`_read_residuals`).
    """
    candidates: List[_Candidate] = []
    for d in dictionaries:
        entry = d.by_name.get(_read_key(name))
        if entry and (entry.description or entry.units):
            candidates.append(_Candidate(
                entry.description, entry.units, d.method, d.confidence,
                entry.evidence, entry.quote,
            ))
    return candidates

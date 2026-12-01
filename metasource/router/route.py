"""The router: from schema fields to a FieldPlan.

The field-driven inversion. Instead of surveying every source and hoping values
fall out, the router starts from *what it must fill* — the schema's fields
(:attr:`~metasource.schemas.Schema.fields`) — and routes each to the source that
can answer it. A field's sources are of four types (:data:`SOURCE_TYPES`):

- **tool** — computed from the data by a deterministic tool (a record count, a date
  range), run on the table or columns the router binds as its arguments;
- **column** — "which column?", routed over the *enriched* catalog
  (:meth:`Catalog.search`), so opaque names resolved by catalog resolution are reachable;
- **description** — what the catalog says a column is, for a field asking about the
  column rather than for its values: the trait's name or unit, from the trait column's
  description. The column matcher reads the value in it, and the routing keeps it with
  the source the description was read from — a data dictionary's row, a document's
  sentence (:attr:`FieldRouting.description_values`);
- **document** — a meaning stated in prose (abstract, licence), routed over the
  document sources.

A field the schema looks up in a public registry is routed like any other: routing
plans only where the deposit's files answer a field, and the registries are asked after
extraction (:mod:`metasource.external_lookup`).

A field can have sources of more than one type — a column, and a sentence stating the
same value — and each is graded on its own: is it the right source for the field
(:func:`_grade`)? The leading one comes first, and the field's own grade is its leading
source's. A field nothing answers is ``unanswered``.

**Ranking alone over-answers, so two adjudicators sit above it.** BM25's only
reject rule is a non-empty score, which on a labeled bundle answered 88% of a
schema whose true answerable rate was 24% — schema and data are written by
different people, so lexical overlap is coincidence in both directions. Above the
ranking, therefore:

- :mod:`metasource.router.type_fit` (deterministic) grades whether a candidate's type
  and units fit the field — a name field against an integer column, a whole-number
  field against fractional values. A mismatch caps the routing's match at
  ``low``; it never removes a candidate, so a blunt rule cannot hide a right answer.
- the judges (optional, a model) decide what answers each field, or that nothing
  does: a :mod:`tool matcher <metasource.router.tool_matcher>` and a
  :mod:`column matcher <metasource.router.column_matcher>` for the structured tier, and a
  :mod:`passage reader <metasource.router.passage_reader>` for the documents. Their most
  valuable answer is *none*.

With a judge, ``candidates[0]`` is the judge's pick rather than BM25's, so the
leading source and its grade follow a judgement instead of corpus iteration order.

Routing runs as **two passes, not field by field**: the structured tier, then the
documents. With judges, the first pass asks which fields a tool computes, then matches
every field — and every chosen tool's arguments — against the whole catalog; the second
reads each passage once for every field. A judge is a network call and a schema is
dozens of fields, so these shapes — one catalog, many fields; one passage, many fields
— are what keep a routing pass affordable.

**With a reader, the documents are read for every field, not only the ones the data
left.** A column is matched on its name and the catalog's description of it, and both
can be thin or wrong: ``p50`` matched to an oxygen *condition* is a fish's response
read as the tank's. What the documentation states about the field is the check on
that, so a field the data answers keeps the sentences that state it beside its tool or
column, and extraction settles any disagreement between them
(:mod:`metasource.extract.arbiter`). A located sentence is graded by the reader's
confidence, as a match is by the matcher's, rather than ranked below the data.

**With judges on, BM25 decides nothing it could get wrong.** The column matcher sees
the whole catalog, and the passage reader reads every passage for every unanswered
field; BM25 only chooses a field's passages when a bundle has too many to read
(``router_read_all_max_passages``). Without judges it is the router: rank 1 is the
answer.

**A property that repeats is read for its records too.** A passage that states a field
of one — a study's conditions — is read once more, for the records it describes, each as
a whole (:meth:`~metasource.router.passage_reader.PassageReader.read_records`): kept on
the plan (:attr:`FieldPlan.described`), and matched with the records the data holds in
extraction (:mod:`metasource.extract.repeating`).

The output is a :class:`FieldPlan` — the persisted routing artifact and the
source of truth extraction reads from. Coverage falls
straight out of it: a field the router cannot route is flagged **before**
extraction, which is the confabulation signal moved upstream.

The router calls the contexts' search methods directly, so its searches are not
recorded in the evidence ledger (:mod:`metasource.provenance`); only tool calls are.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

import yaml

from metasource.context.base_context import (
    EvidenceRef,
    Searchable,
    bm25_scores,
    content_terms,
    tokenize,
)
from metasource import thresholds
from metasource.router.catalog import UNRESOLVED, Catalog, ResolvedColumn, pack_contiguous
from metasource.router.column_matcher import (
    ColumnGroup,
    ColumnMatcher,
    group_card,
    merge_columns,
    table_card,
)
from metasource.router.judge import (
    CELLS,
    DESCRIPTION,
    TABLE_PREFIX,
    TOOL_PREFIX,
    Verdict,
    rank_of,
    weaker,
)
from metasource.router.licence import asks_for_licence, is_licence_file
from metasource.router.passage_reader import PassageReader, RecordRequest, passage_card
from metasource.router.quotes import locate_quote
from metasource.router.tool_matcher import ToolMatcher, tool_card
from metasource.router.type_fit import argument_mismatch, mismatch, mismatches, variations
from metasource.old_saved_files import upgrade_plan, upgrade_routing
from metasource.schemas import FieldSpec, RepeatingGroup, Schema


#: The type of source each kind of candidate is: a tool run on the data, a column's
#: values, what the catalog says a column is, or a sentence in a document.
SOURCE_TYPES = {"tool": "tool", "computed_column": "column",
                "column_description": "description", "quoted_span": "document"}


#: What a display says where a judge gave no reason: a model's answer that left its
#: ``because`` out, or a source chosen by nothing that says why.
NO_REASON = "no reason given"


def source_type(candidate: EvidenceRef) -> str:
    """The type of source ``candidate`` is (:data:`SOURCE_TYPES`)."""
    return SOURCE_TYPES.get(candidate.kind, "column")


@dataclass(frozen=True)
class StatedValue:
    """A value the passage reader read in one passage, and the sentences that state it.

    What extraction takes a document field's value from. The citations are aligned with
    the quotes, ``None`` for a quote that could not be located in the passage.
    """

    value: Any                              # None when the reader gave none
    quotes: Tuple[str, ...]
    citations: Tuple[Optional[str], ...]    # resource#start-end of each quote
    confidence: str = "none"                # the reader's, for this passage
    because: str = ""
    #: Whether each located quote is the passage's own characters, aligned with the
    #: citations: one found only once case, spacing or what is not a letter or digit is
    #: set aside is not (:func:`~metasource.router.quotes.locate_quote`). Empty in a plan
    #: saved before it was kept, whose quotes count as exact.
    exact: Tuple[bool, ...] = ()
    #: The passage says the field does not apply, in the quotes, rather than stating a
    #: value: ``value`` is then ``None``.
    not_applicable: bool = False

    def is_exact(self, index: int) -> bool:
        """Is the ``index``-th quote, located, the passage's own characters?"""
        return index >= len(self.exact) or self.exact[index]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "quotes": list(self.quotes),
            "citations": list(self.citations),
            "confidence": self.confidence,
            "because": self.because,
            "exact": list(self.exact),
            **({"not_applicable": True} if self.not_applicable else {}),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StatedValue":
        return cls(
            value=data.get("value"),
            quotes=tuple(data.get("quotes") or ()),
            citations=tuple(data.get("citations") or ()),
            confidence=data.get("confidence", "none"),
            because=data.get("because", ""),
            exact=tuple(bool(exact) for exact in data.get("exact") or ()),
            not_applicable=bool(data.get("not_applicable")),
        )


@dataclass(frozen=True)
class DescribedRecord:
    """One record of a property that repeats, as a passage describes it — the condition
    the animals were acclimated in: each field it gives, with its value and the sentence
    that states it, located."""

    passage: str                       # the passage's ref: doc::readme
    values: Dict[str, StatedValue]     # by field

    def to_dict(self) -> Dict[str, Any]:
        return {"passage": self.passage,
                "values": {path: value.to_dict() for path, value in self.values.items()}}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DescribedRecord":
        return cls(data.get("passage", ""),
                   {path: StatedValue.from_dict(value)
                    for path, value in (data.get("values") or {}).items()})


@dataclass
class FieldRouting:
    """Where one field is routed, and on what candidate evidence."""

    field_path: str
    query: str                              # the field description, used as the query
    #: Every source that answers the field, the leading one first: the data's tool runs
    #: or columns, then each sentence the documents state it in. Each carries its own
    #: grade, ``match``: is it the right source for the field?
    candidates: List[EvidenceRef] = field(default_factory=list)
    #: The field's grade: its leading source's — the weakest of that source's candidates,
    #: a column in several tables or a tool's runs — capped when two sources disagree.
    #: high | medium | low | none. How the value follows from it is extraction's grade,
    #: its support.
    match: str = "none"
    status: str = "routed"                  # routed | unanswered
    #: The column matcher's verdict on the field itself, whatever answers it in the end:
    #: the column group it picked (``None`` when it picked none), and its reason — for
    #: its pick, or for picking none. Both ``None`` when the matcher did not run.
    column_choice: Optional[str] = None
    column_note: Optional[str] = None
    #: Each passage the passage reader found stating the field, whether or not the data
    #: answers it too: the value it gives, the sentences quoted and where they are, and
    #: its own reason — located passages first, then the strongest. The one place a
    #: routing keeps its quotes; :meth:`quotes` lists them all.
    passage_values: List[StatedValue] = field(default_factory=list)
    #: The value the column matcher read in a column's description, for a field asking
    #: about the column rather than for its values: once per source the catalog took
    #: the description from — a data dictionary's row, a document's sentence — with that
    #: source's words and citation. Empty when no description answers the field.
    description_values: List[StatedValue] = field(default_factory=list)
    mismatches: List[str] = field(default_factory=list)  # candidates or arguments that do not fit
    varies: List[str] = field(default_factory=list)      # columns whose values differ, noted only
    # Populated when the tool matcher chose a tool for the field, whether or not it runs:
    tool_choice: Optional[str] = None      # the tool's ref
    tool_note: Optional[str] = None        # why, and why it was not run if it was not
    #: One argument set per run of the tool — ``resource`` plus any column arguments —
    #: aligned with the routing's tool candidates. Empty when no tool runs.
    tool_arguments: List[Dict[str, str]] = field(default_factory=list)
    #: The column matcher's reason for what it chose for each of the tool's arguments,
    #: by argument: why the tool runs on that table, or is given that column.
    tool_argument_notes: Dict[str, str] = field(default_factory=dict)
    #: For a field nothing answers, what the router found besides the matchers' reasons:
    #: how many passages were read without one stating it, or that no column or passage
    #: shares a word with the field's description. :meth:`why_unanswered` joins them.
    unanswered_note: Optional[str] = None

    @property
    def lead(self) -> Optional[EvidenceRef]:
        """The leading source; ``None`` for a field nothing answers."""
        return self.candidates[0] if self.candidates else None

    def reason_for(
        self, candidate: EvidenceRef, arguments: Optional[Mapping[str, str]] = None
    ) -> str:
        """Why ``candidate`` is a source for the field, as what chose it said: the tool
        matcher's reason for a tool run, with the column matcher's for each argument the
        run is given (``arguments``); the column matcher's for a column, which it chose
        once for every table the column is in; the words shared with the field's
        description for one a word search ranked. A passage's is on its value, in
        :attr:`passage_values`. Empty when nothing gave one."""
        if candidate.kind == "tool" and self.tool_note:
            given = self.tool_argument_notes.items()
            return " · ".join([self.tool_note] + [
                f"{name}: {note}" for name, note in given
                if arguments is None or name in arguments])
        if candidate.kind in ("computed_column", "column_description") and self.column_note:
            return self.column_note
        if candidate.matched_terms:
            return (f"shares {', '.join(candidate.matched_terms)} with the field's "
                    "description")
        return ""

    def checks_on(
        self, candidate: EvidenceRef, arguments: Optional[Mapping[str, str]] = None
    ) -> List[str]:
        """The type-fit findings about ``candidate`` alone: a column's mismatch with the
        field or the variation of its values; for a tool run, a column it is given that
        does not fit its argument. Each as its reason, prefixed ``mismatch`` or
        ``varies``."""
        if candidate.kind == "tool":
            table = (arguments or {}).get("resource", "")
            refs = {f"{table}::{column}" for name, column in (arguments or {}).items()
                    if name != "resource"}
        else:
            refs = {f"{candidate.resource}::{candidate.locator}"}
        found = []
        for label, lines in (("mismatch", self.mismatches), ("varies", self.varies)):
            for line in lines:
                ref, _, reason = line.partition(" — ")
                if ref in refs:
                    found.append(f"{label}: {reason}")
        return found

    def why_unanswered(self) -> str:
        """Why nothing answers the field: the column matcher's reason, the tool
        matcher's if its tool could not run, and what the router found
        (:attr:`unanswered_note`). Empty when none of them said."""
        return "; ".join(note for note in (self.column_note, self.tool_note,
                                           self.unanswered_note) if note)

    def source_types(self) -> List[str]:
        """The types of the field's sources (:data:`SOURCE_TYPES`), the leading one's
        first, each once."""
        return list(dict.fromkeys(source_type(c) for c in self.candidates))

    def quotes(self) -> List[Tuple[str, Optional[str]]]:
        """Every sentence quoted as stating the field, with its ``resource#start-end``
        (``None`` where it could not be located), passage by passage."""
        return [
            pair for stated in self.passage_values
            for pair in zip(stated.quotes, stated.citations)
        ]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field_path": self.field_path,
            "query": self.query,
            "status": self.status,
            "match": self.match,
            "column_choice": self.column_choice,
            "column_note": self.column_note,
            "passage_values": [v.to_dict() for v in self.passage_values],
            **({"description_values": [v.to_dict() for v in self.description_values]}
               if self.description_values else {}),
            "mismatches": self.mismatches,
            "varies": self.varies,
            "tool_choice": self.tool_choice,
            "tool_note": self.tool_note,
            "tool_arguments": self.tool_arguments,
            **({"tool_argument_notes": self.tool_argument_notes}
               if self.tool_argument_notes else {}),
            **({"unanswered_note": self.unanswered_note} if self.unanswered_note else {}),
            "candidates": [c.to_dict() for c in self.candidates],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FieldRouting":
        """Rebuild a routing from :meth:`to_dict`'s output; one an older version saved, in
        the current shape (:func:`~metasource.old_saved_files.upgrade_routing`)."""
        data = upgrade_routing(data)
        return cls(
            field_path=data["field_path"],
            query=data.get("query", ""),
            candidates=[EvidenceRef.from_dict(c) for c in data.get("candidates") or []],
            match=data.get("match", "none"),
            status=data.get("status", "routed"),
            column_choice=data.get("column_choice"),
            column_note=data.get("column_note"),
            passage_values=[StatedValue.from_dict(v)
                            for v in data.get("passage_values") or []],
            description_values=[StatedValue.from_dict(v)
                                for v in data.get("description_values") or []],
            mismatches=list(data.get("mismatches") or []),
            varies=list(data.get("varies") or []),
            tool_choice=data.get("tool_choice"),
            tool_note=data.get("tool_note"),
            tool_arguments=list(data.get("tool_arguments") or []),
            tool_argument_notes=dict(data.get("tool_argument_notes") or {}),
            unanswered_note=data.get("unanswered_note"),
        )


@dataclass
class FieldPlan:
    """The persisted routing artifact: one FieldRouting per leaf field."""

    schema_name: str
    routings: Dict[str, FieldRouting]
    #: The refs of every tool the tool matcher was shown. Empty when it did not run.
    tools_shown: List[str] = field(default_factory=list)
    #: The refs of every card the column matcher was shown — the same catalog for every
    #: field, so recorded once here rather than as a candidate list on each routing.
    #: Empty when no matcher ran.
    catalog_shown: List[str] = field(default_factory=list)
    #: Did a judge decide the routings? A consumer measuring *retrieval* needs to know:
    #: with judges on, nothing was filtered out for retrieval to have missed.
    judged: bool = False
    #: Did the passage reader read the documents? Then every field a passage states
    #: carries the value it states, in :attr:`FieldRouting.passage_values`.
    passages_read: bool = False
    #: The records the documents describe of each property that repeats, by its path,
    #: passage by passage: matched with the data's in extraction. Empty with no passage
    #: reader, or no such property.
    described: Dict[str, List[DescribedRecord]] = field(default_factory=dict)

    def unanswered(self) -> List[str]:
        """Fields with no candidate source — flagged before extraction runs."""
        return [p for p, r in self.routings.items() if r.status == "unanswered"]

    def coverage(self) -> Dict[str, Any]:
        """A one-glance report: how many fields routed, where, and how grounded.

        ``by_source_type`` counts the fields with a source of each type: a field with a
        column and a document is counted under both. Without judges only the leading
        candidate is a source; the rest are guesses ranked below it.
        """
        by_source_type: Dict[str, int] = {}
        by_match: Dict[str, int] = {}
        for r in self.routings.values():
            for kind in r.source_types() if self.judged else r.source_types()[:1]:
                by_source_type[kind] = by_source_type.get(kind, 0) + 1
            by_match[r.match] = by_match.get(r.match, 0) + 1
        total = len(self.routings)
        unanswered = self.unanswered()
        return {
            "total": total,
            "routed": total - len(unanswered),
            "unanswered": unanswered,
            "by_source_type": by_source_type,
            "by_match": by_match,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_name": self.schema_name,
            "routings": {p: r.to_dict() for p, r in self.routings.items()},
            "judged": self.judged,
            "passages_read": self.passages_read,
            "tools_shown": self.tools_shown,
            "catalog_shown": self.catalog_shown,
            **({"described_records": {path: [record.to_dict() for record in records]
                                      for path, records in self.described.items()}}
               if self.described else {}),
            "coverage": self.coverage(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FieldPlan":
        """Rebuild a plan from :meth:`to_dict`'s output — what extraction reads.

        ``coverage`` is not read back: it is derived from the routings, so a saved
        plan whose coverage disagreed with them would be believed over them. One an
        older version saved is read in the current shape
        (:func:`~metasource.old_saved_files.upgrade_plan`).
        """
        data = upgrade_plan(data)
        return cls(
            schema_name=data["schema_name"],
            routings={
                path: FieldRouting.from_dict(routing)
                for path, routing in (data.get("routings") or {}).items()
            },
            tools_shown=list(data.get("tools_shown") or []),
            catalog_shown=list(data.get("catalog_shown") or []),
            judged=bool(data.get("judged", False)),
            passages_read=bool(data.get("passages_read", False)),
            described={path: [DescribedRecord.from_dict(record) for record in records]
                       for path, records in (data.get("described_records") or {}).items()},
        )

    def save(self, path: Path) -> Path:
        """Write this plan for a later :meth:`load`: YAML, or JSON when ``path`` ends in
        ``.json``. YAML is the default because a plan is read by people as well."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Through JSON first, so a span's tuple locator is written as a plain list.
        data = json.loads(json.dumps(self.to_dict(), default=str))
        path.write_text(
            json.dumps(data, indent=1) if path.suffix == ".json"
            else yaml.safe_dump(data, sort_keys=False, width=100)
        )
        return path

    @classmethod
    def load(cls, path: Path) -> "FieldPlan":
        """Read a plan :meth:`save` wrote, in either shape."""
        path = Path(path)
        text = path.read_text()
        return cls.from_dict(json.loads(text) if path.suffix == ".json" else yaml.safe_load(text))


def _pack(chunks: List[Any]) -> List[List[Any]]:
    """Group consecutive chunks into passages of up to ``router_passage_max_chars``.

    Contiguous (:func:`~metasource.router.catalog.pack_contiguous`) because a router candidate's
    locator is a span: ``text[start:end]`` is then the passage exactly, so a citation
    located inside it stays a true document offset.
    """
    return pack_contiguous(chunks, thresholds.current().router_passage_max_chars)


def _document_corpus(
    docs: List[Searchable], packed: bool = True
) -> Tuple[List[EvidenceRef], List[List[str]]]:
    """Every document as candidates — packed into passages, or chunk by chunk.

    **The router only widens what it offers when something can narrow it again.**
    ``packed`` is therefore the passage reader's presence. With a judge, whole passages go out
    and come back narrowed to the cited sentence (:func:`_cite`) — broad retrieval,
    precise result. Without one, rank 1 *is* the answer, so a passage-wide candidate
    would hand extraction a whole section where it used to get the right paragraph,
    and every field of one small document would seed the identical span. Unjudged
    retrieval has to be precise, because nothing downstream will fix it.

    Ranking the chunks and keeping the best three answers the wrong question. A field
    description is written in schema vocabulary and the document in the author's, so
    the paragraph that answers a field routinely shares no word with it: ``photoperiod``
    against "a 12:12-h light–dark cycle" scores zero, and a paragraph naming the
    species, the temperature, the food and the life stage is dropped for every one of
    those fields at once. That is not a ranking a better lexical scorer fixes — the
    term is absent, and a filter cannot recover what it discarded.

    So nothing is discarded. The corpus is packed into whole passages and *all* of them
    are offered, ordered by score; with a small document set every passage survives the
    top-``k`` cut, and a large one still degrades gently, since ``k`` passages cover an
    order of magnitude more text than ``k`` chunks did.

    Built once per routing pass: chunking and tokenizing are per corpus, not per field.
    """
    refs: List[EvidenceRef] = []
    tokens: List[List[str]] = []
    for doc in docs:
        for resource in getattr(doc, "resources", []):
            chunks = list(doc.iter_chunks(resource))
            if not chunks:
                continue
            text = doc.read_text(resource)
            for run in (_pack(chunks) if packed else [[c] for c in chunks]):
                start = run[0].start_offset
                end = run[-1].start_offset + len(run[-1].text)
                passage = text[start:end]
                refs.append(
                    EvidenceRef(
                        resource=resource, locator=(start, end), kind="quoted_span",
                        snippet=passage[:200] + ("…" if len(passage) > 200 else ""),
                        score=0.0,
                    )
                )
                tokens.append(tokenize(passage))
    return refs, tokens


def _search_docs(
    corpus: Tuple[List[EvidenceRef], List[List[str]]],
    query: str,
    k: int,
    offer_unscored: bool = False,
) -> List[EvidenceRef]:
    """Order the document passages against one field's query, best first.

    ``offer_unscored`` decides what happens when *nothing* scores — the ``photoperiod``
    case, where the field's every term is absent from the corpus and the answer is in
    it anyway. Offering the passages regardless is the only way such a field can be
    answered, **and it is only defensible when something can refuse them**: a judge
    may answer "none", where a bare ranking takes rank 1 on faith. So the router
    passes it only with a judge. Without one an empty result stands, and the field is
    reported ``unanswered`` — a coverage gap is the honest reading of a corpus the
    query cannot reach, and far better than a coin flip with a citation attached.
    """
    refs, tokens = corpus
    if not refs:
        return []
    terms = content_terms(query)
    scores = bm25_scores(terms, tokens)
    ranked = [
        EvidenceRef(
            resource=r.resource, locator=r.locator, kind=r.kind,
            snippet=r.snippet, score=s, matched_terms=_shared(terms, words),
        )
        for r, words, s in zip(refs, tokens, scores)
        if s > 0
    ]
    if not ranked and offer_unscored:
        ranked = list(refs)
    ranked.sort(key=lambda r: r.score, reverse=True)
    return ranked[:k]


def _passage_reader(docs: List[Searchable]):
    """Resolve a span candidate back to the **full text it points at**.

    ``EvidenceRef.snippet`` is a 200-character preview — its stated purpose — while a
    retrieved chunk runs to thousands. Handing the judge the preview withholds most of
    what retrieval just found, and the sentence that answers the field is as likely to
    fall past the cut as before it. The span is the pointer; this dereferences it.

    Returns ``None`` for anything that is not a located span, which is every structured
    candidate: a column's card is what catalog resolution produced, not a slice of a document.
    """
    by_resource: Dict[str, Searchable] = {}
    for doc in docs:
        for resource in getattr(doc, "resources", []):
            by_resource.setdefault(resource, doc)

    def read(candidate: EvidenceRef) -> Optional[str]:
        locator = candidate.locator
        doc = by_resource.get(candidate.resource)
        if candidate.kind != "quoted_span" or doc is None:
            return None
        if not isinstance(locator, (tuple, list)) or len(locator) != 2:
            return None
        start, end = locator
        return doc.read_text(candidate.resource)[start:end]

    return read


def _cite(
    candidate: EvidenceRef, quote: str, passage
) -> Tuple[EvidenceRef, Optional[str], bool]:
    """Narrow a span candidate to the sentence the judge actually cited.

    The chunk is where *retrieval* stopped; the quote is where the answer is. Locating
    one inside the other is the same proposes/disposes move catalog resolution makes for a prose
    read (:func:`~metasource.router.quotes.locate_quote`): the model proposes a verbatim
    sentence, and finding it in the source disposes of it — yielding a citation a
    verifier can check by reading, instead of a 2 000-character chunk whose boundaries
    are an artifact of the chunker.

    A paraphrase that cannot be located returns the candidate unchanged, with no
    citation. Its passage's reader graded it ``low`` already, so an unlocatable quote
    is graded; this only declines to invent a span for it. The last of
    the three is whether the sentence located is the quote's own characters.
    """
    text = passage(candidate) if passage else None
    located = locate_quote(quote, text) if text else None
    if located is None or not isinstance(candidate.locator, (tuple, list)):
        return candidate, None, False
    base = candidate.locator[0]
    start, end = base + located.start, base + located.end
    cited = EvidenceRef(
        resource=candidate.resource, locator=(start, end), kind=candidate.kind,
        # The snippet becomes the cited sentence itself: a preview of a chunk is a
        # worse handoff than the one sentence that was judged to answer the field.
        snippet=text[located.start : located.end], score=candidate.score,
    )
    return cited, f"{candidate.resource}#{start}-{end}", located.exact


def _cite_all(
    candidate: EvidenceRef, quotes: Sequence[str], passage
) -> Tuple[List[EvidenceRef], List[Optional[str]], List[bool]]:
    """One span per located quote, a citation per quote (``None`` where not located),
    and whether each is the passage's own characters.

    A passage none of whose quotes can be located stays a candidate at full width:
    the reader said it states the field, and nothing narrower can be shown.
    """
    spans: List[EvidenceRef] = []
    citations: List[Optional[str]] = []
    exact: List[bool] = []
    for quote in quotes:
        cited, citation, as_quoted = _cite(candidate, quote, passage)
        citations.append(citation)
        exact.append(as_quoted)
        if citation is not None and all(span.locator != cited.locator for span in spans):
            spans.append(cited)
    return spans or [candidate], citations, exact


def _structured_candidates(
    query: str, catalog: Optional[Catalog], k: int
) -> List[EvidenceRef]:
    """Rank the query against the *structured* corpus, schema-agnostically.

    The corpus is the field-answering tools (by their own descriptions) plus the
    enriched columns, pooled into one BM25 ranking — both are short, comparable
    documents, so a tool and a column compete on equal footing. The winner leads, of
    whatever type it is. No field-name table anywhere.

    A tool that needs columns is left out: without a column matcher nothing can choose
    them, and a routing to a tool that cannot run is no routing.
    """
    from metasource.tools.base import field_answering_tools

    entries: List[EvidenceRef] = []
    docs: List[List[str]] = []

    for tool in field_answering_tools():
        if tool.column_args:
            continue
        entries.append(
            EvidenceRef(
                resource="", locator=tool.name, kind="tool",
                snippet=tool.description or tool.name, score=0.0,
            )
        )
        docs.append(tokenize(f"{tool.name} {tool.description or ''}"))

    if catalog is not None:
        for col in catalog.columns:
            entries.append(
                EvidenceRef(
                    resource=col.resource, locator=col.name, kind="computed_column",
                    snippet=f"{col.name}: {col.description or col.value_label or col.dtype}",
                    score=0.0,
                )
            )
            docs.append(tokenize(col.document()))

    terms = content_terms(query)
    scores = bm25_scores(terms, docs)
    ranked = [
        EvidenceRef(
            resource=e.resource, locator=e.locator, kind=e.kind,
            snippet=e.snippet, score=s, matched_terms=_shared(terms, words),
        )
        for e, words, s in zip(entries, docs, scores)
        if s > 0
    ]
    ranked.sort(key=lambda r: r.score, reverse=True)
    return ranked[:k]


def _shared(terms: Sequence[str], words: Sequence[str]) -> Tuple[str, ...]:
    """The query ``terms`` a document's ``words`` hold, each once, in the query's order."""
    held = set(words)
    return tuple(term for term in dict.fromkeys(terms) if term in held)


def _routing(
    spec: FieldSpec,
    candidates: List[EvidenceRef],
    catalog: Optional[Catalog],
    decision: Optional[Verdict] = None,
    *,
    values: Optional[List[StatedValue]] = None,
    described: Optional[List[StatedValue]] = None,
    arguments: Optional[List[Dict[str, str]]] = None,
    argument_mismatches: Optional[List[str]] = None,
    ceiling: str = "high",
) -> FieldRouting:
    """A routed field, led by ``candidates[0]``; ``decision`` when a judge chose it.

    Each candidate is graded (:func:`_grade`): one the caller graded already keeps its
    grade — a passage by its reader's confidence, a tool by its matcher's — and the rest
    are graded by ``decision``, the judge's choice of the leading source. The judges'
    reasons are kept where each was given, not here: the column matcher's
    (:func:`_note_column`), the tool matcher's (:func:`_note_tool`), each passage's on
    its value, ``values``. ``ceiling``
    caps every one when the caller knows of a disagreement between them: two routes to
    one value, neither trusted past it — and the value read in a column's description,
    ``described``, with them.

    The field's grade is its leading source's: the weakest of that source's candidates
    — with a judge, a column group in each table or a tool's runs, which are one
    source; without one, the first candidate alone, as the rest are guesses ranked
    below it. A passage is one source of its own.
    """
    confidence = decision.confidence if decision is not None else None
    candidates = [
        replace(c, match=weaker(c.match or _grade(spec, c, catalog, confidence), ceiling))
        for c in candidates
    ]
    top = candidates[0]
    leading = (
        [c for c in candidates if c.kind == top.kind]
        if decision is not None and top.kind != "quoted_span" else [top]
    )
    match = min((c.match for c in leading), key=rank_of)
    return FieldRouting(
        field_path=spec.path, query=spec.description or spec.path,
        candidates=candidates, match=match,
        # For a document field, the value each stating passage gives and the sentences
        # it was read from, checked against the passage: what extraction reads.
        passage_values=list(values or []),
        description_values=[replace(stated, confidence=weaker(stated.confidence, ceiling))
                            for stated in described or []],
        mismatches=mismatches(spec, candidates, catalog) + list(argument_mismatches or []),
        varies=variations(spec, candidates, catalog),
        tool_arguments=list(arguments or []),
    )


def _misfits(spec: FieldSpec, candidate: EvidenceRef, catalog: Optional[Catalog]) -> bool:
    """Does a column's type or units not fit the field?"""
    if candidate.kind != "computed_column" or catalog is None:
        return False
    column = catalog.find(candidate.locator, candidate.resource)
    return column is not None and mismatch(spec, column) is not None


def _unanswered(spec: FieldSpec, *, matched: bool, read: Optional[int]) -> FieldRouting:
    """A field no tier could answer — coverage, computed before extraction runs.

    It carries no candidates: a passage or column that does not answer the field is not
    a place to look for its value. What the judges were shown is recorded once on the
    plan (``catalog_shown``, ``tools_shown``), and the column matcher's reason is its
    own note (:func:`_note_column`). The router's note says the rest: that no column
    shares a word with the field's description, when no matcher was there to say
    (``matched``), and how many passages the reader read for it (``read``), or, with
    no reader, that no passage shares a word with it.
    """
    words = "a word with the field's description"
    if read is None and not matched:
        note = f"no column, tool or passage shares {words}"
    else:
        documents = (f"no passage shares {words}" if read is None
                     else "there are no documents to read" if read == 0
                     else "the one passage read does not state it" if read == 1
                     else f"none of the {read} passages read states it")
        note = documents if matched else f"no column or tool shares {words}; {documents}"
    return FieldRouting(
        field_path=spec.path, query=spec.description or spec.path,
        match="none", status="unanswered", unanswered_note=note,
    )


# ---------------------------------------------------------------------------
# Tier 1 with judges: which fields a tool computes, then what everything runs on
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Slot:
    """One argument a chosen tool must be given, asked of the column matcher as a line."""

    name: str              # "resource", or one of the tool's column arguments
    values: str            # "table" for resource; else the ColumnArg's kind
    line: FieldSpec        # what the column matcher answers, path ``field[name]``


def _first_sentence(text: Optional[str]) -> str:
    flat = " ".join((text or "").split())
    end = flat.find(". ")
    return flat if end == -1 else flat[: end + 1]


def _slots(spec: FieldSpec, tool: Any) -> List[_Slot]:
    """The arguments ``tool`` must be given to compute ``spec``, as column-matcher lines.

    A tool that declares columns runs on the table holding them, so it is asked only for
    those. One that takes only a table is asked for the table. One that takes neither
    runs over the whole context and needs nothing.
    """
    purpose = f"to compute {spec.path}: {spec.description or spec.path}"
    declared = tool.column_args
    if declared:
        return [
            _Slot(name, arg.values, FieldSpec(
                path=f"{spec.path}[{name}]", type="column", required=True,
                description=f"{arg.holds} — for {tool.name}, {purpose}",
            ))
            for name, arg in declared.items()
        ]
    if tool.resource_scoped:
        return [_Slot("resource", "table", FieldSpec(
            path=f"{spec.path}[resource]", type="table", required=True,
            description=(
                f"the table to run {tool.name} on "
                f"({_first_sentence(tool.description)}), {purpose}"
            ),
        ))]
    return []


@dataclass
class _Tooling:
    """What the tool matcher chose, and the argument lines each choice needs."""

    verdicts: Dict[str, Verdict] = field(default_factory=dict)
    tools: Dict[str, Any] = field(default_factory=dict)          # tool name -> tool
    slots: Dict[str, List[_Slot]] = field(default_factory=dict)  # field path -> arguments
    shown: List[str] = field(default_factory=list)               # every tool ref shown

    @property
    def lines(self) -> List[FieldSpec]:
        return [slot.line for slots in self.slots.values() for slot in slots]

    @property
    def wants_tables(self) -> bool:
        return any(slot.values == "table" for slots in self.slots.values() for slot in slots)


def _match_tools(tool_matcher: ToolMatcher, specs: List[FieldSpec]) -> _Tooling:
    """Ask which fields a tool computes — with the fields and the tools, nothing else."""
    from metasource.tools.base import field_answering_tools

    tools = {tool.name: tool for tool in field_answering_tools()}
    cards = [tool_card(tool) for tool in tools.values()]
    verdicts = tool_matcher.match(fields=specs, cards=cards)
    slots = {
        spec.path: _slots(spec, tools[decision.choice[len(TOOL_PREFIX):]])
        for spec in specs
        if (decision := verdicts.get(spec.path)) is not None and not decision.abstained
    }
    return _Tooling(verdicts, tools, slots, [card["ref"] for card in cards])


@dataclass
class _Matching:
    """What the column matcher decided, and what it needs to fan a match back out."""

    verdicts: Dict[str, Verdict]
    groups: Dict[str, ColumnGroup]            # group ref -> its columns
    shown: List[str]                          # every card ref the matcher saw


def _match(
    matcher: ColumnMatcher,
    specs: List[FieldSpec],
    tooling: _Tooling,
    catalog: Optional[Catalog],
) -> _Matching:
    """Match every field, and every chosen tool's arguments, against the whole catalog.

    Nothing is withheld on type or units. Each card carries its column's dtype, units,
    value range and distinct values, so a mismatch is in front of the model when it
    decides; the router grades the pick afterwards (:func:`_routing`). Showing every
    line the same catalog is also what lets them share calls: the matcher splits only
    by size. A card per table is added only when some tool asks for a table.
    """
    columns = catalog.columns if catalog is not None else []
    groups = merge_columns(columns)
    tables: Dict[str, List[ResolvedColumn]] = {}
    if tooling.wants_tables:
        for column in columns:
            tables.setdefault(column.resource, []).append(column)
    cards = (
        [table_card(name, members) for name, members in tables.items()]
        + [group_card(group) for group in groups]
    )
    return _Matching(
        verdicts=matcher.match_many(requests=[(specs + tooling.lines, cards)]),
        groups={group.ref: group for group in groups},
        shown=[card["ref"] for card in cards],
    )


@dataclass
class _Binding:
    """The tool chosen for a field with its arguments bound from the column matcher — or why not."""

    decision: Verdict
    tool: Any
    runs: List[Dict[str, str]] = field(default_factory=list)  # one argument set per table
    confidence: str = "none"
    mismatches: List[str] = field(default_factory=list)
    #: The tables whose runs are given a column that does not fit its argument.
    misfits: Set[str] = field(default_factory=set)
    unbound: Optional[str] = None                              # why the tool cannot run
    #: The column matcher's reason for what it chose for each argument, by argument.
    notes: Dict[str, str] = field(default_factory=dict)

    @property
    def columns(self) -> Set[Tuple[str, str]]:
        """Every (table, column) the tool is given."""
        return {
            (run["resource"], value)
            for run in self.runs
            for name, value in run.items()
            if name != "resource"
        }

    def candidates(self) -> List[EvidenceRef]:
        """One tool candidate per run, on the table it runs on."""
        return [
            EvidenceRef(
                resource=run.get("resource", ""), locator=self.tool.name, kind="tool",
                snippet=self.tool.description or self.tool.name, score=0.0,
            )
            for run in self.runs
        ]


def _tables_of(choice: Optional[str], matching: _Matching) -> List[str]:
    """The tables a pick for a ``resource`` argument names: a table, or a column's tables."""
    if not choice:
        return []
    if choice.startswith(TABLE_PREFIX):
        return [choice[len(TABLE_PREFIX):]]
    group = matching.groups.get(choice)
    return list(dict.fromkeys(c.resource for c in group.members)) if group else []


def _bind(
    spec: FieldSpec, tooling: _Tooling, matching: _Matching
) -> Optional[_Binding]:
    """Bind the arguments of the tool chosen for ``spec`` from the column matcher's picks.

    Code, not a model, joins the two answers. Every argument must be answered — a table
    argument by a table, a column argument by a column — and a tool taking several
    columns runs only on a table holding all of them; a merged column group runs the
    tool once per such table. A tool left with an argument unanswered cannot run. A
    bound column whose values do not fit its argument is kept and recorded, to be
    graded (:func:`~metasource.router.type_fit.argument_mismatch`).
    """
    decision = tooling.verdicts.get(spec.path)
    if decision is None or decision.abstained:
        return None
    binding = _Binding(
        decision, tooling.tools[decision.choice[len(TOOL_PREFIX):]],
        confidence=decision.confidence,
    )
    slots = tooling.slots.get(spec.path, [])
    if not slots:
        binding.runs = [{}]
        return binding

    columns: Dict[str, List[ResolvedColumn]] = {}
    for slot in slots:
        verdict = matching.verdicts.get(slot.line.path) or Verdict(choice=None)
        if verdict.because:
            binding.notes[slot.name] = verdict.because
        if slot.values == "table":
            tables = _tables_of(verdict.choice, matching)
            if not tables:
                binding.unbound = f"no table chosen for {slot.name}"
                return binding
            binding.runs = [{"resource": table} for table in tables]
        else:
            group = matching.groups.get(verdict.choice) if verdict.choice else None
            if group is None:
                binding.unbound = f"no column chosen for {slot.name}"
                return binding
            columns[slot.name] = list(group.members)
        binding.confidence = weaker(binding.confidence, verdict.confidence)
    if not columns:
        return binding

    values = {slot.name: slot.values for slot in slots}
    first = next(iter(columns.values()))
    for table in dict.fromkeys(column.resource for column in first):
        found = {
            name: next((c for c in members if c.resource == table), None)
            for name, members in columns.items()
        }
        if any(column is None for column in found.values()):
            continue
        binding.runs.append({"resource": table, **{n: c.name for n, c in found.items()}})
        misfits = [
            f"{table}::{column.name} — {reason}"
            for name, column in found.items()
            if (reason := argument_mismatch(name, values[name], column))
        ]
        binding.mismatches += misfits
        if misfits:
            binding.misfits.add(table)
    if not binding.runs:
        binding.unbound = f"no one table holds a column for each of {', '.join(columns)}"
    return binding


@dataclass(frozen=True)
class _ColumnPick:
    """What the column matcher chose for a field itself: its verdict, the columns it
    named — their cells, or their description — and, for a description, the value read
    in it, stated where the description was read."""

    decision: Verdict
    columns: List[EvidenceRef] = field(default_factory=list)
    described: List[StatedValue] = field(default_factory=list)


def _column_pick(spec: FieldSpec, matching: _Matching) -> _ColumnPick:
    """The column matcher's verdict on the field itself, fanned out to every member column.

    A table named for a field is not an answer to it: tables are offered only for tools.
    """
    decision = matching.verdicts.get(spec.path) or Verdict(
        choice=None, because="the column matcher returned no verdict for this field"
    )
    group = matching.groups.get(decision.choice) if decision.choice else None
    if group is None:
        return _ColumnPick(decision)
    if decision.reads == DESCRIPTION:
        return _ColumnPick(decision, [
            EvidenceRef(
                resource=c.resource, locator=c.name, kind="column_description",
                snippet=f"{c.name}: {c.description or c.units or ''}".rstrip(": "),
                score=0.0,
            )
            for c in group.members
        ], _description_statements(decision, group.members))
    return _ColumnPick(decision, [
        EvidenceRef(
            resource=c.resource, locator=c.name, kind="computed_column",
            snippet=f"{c.name}: {c.description or c.value_label or c.dtype}",
            score=0.0,
        )
        for c in group.members
    ])


def _description_statements(
    decision: Verdict, columns: Sequence[ResolvedColumn]
) -> List[StatedValue]:
    """The value the column matcher read in the description of ``columns``, stated where
    the catalog read that description: once per source, with its words and citation —
    a data dictionary's row (``codebook row 'dev_time'``), a document's sentence
    (``readme#120-180``). Merged columns share a description, often from one source.

    Each is graded as the description column is (:func:`_kind_grade`): no stronger than
    the matcher was sure of reading it, nor than the catalog was of the description. A
    description with no source the catalog cites — a unit read from the column's name —
    is stated with no citation, which extraction cannot read, and says so.
    """
    stated: List[StatedValue] = []
    seen: Set[Optional[str]] = set()
    for column in columns:
        if column.link_evidence in seen:
            continue
        seen.add(column.link_evidence)
        stated.append(StatedValue(
            value=decision.value,
            quotes=(column.link_quote or "",),
            citations=(column.link_evidence,),
            confidence=weaker(decision.confidence,
                              column.link_confidence if column.resolved else "low"),
            because=decision.because,
        ))
    return stated


def _settle_structured(
    spec: FieldSpec,
    binding: Optional[_Binding],
    matching: _Matching,
    catalog: Optional[Catalog],
) -> Optional[FieldRouting]:
    """Tier 1's routing for one field: its tool, its column, both, or neither.

    - **A tool that can run leads.** If the column matcher also picked a column for the
      field and it is one the tool is given, the two agree: one tool routing.
    - **A different column is kept beside it, first.** It was chosen with the data in
      view and the tool without, and two routes to one value is a disagreement for
      extraction to settle, so neither is trusted past ``medium``.

    Each tool run is graded by the tool matcher's confidence, lowered by the column
    matcher's in the columns it is given; a run given a column that does not fit its
    argument is ``low``.
    - **A tool that cannot run is dropped**, and the column pick stands alone.

    A matched column group fans out to every member, so a field answered by the same
    column in six tables routes to all six. No retrieval ranking is appended: the
    matchers saw the whole catalog, which the plan records once.

    A column's description, picked for the field, is a source of its own: the tool
    computes from a column's cells what its description cannot state, so the two never
    agree by sharing a column, and are kept side by side.
    """
    picked = _column_pick(spec, matching)
    decision, columns = picked.decision, picked.columns
    if binding is not None and binding.unbound is None:
        tools = [
            replace(run, match=_grade(spec, run, catalog, binding.confidence,
                                      misfit=run.resource in binding.misfits))
            for run in binding.candidates()
        ]
        led = replace(binding.decision, confidence=binding.confidence)
        options = dict(arguments=binding.runs, argument_mismatches=binding.mismatches)
        if decision.reads == CELLS and {(c.resource, c.locator) for c in columns} <= binding.columns:
            return _routing(spec, tools, catalog, led, **options)
        return _routing(spec, columns + tools, catalog, decision, ceiling="medium",
                        described=picked.described, **options)
    if columns:
        return _routing(spec, columns, catalog, decision, described=picked.described)
    return None


def _note_tool(routing: FieldRouting, binding: Optional[_Binding]) -> None:
    """Record the tool matcher's choice on a routing, whether or not the tool runs, and
    the column matcher's reason for each argument it chose."""
    if binding is None:
        return
    routing.tool_choice = binding.decision.choice
    reasons = [binding.decision.because, f"not run: {binding.unbound}" if binding.unbound else ""]
    routing.tool_note = " — ".join(r for r in reasons if r) or None
    routing.tool_argument_notes = dict(binding.notes)


def _note_column(routing: FieldRouting, spec: FieldSpec, matching: Optional[_Matching]) -> None:
    """Record the column matcher's verdict on the field itself, whatever answers it: the
    column group it picked, and its reason — for that pick, or for none. A table it
    named is no pick: a table answers a tool's argument, not a field."""
    if matching is None:
        return
    decision = _column_pick(spec, matching).decision
    routing.column_choice = decision.choice if decision.choice in matching.groups else None
    routing.column_note = decision.because or None


# ---------------------------------------------------------------------------
# Tier 2 with a judge: read each retrieved passage once, for all its fields
# ---------------------------------------------------------------------------


def _span_key(candidate: EvidenceRef) -> Tuple[str, Any]:
    locator = candidate.locator
    return candidate.resource, tuple(locator) if isinstance(locator, list) else locator


def _read(
    reader: PassageReader,
    specs: List[FieldSpec],
    spans: Dict[str, List[EvidenceRef]],
    passage,
) -> Dict[str, Dict[Tuple[str, Any], Verdict]]:
    """Read each passage once, for every field it is to be read for.

    Which passages a field is read against is :func:`_passages_for`'s decision;
    reading is per passage, so a passage six fields are read against is one call (or
    a few, at the fields-per-call limit), not six. Returns, per field, the verdict
    each of its passages gave.
    """
    order: List[Tuple[str, Any]] = []
    by_span: Dict[Tuple[str, Any], Tuple[EvidenceRef, List[FieldSpec]]] = {}
    for spec in specs:
        for candidate in spans[spec.path]:
            key = _span_key(candidate)
            if key not in by_span:
                order.append(key)
                by_span[key] = (candidate, [])
            by_span[key][1].append(spec)

    requests = [
        (by_span[key][1], passage_card(by_span[key][0], passage(by_span[key][0]) or ""))
        for key in order
    ]
    results = reader.read_many(requests=requests) if requests else []

    readings: Dict[str, Dict[Tuple[str, Any], Verdict]] = {s.path: {} for s in specs}
    for key, result in zip(order, results):
        for spec in by_span[key][1]:
            readings[spec.path][key] = result.get(spec.path) or Verdict(
                choice=None, because="the passage reader returned no verdict"
            )
    return readings


@dataclass(frozen=True)
class _Stated:
    """What the documents state about one field: the sentences, located, each passage's
    value with its quotes, and the verdict of the passage that leads."""

    candidates: List[EvidenceRef]
    values: List[StatedValue]
    lead: Verdict


def _stated(
    ranked: List[EvidenceRef],
    readings: Dict[Tuple[str, Any], Verdict],
    passage,
) -> Optional[_Stated]:
    """Every passage that states the field, each narrowed to the sentences it quoted.

    Several passages can state one field — a README and a methods section both give
    the title — and one passage can state it twice. Each located quote becomes a
    candidate of its own. A passage the reader read and found nothing in is dropped.

    A passage with a quote that could not be found in it is kept, with its value and
    its reason, after every passage whose quotes were all found: a located sentence
    beats a paraphrase, and a value the documents state is not dropped unseen. Its
    reader graded it ``low``, and extraction reads only the quotes that were found.
    Within each, higher confidence leads, then the passage's position in ``ranked`` —
    document order when every passage was read, retrieval rank when BM25 chose them.
    The leading passage's verdict grades a routing the documents lead.

    Each stating passage's value travels with its own quotes and reason
    (:class:`StatedValue`), in the same order: two passages that give two values are two
    sources, and extraction settles them.
    """
    stated = [
        (rank, candidate, verdict)
        for rank, candidate in enumerate(ranked)
        if (verdict := readings.get(_span_key(candidate))) and not verdict.abstained
    ]
    if not stated:
        return None
    stated.sort(key=lambda item: (not item[2].grounded, -rank_of(item[2].confidence),
                                  item[0]))

    candidates: List[EvidenceRef] = []
    values: List[StatedValue] = []
    for _, read, verdict in stated:
        spans, cited, exact = _cite_all(read, verdict.quotes, passage)
        # A sentence the reader read is graded by its confidence in the passage
        # (:func:`_kind_grade`), which it lowers itself for a quote it could not locate.
        candidates += [replace(span, match=verdict.confidence) for span in spans]
        values.append(StatedValue(
            value=verdict.value, quotes=tuple(verdict.quotes), citations=tuple(cited),
            confidence=verdict.confidence, because=verdict.because, exact=tuple(exact),
            not_applicable=verdict.not_applicable,
        ))
    return _Stated(candidates, values, stated[0][2])


def _read_records(
    reader: PassageReader,
    specs: List[FieldSpec],
    repeating: Mapping[str, RepeatingGroup],
    spans: Dict[str, List[EvidenceRef]],
    readings: Dict[str, Dict[Tuple[str, Any], Verdict]],
    passage,
) -> Dict[str, List[DescribedRecord]]:
    """The records the documents describe of each property that repeats.

    Only a passage the reader found stating one of its fields is read for them, once
    per property: one that states none describes none of its records. Each value's
    quotes are located as a field's are.
    """
    requests: List[RecordRequest] = []
    read: List[EvidenceRef] = []           # the passage of each request
    for path, group in repeating.items():
        members = [spec for spec in specs if spec.record_group == path]
        stating: Dict[Tuple[str, Any], EvidenceRef] = {}
        for spec in members:
            for candidate in spans.get(spec.path, []):
                verdict = readings.get(spec.path, {}).get(_span_key(candidate))
                if verdict is not None and not verdict.abstained and not verdict.not_applicable:
                    stating.setdefault(_span_key(candidate), candidate)
        for candidate in stating.values():
            requests.append(RecordRequest(path, group.description, group.identified_by,
                                          members, passage_card(candidate, passage(candidate) or "")))
            read.append(candidate)
    results = reader.read_records_many(requests=requests) if requests else []
    described: Dict[str, List[DescribedRecord]] = {}
    for request, candidate, records in zip(requests, read, results):
        for record in records:
            values = {}
            for path, verdict in record.items():
                _, cited, exact = _cite_all(candidate, verdict.quotes, passage)
                values[path] = StatedValue(
                    value=verdict.value, quotes=tuple(verdict.quotes),
                    citations=tuple(cited), confidence=verdict.confidence,
                    because=verdict.because, exact=tuple(exact),
                )
            described.setdefault(request.group, []).append(
                DescribedRecord(request.passage["ref"], values))
    return described


def _add_document_statements(routing: FieldRouting, stated: _Stated) -> None:
    """Put what the documents state beside the data's answer to the same field.

    The data's tool or column still leads — the field's grade stays its own — and the
    located sentences follow it as candidates, each graded by its passage's reader,
    each passage's value and reason on ``passage_values``. Extraction reads both and
    settles them.
    """
    routing.candidates += stated.candidates
    routing.passage_values = list(stated.values)


def _grade(
    spec: FieldSpec, candidate: EvidenceRef, catalog: Optional[Catalog],
    confidence: Optional[str] = None, *, misfit: bool = False,
) -> str:
    """One source's match: is it the right source for the field?

    Its grade by its type (:func:`_kind_grade`), then — when a judge chose it — no
    stronger than the judge's ``confidence``: two hops, and the source is only as strong
    as the weaker. A column whose type or units do not fit the field is ``low`` at most,
    and so is a tool run on a column that does not fit its argument (``misfit``): it may
    still be right, so it stays, but it is a source to check rather than trust.
    """
    grade = _kind_grade(candidate, catalog, judged=confidence is not None)
    if confidence is not None:
        grade = weaker(confidence, grade)
    if misfit or _misfits(spec, candidate, catalog):
        grade = weaker(grade, "low")
    return grade


def _kind_grade(candidate: EvidenceRef, catalog: Optional[Catalog], judged: bool) -> str:
    """A source's match by its type, before a judge's confidence is taken into it.

    A column's match is only as strong as the catalog resolution behind its meaning:
    that the column means what the field asks is a claim the catalog makes, at its own
    confidence. A column nothing describes was matched on its name and values alone.
    ``judged`` — chosen by the column matcher, which weighs its name, units, range and
    values against the field — it is ``medium`` at most: a name such as ``pH`` or
    ``temperature`` says what the column holds, but no source states it. Picked by BM25
    on a shared word, it is ``low``. A column whose sources disagree on its meaning is
    ``low`` either way: what it holds is the open question.

    A tool computes what it says, so it starts ``high``. A span the passage reader read
    (``judged``) is graded by the reader's confidence alone, which the reader caps at
    ``low`` itself when a quote could not be located: a located sentence the reader is
    sure of stands level with a column the matcher is sure of. A span BM25 retrieved
    and nothing read is taken on faith, and ``low``.

    A column's description is as strong as the catalog was of it, as a column's is; a
    column nothing describes has no description to read, and one whose sources
    disagree, no one description: ``low``.
    """
    kind = source_type(candidate)
    if kind == "description":
        column = catalog.find(candidate.locator, candidate.resource) if catalog else None
        return column.link_confidence if column is not None and column.resolved else "low"
    if kind == "column" and catalog is not None:
        # Disambiguate by resource: a multi-table catalog can hold the same column
        # name in two tables, and the candidate names the one it is.
        column = catalog.find(candidate.locator, candidate.resource)
        if column is not None and column.resolved:
            return column.link_confidence
        if column is not None and column.link_method == UNRESOLVED and judged:
            return "medium"
        return "low"
    if kind == "document" and not judged:
        return "low"
    return "high"


def _passages_for(
    specs: List[FieldSpec],
    corpus: Tuple[List[EvidenceRef], List[List[str]]],
    k: int,
    reader: Optional[PassageReader],
) -> Dict[str, List[EvidenceRef]]:
    """The passages each field is read against, in the order they are weighed.

    **With a reader, every passage is read for every field**, in document order, while
    the bundle has at most ``router_read_all_max_passages`` of them. Choosing passages
    by BM25 would save almost nothing — each passage is read once for many fields
    anyway — and would skip, for a field, the passage that states it in words the field
    description does not use: the vocabulary gap the reader exists to cross. Only a
    bundle too large to read whole falls back to BM25, top ``k`` per field.

    Without a reader, BM25 is the router, and rank 1 is the answer.

    **A licence file is offered only to the fields about the licence**
    (:mod:`metasource.router.licence`): it states no other field, and read for every
    field it cost a call per group of them. Its passages do not count toward
    ``router_read_all_max_passages`` either, which bounds what every field is read against.
    """
    refs, tokens = corpus
    kept = [index for index, ref in enumerate(refs) if not is_licence_file(ref.resource)]
    unlicensed = ([refs[index] for index in kept], [tokens[index] for index in kept])

    def offered(spec: FieldSpec) -> Tuple[List[EvidenceRef], List[List[str]]]:
        return corpus if asks_for_licence(spec) else unlicensed

    limit = thresholds.current().router_read_all_max_passages
    if reader is not None and len(unlicensed[0]) <= limit:
        return {spec.path: list(offered(spec)[0]) for spec in specs}
    return {
        spec.path: _search_docs(
            offered(spec), spec.description or spec.path, k, offer_unscored=reader is not None
        )
        for spec in specs
    }


def route_fields(
    schema: Schema,
    catalog: Optional[Catalog] = None,
    docs: Optional[List[Searchable]] = None,
    k: int = 3,
    matcher: Optional[ColumnMatcher] = None,
    reader: Optional[PassageReader] = None,
    tool_matcher: Optional[ToolMatcher] = None,
    repeating: Optional[Mapping[str, RepeatingGroup]] = None,
) -> FieldPlan:
    """Route every field of ``schema`` to a source, producing a FieldPlan.

    ``catalog`` is the enriched column catalog for structural fields;
    ``docs`` are the document sources for narrative fields. A field that neither
    can answer is left ``unanswered`` — coverage, computed before any extraction.

    ``tool_matcher``, ``matcher`` and ``reader`` are the judges. Without them
    rank 1 wins on BM25 score alone, which over-answers badly when the schema and the
    data were authored independently. A tool matcher needs a column matcher, which
    chooses what the tools run on. Every routing is graded on type and unit fit
    (type fit), which lowers its match but never removes a candidate. See
    :mod:`metasource.router.type_fit`, :mod:`metasource.router.tool_matcher`,
    :mod:`metasource.router.column_matcher` and :mod:`metasource.router.passage_reader`.

    ``repeating`` — the schema's properties that repeat, by path — has the reader
    read the passages stating their fields for the records they describe as well.
    """
    if tool_matcher is not None and matcher is None:
        raise ValueError(
            "a tool matcher needs a column matcher: it chooses the table and columns "
            "each tool runs on"
        )
    docs = docs or []
    specs = list(schema.fields)
    passage = _passage_reader(docs)
    corpus = _document_corpus(docs, packed=reader is not None)
    judged = any(judge is not None for judge in (tool_matcher, matcher, reader))

    # Tier 1 — tools and columns. With judges, the tool matcher says which fields a tool
    # computes, the column matcher matches every field and every tool argument against
    # the whole catalog, and code joins the two; nothing is ranked. Without them, BM25
    # ranks the tools and enriched columns together and rank 1 is the routing.
    tooling = _match_tools(tool_matcher, specs) if tool_matcher is not None else _Tooling()
    matching = _match(matcher, specs, tooling, catalog) if matcher is not None else None
    bindings = (
        {spec.path: _bind(spec, tooling, matching) for spec in specs}
        if matching is not None else {}
    )
    routings: Dict[str, FieldRouting] = {}
    pending: List[FieldSpec] = []
    for spec in specs:
        if matching is not None:
            settled = _settle_structured(spec, bindings[spec.path], matching, catalog)
        else:
            ranked = _structured_candidates(spec.description or spec.path, catalog, k)
            settled = _routing(spec, ranked, catalog) if ranked else None
        if settled is None:
            pending.append(spec)
        else:
            routings[spec.path] = settled

    # Tier 2 — the documents. With a reader, every field is read in them: a field the
    # data answered keeps what they state beside its tool or column, as the check on a
    # match made from a column's name and description; a field it did not — nothing
    # structured matched, or the matcher rejected what did — is answered by them, if
    # by anything. Without a reader, BM25 ranks passages for the unanswered fields only:
    # rank 1 taken on faith is no check on anything.
    read_for = specs if reader is not None else pending
    spans = _passages_for(read_for, corpus, k, reader)
    readings = _read(reader, read_for, spans, passage) if reader is not None else None
    for spec in read_for:
        ranked = spans[spec.path]
        stated = _stated(ranked, readings[spec.path], passage) if readings is not None else None
        if spec.path in routings:
            if stated is not None:
                _add_document_statements(routings[spec.path], stated)
            continue
        if readings is not None:
            settled = (
                _routing(spec, stated.candidates, catalog, stated.lead, values=stated.values)
                if stated is not None else None
            )
        else:
            settled = _routing(spec, ranked, catalog) if ranked else None
        routings[spec.path] = settled or _unanswered(
            spec, matched=matching is not None,
            read=len(ranked) if readings is not None else None)

    for spec in specs:
        _note_column(routings[spec.path], spec, matching)
        _note_tool(routings[spec.path], bindings.get(spec.path))
    described = (_read_records(reader, read_for, repeating, spans, readings, passage)
                 if reader is not None and readings is not None and repeating else {})

    # Emit in schema order, which the two-tier pass does not preserve on its own.
    return FieldPlan(
        schema_name=schema.schema_name,
        routings={spec.path: routings[spec.path] for spec in specs},
        tools_shown=tooling.shown,
        catalog_shown=matching.shown if matching is not None else [],
        judged=judged,
        passages_read=readings is not None,
        described=described,
    )

"""Where a source a result names is: the file the run read, and the place in it.

The result tabs name every source as ``source#location`` — a document and the characters
a quote is at (``readme#120-160``), a table and its column (``growth#temp``), a codebook
and its row (``codebook#row 'mass'``), a table and the calculation run on it
(``growth#get_temporal_extent(time_column=date)``). A :class:`Source` is one of them,
read back into its parts; :func:`find` finds its file among those the run read, reads
the file as the pipeline reads it, and checks the place is there. A lookup in a public
registry is a source in no file (``Catalogue of Life COL26.10: Gammarus duebeni``): it
carries the records the registry gave.

A source that cannot be shown says why rather than showing another place: the run's
files are not known (a result with no catalog), its folder is not on this computer, no
file of the run has its name, or the place is not in the file — characters past the
end of the text, a column the table does not have, a row the codebook does not have. A
file that changed since the catalog was made is still shown, and said to have changed:
what is at the place may not be what the run read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

import pandas as pd

from demo import workspace
from demo.components import file_view
from metasource.context.base_context import EvidenceRef
from metasource.context.pdf_text import PdfText, page_label, read_pdf_text
from metasource.context.sections import Section, markdown_sections, pdf_sections, section_at
from metasource.context.text_context import is_pdf
from metasource.context.workbook import is_workbook
from metasource.external_lookup import LOOK_UP
from metasource.registries import registry_title
from metasource.router.bundle import ResolvedBundle, fingerprint
from metasource.router.quotes import locate_quote
from metasource.tools import tool_named

#: The kinds of place a source is. A lookup is in no file: it is what a public registry
#: holds for a query.
QUOTE, COLUMN, ROW, CALCULATION, LOOKUP = "quote", "column", "row", "calculation", "lookup"

#: What a calculation run on no one table is run on.
WHOLE_DATASET = "the whole dataset"

_SPAN = re.compile(r"(\d+)-(\d+)")


@dataclass(frozen=True)
class Source:
    """A place a result names: a quote, a column, a codebook row or a calculation.

    ``str(source)`` is how the result tabs write it, ``source#location``.
    """

    kind: str
    #: The file's name as the pipeline names it, its stem; empty for a calculation run
    #: on the whole dataset.
    resource: str
    #: What follows the ``#``: ``120-160``, ``temp``, ``row 'mass'``, ``tool(a=b)``.
    location: str
    #: A quote's characters, ``(start, end)``, in the document's text.
    span: Optional[Tuple[int, int]] = None
    #: A column's name, or a codebook row's key.
    name: str = ""
    #: A calculation's tool, and the columns it was given, ``(argument, column)``.
    tool: str = ""
    arguments: Tuple[Tuple[str, str], ...] = ()
    #: What the result says is there: the sentence quoted, or the row restated.
    quote: str = ""
    #: A quote: whether ``quote`` is the document's own characters. One found only once
    #: case, spacing or what is not a letter or digit was set aside is not, and its
    #: ``quote`` is the words the model quoted (:func:`~metasource.router.quotes.
    #: locate_quote`).
    exact: bool = True
    #: A lookup: the registry's edition it was answered from, and each record it gave,
    #: as ``(label, value)`` pairs. Both empty for a lookup a routing names, not yet made.
    edition: str = ""
    records: Tuple[Tuple[Tuple[str, str], ...], ...] = ()

    def __str__(self) -> str:
        if self.kind == LOOKUP:
            registry = " ".join(filter(None, [registry_title(self.resource), self.edition]))
            return f"{registry}: {self.location}"
        return f"{self.resource or WHOLE_DATASET}#{self.location}"


def readable_location(source: Optional[Source], files: "SourceFiles") -> str:
    """Where ``source`` is, in the words a person finds it by.

    A quote is named by its document, the section it is in, and the page it is on —
    ``manuscript › 2 MATERIALS AND METHODS › 2.2 Experimental design · page 3`` — or, in
    a document that is not a PDF, its line: ``README › Licence · line 12``. Its
    characters (``manuscript#11300-11420``) say exactly where it is, but nothing a person
    can find; they stay in the files a run writes, and Show in source opens the place.
    A quote before a document's first heading, such as on a manuscript's title page, is
    named by its page or line alone (:mod:`metasource.context.sections`).

    Any other source, and a quote whose document is not here to read, is
    ``source#location``.
    """
    if source is None:
        return ""
    if source.kind != QUOTE or source.span is None or files.unknown:
        return str(source)
    path, _ = _path_of(source.resource, files)
    if path is None:
        return str(source)
    try:
        stat = path.stat()
        sections, pdf, text = _document_places(str(path), stat.st_size, stat.st_mtime_ns)
    except Exception:  # noqa: BLE001 — a document that cannot be read is named as cited
        return str(source)
    start, end = source.span
    if not 0 <= start < end <= len(text):
        return str(source)
    section = section_at(sections, start)
    named = " › ".join((source.resource, *(section.path if section else ())))
    at = page_label(pdf.pages_of(start, end)) if pdf else f"line {text.count(chr(10), 0, start) + 1}"
    return f"{named} · {at}"


@lru_cache(maxsize=32)
def _document_places(
    path: str, size: int, mtime: int,
) -> Tuple[Tuple[Section, ...], Optional[PdfText], str]:
    """A document's sections, its PDF when it is one, and its text as the pipeline read
    it: once per version of the file."""
    if is_pdf(path):
        pdf = read_pdf_text(path)
        return tuple(pdf_sections(pdf)), pdf, pdf.text
    text = file_view.document_as_read(Path(path))["text"]
    return tuple(markdown_sections(text)), None, text


def quote_at(resource: str, start: int, end: int, quote: str = "", *,
             exact: bool = True) -> Source:
    return Source(QUOTE, resource, f"{start}-{end}", span=(start, end), quote=quote,
                  exact=exact)


def column_of(resource: str, column: str) -> Source:
    return Source(COLUMN, resource, column.strip(), name=column)


def row_of(resource: str, key: str, quote: str = "") -> Source:
    return Source(ROW, resource, f"row '{key}'", name=key, quote=quote)


def calculation(resource: str, tool: str, arguments: Dict[str, Any]) -> Source:
    given = tuple((name, str(value)) for name, value in arguments.items())
    shown = ", ".join(f"{name}={value}" for name, value in given)
    return Source(CALCULATION, resource, f"{tool}({shown})", tool=tool, arguments=given)


def lookup_in(registry: str, asked: str, *, edition: str = "",
              records: Tuple[Tuple[Tuple[str, str], ...], ...] = ()) -> Source:
    """What ``registry`` was asked: a query, and the records it gave."""
    return Source(LOOKUP, registry, asked, name=asked, edition=edition, records=records)


def of_citation(citation: str, quote: str = "", *, exact: bool = True) -> Optional[Source]:
    """A citation as its source: ``readme#120-160`` a quote, ``codebook row 'mass'`` (or
    ``codebook#row 'mass'``) a codebook row; ``None`` for anything else, such as a quote
    that was not located. ``exact``: whether a quote is the document's own characters."""
    resource, _, location = citation.rpartition("#")
    span = _SPAN.fullmatch(location)
    if resource and span:
        return quote_at(resource, int(span.group(1)), int(span.group(2)), quote,
                        exact=exact)
    resource, row, key = citation.rpartition(" row ")
    if not row:
        resource, row, key = citation.rpartition("#row ")
    if resource and row and len(key) >= 2 and key[0] == key[-1] == "'":
        return row_of(resource, key[1:-1], quote)
    return None


def of_evidence(entry: Dict[str, Any]) -> Optional[Source]:
    """A read the record's evidence ledger recorded, as the place it read: a column's
    values (``get_unique_values``), a quote (``read_span``, with the text it read), a
    data dictionary's row (``read_row``), a registry's records for a query
    (``look_up``), or a calculation and the columns it was given; ``None`` for an entry
    that names no tool."""
    tool, resource = entry.get("tool") or "", entry.get("resource") or ""
    arguments = dict(entry.get("args") or {})
    if tool == "get_unique_values" and resource and arguments.get("field") is not None:
        return column_of(resource, str(arguments["field"]))
    if tool == "read_span" and resource and {"start", "end"} <= set(arguments):
        return quote_at(resource, int(arguments["start"]), int(arguments["end"]),
                        str(entry.get("result") or ""))
    if tool == "read_row" and resource and arguments.get("key") is not None:
        cells = entry.get("result") or {}
        return row_of(resource, str(arguments["key"]), "; ".join(
            f"{name}: {value}" for name, value in cells.items()) if isinstance(cells, dict) else "")
    if tool == LOOK_UP and resource:
        result = entry.get("result") or {}
        return lookup_in(
            resource, str(arguments.get("query") or ""),
            edition=str((result.get("edition") or {}).get("label") or ""),
            records=tuple(_record_cells(record) for record in result.get("records") or []),
        )
    return calculation(resource, tool, arguments) if tool else None


def _record_cells(record: Dict[str, Any]) -> Tuple[Tuple[str, str], ...]:
    """A registry's record as the cells of a row: its id, name and status, then each
    part a lookup can take of it."""
    parts = {key: value for key, value in (record.get("parts") or {}).items()
             if key not in ("taxon_id", "name")}
    cells = {"record": record.get("id"), "name": record.get("name"),
             "status": record.get("status"), **parts}
    return tuple((label, str(value)) for label, value in cells.items() if value)


def of_candidate(candidate: EvidenceRef, runs: Iterator[Dict[str, Any]]) -> Source:
    """A routing's candidate as its source. A calculation's columns are those of its
    run: one candidate per run, in the order of the runs, so ``runs`` is shared by a
    field's candidates."""
    if candidate.kind == "tool":
        arguments = dict(next(runs, None) or {})
        table = arguments.pop("resource", None) or candidate.resource or ""
        return calculation(table, str(candidate.locator), arguments)
    locator = candidate.locator
    if candidate.kind == "quoted_span" and isinstance(locator, (list, tuple)):
        # Its snippet is not the passage: it is cut short, so not compared with the text.
        return quote_at(candidate.resource, int(locator[0]), int(locator[1]))
    return column_of(candidate.resource, str(locator))


# ---------------------------------------------------------------------------
# The files a run read
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceFiles:
    """The files a run's sources are in, each under the name the pipeline gave it."""

    root: Optional[Path]
    files: Dict[str, Path]
    #: Each file's fingerprint when the catalog was made, by its path.
    fingerprints: Dict[str, str]
    #: Why the files are not known, when they are not.
    unknown: str = ""


#: A result with no catalog: it does not say which files its sources are in.
NO_FILES = SourceFiles(
    None, {}, {},
    unknown="The catalog is not in this result, so the files its sources are in are not "
            "known.",
)


def files_of(resolved: Optional[ResolvedBundle]) -> SourceFiles:
    """The files ``resolved`` was made from — its tables, codebooks and documents."""
    if resolved is None:
        return NO_FILES
    paths = [*resolved.tables, *resolved.codebooks, *resolved.documents]
    return SourceFiles(
        Path(resolved.root), {Path(path).stem: Path(path) for path in paths},
        dict(resolved.fingerprints),
    )


@dataclass(frozen=True)
class Found:
    """What is at a source: its file read as the pipeline reads it, and the place in it.

    ``problem`` says why the place cannot be shown, when it cannot; what is set beside
    it depends on the source's kind.
    """

    source: Source
    path: Optional[Path] = None
    problem: str = ""
    #: The file changed since the catalog was made, or the files' fingerprints were not
    #: recorded: ``None`` when that is not known.
    changed: Optional[bool] = None
    #: A quote: the document's text, and the PDF it was converted from.
    text: str = ""
    pdf: Optional[PdfText] = None
    #: The text at the quote's characters is not the quote, even set side by side as a
    #: quote is located: the file may have changed.
    differs: bool = False
    #: A column, a codebook row, a calculation's table: the table as read, its rows.
    frame: Optional[pd.DataFrame] = None
    rows: int = 0
    #: The column, and a calculation's columns, as the table names them.
    columns: Tuple[str, ...] = ()
    #: A codebook row's position in ``frame``.
    row: Optional[int] = None
    tool: Any = None


def find(source: Source, files: SourceFiles) -> Found:
    """``source`` in ``files``: its file read, and its place checked. A lookup is in no
    file: what it found is on the source itself."""
    if source.kind == LOOKUP:
        return Found(source)
    if source.kind == CALCULATION:
        tool = tool_named(source.tool)
        if tool is None:
            return Found(source, problem=f"No calculation is named `{source.tool}`.")
        if not source.resource:
            return Found(source, tool=tool)
    if files.unknown:
        return Found(source, problem=files.unknown)
    path, problem = _path_of(source.resource, files)
    if path is None:
        return Found(source, problem=problem)
    found = Found(source, path=path, changed=_changed(path, source.resource, files))
    try:
        return _read(found)
    except Exception as error:  # noqa: BLE001 — a file that cannot be read is the finding
        return _with(found, problem=f"`{path.name}` cannot be read: {error}")


def _path_of(resource: str, files: SourceFiles) -> Tuple[Optional[Path], str]:
    """The file ``resource`` names, or why there is none here."""
    root = files.root
    if root is not None and not root.is_dir():
        return None, (f"The folder the run read, `{workspace.shown(root)}`, is not on this "
                      "computer.")
    path = files.files.get(resource)
    if path is None:
        return None, f"No file the run read is named `{resource}`."
    if workspace.outside([path]):
        return None, f"`{path.name}` is not in the workspace."
    if path.is_file():
        return path, ""
    # A workbook's piece is a file the split wrote to a cache that may since have been
    # cleared: the workbook is split again.
    if root is not None:
        from demo.components.bundle_controls import classified

        try:
            found = classified(root)
        except ValueError:
            found = None
        for again in (*found.tables, *found.codebooks, *found.documents) if found else ():
            if again.stem == resource and again.is_file():
                return again, ""
    return None, f"`{path.name}` is no longer in `{root.name if root else path.parent}`."


def _changed(path: Path, resource: str, files: SourceFiles) -> Optional[bool]:
    """Whether the file changed since the catalog was made: a workbook's piece is the
    workbook's. ``None`` when its fingerprint was not recorded."""
    recorded = files.fingerprints.get(str(path))
    checked = path
    if recorded is None:
        workbook = next((Path(p) for p in files.fingerprints
                         if is_workbook(p) and resource.startswith(f"{Path(p).stem} [")), None)
        if workbook is None:
            return None
        recorded, checked = files.fingerprints[str(workbook)], workbook
    if not checked.is_file():
        return True
    stat = checked.stat()
    return fingerprint_once(str(checked), stat.st_size, stat.st_mtime_ns) != recorded


@lru_cache(maxsize=256)
def fingerprint_once(path: str, size: int, mtime: int) -> str:
    """:func:`~metasource.router.bundle.fingerprint`, once per version of the file."""
    return fingerprint(Path(path))


def _read(found: Found) -> Found:
    source, path = found.source, found.path
    if source.kind == QUOTE:
        return _quote(found, path)
    table = file_view.table_as_read(path)
    frame = table["frame"]
    found = _with(found, frame=frame, rows=table["rows"])
    if source.kind == COLUMN:
        column = _column_named(frame, source.name)
        if column is None:
            return _with(found, problem=f"`{source.resource}` has no column `{source.name}`.")
        return _with(found, columns=(column,))
    if source.kind == ROW:
        row = _row_keyed(frame, source.name)
        if row is None:
            return _with(found, problem=f"No row of `{source.resource}` is `{source.name}`.")
        return _with(found, row=row)
    tool = tool_named(source.tool)
    named = [_column_named(frame, column) for _, column in source.arguments]
    missing = [column for (_, column), name in zip(source.arguments, named) if name is None]
    if missing:
        return _with(found, tool=tool, problem=(
            f"`{source.resource}` has no column `{'`, `'.join(missing)}`."))
    return _with(found, tool=tool, columns=tuple(named))


def _quote(found: Found, path: Path) -> Found:
    """A quote: the document's text, and whether the characters are in it and are the
    quote."""
    start, end = found.source.span
    pdf = None
    if is_pdf(path):
        pdf = read_pdf_text(str(path))
        if pdf.unreadable:
            return _with(found, pdf=pdf, problem=f"`{path.name}` has no text: {pdf.unreadable}.")
        text = pdf.text
    else:
        text = file_view.document_as_read(path)["text"]
    if not 0 <= start < end <= len(text):
        return _with(found, text=text, pdf=pdf, problem=(
            f"Characters {start}-{end} are past the end of `{found.source.resource}`, "
            f"whose text has {len(text):,}."))
    quote = found.source.quote
    differs = bool(quote) and locate_quote(quote, text[start:end]) is None
    return _with(found, text=text, pdf=pdf, differs=differs)


def _column_named(frame: pd.DataFrame, name: str) -> Optional[str]:
    """The table's column ``name``, as the table writes it: the space around a name is
    not part of it."""
    for column in frame.columns:
        if str(column) == name:
            return column
    return next((c for c in frame.columns if str(c).strip() == name.strip()), None)


def _row_keyed(frame: pd.DataFrame, key: str) -> Optional[int]:
    """The position of the codebook's row whose key is ``key``: its first column that
    holds the key, as the resolver found the key column."""
    for column in frame.columns:
        cells = frame[column].astype(str).str.strip()
        hits = cells.index[cells == key.strip()]
        if len(hits):
            return int(frame.index.get_loc(hits[0]))
    return None


def _with(found: Found, **changes: Any) -> Found:
    return replace(found, **changes)


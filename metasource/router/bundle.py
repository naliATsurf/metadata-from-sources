"""Classifying a directory of files into the roles the resolver plays them in.

A bundle arrives as a folder. Something has to decide which files are data, which
describe that data, and which are prose — and doing it by filename convention makes
every caller restate what the resolver can already work out. A table is a ``.csv`` or
``.tsv`` file, or a ``.txt`` file of delimited columns; a document is any other text
file; and a codebook is a table of a certain shape (a column whose values are the
bundle's column names), so classification needs nothing declared about a bundle.

A document is a text file (``.md``, ``.txt``) that is not a table, or a PDF, read as the
text it converts to. A spreadsheet workbook is split into the tables, codebooks and notes
its sheets hold (:mod:`metasource.context.workbook`): its tables join the bundle's tables,
its notes its documents.
A PDF that cannot be read that way, a scan, is not a document, and neither is a PDF
beside a text file of the same name, which is read instead: both would be the resource
of that name. Either is listed in :attr:`Bundle.unread` with the reason, rather than
dropped without a word.

That is what production wants. :func:`select` is the other half, for a caller that
wants to resolve a *subset* — a UI comparing inputs, or a run isolating one source.

:class:`ResolvedBundle` is what leaves resolution: the catalog together with the files
it was resolved from. Routing needs both — the catalog to rank columns, the documents
to rank spans — so the two travel as one value, and a catalog can be resolved once and
routed later, elsewhere, from a file.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from metasource.context import create_context
from metasource.context.pdf_text import read_pdf_text
from metasource.context.registry import is_table
from metasource.context.text_context import is_pdf
from metasource.context.workbook import WorkbookLayout, is_workbook, read_workbook
from metasource.router.catalog import Catalog, looks_like_dictionary


#: Passed to :func:`select` to use none of a source kind. A filename could never be
#: this, and it gives a command line a way to say "none" that an empty list cannot.
NONE = "none"

_DOC_SUFFIXES = (".md", ".txt", ".pdf")


@dataclass(frozen=True)
class Bundle:
    """A directory's files, sorted into the roles they will be used in."""

    root: Path
    tables: List[Path]
    codebooks: List[Path]
    documents: List[Path]
    #: Files that look like documents but are not read, by name, with why.
    unread: Dict[str, str] = field(default_factory=dict)
    #: The workbooks the tables and documents came from in part, by file name, each with
    #: how its sheets were split.
    workbooks: Dict[str, WorkbookLayout] = field(default_factory=dict)

    def summary(self) -> str:
        """A one-line description of what was found."""
        return (
            f"{len(self.tables)} tables, {len(self.codebooks)} codebooks, "
            f"{len(self.documents)} documents"
        ) + (f", {len(self.unread)} not read" if self.unread else "")


def discover_bundle(root: Path) -> Bundle:
    """Classify every file in ``root`` — no filenames, no conventions.

    :param root: The bundle directory.
    :returns: The classified :class:`Bundle`.
    :raises ValueError: If the directory holds no table, or nothing but codebooks.
    """
    files = _files(root)
    csvs, workbooks, unread_workbooks = _tables(files)
    if not csvs:
        raise ValueError(
            f"No table found in {root}: a table is a .csv or .tsv file, a .txt file of "
            "delimited columns, or a sheet of a workbook."
        )
    documents, unread = _readable(
        [p for p in files if p.suffix.lower() in _DOC_SUFFIXES and p not in csvs]
    )
    unread.update(unread_workbooks)
    for layout in workbooks.values():
        documents += layout.notes

    contexts = {path: create_context(str(path), name=path.stem) for path in csvs}
    vocabulary = [
        name
        for context in contexts.values()
        for name in context.get_resource_info(context.resources[0]).field_names
    ]
    codebooks = [p for p in csvs if looks_like_dictionary(contexts[p], vocabulary)]
    tables = [p for p in csvs if p not in codebooks]
    if not tables:
        raise ValueError(f"No data table in {root}; every CSV looks like a codebook.")
    return Bundle(
        root=root, tables=tables, codebooks=codebooks, documents=documents, unread=unread,
        workbooks=workbooks,
    )


def has_table(root: Path) -> bool:
    """Does ``root`` hold a table, as :func:`discover_bundle` finds one?

    Quick next to discovering the bundle: no document is read, a PDF least of all.
    """
    return bool(_tables(_files(root))[0])


def _files(root: Path) -> List[Path]:
    """The files directly in ``root``, by name, leaving out hidden ones."""
    return sorted(p for p in root.iterdir() if p.is_file() and not p.name.startswith("."))


def _tables(
    files: List[Path],
) -> Tuple[List[Path], Dict[str, WorkbookLayout], Dict[str, str]]:
    """The tables among ``files`` and in their workbooks' sheets; the workbooks that hold
    a table or text, by name; and why each other workbook is not read."""
    tables = [p for p in files if is_table(str(p))]
    workbooks: Dict[str, WorkbookLayout] = {}
    unread: Dict[str, str] = {}
    for path in (p for p in files if is_workbook(p)):
        layout = read_workbook(path)
        if layout.unreadable or not (layout.tables or layout.notes):
            unread[path.name] = layout.unreadable or "it holds no table and no text"
            continue
        workbooks[path.name] = layout
        tables += layout.tables
    return tables, workbooks, unread


def _readable(documents: List[Path]) -> Tuple[List[Path], Dict[str, str]]:
    """The documents that can be read as text, and why each of the others cannot."""
    texts = {path.stem: path.name for path in documents if not is_pdf(path)}
    readable: List[Path] = []
    unread: Dict[str, str] = {}
    for path in documents:
        if is_pdf(path):
            if path.stem in texts:
                unread[path.name] = f"{texts[path.stem]}, of the same name, is read instead"
                continue
            why = read_pdf_text(str(path)).unreadable
            if why:
                unread[path.name] = why
                continue
        readable.append(path)
    return readable, unread


def select(discovered: List[Path], chosen: Optional[List[str]]) -> List[Path]:
    """Narrow what :func:`discover_bundle` found to a chosen subset.

    Three states, so a UI can express every one of them and the equivalent command
    line round-trips:

    * ``None`` — nothing was chosen: use everything discovered (production).
    * ``[NONE]`` — use nothing of this kind.
    * filenames — use exactly those.

    :param discovered: What classification found.
    :param chosen: The caller's choice, in one of the three forms above.
    :returns: The paths to use.
    """
    if chosen is None:
        return discovered
    names = {c.strip() for c in chosen}
    if NONE in {n.lower() for n in names}:
        return []
    return [p for p in discovered if p.name in names]


@dataclass(frozen=True)
class ResolvedBundle:
    """A resolved catalog and the bundle files it was resolved from — what catalog resolution produces.

    ``codebooks`` and ``documents`` are the sources the resolution *used*, which may be
    a subset of what the bundle holds (:func:`select`). The router reads the same
    documents the catalog was resolved against, so a routing never quietly draws on a
    source the catalog did not see. ``reader`` names the prose reader that ran, so a
    saved resolution records what produced it.

    ``fingerprints`` holds each file the resolution read, as it was then
    (:func:`input_fingerprints`). The catalog, the routing made from it and the plan's
    quotes all describe those bytes, so extraction checks the files are unchanged before
    it reads anything (:func:`changed_files`). A resolution saved before fingerprints
    were recorded has none, and nothing is checked.
    """

    root: Path
    tables: List[Path]
    codebooks: List[Path]
    documents: List[Path]
    reader: str
    catalog: Catalog
    fingerprints: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root": str(self.root),
            "tables": [str(p) for p in self.tables],
            "codebooks": [str(p) for p in self.codebooks],
            "documents": [str(p) for p in self.documents],
            "reader": self.reader,
            "catalog": self.catalog.to_dict(),
            "fingerprints": dict(self.fingerprints),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResolvedBundle":
        return cls(
            root=Path(data["root"]),
            tables=[Path(p) for p in data["tables"]],
            codebooks=[Path(p) for p in data["codebooks"]],
            documents=[Path(p) for p in data["documents"]],
            reader=data["reader"],
            catalog=Catalog.from_dict(data["catalog"]),
            fingerprints=dict(data.get("fingerprints") or {}),
        )

    def save(self, path: Path) -> Path:
        """Write this resolution as JSON, for a later :meth:`load`."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1, default=str))
        return path

    @classmethod
    def load(cls, path: Path) -> "ResolvedBundle":
        return cls.from_dict(json.loads(Path(path).read_text()))


def fingerprint(path: Path) -> str:
    """A file's size and the SHA-256 of its bytes, as ``"<size>:<hex>"``: two files with
    one fingerprint hold the same bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return f"{Path(path).stat().st_size}:{digest.hexdigest()}"


def fingerprints_of(paths: Iterable[Path]) -> Dict[str, str]:
    """Each file's fingerprint, by its path."""
    return {str(path): fingerprint(Path(path)) for path in dict.fromkeys(paths)}


def input_fingerprints(bundle: Bundle, used: Sequence[Path]) -> Dict[str, str]:
    """The fingerprint of each file in the folder that ``used`` was read from.

    A file is its own input, except a piece of a workbook, whose input is the workbook:
    a piece is a file the split wrote to the cache, and a changed workbook is split
    again into a new folder, leaving the old piece unchanged where a saved resolution
    still points.
    """
    workbook_of = {
        piece: Path(layout.path)
        for layout in bundle.workbooks.values()
        for piece in (*layout.tables, *layout.notes)
    }
    return fingerprints_of(workbook_of.get(Path(path), Path(path)) for path in used)


def changed_files(fingerprints: Dict[str, str]) -> List[Path]:
    """The files among ``fingerprints`` that changed since, or are gone."""
    return [
        Path(path) for path, recorded in fingerprints.items()
        if not Path(path).is_file() or fingerprint(Path(path)) != recorded
    ]

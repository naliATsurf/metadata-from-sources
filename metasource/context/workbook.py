"""A spreadsheet workbook read as the tables, codebooks and notes it holds.

A workbook is not one table. A sheet may hold a table under a title, a codebook beside
the table, a row of units under its header, two tables side by side, or a README of
prose; in a sample of deposits each of these occurs. So each sheet is split into
**regions**, rectangles of cells with empty rows or columns around them, and each
region is read as what it is:

- a **table**: header rows over rows of values. Group labels above the column names and
  units in brackets below them are kept, as a codebook of the table's columns would
  state them;
- a **codebook**: a column of the workbook's column names beside a column describing
  them, written as a legend beside a table, with no header of its own;
- **notes**: anything else — a title, a citation, a README, a block that is not
  clearly a table. A region is never guessed into a table: in doubt it is notes, and
  its text is still searched and quoted, as a document's is.

The pipeline reads one file as one resource, so each piece is written once to a file of
its own — a CSV per table and per codebook, a text file of each sheet's notes — under
:data:`CACHE`, never beside the workbook. A piece is named after its workbook and sheet:
``results [growth]``. :func:`read_workbook` returns how each sheet was split, which is
what the app shows.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

#: The files read as workbooks.
WORKBOOK_SUFFIXES = (".xlsx", ".xlsm", ".xls")

#: Where a workbook's pieces are written. Git-ignored, and safe to delete: a workbook is
#: split again when its pieces are not there.
CACHE = Path(__file__).resolve().parents[2] / ".cache" / "workbooks"

#: Changed when the split changes, so pieces an older split wrote are not reused.
_SPLIT_VERSION = "8"

#: At most this many rows above a table's values are its header.
_MAX_HEADER_ROWS = 4

#: A column is of values when this share of what it holds is numbers or dates.
_VALUE_SHARE = 0.8

#: A cell longer than this is prose: a title, a description, not a column's name.
_NAME_CHARS = 40

#: What a cell writes for a value that is not there.
_MISSING = {"na", "n/a", "nan", "null", "none", "-", "--", ".", "?"}

_NUMBER = re.compile(r"[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?")
_UNITS = re.compile(r"[(\[]\s*(.{1,24}?)\s*[)\]]")

TABLE, CODEBOOK, NOTES = "table", "codebook", "notes"

Value = Union[str, int, float, bool, datetime, date, time]
Box = Tuple[int, int, int, int]                      # first row, first column, last row, last column


@dataclass(frozen=True)
class Region:
    """A rectangle of a sheet, how it was read, and the piece it was written as."""

    sheet: str
    cells: str                      #: ``A1:K501``
    kind: str                       #: :data:`TABLE`, :data:`CODEBOOK` or :data:`NOTES`
    how: str                        #: what was read where: ``header on rows 2-3``
    name: str = ""                  #: the piece's resource name, its file's stem
    path: str = ""                  #: the file the piece was written to
    box: Box = (0, 0, 0, 0)         #: the cells, from (0, 0): first row and column, last


@dataclass(frozen=True)
class SheetLayout:
    name: str
    hidden: bool
    regions: Tuple[Region, ...] = ()


@dataclass(frozen=True)
class WorkbookLayout:
    """How a workbook was split, and the files its pieces were written to."""

    path: str
    sheets: Tuple[SheetLayout, ...] = ()
    #: Why the workbook could not be read; ``None`` when it could.
    unreadable: Optional[str] = None

    def _pieces(self, kinds: Sequence[str]) -> List[Path]:
        paths = [r.path for s in self.sheets for r in s.regions if r.kind in kinds and r.path]
        return [Path(p) for p in dict.fromkeys(paths)]

    @property
    def tables(self) -> List[Path]:
        """Its tables and codebooks: which is which the bundle decides, as for any CSV."""
        return self._pieces((TABLE, CODEBOOK))

    @property
    def notes(self) -> List[Path]:
        return self._pieces((NOTES,))


def is_workbook(path: Union[str, Path]) -> bool:
    """Is the file at ``path`` a spreadsheet workbook (:data:`WORKBOOK_SUFFIXES`)?"""
    return Path(path).suffix.lower() in WORKBOOK_SUFFIXES


def read_workbook(path: Union[str, Path]) -> WorkbookLayout:
    """The workbook at ``path`` split into its pieces, each written to a file.

    Split once per version of the file: cached on its path, size and modification time,
    and on where the pieces are kept. Pieces deleted since are written again.
    """
    file = Path(path).resolve()
    stat = file.stat()
    key = (str(file), stat.st_size, stat.st_mtime_ns, str(CACHE))
    layout = _split(*key)
    if not all(piece.is_file() for piece in (*layout.tables, *layout.notes)):
        _split.cache_clear()
        layout = _split(*key)
    return layout


@lru_cache(maxsize=32)
def _split(path: str, size: int, mtime: int, cache: str) -> WorkbookLayout:
    try:
        sheets = _read_xls(path) if path.lower().endswith(".xls") else _read_xlsx(path)
    except Exception as error:                          # noqa: BLE001 — any failure is unreadable
        return WorkbookLayout(path, unreadable=f"the workbook could not be opened: {error}")
    stamp = hashlib.sha1(f"{path}|{size}|{mtime}|{_SPLIT_VERSION}".encode()).hexdigest()[:16]
    folder = Path(cache) / f"{Path(path).stem[:60]}-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    return _Splitter(Path(path).stem, sheets, folder).layout(path)


def sheet_as_written(
    path: Union[str, Path], sheet: str, rows: int = 100
) -> Tuple[List[str], List[List[str]]]:
    """The first ``rows`` rows of ``sheet`` as the workbook writes them, each cell as
    text, and the column letters over them — what a person sees opening the sheet."""
    read = _read_xls(str(path)) if str(path).lower().endswith(".xls") else _read_xlsx(str(path))
    cells = next((s.cells for s in read if s.name == sheet), {})
    if not cells:
        return [], []
    width = max(c for _, c in cells) + 1
    height = min(max(r for r, _ in cells) + 1, rows)
    letters = [cell_name(0, c)[:-1] for c in range(width)]
    return letters, [[_text(cells.get((r, c))) for c in range(width)] for r in range(height)]


# ---------------------------------------------------------------------------
# Reading the cells
# ---------------------------------------------------------------------------


@dataclass
class _Sheet:
    name: str
    hidden: bool
    cells: Dict[Tuple[int, int], Value]                 # non-empty cells, from (0, 0)
    merges: List[Box] = field(default_factory=list)


def _kept(value: object) -> Optional[Value]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return value                                        # type: ignore[return-value]


def _read_xlsx(path: str) -> List[_Sheet]:
    import openpyxl

    # data_only: a formula's value as last saved, not the formula.
    book = openpyxl.load_workbook(path, data_only=True)
    sheets = []
    for ws in book.worksheets:
        cells = {}
        for row in ws.iter_rows():
            for cell in row:
                value = _kept(cell.value)
                if value is not None:
                    cells[(cell.row - 1, cell.column - 1)] = value
        merges = [
            (m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1)
            for m in ws.merged_cells.ranges
        ]
        sheets.append(_Sheet(ws.title, ws.sheet_state != "visible", cells, merges))
    return sheets


def _read_xls(path: str) -> List[_Sheet]:
    import xlrd

    book = xlrd.open_workbook(path, formatting_info=True)
    sheets = []
    for sh in book.sheets():
        cells = {}
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value: object = xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
                elif cell.ctype == xlrd.XL_CELL_NUMBER:
                    value = int(cell.value) if float(cell.value).is_integer() else cell.value
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(cell.value)
                elif cell.ctype == xlrd.XL_CELL_TEXT:
                    value = cell.value
                else:
                    continue
                kept = _kept(value)
                if kept is not None:
                    cells[(r, c)] = kept
        merges = [(r0, c0, r1 - 1, c1 - 1) for r0, r1, c0, c1 in sh.merged_cells]
        sheets.append(_Sheet(sh.name, sh.visibility != 0, cells, merges))
    return sheets


# ---------------------------------------------------------------------------
# Regions
# ---------------------------------------------------------------------------


def _runs(values: List[int]) -> List[Tuple[int, int]]:
    """Consecutive runs in sorted ``values``: ``[1, 2, 3, 7, 8]`` -> ``[(1, 3), (7, 8)]``."""
    runs: List[Tuple[int, int]] = []
    for v in values:
        if runs and v == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], v)
        else:
            runs.append((v, v))
    return runs


def regions_of(cells: Sequence[Tuple[int, int]]) -> List[Box]:
    """The sheet's regions: rectangles of cells with empty rows or columns around them.

    Cut along every empty row, then within each band along every empty column, and so on
    until nothing more is cut. Top to bottom, then left to right.
    """
    def cut(keys: List[Tuple[int, int]]) -> List[Box]:
        rows = sorted({r for r, _ in keys})
        cols = sorted({c for _, c in keys})
        for axis, values in ((0, rows), (1, cols)):
            runs = _runs(values)
            if len(runs) > 1:
                return [
                    box for lo, hi in runs
                    for box in cut([k for k in keys if lo <= k[axis] <= hi])
                ]
        return [(rows[0], cols[0], rows[-1], cols[-1])]

    return cut(list(cells)) if cells else []


def cell_name(row: int, column: int) -> str:
    """``(0, 0)`` -> ``A1``."""
    letters, n = "", column + 1
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def _range(box: Box) -> str:
    r0, c0, r1, c1 = box
    return f"{cell_name(r0, c0)}:{cell_name(r1, c1)}"


# ---------------------------------------------------------------------------
# Reading a region
# ---------------------------------------------------------------------------


def _missing(value: Optional[Value]) -> bool:
    return value is None or (isinstance(value, str) and value.lower() in _MISSING)


def _is_value(value: Optional[Value]) -> bool:
    """A number or a date, as a column of measurements holds."""
    if isinstance(value, (int, float, datetime, date, time)):
        return True
    return isinstance(value, str) and bool(_NUMBER.fullmatch(value))


def _is_text(value: Optional[Value]) -> bool:
    return isinstance(value, str) and not _missing(value) and not _is_value(value)


def _of_values(column: List[Optional[Value]]) -> bool:
    present = [v for v in column if not _missing(v)]
    return bool(present) and sum(map(_is_value, present)) >= _VALUE_SHARE * len(present)


#: Significant digits a number is written with: more than a sheet shows (Excel, about
#: eleven), and fewer than the binary noise a file may store from the 14th digit on
#: (``0.2033000000000058`` for the ``0.2033`` the sheet shows).
_DIGITS = 12


def _text(value: Optional[Value]) -> str:
    """A cell as the sheet shows it: a date without a midnight time, a time without
    seconds that are not there (``12:12``, a photoperiod a sheet stored as a time), a
    number without binary noise."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat()
    if isinstance(value, time):
        if value.second == value.microsecond == 0:
            return f"{value.hour}:{value.minute:02d}"
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(value, f".{_DIGITS}g")
    return str(value)


@dataclass
class _Read:
    """A region as read: its kind, and what its piece holds."""

    kind: str
    how: str
    header: List[str] = field(default_factory=list)
    rows: List[List[Optional[Value]]] = field(default_factory=list)
    label: str = ""                                     #: a label the header gave the region
    #: Each column's name, what its group label says of it, and its units.
    columns: List[Tuple[str, str, str]] = field(default_factory=list)
    lines: List[str] = field(default_factory=list)      #: for notes


class _Splitter:
    """One workbook's sheets, split and written."""

    def __init__(self, book: str, sheets: List[_Sheet], folder: Path):
        self.book, self.sheets, self.folder = book, sheets, folder

    def layout(self, path: str) -> WorkbookLayout:
        boxes = {sheet.name: regions_of(_occupied(sheet)) for sheet in self.sheets}
        # Tables first: a codebook is told by the column names it lists, which are theirs.
        tables = {
            (sheet.name, box): self._table(sheet, box)
            for sheet in self.sheets for box in boxes[sheet.name]
        }
        vocabulary = {
            name.lower() for read in tables.values() if read is not None
            for name, _, _ in read.columns
        }
        reads = {
            sheet.name: [
                (box, tables[(sheet.name, box)] or self._text_region(sheet, box, vocabulary))
                for box in boxes[sheet.name]
            ]
            for sheet in self.sheets
        }
        _units_into_legends([read for sheet in reads.values() for _, read in sheet])
        return WorkbookLayout(path, tuple(
            SheetLayout(sheet.name, sheet.hidden, self._write(sheet, reads[sheet.name]))
            for sheet in self.sheets
        ))

    # -- tables --------------------------------------------------------------

    def _grid(self, sheet: _Sheet, box: Box) -> Tuple[List[List[Optional[Value]]], List[int]]:
        """The region's rows, and the sheet row each is. A row that only a merged cell
        above it reaches is no row of its own: a header merged over two rows is one."""
        r0, c0, r1, c1 = box
        grid, numbers = [], []
        for r in range(r0, r1 + 1):
            row = [sheet.cells.get((r, c)) for c in range(c0, c1 + 1)]
            if any(v is not None for v in row):
                grid.append(row)
                numbers.append(r)
        return grid, numbers

    def _table(self, sheet: _Sheet, box: Box) -> Optional[_Read]:
        """The region read as a table of values under a header, or ``None``."""
        grid, numbers = self._grid(sheet, box)
        rows, width = len(grid), len(grid[0])
        if rows < 2 or width < 2:
            return None
        # Which columns are of values is judged from the first row holding one down: a
        # header above it, however many rows, does not count against its columns. A
        # first value further down than a header reaches is not a table's.
        first = next((i for i, row in enumerate(grid) if any(map(_is_value, row))), None)
        if first is None or first > _MAX_HEADER_ROWS:
            return None
        body = grid[first:]
        of_values = [c for c in range(width) if _of_values([row[c] for row in body])]
        if not of_values:
            return None
        def heads(row: List[Optional[Value]]) -> bool:
            """No value over a column of values, and a name over one — or a lone label.
            A row of values all missing is data, not a header."""
            present = [v for v in row if v is not None]
            return not any(_is_value(row[c]) for c in of_values) and (
                any(_is_text(row[c]) for c in of_values) or len(present) == 1
            )

        header = 0
        while header < min(_MAX_HEADER_ROWS, rows - 1) and heads(grid[header]):
            header += 1
        if header == 0:
            return None                                  # values with no names over them
        return self._named(sheet, box, grid, numbers, header)

    def _named(
        self, sheet: _Sheet, box: Box, grid, numbers: List[int], header: int
    ) -> _Read:
        """Name the columns from ``header`` rows: the fullest is the names; above it,
        group labels; below it, units in brackets or the rest of a name."""
        _, c0, _, _ = box
        width = len(grid[0])
        heads = grid[:header]
        names_at = max(range(header), key=lambda i: (sum(v is not None for v in heads[i]), -i))
        names = [_text(v) for v in heads[names_at]]
        groups = [""] * width
        units = [""] * width
        label = ""
        for i, row in enumerate(heads):
            if i == names_at:
                continue
            present = [c for c, v in enumerate(row) if v is not None]
            if i < names_at:
                if len(present) == 1:
                    # A lone cell is the region's title, unless merged over some of its
                    # columns: then it labels those, as a group does.
                    span = self._merged_span(sheet, numbers[i], c0 + present[0])
                    text = _text(row[present[0]])
                    if len(text) > _NAME_CHARS or (i == 0 and (span == 1 or span >= width)):
                        label = label or text
                        continue
                for c in present:
                    span = self._merged_span(sheet, numbers[i], c0 + c)
                    for cc in range(c, min(width, c + span)):
                        groups[cc] = _text(row[c])
            else:
                for c in present:
                    text = _text(row[c])
                    found = _UNITS.fullmatch(text)
                    if found:
                        units[c] = found.group(1)
                    else:
                        names[c] = f"{names[c]} {text}".strip()
        for c in range(width):
            names[c] = names[c] or groups[c] or f"column {cell_name(0, c0 + c)[:-1]}"
        written = list(names)                           # as the header writes them
        names = _unique(names, groups)
        how = [f"header on row {numbers[names_at] + 1}"]
        if any(groups):
            how.append("group labels above it")
        if any(units):
            how.append("units below it")
        if label:
            how.append(f"titled '{label[:40]}'")
        return _Read(
            TABLE, ", ".join(how), names, grid[header:], label,
            [(n, f"{g}: {w}" if g else "", u) for n, w, g, u in zip(names, written, groups, units)],
        )

    def _merged_span(self, sheet: _Sheet, row: int, column: int) -> int:
        for r0, c0, r1, c1 in sheet.merges:
            if r0 <= row <= r1 and c0 == column:
                return c1 - c0 + 1
        return 1

    # -- codebooks and notes -------------------------------------------------

    def _text_region(self, sheet: _Sheet, box: Box, vocabulary: set) -> _Read:
        """A region that is not a table of values: a codebook, a table of words, or notes."""
        grid, _ = self._grid(sheet, box)
        rows, width = len(grid), len(grid[0])
        if 2 <= width <= 3 and rows >= 2:
            keys = [_text(row[0]).lower() for row in grid]
            listed = sum(key in vocabulary for key in keys)
            if listed >= 3 or (listed >= 2 and listed * 2 >= rows):
                # Its first row is its own heading when it names none of the columns.
                start = 0 if keys[0] in vocabulary else 1
                return _Read(
                    CODEBOOK,
                    f"lists {listed} of the workbook's column names, with what they mean",
                    ["column", "description", "notes"][:width], grid[start:],
                )
        if rows >= 4 and width >= 2 and _names(grid[0]) and all(
            len(_text(v)) <= _NAME_CHARS for row in grid[1:] for v in row
        ):
            return _Read(TABLE, "a table of words, header on its first row",
                         _unique([_text(v) for v in grid[0]], [""] * width), grid[1:],
                         columns=[(_text(v), "", "") for v in grid[0]])
        return _Read(NOTES, "notes: text, not a table", lines=[_line(row) for row in grid])

    # -- writing -------------------------------------------------------------

    def _write(self, sheet: _Sheet, reads: List[Tuple[Box, _Read]]) -> Tuple[Region, ...]:
        base = f"{self.book} [{sheet.name}]"
        tables = [read for _, read in reads if read.kind == TABLE]
        codebooks = [read for _, read in reads if read.kind == CODEBOOK]
        notes: List[str] = []
        notes_name = f"{base} notes"
        regions = []
        for box, read in reads:
            if read.kind == NOTES:
                notes.extend([*read.lines, ""])
                regions.append(Region(sheet.name, _range(box), NOTES, read.how, notes_name,
                                      str(self.folder / f"{_file(notes_name)}.txt"), box))
                continue
            same = tables if read.kind == TABLE else codebooks
            name = base if read.kind == TABLE else f"{base} codebook"
            if len(same) > 1:
                name = f"{name} {read.label or _range(box)}"
            path = self.folder / f"{_file(name)}.csv"
            _write_csv(path, read.header, read.rows)
            regions.append(Region(sheet.name, _range(box), read.kind, read.how, name, str(path),
                                  box))
            described = [(n, g, u) for n, g, u in read.columns if g or u]
            if read.kind == TABLE and described:
                # What the header says of its columns, beside the names: a codebook.
                header_name = f"{name} header"
                header_path = self.folder / f"{_file(header_name)}.csv"
                _write_csv(header_path, ["column", "description", "units"],
                           [list(column) for column in described])
                regions.append(Region(sheet.name, _range(box), CODEBOOK,
                                      "the group labels and units in the table's header",
                                      header_name, str(header_path), box))
        if notes:
            _write_text(self.folder / f"{_file(notes_name)}.txt", "\n".join(notes).strip() + "\n")
        return tuple(regions)


def _units_into_legends(reads: List[_Read]) -> None:
    """Give a legend the units its columns' header states, and leave those columns out
    of the header's own codebook: one entry says what a column means and in what units,
    where two would each say half and be read as disagreeing."""
    units = {
        name.lower(): unit for read in reads if read.kind == TABLE
        for name, _, unit in read.columns if unit
    }
    described = set()
    for legend in (read for read in reads if read.kind == CODEBOOK):
        keys = [_text(row[0]).lower() for row in legend.rows]
        described.update(keys)
        if any(key in units for key in keys):
            legend.header = [*legend.header, "units"]
            legend.rows = [
                [*row, units.get(key, "")] for row, key in zip(legend.rows, keys)
            ]
    for read in reads:
        if read.kind == TABLE:
            read.columns = [
                (name, "", "") if name.lower() in described else (name, group, unit)
                for name, group, unit in read.columns
            ]


def _occupied(sheet: _Sheet) -> List[Tuple[int, int]]:
    """The cells that hold something, or that a merged cell covers: a header merged down
    over two rows leaves no empty row between it and its values."""
    cells = set(sheet.cells)
    for r0, c0, r1, c1 in sheet.merges:
        cells.update((r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1))
    return list(cells)


def _names(row: List[Optional[Value]]) -> bool:
    """Is ``row`` a header: every cell a short, distinct name?"""
    texts = [_text(v) for v in row]
    return (
        all(_is_text(v) for v in row) and len(set(texts)) == len(texts)
        and all(len(t) <= _NAME_CHARS for t in texts)
    )


def _unique(names: List[str], groups: List[str]) -> List[str]:
    """Names made distinct: by their group label where they have one, else a number."""
    counts = {n: names.count(n) for n in names}
    out, seen = [], set()
    for name, group in zip(names, groups):
        if counts[name] > 1 and group:
            name = f"{name} ({group})"
        candidate, n = name, 2
        while candidate in seen:
            candidate, n = f"{name} {n}", n + 1
        seen.add(candidate)
        out.append(candidate)
    return out


def _line(row: List[Optional[Value]]) -> str:
    """A row of notes as a line: ``key: value`` for two cells, else ``a | b | c``."""
    cells = [_text(v) for v in row if v is not None]
    if len(cells) == 2 and len(cells[0]) <= _NAME_CHARS:
        return f"{cells[0]}: {cells[1]}"
    return " | ".join(cells)


def _file(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name).strip()


def _write_csv(path: Path, header: List[str], rows: List[List[Optional[Value]]]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_text(v) for v in row])
    _write_text(path, buffer.getvalue())


def _write_text(path: Path, text: str) -> None:
    """Written whole or not at all: another process may be reading the piece."""
    partial = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)

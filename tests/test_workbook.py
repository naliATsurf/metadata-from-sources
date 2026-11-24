"""Tests for reading a spreadsheet workbook (metasource/context/workbook.py).

A sheet is split into regions, cells with empty rows or columns around them, and each
is read as a table, a codebook or notes. What is worth testing is each layout a deposit
writes — a title above the table, a codebook beside it, header rows of group labels and
units, two tables side by side, a README sheet — and that a region which is not clearly
a table is read as notes rather than guessed into one.

The workbooks are written by the tests, so no real deposit is needed.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl
import pandas as pd

from metasource.context import workbook
from metasource.context.workbook import (
    CODEBOOK,
    NOTES,
    TABLE,
    read_workbook,
    regions_of,
    sheet_as_written,
)
from metasource.pipelines import resolve_directory
from metasource.router import discover_bundle
from metasource.router.bundle import has_table


def write_book(path: Path, sheets: dict, merges: dict | None = None) -> Path:
    """A workbook of ``sheets``: name -> {cell: value}, ``merges``: name -> ranges."""
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, cells in sheets.items():
        sheet = book.create_sheet(name)
        for ref, value in cells.items():
            sheet[ref] = value
        for merged in (merges or {}).get(name, []):
            sheet.merge_cells(merged)
    book.save(path)
    return path


def rows(*rows, top: int = 1, left: str = "A") -> dict:
    """Cells for ``rows`` written from ``left``/``top``: ``rows(["a", "b"], [1, 2])``."""
    start = ord(left) - 65
    return {
        f"{chr(65 + start + c)}{top + r}": value
        for r, row in enumerate(rows) for c, value in enumerate(row) if value is not None
    }


DATA = [["temp", "mass"], [20, 1.5], [25, 1.7], [30, 1.9]]


class WorkbookTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(workbook, "CACHE", self.dir / "cache"))
        workbook._split.cache_clear()

    def _regions(self, sheets: dict, merges: dict | None = None):
        layout = read_workbook(write_book(self.dir / "book.xlsx", sheets, merges))
        return [(r.cells, r.kind) for s in layout.sheets for r in s.regions], layout

    def _piece(self, layout, name: str) -> pd.DataFrame:
        region = next(r for s in layout.sheets for r in s.regions if r.name == name)
        return pd.read_csv(region.path, keep_default_na=False)


class RegionTest(unittest.TestCase):
    def test_a_sheet_is_cut_along_its_empty_rows_and_columns(self):
        cells = [(0, 0), (0, 1), (1, 0), (1, 1), (0, 4), (1, 4), (4, 0)]
        self.assertEqual(regions_of(cells), [(0, 0, 1, 1), (0, 4, 1, 4), (4, 0, 4, 0)])


class LayoutTest(WorkbookTestBase):
    def test_one_table_with_its_header_on_the_first_row(self):
        regions, layout = self._regions({"trial": rows(*DATA)})
        self.assertEqual(regions, [("A1:B4", TABLE)])
        self.assertEqual(layout.sheets[0].regions[0].name, "book [trial]")
        self.assertEqual(list(self._piece(layout, "book [trial]")["mass"]), [1.5, 1.7, 1.9])

    def test_pieces_deleted_since_the_split_are_written_again(self):
        """The cache folder is safe to delete, even while the process that split the
        workbook still runs."""
        book = write_book(self.dir / "book.xlsx", {"trial": rows(*DATA)})
        shutil.rmtree(read_workbook(book).tables[0].parent)
        self.assertTrue(all(piece.is_file() for piece in read_workbook(book).tables))

    def test_a_title_above_the_table_is_notes(self):
        regions, layout = self._regions({"trial": {
            "A1": "Masses of fish reared at three temperatures", **rows(*DATA, top=3),
        }})
        self.assertEqual(regions, [("A1:A1", NOTES), ("A3:B6", TABLE)])
        notes = Path(layout.notes[0]).read_text()
        self.assertIn("Masses of fish reared at three temperatures", notes)

    def test_a_codebook_beside_the_table_with_no_header_of_its_own(self):
        regions, layout = self._regions({"trial": {
            **rows(*DATA),
            **rows(["temp", "Rearing temperature"], ["mass", "Body mass"],
                   ["NA", "Not measured"], left="E", top=2),
        }})
        self.assertEqual(regions, [("A1:B4", TABLE), ("E2:F4", CODEBOOK)])
        codebook = self._piece(layout, "book [trial] codebook")
        self.assertEqual(list(codebook["column"]), ["temp", "mass", "NA"])

    def test_a_codebook_s_own_heading_is_not_one_of_its_entries(self):
        _, layout = self._regions({"trial": {
            **rows(*DATA),
            **rows(["metadata", None], ["temp", "Rearing temperature"],
                   ["mass", "Body mass"], ["sex", "Sex"], left="E"),
        }})
        codebook = self._piece(layout, "book [trial] codebook")
        self.assertEqual(list(codebook["column"]), ["temp", "mass", "sex"])

    def test_group_labels_and_units_in_the_header_are_kept(self):
        """Group labels above the names, units in brackets below: the names are the
        columns', the rest a codebook of them, and a repeated name told by its group."""
        regions, layout = self._regions({"trial": {
            **rows([None, "Water", None], ["Temp", "Temp", "Oxygen"],
                   [None, "(°C)", "(mg/L)"], [20, 19.5, 8.1], [25, 24.2, 7.6]),
        }}, merges={"trial": ["B1:C1"]})
        self.assertEqual(regions, [("A1:C5", TABLE), ("A1:C5", CODEBOOK)])
        table = self._piece(layout, "book [trial]")
        self.assertEqual(list(table.columns), ["Temp", "Temp (Water)", "Oxygen"])
        header = self._piece(layout, "book [trial] header")
        self.assertEqual(header.to_dict("records"), [
            {"column": "Temp (Water)", "description": "Water: Temp", "units": "°C"},
            {"column": "Oxygen", "description": "Water: Oxygen", "units": "mg/L"},
        ])

    def test_two_tables_side_by_side_are_two_tables_named_by_their_labels(self):
        regions, layout = self._regions({"trial": {
            **rows(["Fish"], *DATA),
            **rows(["Snails"], ["id", "shell"], [1, 4.2], [2, 3.9], [3, 4.4], left="D"),
        }})
        self.assertEqual(regions, [("A1:B5", TABLE), ("D1:E5", TABLE)])
        names = [r.name for r in layout.sheets[0].regions]
        self.assertEqual(names, ["book [trial] Fish", "book [trial] Snails"])

    def test_a_readme_sheet_is_notes_and_the_codebook_in_it(self):
        regions, layout = self._regions({
            "README": {
                "A1": "Two experiments on fish growth.",
                **rows(["temp", "Rearing temperature"], ["mass", "Body mass, in grams"],
                       left="B", top=3),
            },
            "trial": rows(*DATA),
        })
        self.assertEqual(regions, [("A1:A1", NOTES), ("B3:C4", CODEBOOK), ("A1:B4", TABLE)])

    def test_an_empty_sheet_holds_nothing(self):
        regions, layout = self._regions({"trial": rows(*DATA), "Sheet2": {}})
        self.assertEqual(layout.sheets[1].regions, ())

    def test_a_header_merged_over_two_rows_is_one_header(self):
        regions, layout = self._regions(
            {"trial": rows(*DATA[:1], [None, None], *DATA[1:])},
            merges={"trial": ["A1:A2", "B1:B2"]},
        )
        self.assertEqual(regions, [("A1:B5", TABLE)])
        self.assertEqual(len(self._piece(layout, "book [trial]")), 3)

    def test_values_with_no_header_are_not_guessed_into_a_table(self):
        regions, _ = self._regions({"trial": rows([20, 1.5], [25, 1.7], [30, 1.9])})
        self.assertEqual(regions, [("A1:B3", NOTES)])

    def test_a_row_of_missing_values_under_the_header_is_data(self):
        _, layout = self._regions({"trial": rows(["id", "mass"], ["a", "NA"], ["b", 1.7],
                                                 ["c", 1.9], ["d", 2.0])})
        table = self._piece(layout, "book [trial]")
        self.assertEqual(list(table["id"]), ["a", "b", "c", "d"])

    def test_a_cell_is_written_as_the_sheet_shows_it(self):
        """Not the binary noise a float is stored with, nor the seconds of a ``12:12``
        the sheet stored as a time."""
        from datetime import time as clock

        _, layout = self._regions({"trial": rows(
            ["photoperiod", "mass"], [clock(12, 12), 0.1349000000000018],
            [clock(16, 8), 0.2033000000000058], [clock(8, 16), 25.0],
        )})
        with open(layout.tables[0]) as written:
            self.assertEqual(written.read().splitlines()[1:], [
                "12:12,0.1349", "16:08,0.2033", "8:16,25",
            ])

    def test_a_workbook_that_cannot_be_opened_says_so(self):
        broken = self.dir / "broken.xlsx"
        broken.write_bytes(b"not a workbook")
        self.assertIn("could not be opened", read_workbook(broken).unreadable)

    def test_the_sheet_as_written_is_its_cells_under_their_letters(self):
        path = write_book(self.dir / "book.xlsx", {"trial": rows(*DATA)})
        letters, cells = sheet_as_written(path, "trial")
        self.assertEqual(letters, ["A", "B"])
        self.assertEqual(cells[:2], [["temp", "mass"], ["20", "1.5"]])


class BundleTest(WorkbookTestBase):
    """A bundle whose data is a workbook, where the resolver once found no CSV."""

    def setUp(self):
        super().setUp()
        self.bundle = self.dir / "deposit"
        self.bundle.mkdir()
        write_book(self.bundle / "data.xlsx", {
            "README": {"A1": "Fish reared at three temperatures."},
            "trial": {
                **rows(["temp", "mass"], [None, "(g)"], [20, 1.5], [25, 1.7], [30, 1.9]),
                **rows(["temp", "Rearing temperature"], ["mass", "Body mass"], left="E", top=2),
            },
        })

    def test_its_sheets_are_tables_codebooks_and_documents(self):
        found = discover_bundle(self.bundle)
        self.assertEqual([p.stem for p in found.tables], ["data [trial]"])
        # The header's units go into the legend that describes the same columns.
        self.assertEqual([p.stem for p in found.codebooks], ["data [trial] codebook"])
        self.assertEqual([p.stem for p in found.documents], ["data [README] notes"])
        self.assertIn("data.xlsx", found.workbooks)

    def test_its_columns_are_described_with_their_units_from_the_sheet(self):
        catalog = resolve_directory(self.bundle).catalog
        mass = next(c for c in catalog.columns if c.name == "mass")
        self.assertEqual((mass.description, mass.units), ("Body mass", "g"))

    def test_its_pieces_are_fingerprinted_as_the_workbook(self):
        """A changed workbook is split again into a new folder, leaving the old pieces
        where a saved catalog points: only the workbook itself can show the change."""
        resolved = resolve_directory(self.bundle)
        self.assertEqual([Path(path).name for path in resolved.fingerprints], ["data.xlsx"])

    def test_nothing_is_written_beside_the_workbook(self):
        discover_bundle(self.bundle)
        self.assertEqual([p.name for p in self.bundle.iterdir()], ["data.xlsx"])

    def test_a_sheet_of_a_workbook_is_a_table_to_find(self):
        self.assertTrue(has_table(self.bundle))
        (self.bundle / "data.xlsx").unlink()
        (self.bundle / "broken.xlsx").write_bytes(b"not a workbook")
        self.assertFalse(has_table(self.bundle))

    def test_a_workbook_that_cannot_be_opened_is_listed_as_not_read(self):
        (self.bundle / "broken.xlsx").write_bytes(b"not a workbook")
        found = discover_bundle(self.bundle)
        self.assertIn("could not be opened", found.unread["broken.xlsx"])


if __name__ == "__main__":
    unittest.main()

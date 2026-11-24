"""Tests for finding a source a result names (demo/components/sources.py).

A result names each source as ``source#location``. What is worth testing is that each
kind is read back into its place — a quote's characters, a column, a codebook row, a
calculation and the columns it was given — that the place is found in the file the run
read, and that a source that cannot be found says why instead of showing another place.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import openpyxl
from minimal_pdf import Line, write_pdf
from local_demo import setUpModule  # noqa: F401 — the workspace is data/

import metasource.tools  # noqa: F401 — registers the tools
from demo.components.sources import (
    CALCULATION, COLUMN, LOOKUP, NO_FILES, QUOTE, ROW, SourceFiles, calculation, column_of,
    find, files_of, of_candidate, of_citation, of_evidence, quote_at, row_of,
)
from metasource.context import workbook
from metasource.context.base_context import EvidenceRef
from metasource.pipelines import resolve_directory

BUNDLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"

README = "Fish were reared at 20 degrees.\nMass was weighed to the nearest gram.\n"


#: A lookup as the record's evidence ledger keeps it.
LOOKED_UP = {
    "tool": "look_up", "resource": "catalogue_of_life",
    "args": {"query": "Gammarus duebeni", "edition": "316595"},
    "result": {
        "edition": {"label": "COL26.10", "key": "316595", "issued": "2026-10-14", "doi": ""},
        "query": "Gammarus duebeni", "match": "variant",
        "records": [{"id": "6JWXK", "name": "Gammarus duebeni", "status": "accepted",
                     "parts": {"taxon_id": "6JWXK", "name": "Gammarus duebeni",
                               "family": "Gammaridae", "genus": "Gammarus"}}],
    },
}


def _ref(resource, locator, kind):
    return EvidenceRef(resource=resource, locator=locator, kind=kind, snippet="", score=0.0)


class ParseTest(unittest.TestCase):
    """A ``source#location`` read back into its parts."""

    def test_a_quote_s_citation_is_its_characters(self):
        source = of_citation("read me#3-9", "a quote")
        self.assertEqual((source.kind, source.resource, source.span, source.quote),
                         (QUOTE, "read me", (3, 9), "a quote"))
        self.assertEqual(str(source), "read me#3-9")

    def test_a_codebook_row_is_read_as_the_catalog_and_the_tabs_write_it(self):
        for citation in ("codebook row 'mass'", "codebook#row 'mass'"):
            source = of_citation(citation)
            self.assertEqual((source.kind, source.resource, source.name),
                             (ROW, "codebook", "mass"))
            self.assertEqual(str(source), "codebook#row 'mass'")

    def test_anything_else_is_no_place(self):
        for citation in ("not located", "somewhere", "readme#start", "", "codebook row mass"):
            self.assertIsNone(of_citation(citation), citation)

    def test_a_calculation_is_its_table_tool_and_columns(self):
        source = of_candidate(_ref("growth", "get_temporal_extent", "tool"),
                              iter([{"resource": "growth", "time_column": "date"}]))
        self.assertEqual((source.kind, source.resource, source.tool, source.arguments),
                         (CALCULATION, "growth", "get_temporal_extent", (("time_column", "date"),)))
        self.assertEqual(str(source), "growth#get_temporal_extent(time_column=date)")

    def test_a_calculation_on_the_whole_dataset_says_so(self):
        source = of_candidate(_ref("", "get_item_count", "tool"), iter([{}]))
        self.assertEqual(str(source), "the whole dataset#get_item_count()")

    def test_a_column_keeps_its_name_as_the_table_writes_it(self):
        source = of_candidate(_ref("growth", "temp ", "computed_column"), iter([]))
        self.assertEqual((source.kind, source.name, str(source)), (COLUMN, "temp ", "growth#temp"))

    def test_a_read_the_ledger_recorded_is_the_place_it_read(self):
        """A record's evidence: a column's values, a quote with what it read, a
        calculation and the columns it was given."""
        column = of_evidence({"tool": "get_unique_values", "resource": "growth",
                              "args": {"field": "temp", "limit": 51}})
        self.assertEqual(str(column), "growth#temp")
        quote = of_evidence({"tool": "read_span", "resource": "readme",
                             "args": {"start": 3, "end": 9}, "result": "at 20 C"})
        self.assertEqual((str(quote), quote.quote), ("readme#3-9", "at 20 C"))
        run = of_evidence({"tool": "get_temporal_extent", "resource": "growth",
                           "args": {"time_column": "date"}})
        self.assertEqual(str(run), "growth#get_temporal_extent(time_column=date)")
        self.assertIsNone(of_evidence({"resource": "growth"}))

    def test_a_passage_is_its_characters(self):
        source = of_candidate(_ref("readme", [0, 150], "quoted_span"), iter([]))
        self.assertEqual((source.kind, source.span, source.quote), (QUOTE, (0, 150), ""))

    def test_a_lookup_the_ledger_recorded_is_the_registry_s_records_for_its_query(self):
        source = of_evidence(LOOKED_UP)
        self.assertEqual(source.kind, LOOKUP)
        self.assertEqual(str(source), "Catalogue of Life COL26.10: Gammarus duebeni")
        self.assertEqual([dict(record) for record in source.records], [
            {"record": "6JWXK", "name": "Gammarus duebeni", "status": "accepted",
             "family": "Gammaridae", "genus": "Gammarus"},
        ])

    def test_a_lookup_is_in_no_file_so_is_found_whatever_files_are_known(self):
        found = find(of_evidence(LOOKED_UP), NO_FILES)
        self.assertEqual((found.problem, found.path), ("", None))


class FindTest(unittest.TestCase):
    """Each kind found in its file, and each way it cannot be."""

    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.dir / "readme.md").write_text(README)
        (self.dir / "growth.csv").write_text("temp ,mass,date\n20,1.5,2021-06-03\n25,1.7,2021-06-09\n")
        (self.dir / "codebook.csv").write_text(
            "column,description\ntemp,Rearing temperature\nmass,Body mass\n")
        write_pdf(self.dir / "paper.pdf", [
            [Line(72, 100, "Methods", 12, True), Line(72, 130, "Fish were kept at 20 degrees.")],
            [Line(72, 100, "Mass was weighed to the nearest gram.")],
        ])
        self.files = SourceFiles(
            self.dir, {name: self.dir / file for name, file in [
                ("readme", "readme.md"), ("growth", "growth.csv"),
                ("codebook", "codebook.csv"), ("paper", "paper.pdf")]}, {},
        )

    def test_a_quote_is_found_at_its_characters(self):
        start = README.index("Mass")
        # Located as the router locates one: in another case and spacing, and without
        # the full stop a model ends a quote with.
        found = find(quote_at("readme", start, start + 16, "mass  was\nweighed."), self.files)
        self.assertEqual((found.problem, found.differs), ("", False))
        self.assertEqual(found.text[start:start + 16], "Mass was weighed")
        self.assertEqual(found.path.name, "readme.md")

    def test_a_quote_that_is_not_at_its_characters_says_so(self):
        found = find(quote_at("readme", 0, 4, "Snails"), self.files)
        self.assertEqual(found.problem, "")
        self.assertTrue(found.differs)

    def test_characters_past_the_end_are_not_shown(self):
        found = find(quote_at("readme", 10, 900), self.files)
        self.assertIn("past the end", found.problem)

    def test_a_quote_in_a_pdf_is_on_its_page(self):
        found = find(quote_at("paper", 0, 1), self.files)
        start = found.text.index("Mass was weighed")
        found = find(quote_at("paper", start, start + 16), self.files)
        self.assertEqual(found.problem, "")
        self.assertEqual(found.pdf.pages_of(start, start + 16), (2, 2))
        [(page, *_)] = found.pdf.boxes_of(start, start + 16)
        self.assertEqual(page, 2)

    def test_a_column_is_found_by_its_name_as_the_table_writes_it(self):
        found = find(column_of("growth", "temp"), self.files)
        self.assertEqual((found.problem, found.columns, found.rows), ("", ("temp ",), 2))

    def test_a_column_the_table_does_not_have_says_so(self):
        self.assertIn("has no column `ph`", find(column_of("growth", "ph"), self.files).problem)

    def test_a_codebook_row_is_found_by_its_key(self):
        found = find(row_of("codebook", "mass"), self.files)
        self.assertEqual((found.problem, found.row), ("", 1))
        self.assertIn("No row of `codebook` is `ph`",
                      find(row_of("codebook", "ph"), self.files).problem)

    def test_a_calculation_is_found_with_the_columns_it_was_given(self):
        found = find(calculation("growth", "get_temporal_extent", {"time_column": "date"}),
                     self.files)
        self.assertEqual((found.problem, found.tool.name, found.columns),
                         ("", "get_temporal_extent", ("date",)))
        missing = find(calculation("growth", "get_temporal_extent", {"time_column": "when"}),
                       self.files)
        self.assertIn("has no column `when`", missing.problem)

    def test_a_calculation_on_the_whole_dataset_needs_no_file(self):
        found = find(calculation("", "get_item_count", {}), NO_FILES)
        self.assertEqual((found.problem, found.tool.name), ("", "get_item_count"))

    def test_a_calculation_that_is_not_registered_says_so(self):
        found = find(calculation("growth", "count_fish", {}), self.files)
        self.assertIn("No calculation is named `count_fish`", found.problem)

    def test_a_file_the_run_did_not_read_says_so(self):
        found = find(column_of("swim", "temp"), self.files)
        self.assertIn("No file the run read is named `swim`", found.problem)

    def test_a_file_gone_from_the_folder_says_so(self):
        (self.dir / "growth.csv").unlink()
        found = find(column_of("growth", "temp"), self.files)
        self.assertIn("`growth.csv` is no longer in", found.problem)

    def test_a_folder_not_on_this_computer_says_so(self):
        files = SourceFiles(Path("/nowhere/deposit"), self.files.files, {})
        found = find(column_of("growth", "temp"), files)
        self.assertIn("`/nowhere/deposit`, is not on this computer", found.problem)

    def test_a_result_without_a_catalog_says_its_files_are_not_known(self):
        found = find(column_of("growth", "temp"), NO_FILES)
        self.assertIn("The catalog is not in this result", found.problem)


class ChangedTest(unittest.TestCase):
    """A file that changed since the catalog was made is shown, and said to have."""

    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(workbook, "CACHE", self.dir / "cache"))
        workbook._split.cache_clear()

    def _files(self, bundle: Path) -> SourceFiles:
        return files_of(resolve_directory(bundle))

    def test_a_file_as_it_was_is_unchanged_and_an_edited_one_changed(self):
        bundle = self.dir / "deposit"
        shutil.copytree(BUNDLE, bundle)
        files = self._files(bundle)
        self.assertIs(find(quote_at("README", 0, 10), files).changed, False)
        with open(bundle / "README.md", "a") as readme:
            readme.write("\nAdded later.\n")
        found = find(quote_at("README", 0, 10), files)
        self.assertIs(found.changed, True)
        self.assertEqual(found.problem, "")              # still shown

    def test_without_fingerprints_whether_it_changed_is_not_known(self):
        files = files_of(resolve_directory(BUNDLE))
        bare = SourceFiles(files.root, files.files, {})
        self.assertIsNone(find(quote_at("README", 0, 10), bare).changed)

    def test_a_workbook_s_piece_changed_with_the_workbook(self):
        bundle = self.dir / "deposit"
        bundle.mkdir()
        book = openpyxl.Workbook()
        book.active.title = "trial"
        for row in (["temp", "mass"], [20, 1.5], [25, 1.7], [30, 1.9]):
            book.active.append(row)
        book.save(bundle / "data.xlsx")
        files = self._files(bundle)
        source = column_of("data [trial]", "mass")
        self.assertEqual(find(source, files).problem, "")
        self.assertIs(find(source, files).changed, False)
        book.active.append([35, 2.1])
        book.save(bundle / "data.xlsx")
        self.assertIs(find(source, files).changed, True)


if __name__ == "__main__":
    unittest.main()

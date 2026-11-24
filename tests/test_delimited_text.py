"""Tests for tables that are not CSV files (metasource/context/delimited_text.py).

Deposits keep tables in ``.txt`` and ``.tsv`` files, separated by tabs, commas,
semicolons or — as R writes them — single spaces with quoted text, and not always in
UTF-8. What is worth testing is that a table is told from prose by its content, and that
it is then read as any table is: in a bundle, by the resolver, and through the factory.
"""

import tempfile
import unittest
from pathlib import Path

from metasource.context import CSVContext, TextContext, create_context
from metasource.context.delimited_text import (
    SAMPLE_BYTES,
    decode,
    delimiter_of,
    looks_like_table,
)
from metasource.pipelines import resolve_directory
from metasource.router import discover_bundle
from metasource.router.bundle import has_table

TAB_TABLE = "temp\tphoto\tegg_load\n20\t16\t12\n25\t16\t15\n30\t12\t9\n"
R_TABLE = '"Treat" "NP" "egg"\n"1" "A" 12.5 115\n"2" "A" 12.5 9\n"3" "B" 10.25 0\n'
R_CODEBOOK = (
    '"Name" "Description"\n"1" "temp" "Rearing temperature, in degrees Celsius"\n'
    '"2" "photo" "Photoperiod, hours of light"\n"3" "egg_load" "Eggs per female"\n'
)
README = (
    "Site: where the animals were collected\n"
    "Temperature: the temperature in Celsius\n"
    "Mass: the mass of each animal, in grams, weighed after the trial\n"
)
ALIGNED = (
    "File name                 Size\n"
    "---------                 ----\n"
    "plants.csv                1200\n"
    "methods.pdf               50000\n"
)


class DelimiterTest(unittest.TestCase):
    def test_each_delimiter_is_found(self):
        for delimiter in ("\t", ",", ";", "|"):
            with self.subTest(delimiter=delimiter):
                self.assertEqual(delimiter_of(TAB_TABLE.replace("\t", delimiter)), delimiter)

    def test_r_s_space_separated_tables_with_their_unheaded_row_names(self):
        """R's ``write.table`` quotes text and writes no heading over the row names."""
        self.assertEqual(delimiter_of(R_TABLE), " ")
        self.assertEqual(delimiter_of(R_CODEBOOK), " ")

    def test_a_decimal_comma_does_not_make_a_semicolon_table_a_comma_one(self):
        text = "Treatment;Body weight (g)\nwarm;1,52\ncold;1,73\nwarm;1,49\n"
        self.assertEqual(delimiter_of(text), ";")

    def test_prose_and_text_aligned_with_spaces_are_not_tables(self):
        for text in (README, ALIGNED, '{\n  "links": [],\n  "title": "x"\n}\n'):
            with self.subTest(text=text[:20]):
                self.assertIsNone(delimiter_of(text))

    def test_two_lines_are_not_enough_to_tell_a_table_from_prose(self):
        """Unless the text is known to be a table: then a header alone is one."""
        self.assertIsNone(delimiter_of("a;b\n1;2\n"))
        self.assertEqual(delimiter_of("a;b\n", fewest_lines=1), ";")

    def test_a_sample_that_cuts_the_last_line_short_is_still_a_table(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "long.txt"
            row = "\t".join(str(n) for n in range(12)) + "\n"
            path.write_text("\t".join(f"c{n}" for n in range(12)) + "\n" + row * 10000)
            self.assertGreater(path.stat().st_size, SAMPLE_BYTES)
            self.assertTrue(looks_like_table(path))

    def test_text_that_is_not_utf_8_is_read_in_windows_encoding(self):
        self.assertEqual(decode("Temp (°C)\r\n".encode("cp1252")), ("Temp (°C)\n", "cp1252"))


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _write(self, name: str, text: str, encoding: str = "utf-8") -> str:
        path = self.dir / name
        path.write_bytes(text.encode(encoding))
        return str(path)

    def test_a_text_file_of_columns_is_a_table_and_a_readme_a_document(self):
        self.assertIsInstance(create_context(self._write("eggs.txt", TAB_TABLE)), CSVContext)
        self.assertIsInstance(create_context(self._write("notes.txt", README)), TextContext)

    def test_a_table_is_read_whatever_its_delimiter_and_encoding(self):
        table = create_context(self._write(
            "mass.csv", "Treatment;Temp (°C)\nwarm;25\ncold;15\n", encoding="cp1252",
        ))
        frame = table.read_resource("mass")
        self.assertEqual(list(frame.columns), ["Treatment", "Temp (°C)"])
        self.assertEqual(frame["Temp (°C)"].tolist(), [25, 15])

    def test_r_s_row_names_are_not_a_column(self):
        frame = create_context(self._write("compar.txt", R_TABLE)).read_resource("compar")
        self.assertEqual(list(frame.columns), ["Treat", "NP", "egg"])
        self.assertEqual(frame["NP"].tolist(), [12.5, 12.5, 10.25])


class BundleTest(unittest.TestCase):
    """A bundle whose tables are text files, where the resolver once found no CSV."""

    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.dir / "eggs.txt").write_text(TAB_TABLE)
        (self.dir / "codebook.txt").write_text(R_CODEBOOK)
        (self.dir / "README.txt").write_text(README)

    def test_its_text_tables_are_tables_and_its_readme_a_document(self):
        bundle = discover_bundle(self.dir)
        self.assertEqual([p.name for p in bundle.tables], ["eggs.txt"])
        self.assertEqual([p.name for p in bundle.codebooks], ["codebook.txt"])
        self.assertEqual([p.name for p in bundle.documents], ["README.txt"])

    def test_a_tsv_file_is_a_table(self):
        (self.dir / "eggs.txt").rename(self.dir / "eggs.tsv")
        self.assertEqual([p.name for p in discover_bundle(self.dir).tables], ["eggs.tsv"])

    def test_it_resolves_its_columns_from_its_codebook(self):
        catalog = resolve_directory(self.dir).catalog
        described = {c.name: c.description for c in catalog.columns}
        self.assertEqual(described["temp"], "Rearing temperature, in degrees Celsius")

    def test_a_folder_with_no_table_says_what_a_table_is(self):
        (self.dir / "eggs.txt").unlink()
        (self.dir / "codebook.txt").unlink()
        with self.assertRaises(ValueError) as caught:
            discover_bundle(self.dir)
        self.assertIn("a .txt file of delimited columns", str(caught.exception))

    def test_has_table_says_whether_there_is_one_to_find(self):
        self.assertTrue(has_table(self.dir))
        (self.dir / "eggs.txt").unlink()
        (self.dir / "codebook.txt").unlink()
        self.assertFalse(has_table(self.dir))


if __name__ == "__main__":
    unittest.main()

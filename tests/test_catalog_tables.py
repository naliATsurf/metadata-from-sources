"""Tests for the Catalog tab (demo/components/catalog_tables.py): a row per column, or
per description still claimed for a contested one, and where each is stated."""

import unittest

from demo.components.catalog_tables import _values, rows_of, sources_of
from demo.components.catalog_view import source_location
from metasource.router.catalog import ResolvedColumn


def _column(**values) -> ResolvedColumn:
    return ResolvedColumn(resource="growth", name="mass", dtype="float64", **values)


class RowsTest(unittest.TestCase):
    def test_a_column_shows_its_description_and_where_it_is_stated(self):
        [row] = rows_of(_column(
            description="Body mass", units="g", link_method="text_codebook",
            link_confidence="medium", link_evidence="readme#120-160",
            link_quote="mass – Body mass (g)",
        ), with_table=True)
        self.assertEqual(row, {
            "Table": "growth", "Column": "mass", "Description": "Body mass", "Unit": "g",
            "Source": "≡ definition list · readme#120-160", "Quote": "mass – Body mass (g)",
            "Confidence": "🟡 medium",
        })
        self.assertEqual(list(row), ["Table", "Column", "Description", "Unit", "Source",
                                     "Quote", "Confidence"])

    def test_a_quote_that_is_not_exact_is_shown_as_the_model_quoted_it(self):
        column = _column(description="Water", link_method="prose_read",
                         link_evidence="paper#40-90", link_quote="the wellaerated tank",
                         link_inexact_quote="the well-aerated tank")
        [row] = rows_of(column, with_table=False)
        self.assertEqual(row["Quote"], "the well-aerated tank")
        [source] = sources_of(column)
        self.assertFalse(source.exact)
        self.assertTrue(sources_of(_column(link_evidence="paper#40-90",
                                           link_quote="the water"))[0].exact)

    def test_a_codebook_row_is_its_location(self):
        [row] = rows_of(_column(description="Body mass", link_method="structured_dictionary",
                                link_evidence="codebook row 'mass'"), with_table=False)
        self.assertEqual(row["Source"], "▤ codebook table · codebook#row 'mass'")

    def test_one_table_needs_no_table_column(self):
        [row] = rows_of(_column(), with_table=False)
        self.assertNotIn("Table", row)

    def test_a_column_nothing_describes_has_no_source(self):
        [row] = rows_of(_column(), with_table=False)
        self.assertEqual((row["Description"], row["Confidence"], row["Source"]),
                         ("", "—", "– none"))

    def test_each_description_a_contested_column_still_has_is_a_row(self):
        rows = rows_of(_column(link_method="contested", alternatives=[
            {"description": "Body mass", "units": "g", "claim": 1, "method": "text_codebook",
             "confidence": "medium", "evidence": "readme#3-20", "contending": True},
            {"description": "Egg mass", "units": "mg", "claim": 2, "method": "prose_read",
             "confidence": "low", "evidence": "paper#40-90", "contending": True},
            {"description": "Mass", "claim": 3, "method": "prose_read",
             "evidence": "paper#5-9", "contending": False},
        ]), with_table=True)
        self.assertEqual(rows, [
            {"Table": "growth", "Column": "mass", "Description": "⚖ Body mass", "Unit": "g",
             "Source": "≡ definition list · readme#3-20", "Quote": "",
             "Confidence": "🟡 medium"},
            # The column named on its first row only: one column, one block.
            {"Table": "", "Column": "", "Description": "⚖ Egg mass", "Unit": "mg",
             "Source": "¶ document text · paper#40-90", "Quote": "",
             "Confidence": "🟠 low"},
        ])


class CitationTest(unittest.TestCase):
    def test_a_citation_is_written_as_source_and_location(self):
        self.assertEqual(source_location("read me#3-9"), "read me#3-9")
        self.assertEqual(source_location("codebook row 'a'"), "codebook#row 'a'")
        self.assertEqual(source_location("somewhere"), "somewhere")


class ValuesTest(unittest.TestCase):
    def test_a_numeric_column_s_values_are_its_kind_and_range(self):
        self.assertEqual(_values(_column(value_label="numeric", value_range=(0.97, 1.11),
                                         distinct_count=40)),
                         "numeric · 0.97 to 1.11 · 40 different values")

    def test_a_few_values_are_listed(self):
        self.assertEqual(_values(_column(value_label="categorical", distinct_count=2,
                                         distinct_values=["male", "female"])),
                         "categorical · male, female")


class CoverageTest(unittest.TestCase):
    """How many columns a description was taken for, and how."""

    def test_columns_are_counted_by_source_type_and_confidence_and_the_rest_named(self):
        from demo.components.catalog_tables import coverage_lines

        columns = [
            ResolvedColumn(resource="t", name="temp", dtype="float64", description="Temperature",
                           link_method="structured_dictionary", link_confidence="high"),
            ResolvedColumn(resource="t", name="site", dtype="object", description="Site",
                           link_method="prose_read", link_confidence="low",
                           link_unconfirmed="quote not found as written"),
            ResolvedColumn(resource="t", name="rep", dtype="int64"),
            ResolvedColumn(resource="t", name="mass", dtype="float64", link_method="contested",
                           alternatives=[{"description": "body mass", "claim": 1},
                                         {"description": "dry mass", "claim": 2}]),
        ]
        self.assertEqual(coverage_lines(columns), [
            "**Columns described** · 2 of 4",
            "**Columns described from each type of source** · ▤ codebook table 1 · "
            "¶ document text 1",
            "**Columns described by confidence** · 🟢 high 1 · 🟠 low 1",
            "**Contested** · 1: `mass`",
            "**Not described** · 1: `rep`",
            "**Described from a quote not found as written** · 1: `site`",
        ])

    def test_a_long_list_of_columns_names_the_first_and_counts_the_rest(self):
        from demo.components.catalog_tables import coverage_lines

        columns = [ResolvedColumn(resource="t", name=f"c{n}", dtype="int64") for n in range(10)]
        self.assertEqual(coverage_lines(columns)[-1],
                         "**Not described** · 10: `c0`, `c1`, `c2`, `c3`, `c4`, `c5`, `c6`, "
                         "`c7`, and 2 more")


if __name__ == "__main__":
    unittest.main()

"""Tests for the catalog page (demo/components/catalog_view.py): its table, and the
columns more than one source spoke to, each source's claim on a line."""

import unittest

from demo.components.catalog_view import (
    OPTIONAL_COLUMNS,
    _claim_line,
    _contested_lines,
    _findings,
    _row,
    _short,
    claim_lines,
)
from metasource.router.catalog import ResolvedColumn


class CatalogRowTest(unittest.TestCase):
    def _row(self, **values) -> dict:
        column = ResolvedColumn(resource="growth", name="mass", dtype="float64", **values)
        return _row(column, include_table=False, visible=list(OPTIONAL_COLUMNS))

    def test_a_numeric_columns_range_is_shown(self):
        self.assertEqual(self._row(value_range=(0.97, 1.11))["value_range"], "0.97 to 1.11")

    def test_a_column_without_a_range_shows_none(self):
        self.assertEqual(self._row()["value_range"], "")

    def test_a_codebook_row_s_quote_shows_only_what_it_adds(self):
        """The key, description and units are in the row already; its notes are not."""
        row = self._row(
            description="Body mass", units="g", link_method="structured_dictionary",
            link_quote="mass — Body mass [g] (Weighed after the trial)",
        )
        self.assertEqual(row["link_quote"], "Weighed after the trial")
        self.assertEqual(self._row(
            description="Body mass", link_method="structured_dictionary",
            link_quote="mass — Body mass",
        )["link_quote"], "")

    def test_a_sentence_from_a_document_is_shown_whole(self):
        row = self._row(description="Body mass", link_method="text_codebook",
                        link_quote="mass = body mass of each fish")
        self.assertEqual(row["link_quote"], "mass = body mass of each fish")

    def test_evidence_is_its_source_and_location_in_full(self):
        """Even where the source is the column's own table: nothing is left to guess."""
        column = ResolvedColumn(
            resource="results [growth]", name="mass", dtype="float64",
            link_evidence="results [growth] codebook row 'mass'",
        )
        row = _row(column, include_table=True, visible=list(OPTIONAL_COLUMNS))
        self.assertEqual(row["link_evidence"], "results [growth] codebook#row 'mass'")


class ClaimsTest(unittest.TestCase):
    """Each source's claim on a line, so what differs is what stands out."""

    def _column(self, **values) -> ResolvedColumn:
        return ResolvedColumn(
            resource="growth", name="ctmax", dtype="float64",
            description="Critical thermal maximum", units="kelvin",
            link_method="structured_dictionary", link_evidence="codebook row 'ctmax'",
            **values,
        )

    def test_a_long_name_is_cut_in_the_middle_where_its_pieces_differ_least(self):
        name = "A very long workbook name of a deposit [growth]"
        short = _short(name, 24)
        self.assertEqual(len(short), 24)
        self.assertTrue(short.startswith("A very long"))
        self.assertTrue(short.endswith("[growth]"))           # the sheet, which tells pieces apart
        self.assertIn("…", short)
        self.assertEqual(_short("growth", 24), "growth")

    def test_the_values_conflict_is_kept_and_the_sources_disagreeing_note_dropped(self):
        """The claims show that the sources disagree; what the values say they do not."""
        column = self._column(conflicts=[
            "claimed units Kelvin, but values 26.9-34.4 lie in the Celsius range",
            "sources disagree: structured_dictionary 'a'; text_codebook 'b'",
        ])
        self.assertEqual(_findings(column), [
            "claimed units Kelvin, but values 26.9-34.4 lie in the Celsius range",
        ])

    def test_a_quote_not_found_is_unconfirmed_not_a_conflict(self):
        from demo.components.catalog_view import claim_tallies

        column = ResolvedColumn(
            resource="growth", name="site", dtype="object", description="location of experiment",
            link_method="prose_read", link_evidence="manuscript#15373", link_confidence="low",
            link_unconfirmed="quote not found as written",
            alternatives=[{"method": "prose_read", "description": "the site of the trial",
                           "evidence": "README#0", "unconfirmed": "no quote given",
                           "agrees": True, "not_counted": "quote not found"}],
        )
        self.assertNotIn("conflict", claim_tallies(column))
        below = [line.below for line in claim_lines(column)]
        self.assertIn(":gray[? quote not found as written]", below[0])
        self.assertIn(":gray[? no quote given]", below[1])
        self.assertFalse(any("⚠" in text for text in below))

    def test_a_conflict_about_another_claim_goes_with_that_claim(self):
        loser = {"method": "text_codebook", "description": "in degrees Fahrenheit",
                 "evidence": "README#10-40"}
        column = self._column(
            alternatives=[loser],
            conflicts=["text_codebook 'in degrees Fahrenheit': values lie in the Celsius range"],
        )
        self.assertEqual(_findings(column), [])

    def test_the_claim_taken_is_bold_one_that_differs_highlighted(self):
        claim = {"description": "in degrees Celsius", "method": "text_codebook",
                 "evidence": "README#10-40", "quote": "ctmax = in degrees Celsius"}
        taken = _claim_line("✓", claim)
        differs = _claim_line("≠", claim, colour="orange")
        self.assertIn("**in degrees Celsius**", taken.text)
        self.assertIn(":orange-background[in degrees Celsius]", differs.text)
        self.assertIn("“ctmax = in degrees Celsius”", differs.below)     # a sentence: quoted
        codebook = {**claim, "method": "structured_dictionary"}
        self.assertNotIn("“", _claim_line("=", codebook, colour="green").markdown)

    def test_a_claim_s_source_is_its_place_with_what_it_quotes(self):
        claim = {"description": "in degrees Celsius", "method": "text_codebook",
                 "evidence": "README#10-40", "quote": "ctmax = in degrees Celsius"}
        [source] = _claim_line("✓", claim).sources
        self.assertEqual((str(source), source.span, source.quote),
                         ("README#10-40", (10, 40), "ctmax = in degrees Celsius"))
        [row] = _claim_line("✓", {**claim, "evidence": "codebook row 'ctmax'"}).sources
        self.assertEqual((str(row), row.name), ("codebook#row 'ctmax'", "ctmax"))

    def test_a_source_that_is_not_a_place_is_written_out(self):
        line = _claim_line("✓", {"description": "x", "evidence": "somewhere"})
        self.assertEqual(line.sources, ())
        self.assertIn("somewhere", line.text)


    def test_units_the_quote_does_not_state_say_where_they_are_from(self):
        claim = {"description": "fish mass", "units": "g", "units_note": "not in the quote",
                 "method": "prose_read", "evidence": "README#10-40", "quote": "The fish mass."}
        self.assertIn("[g — not in the quote]", _claim_line("✓", claim).text)
        row = self._row_of(units="g", units_note="from the column name, not the quote")
        self.assertEqual(row["units"], "g — from the column name, not the quote")

    def _row_of(self, **values) -> dict:
        column = ResolvedColumn(resource="growth", name="mass", dtype="float64",
                                description="fish mass", link_method="prose_read", **values)
        return _row(column, include_table=False, visible=list(OPTIONAL_COLUMNS))


class AgreementTest(unittest.TestCase):
    """Each claim not taken says whether it agrees, and an agreeing one that is not
    corroboration says why, rather than reading as a difference."""

    def _lines(self, *alternatives, corroborated_by=(), saved=False) -> list:
        """The lines of a column with ``alternatives``; ``saved``, as read from a file."""
        column = ResolvedColumn(
            resource="egg-load", name="temp", dtype="float64", description="temperature",
            units="°C", link_method="prose_read", link_evidence="egg-load#0-4",
            link_quote="temp", alternatives=list(alternatives),
            corroborated_by=list(corroborated_by),
        )
        return claim_lines(ResolvedColumn.from_dict(column.to_dict()) if saved else column)

    def _claim(self, evidence, **values) -> dict:
        return {"description": "temperature", "units": "°C", "method": "prose_read",
                "evidence": evidence, "quote": "temp", **values}

    def test_every_source_is_written_in_full(self):
        taken = self._lines()[0].markdown
        self.assertIn("egg-load\\#0-4", taken)
        self.assertNotIn("…", taken)

    def test_an_agreeing_claim_that_counts_is_corroboration(self):
        line = self._lines(self._claim("traits#1-5", agrees=True),
                           corroborated_by=["traits#1-5"])[1].markdown
        self.assertTrue(line.startswith("= :green-background[temperature]"))
        self.assertNotIn("not counted", line)

    def test_an_agreeing_claim_quoting_the_same_text_says_why_it_does_not_count(self):
        line = self._lines(self._claim("traits#120-124", agrees=True,
                                       not_counted="same text quoted"))[1].markdown
        self.assertTrue(line.startswith("= :gray-background[temperature]"))
        # As shown: Markdown's escapes removed.
        self.assertIn("(agrees, not counted: same text quoted)", line.replace("\\", ""))

    def test_a_differing_claim_differs(self):
        line = self._lines(self._claim("traits#1-5", description="tempo", agrees=False))[1].text
        self.assertTrue(line.startswith("≠ :orange-background[tempo]"))

    def test_a_catalog_saved_before_agreement_was_recorded_reads_as_before(self):
        lines = self._lines(self._claim("traits#1-5"), self._claim("longevity#3-7"),
                            corroborated_by=["traits#1-5"], saved=True)
        self.assertEqual([line.text[0] for line in lines[1:]], ["=", "≠"])


class ContestedTest(unittest.TestCase):
    """A column whose sources disagree, equally backed: no claim is taken."""

    def setUp(self):
        claims = [
            {"description": "weight per egg", "units": "g", "method": "prose_read",
             "evidence": "paper#10-40", "quote": "weight per egg", "claim": 1},
            {"description": "investment per offspring", "units": "g", "method": "prose_read",
             "evidence": "paper#90-140", "quote": "investment per offspring", "claim": 2},
            {"description": "egg weight", "units": "g", "method": "prose_read",
             "evidence": "readme#0-20", "quote": "egg weight", "claim": 1},
        ]
        self.column = ResolvedColumn(
            resource="eggs", name="per_egg", dtype="float64", link_method="contested",
            alternatives=claims,
            conflicts=["sources disagree: prose_read 'investment per offspring'; …"],
        )

    def test_its_row_shows_every_meaning_claimed(self):
        row = _row(self.column, include_table=False, visible=[])
        self.assertEqual(row["description"],
                         "⚖ contested: weight per egg [g] · investment per offspring [g]")

    def test_its_claims_are_listed_with_none_taken_one_colour_per_meaning(self):
        lines = [line.markdown for line in _contested_lines(self.column)]
        self.assertIn("No meaning taken", lines[0])
        self.assertIn("2 claims", lines[0])
        self.assertNotIn("✓", "".join(lines))
        self.assertIn(":blue-background[weight per egg]", lines[1])
        self.assertIn(":orange-background[investment per offspring]", lines[2])
        self.assertIn(":blue-background[egg weight]", lines[3])      # the same meaning as 1


if __name__ == "__main__":
    unittest.main()

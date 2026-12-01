"""Tests for the Routing tab (demo/components/routing_tables.py): a row per mapped
source, the field's own cells on its first row, each source's type before where it is,
and what agrees and what differs between its sources."""

import unittest

from demo.components.routing_tables import _where, mapped_sources, rows_of
from demo.components.sources import CALCULATION, COLUMN, QUOTE
from metasource.context.base_context import EvidenceRef
from metasource.router.route import FieldRouting, StatedValue
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside


def _ref(resource, locator, kind, match=""):
    return EvidenceRef(resource=resource, locator=locator, kind=kind, snippet="", score=0.0,
                       match=match)


def _routing(path="f", **values) -> FieldRouting:
    return FieldRouting(field_path=path, query=f"the {path}", **values)


def _mapped(rows) -> list:
    return [(r["Mapped source"], r["Stated value"], r["Quote"]) for r in rows]


class RowsTest(unittest.TestCase):
    def test_each_quote_is_a_row_with_its_location_and_value(self):
        rows = rows_of("title", _routing(
            "title", match="high",
            candidates=[_ref("readme", (0, 17), "quoted_span"),
                        _ref("readme", (40, 52), "quoted_span")],
            passage_values=[StatedValue("Foo", ("The title is Foo.", "Cite as Foo."),
                                        ("readme#0-17", "readme#40-52"), confidence="high",
                                        because="the title is stated")],
        ), judged=True)
        self.assertEqual(rows[0], {
            "Field": "title", "Stated value": "Foo",
            "Mapped source": "¶ document · readme#0-17", "Reason": "the title is stated",
            "Quote": "The title is Foo.", "Match confidence": "🟢 high",
        })
        self.assertEqual(list(rows[0]), ["Field", "Stated value", "Mapped source", "Reason",
                                         "Quote", "Match confidence"])
        # The field on its first row only: one field, one block. Each row is a source,
        # with its own type, match and reason — a quote's is its passage's.
        self.assertEqual(rows[1], {
            "Field": "", "Stated value": "Foo", "Mapped source": "¶ document · readme#40-52",
            "Reason": "the title is stated", "Quote": "Cite as Foo.",
            "Match confidence": "🟢 high",
        })

    def test_each_source_has_its_own_type_and_match(self):
        """A column and a calculation that answer one field, and a passage that states
        it: each graded on its own, as the router graded it."""
        rows = rows_of("period", _routing(
            "period", match="medium",
            candidates=[_ref("growth", "date", "computed_column", "medium"),
                        _ref("growth", "get_temporal_extent", "tool", "high"),
                        _ref("readme", (5, 30), "quoted_span", "low")],
            tool_arguments=[{"resource": "growth", "time_column": "date"}],
            passage_values=[StatedValue("June", ("in June",), ("readme#5-30",), confidence="low")],
        ), judged=True)
        self.assertEqual([(r["Mapped source"].split(" · ")[0], r["Match confidence"])
                          for r in rows], [
            ("▦ column", "🟡 medium"), ("ƒ calculation", "🟢 high"), ("¶ document", "🟠 low"),
        ])

    def test_passages_stating_different_values_are_rows_of_their_own(self):
        rows = rows_of("t", _routing(
            "t", candidates=[_ref("readme", (0, 5), "quoted_span"), _ref("paper", (9, 20), "quoted_span")],
            passage_values=[StatedValue("28", ("28 C",), ("readme#0-5",)),
                          StatedValue("23", ("at 23 C",), ("paper#9-20",))],
        ), judged=True)
        self.assertEqual(_mapped(rows), [("¶ document · readme#0-5", "28", "28 C"),
                                         ("¶ document · paper#9-20", "23", "at 23 C")])

    def test_a_column_in_two_tables_is_two_rows(self):
        rows = rows_of("pH", _routing(
            "pH", match="medium",
            candidates=[_ref("growth", "pH ", "computed_column"),
                        _ref("swim", "pH", "computed_column")],
        ), judged=True)
        self.assertEqual([r["Mapped source"] for r in rows],
                         ["▦ column · growth#pH", "▦ column · swim#pH"])

    def test_a_column_comes_before_the_sentence_stating_the_field(self):
        rows = rows_of("t", _routing(
            "t", candidates=[_ref("growth", "temp", "computed_column"),
                             _ref("readme", (5, 30), "quoted_span")],
            passage_values=[StatedValue("28", ("at 28 degrees",), ("readme#5-30",))],
        ), judged=True)
        self.assertEqual(_mapped(rows), [("▦ column · growth#temp", "", ""),
                                         ("¶ document · readme#5-30", "28", "at 28 degrees")])

    def test_a_passage_whose_quote_was_not_located_is_mapped_whole(self):
        rows = rows_of("t", _routing(
            "t", candidates=[_ref("readme", (0, 900), "quoted_span")],
            passage_values=[StatedValue("28", ("reworded",), (None,))],
        ), judged=True)
        self.assertEqual(_mapped(rows), [
            ("¶ document · readme#0-900 · quote not found", "28", "reworded")])

    def test_a_calculation_is_located_at_its_table_and_columns(self):
        rows = rows_of("period", _routing(
            "period", candidates=[_ref("growth", "get_temporal_extent", "tool")],
            tool_arguments=[{"resource": "growth", "time_column": "date"}],
        ), judged=True)
        self.assertEqual(rows[0]["Mapped source"],
                         "ƒ calculation · growth#get_temporal_extent(time_column=date)")

    def test_a_passage_saying_the_field_does_not_apply_is_a_row(self):
        rows = rows_of("acclimation_temperature", _routing(
            "acclimation_temperature", match="high",
            candidates=[_ref("readme", (0, 30), "quoted_span")],
            passage_values=[StatedValue(None, ("The animals were not acclimated.",),
                                      ("readme#0-30",), confidence="high",
                                      not_applicable=True)],
        ), judged=True)
        self.assertEqual(_mapped(rows), [
            ("¶ document · readme#0-30", "⊘ does not apply", "The animals were not acclimated.")])

    def test_a_field_nothing_answers_is_one_row_without_a_source(self):
        routing = _routing("doi", status="unanswered", column_note="no column holds a DOI",
                           unanswered_note="none of the 3 passages read states it")
        [row] = rows_of("doi", routing, judged=True)
        self.assertEqual((row["Mapped source"], row["Match confidence"]), ("– none", "—"))
        self.assertEqual(row["Reason"],
                         "no column holds a DOI; none of the 3 passages read states it")

    def test_each_mapped_source_is_its_place_in_its_file(self):
        """What a row's source shows: a column, a calculation's columns, a quote's
        characters, each quote with the sentence the reader gave."""
        mapped = mapped_sources(_routing(
            "t", candidates=[_ref("growth", "temp", "computed_column"),
                             _ref("growth", "get_temporal_extent", "tool"),
                             _ref("readme", (5, 30), "quoted_span")],
            tool_arguments=[{"resource": "growth", "time_column": "date"}],
            passage_values=[StatedValue("28", ("at 28 degrees",), ("readme#5-30",))],
        ))
        column, run, quote = (entry.source for entry in mapped)
        self.assertEqual((column.kind, column.resource, column.name), (COLUMN, "growth", "temp"))
        self.assertEqual((run.kind, run.tool, run.arguments),
                         (CALCULATION, "get_temporal_extent", (("time_column", "date"),)))
        self.assertEqual((quote.kind, quote.span, quote.quote), (QUOTE, (5, 30), "at 28 degrees"))

    def test_a_quote_not_located_where_another_was_has_no_source(self):
        rows = rows_of("t", _routing(
            "t", candidates=[_ref("readme", (0, 9), "quoted_span")],
            passage_values=[StatedValue("28", ("28 C", "reworded"), ("readme#0-9", None))],
        ), judged=True)
        self.assertEqual(_mapped(rows), [("¶ document · readme#0-9", "28", "28 C"),
                                         ("¶ document · quote not found", "28", "reworded")])

    def test_a_column_in_two_tables_shares_the_one_reason_it_was_chosen_on(self):
        """The matcher chose the column once for both tables; a mismatch is the table's."""
        rows = rows_of("pH", _routing(
            "pH", column_note="the only pH column",
            candidates=[_ref("growth", "pH", "computed_column"),
                        _ref("swim", "pH", "computed_column")],
            mismatches=["swim::pH — pH needs numbers; pH holds text values"],
        ), judged=True)
        self.assertEqual([r["Reason"] for r in rows], [
            "the only pH column",
            "the only pH column · mismatch: pH needs numbers; pH holds text values"])

    def test_a_calculation_run_gives_its_reason_and_each_argument_s(self):
        rows = rows_of("period", _routing(
            "period", tool_note="the extent of the sampling dates",
            tool_argument_notes={"time_column": "the sampling date"},
            candidates=[_ref("growth", "get_temporal_extent", "tool")],
            tool_arguments=[{"resource": "growth", "time_column": "date"}],
        ), judged=True)
        self.assertEqual(rows[0]["Reason"],
                         "the extent of the sampling dates · time_column: the sampling date")

    def test_a_word_match_gives_the_words_it_shares(self):
        matched = EvidenceRef("growth", "pH", "computed_column", "", 1.2, matched_terms=("ph",))
        [row] = rows_of("pH", _routing("pH", candidates=[matched]), judged=False)
        self.assertEqual(row["Reason"], "shares ph with the field's description")

    def test_a_value_given_with_no_quote_is_kept_and_says_so(self):
        """A value a model gave with no sentence to show it in — often one it named from
        what it knows — is kept to read back, marked."""
        rows = rows_of("family", _routing(
            "family", candidates=[_ref("paper", (0, 30), "quoted_span")],
            passage_values=[StatedValue("Percidae", (), (), confidence="low",
                                        because="silver perch belong to the Percidae")],
        ), judged=True)
        self.assertEqual([(r["Mapped source"], r["Stated value"]) for r in rows],
                         [("¶ document · paper#0-30 · no quote given", "Percidae")])

    def test_a_source_chosen_with_no_reason_says_so(self):
        """A model's answer can leave its reason out: the row says none was given,
        rather than leaving the cell blank."""
        rows = rows_of("origin", _routing(
            "origin", candidates=[_ref("growth", "site", "computed_column"),
                                  _ref("paper", (10, 40), "quoted_span")],
            passage_values=[StatedValue("laboratory", ("Fish were reared.",),
                                        ("paper#10-40",), confidence="low")],
        ), judged=True)
        self.assertEqual([r["Reason"] for r in rows], ["no reason given", "no reason given"])

    def test_without_a_model_every_match_is_shown(self):
        rows = rows_of("pH", _routing(
            "pH", candidates=[_ref("growth", "pH", "computed_column"),
                              _ref("swim", "temp", "computed_column")],
        ), judged=False)
        self.assertEqual([r["Mapped source"] for r in rows],
                         ["▦ column · growth#pH", "▦ column · swim#temp"])


class WhereTest(unittest.TestCase):
    def test_a_located_quote_is_its_citation(self):
        self.assertEqual(_where("read me#0-150"), "read me\\#0-150")

    def test_a_quote_not_located_says_so(self):
        self.assertIn("Quote not found", _where(None))


if __name__ == "__main__":
    unittest.main()


class AppliesTest(unittest.TestCase):
    """The Routing tab says whether each field with a rule applied, from the run's record."""

    SCHEMA = """\
fields:
  trait_type:
    type: str
    description: The kind of trait.
    values: [development, metabolic_rate]
  chamber_volume:
    type: float
    description: The chamber's volume.
    applies_when: {trait_type: metabolic_rate}
  title:
    type: str
    description: The title.
"""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.path = Path(tempfile.mkdtemp()) / "ruled.yaml"
        self.path.write_text(self.SCHEMA)

    def _record(self, **values):
        return {"schema": str(self.path), "values": {
            path: {"field": path, **entry} for path, entry in values.items()}}

    def test_each_outcome_in_words(self):
        from demo.components.routing_tables import applicability_of

        rule = "it applies when trait_type is metabolic_rate"
        cases = {
            "metabolic_rate": "✓ applies: trait_type is metabolic_rate",
            "development": f"⊘ not applicable: trait_type is development; {rule}",
        }
        for trait, shown in cases.items():
            status = "not_applicable" if trait == "development" else "not_stated"
            record = self._record(
                trait_type={"value": trait, "status": "filled"},
                chamber_volume={"status": status}, title={"status": "not_stated"})
            self.assertEqual(applicability_of(record), {"chamber_volume": shown})
        undecided = self._record(trait_type={"status": "not_stated"},
                                 chamber_volume={"status": "not_stated"})
        self.assertEqual(applicability_of(undecided)["chamber_volume"],
                         f"? undecided: trait_type is not stated; {rule}")
        stated = self._record(trait_type={"value": "development", "status": "filled"},
                              chamber_volume={"value": 1.9, "status": "filled"})
        self.assertTrue(applicability_of(stated)["chamber_volume"].startswith(
            "⊘ does not apply, yet a source states it: trait_type is development"))

    def test_no_record_or_no_rules_shows_nothing(self):
        from demo.components.routing_tables import applicability_of

        self.assertEqual(applicability_of(None), {})
        self.assertEqual(applicability_of({"schema": "no_such_schema", "values": {}}), {})

    def test_the_column_is_on_a_field_s_first_row(self):
        rows = rows_of("chamber_volume", _routing("chamber_volume"), judged=True,
                       applies={"chamber_volume": "⊘ not applicable: …"})
        self.assertEqual(list(rows[0])[-1], "Applies")
        self.assertEqual(rows[0]["Applies"], "⊘ not applicable: …")
        self.assertNotIn("Applies", rows_of("title", _routing("title"), judged=True))


def _routing_page(applies):
    from demo.components.routing_tables import render_routing_tables
    from metasource.router.route import FieldPlan, FieldRouting

    plan = FieldPlan("S", {name: FieldRouting(field_path=name, query=name, status="unanswered")
                           for name in ("trait_type", "chamber_volume")}, judged=True)
    render_routing_tables(plan, key="routing", applies=applies)


class AppliesPageTest(unittest.TestCase):
    def test_the_table_shows_the_column_only_with_rules(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_routing_page, args=({"chamber_volume": "✓ applies: x"},),
                                   default_timeout=60).run()
        self.assertFalse(at.exception)
        table = at.dataframe[0].value
        self.assertEqual(list(table["Applies"]), ["", "✓ applies: x"])
        at = AppTest.from_function(_routing_page, args=(None,), default_timeout=60).run()
        self.assertNotIn("Applies", list(at.dataframe[0].value.columns))


def _described_page():
    from demo.components.routing_tables import render_routing_tables
    from metasource.router.route import DescribedRecord, FieldPlan, FieldRouting, StatedValue

    quote = "Animals were acclimated at 23 °C."
    told = DescribedRecord("doc::readme", {
        "condition_label": StatedValue("acclimation", (quote,), ("readme#0-33",), "high"),
        "temperature": StatedValue(23, (quote,), ("readme#0-33",), "high"),
    })
    plan = FieldPlan("S", {"temperature": FieldRouting(field_path="temperature", query="t",
                                                        status="unanswered")},
                     judged=True, described={"method/condition": [told]})
    render_routing_tables(plan, key="routing")


class DescribedPageTest(unittest.TestCase):
    def test_the_records_the_documents_describe_are_a_table_of_their_own(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_described_page, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        table = at.dataframe[1].value
        self.assertEqual(list(table.columns),
                         ["Described", "condition_label", "temperature", "Quote"])
        self.assertEqual(list(table.iloc[0]),
                         ["#1", "acclimation", "23", "Animals were acclimated at 23 °C."])
        self.assertTrue(any("method › condition" in m.value and "1 record the documents" in m.value
                            for m in at.markdown))

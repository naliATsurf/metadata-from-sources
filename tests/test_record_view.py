"""Tests for the record view (demo/components/record_view.py).

A record is read for two things at once: the values it filled, and what it could not.
These check that the rows carry both, and that the view renders headlessly.
"""

import unittest

from streamlit.testing.v1 import AppTest

from demo.components.record_view import VALUE_COLUMNS, _row
from metasource.extract.record import FieldValue, Gap, MetadataRecord
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside


def _value(path="f", **values) -> FieldValue:
    return FieldValue(field=path, **values)


def _shown(value) -> dict:
    return _row(value.field, value, list(VALUE_COLUMNS))


class SettledByTest(unittest.TestCase):
    """Who settled a value is kept with it."""

    def test_who_settled_a_value_survives_the_record_file(self):
        value = _value(value="x", status="filled", settled_by="arbiter")
        self.assertEqual(FieldValue.from_dict(value.to_dict()).settled_by, "arbiter")


class RowTest(unittest.TestCase):
    def test_a_filled_value_shows_what_backs_it_and_where_it_came_from(self):
        row = _shown(_value(
            "record_count", value=200, status="filled", support="computed",
            match="high", assurance="high", citation="get_item_count(observations)",
        ))
        self.assertEqual(row["value"], "200")
        self.assertIn("filled", row["status"])
        self.assertEqual(row["support"], "computed")
        self.assertEqual(row["citation"], "get_item_count(observations)")

    def test_an_empty_value_says_so_rather_than_showing_nothing(self):
        row = _shown(_value("licence", status="not_stated", reason="nothing states it"))
        self.assertEqual(row["value"], "—")
        self.assertEqual(row["citation"], "")
        self.assertEqual(row["reason"], "nothing states it")

    def test_an_unsettled_value_carries_its_reason(self):
        row = _shown(_value(
            "site", status="conflict", match="high",
            reason="2 sources give different values, all at high assurance",
        ))
        self.assertIn("conflict", row["status"])
        self.assertIn("different values", row["reason"])

    def test_assurance_is_read_beside_the_status(self):
        row = _shown(_value("site", value="Clew Bay", status="filled", assurance="high"))
        columns = [name for name in row if not name.startswith("_")]
        self.assertEqual(columns[:5], ["field", "required", "status", "assurance", "value"])

    def test_a_hidden_assurance_leaves_the_value_beside_the_status(self):
        row = _row("site", _value("site", status="filled"), ["citation"])
        self.assertEqual([name for name in row if not name.startswith("_")],
                         ["field", "required", "status", "value", "citation"])

    def test_a_required_field_says_so_and_an_optional_one_is_left_blank(self):
        self.assertEqual(_shown(_value("title", required=True))["required"], "yes")
        self.assertEqual(_shown(_value("depth"))["required"], "")

    def test_a_long_value_is_cut_to_one_line(self):
        row = _shown(_value("abstract", value="word " * 200, status="filled"))
        self.assertLessEqual(len(row["value"]), 300)
        self.assertTrue(row["value"].endswith("…"))

    def test_a_row_is_searchable_by_value_and_citation(self):
        row = _shown(_value("site", value="Clew Bay", status="filled", citation="obs::site"))
        self.assertIn("clew bay", row["_search"])
        self.assertIn("obs::site", row["_search"])


class RenderTest(unittest.TestCase):
    """The view renders headlessly, its gaps read in the values table."""

    def _record(self) -> MetadataRecord:
        return MetadataRecord(
            standard="extraction_test",
            values={
                "record_count": _value(
                    "record_count", value=200, status="filled", support="computed",
                    match="high", assurance="high", citation="get_item_count(obs)",
                    evidence=["ev_000001"],
                ),
                "site": _value(
                    "site", required=True, status="varies", match="high",
                    reason="obs::site holds 3 values; the field takes one",
                    considered=[{"value": "A", "citation": "obs::site", "support": "computed",
                                 "assurance": "high", "evidence": ["ev_000002"]}],
                ),
            },
            evidence=[{"id": "ev_000001", "tool": "get_item_count", "resource": "obs",
                       "args": {}, "result": 200, "citation": "get_item_count(obs)",
                       "used_by": []}],
            gaps=[Gap("site", "varies: obs::site holds 3 values; the field takes one")],
        )

    def _render(self):
        def page(record):
            from demo.components.record_view import render_record_view
            render_record_view(record, key="t")

        at = AppTest.from_function(page, args=(self._record(),), default_timeout=30).run()
        self.assertFalse(at.exception)
        return at

    def test_the_table_reads_one_row_per_field(self):
        table = self._render().dataframe[0].value
        self.assertEqual(list(table["field"]), ["record_count", "site"])
        self.assertIn("status", table)

    def test_the_gaps_are_read_in_the_values_table_not_listed_again(self):
        at = self._render()
        self.assertEqual(len(at.dataframe), 1)
        table = at.dataframe[0].value
        self.assertEqual(list(table["required"]), ["", "yes"])

    def test_the_headline_counts_what_was_filled(self):
        at = self._render()
        self.assertEqual(at.metric[0].value, "1/2")

    def test_a_run_with_no_record_says_so_instead_of_breaking(self):
        def page():
            from demo.components.record_view import render_record_view
            render_record_view(None, key="t")

        at = AppTest.from_function(page, default_timeout=30).run()
        self.assertFalse(at.exception)
        self.assertTrue(at.info)


if __name__ == "__main__":
    unittest.main()

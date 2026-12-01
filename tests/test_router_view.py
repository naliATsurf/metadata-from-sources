"""Tests for the router page's routing table (demo/components/router_view.py).

With the judges on a candidate is an answer, not a ranked proposal, so the table states
the answer and what to distrust about it. These check the rows that table is built from,
and that both shapes render.
"""

import unittest

from streamlit.testing.v1 import AppTest

from demo.components.router_view import (
    ANSWER_COLUMNS,
    _answer_rows,
)
from metasource.context.base_context import EvidenceRef
from metasource.router.route import FieldPlan, FieldRouting, StatedValue
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside


def _ref(resource, locator, kind, snippet=""):
    return EvidenceRef(resource=resource, locator=locator, kind=kind, snippet=snippet, score=0.0)


def _routing(path="f", **values) -> FieldRouting:
    return FieldRouting(field_path=path, query=f"the {path}", **values)


def _row(routing) -> dict:
    return _answer_rows(routing.field_path, routing, list(ANSWER_COLUMNS))[0]


def _rows(routing) -> list:
    return _answer_rows(routing.field_path, routing, list(ANSWER_COLUMNS))


class AnswerRowTest(unittest.TestCase):
    """One row per candidate — per quote for a document field — under one field_path."""

    def test_a_column_matched_in_two_tables_is_two_rows(self):
        rows = _rows(_routing(
            "pH", match="high",
            candidates=[_ref("growth", "pH", "computed_column", "pH: acclimation pH"),
                        _ref("swim", "pH", "computed_column", "pH: acclimation pH")],
            column_note="the only pH treatment column",
            varies=["growth::pH — pH holds 2 different values"],
        ))
        self.assertEqual([r["candidates"] for r in rows], ["growth:pH", "swim:pH"])
        self.assertEqual([r["#"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["column_note"], "the only pH treatment column")
        self.assertIn("pH holds 2", rows[0]["varies"])
        # Each row has its reason: the one the column was chosen on, and its own finding.
        self.assertEqual([r["reason"] for r in rows], [
            "the only pH treatment column · varies: pH holds 2 different values",
            "the only pH treatment column"])
        self.assertEqual(rows[0]["value"], "")         # a column's value is read at extraction

    def test_each_tool_run_is_a_row_with_its_own_arguments(self):
        rows = _rows(_routing(
            "period", match="high",
            candidates=[_ref("growth", "get_temporal_extent", "tool", "date range"),
                        _ref("swim", "get_temporal_extent", "tool", "date range")],
            tool_choice="tool::get_temporal_extent", tool_note="the sampling period",
            tool_arguments=[{"resource": "growth", "time_column": "date"},
                            {"resource": "swim", "time_column": "day"}],
            tool_argument_notes={"time_column": "the sampling date"},
        ))
        self.assertEqual([r["tool_arguments"] for r in rows],
                         ["growth (time_column=date)", "swim (time_column=day)"])
        self.assertEqual(rows[0]["tool_choice"], "tool::get_temporal_extent")
        self.assertEqual({r["reason"] for r in rows},
                         {"the sampling period · time_column: the sampling date"})

    def test_each_quote_is_a_row_with_its_candidate_citation_and_value(self):
        rows = _rows(_routing(
            "title", match="low",
            candidates=[_ref("readme", (0, 17), "quoted_span"),
                        _ref("readme", (40, 52), "quoted_span")],
            passage_values=[StatedValue(
                "Foo", ("The title is Foo.", "Cite as Foo."), ("readme#0-17", "readme#40-52"),
                because="the readme states it",
            )],
        ))
        self.assertEqual(
            [(r["candidates"], r["quotes"], r["citations"], r["value"]) for r in rows],
            [("readme:(0, 17)", "The title is Foo.", "✓ readme#0-17", "Foo"),
             ("readme:(40, 52)", "Cite as Foo.", "✓ readme#40-52", "Foo")],
        )
        self.assertEqual([r["reason"] for r in rows], ["the readme states it"] * 2)

    def test_a_quote_not_located_is_shown_against_its_whole_passage(self):
        """The passage is kept as the candidate: the one place that says where it came from."""
        [row] = _rows(_routing(
            "title",
            candidates=[_ref("readme", (0, 90), "quoted_span")],
            passage_values=[StatedValue("Foo", ("The title is Bar.",), (None,))],
        ))
        self.assertEqual((row["candidates"], row["citations"]),
                         ("readme:(0, 90)", "✗ quote not found"))

    def test_each_citation_is_marked_located_or_not(self):
        """One passage, two quotes, one found word for word: each row says which."""
        rows = _rows(_routing(
            "title",
            candidates=[_ref("readme", (0, 17), "quoted_span")],
            passage_values=[StatedValue(
                "Foo", ("The title is Foo.", "It is called Foo."), ("readme#0-17", None),
            )],
        ))
        self.assertEqual([r["citations"] for r in rows], ["✓ readme#0-17", "✗ quote not found"])
        # The router narrowed that passage to the sentence it found: no candidate is left
        # for the one it could not.
        self.assertEqual([r["candidates"] for r in rows], ["readme:(0, 17)", ""])

    def test_two_passages_take_their_own_candidates(self):
        """A paraphrased passage keeps its whole span; a located one, its sentence."""
        rows = _rows(_routing(
            "title", candidates=[_ref("readme", (0, 17), "quoted_span"),
                        _ref("article", (0, 120), "quoted_span")],
            passage_values=[
                StatedValue("Foo", ("The title is Foo.",), ("readme#0-17",)),
                StatedValue("Foo", ("It is about Foo.",), (None,)),
            ],
        ))
        self.assertEqual([r["candidates"] for r in rows], ["readme:(0, 17)", "article:(0, 120)"])

    def test_a_column_and_the_sentence_stating_the_field_are_both_rows(self):
        """The data's answer leads; what the documents state follows it, as its check."""
        rows = _rows(_routing(
            "oxygen", match="high",
            candidates=[_ref("eq", "p50", "computed_column", "p50: oxygen at half saturation"),
                        _ref("readme", (40, 80), "quoted_span")],
            passage_values=[StatedValue(100.0, ("Water was air-saturated.",), ("readme#40-80",))],
        ))
        self.assertEqual(
            [(r["candidates"], r["quotes"], r["value"]) for r in rows],
            [("eq:p50", "", ""), ("readme:(40, 80)", "Water was air-saturated.", "100")],
        )

    def test_an_unanswered_field_is_one_row_with_why(self):
        [row] = _rows(_routing(
            "family_name", status="unanswered",
            column_note="no column holds a family name",
            unanswered_note="none of the 2 passages read states it",
        ))
        self.assertEqual((row["candidates"], row["value"], row["quotes"], row["#"]),
                         ("", "", "", None))
        self.assertEqual(row["reason"], "no column holds a family name; "
                                        "none of the 2 passages read states it")


class RenderTest(unittest.TestCase):
    """Both shapes render headlessly, with the columns each is for."""

    def _plan(self, judged):
        routings = {
            "pH": _routing("pH", match="high",
                           candidates=[_ref("growth", "pH", "computed_column", "pH: acclimation pH")],
                           column_note="the pH treatment column" if judged else None),
            "family_name": _routing("family_name", status="unanswered",
                                    column_note="nothing answers it" if judged else None),
        }
        return FieldPlan(schema_name="Meta", routings=routings, judged=judged)

    def _render(self, judged):
        def page(plan):
            from demo.components.router_view import _render_routings
            _render_routings(plan, key="t")

        at = AppTest.from_function(page, args=(self._plan(judged),), default_timeout=30).run()
        self.assertFalse(at.exception)
        return at

    def test_a_judged_plan_reads_one_row_per_field(self):
        at = self._render(judged=True)
        table = at.dataframe[0].value
        self.assertEqual(list(table["field_path"]), ["pH", "family_name"])
        self.assertIn("reason", table)
        self.assertIn("value", table)
        self.assertNotIn("score", table)            # BM25 scored nothing
        self.assertNotIn("tool_note", table)        # shown on request
        self.assertEqual(at.segmented_control, [])  # no view to choose

    def test_a_fields_own_columns_are_on_its_first_row_only(self):
        """One block per field, the way merged cells would show it."""
        plan = self._plan(judged=True)
        plan.routings["pH"].candidates.append(
            _ref("swim", "pH", "computed_column", "pH: acclimation pH")
        )

        def page(plan):
            from demo.components.router_view import _render_routings
            _render_routings(plan, key="t")

        at = AppTest.from_function(page, args=(plan,), default_timeout=30).run()
        table = at.dataframe[0].value
        self.assertEqual(list(table["field_path"]), ["pH", "", "family_name"])
        self.assertEqual(list(table["candidates"]), ["growth:pH", "swim:pH", ""])
        # The reason is each row's own; the matcher's note, the field's.
        self.assertEqual(list(table["reason"])[:2], ["the pH treatment column"] * 2)

    def test_the_working_waits_for_a_selected_field(self):
        at = self._render(judged=True)
        # A field's working is drawn under its name, once it is selected.
        self.assertFalse(any(m.value == "**pH**" for m in at.markdown))

    def test_an_unjudged_plan_keeps_the_ranked_candidates(self):
        at = self._render(judged=False)
        table = at.dataframe[0].value
        self.assertIn("score", table)
        self.assertEqual(at.segmented_control[0].value, "Candidates")


if __name__ == "__main__":
    unittest.main()

"""Tests for showing a JSON document as tables (demo/components/json_tables.py)."""

import unittest

from streamlit.testing.v1 import AppTest

from demo.components.json_tables import _cell
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside

DOCUMENT = {
    "name": "survey",
    "tags": ["lake", "2024"],
    "evidence": [{"id": "ev_1"}],
    "rows": {
        "depth": {"field": "depth", "unit": "m", "evidence": ["ev_1"],
                  "tried": [{"value": 3}, {"value": 4}]},
    },
    "unnamed": {"a": {"size": 1}},
    "summary": {"total": 2, "by_kind": {"x": 1, "y": 1}, "missing": ["z"]},
}


def _shown(selected: bool = False) -> AppTest:
    """``DOCUMENT`` rendered, with each table's first row selected when ``selected``."""
    def app(document, select):
        from types import SimpleNamespace
        from unittest import mock

        import streamlit as st

        from demo.components.json_tables import render_json_tables

        real = st.dataframe

        def first_row(*args, **kwargs):
            real(*args, **kwargs)
            return SimpleNamespace(selection={"rows": [0] if select else []})

        with mock.patch.object(st, "dataframe", side_effect=first_row):
            render_json_tables(document, key="doc", leave_out=("evidence",))

    return AppTest.from_function(app, args=(DOCUMENT, selected)).run()


def _headings(at: AppTest) -> list[str]:
    return [m.value.lstrip("# ") for m in at.markdown if m.value.startswith("#")]


class JsonTablesTest(unittest.TestCase):
    def test_every_key_is_shown_under_its_own_name(self):
        at = _shown()
        self.assertFalse(at.exception)
        self.assertEqual(list(at.table[0].value["key"]), ["**name**", "**tags**"])
        self.assertEqual(_headings(at), ["rows", "unnamed", "summary"])
        self.assertEqual(list(at.dataframe[0].value.columns), ["field", "unit", "tried"])
        self.assertEqual(at.dataframe[0].value["tried"][0], "2 entries")

    def test_a_left_out_key_is_left_out_at_every_depth(self):
        at = _shown(selected=True)
        shown = " ".join(
            [*_headings(at), *(" ".join(t.value["key"]) for t in at.table),
             *(" ".join(d.value.columns) for d in at.dataframe)]
        )
        self.assertNotIn("evidence", shown)

    def test_an_entry_that_does_not_carry_its_name_is_given_it(self):
        at = _shown()
        self.assertEqual(list(at.dataframe[1].value.columns), ["key", "size"])
        self.assertEqual(at.dataframe[1].value["key"][0], "a")

    def test_a_selected_row_shows_its_own_tables(self):
        at = _shown(selected=True)
        self.assertIn("rows › depth › tried", [h.replace("\\", "") for h in _headings(at)])

    def test_a_cell_says_a_plain_value_on_one_line(self):
        self.assertEqual(_cell(None), "—")
        self.assertEqual(_cell(True), "true")
        self.assertEqual(_cell({"x": 1, "y": None}), "x: 1, y: —")
        self.assertEqual(_cell("two\n  lines"), "two lines")
        self.assertEqual(_cell([[1, 2]]), "[[1, 2]]")


if __name__ == "__main__":
    unittest.main()

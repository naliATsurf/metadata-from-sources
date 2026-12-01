"""Tests for the Record tab (demo/components/record_tables.py): a row per source of a
value, the value chosen marked and those not taken greyed, the field's own cells on its
first row, and each source read from the evidence ledger as the place it was read."""

import unittest

from demo.components.record_tables import _greyed, ledger_of, offered_values, rows_of
from metasource.old_saved_files import upgrade_field_value
from demo.components.sources import COLUMN, QUOTE
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside

LEDGER = ledger_of({"evidence": [
    {"id": "ev_1", "tool": "get_unique_values", "resource": "growth",
     "args": {"field": "temp", "limit": 51}, "result": [20]},
    {"id": "ev_2", "tool": "get_unique_values", "resource": "swim",
     "args": {"field": "temp", "limit": 51}, "result": [20]},
    {"id": "ev_3", "tool": "read_span", "resource": "readme",
     "args": {"start": 10, "end": 40}, "result": "reared at 25 degrees"},
    {"id": "ev_4", "tool": "look_up", "resource": "catalogue_of_life",
     "args": {"query": "Gammarus duebeni", "edition": "316595"},
     "result": {"edition": {"label": "COL26.10"}, "query": "Gammarus duebeni",
                "records": [{"id": "6JWXK", "name": "Gammarus duebeni",
                             "parts": {"genus": "Gammarus"}}]}},
]})


def _option(value, *evidence, assurance="high", citation=""):
    return {"value": value, "evidence": list(evidence), "assurance": assurance,
            "match": assurance, "support": "computed", "citation": citation}


class RowsTest(unittest.TestCase):
    def test_each_source_of_a_value_is_a_row_the_record_s_value_first(self):
        entry = {
            "value": 20, "status": "filled", "required": True, "reason": "chosen by assurance",
            "considered": [_option(25, "ev_3", assurance="medium"),
                           _option(20, "ev_1", "ev_2")],
        }
        rows = rows_of("temperature", upgrade_field_value(entry), LEDGER)
        self.assertEqual([(r["Chosen"], r["Value"], r["Source"]) for r in rows], [
            ("★ chosen", "20", "▦ column · growth#temp"),
            ("★ chosen", "20", "▦ column · swim#temp"),
            ("☆ not taken", "25", "¶ document · readme#10-40"),
        ])
        self.assertNotIn("Source type", rows[0])
        self.assertEqual([r["Confidence"] for r in rows], ["🟢 high", "🟢 high", "🟡 medium"])
        # The field's own cells on its first row only: one field, one block.
        self.assertEqual([(r["Field"], r["Status"], r["Reason"]) for r in rows], [
            ("temperature", "✓ filled", "chosen by assurance"), ("", "", ""), ("", "", ""),
        ])
        self.assertEqual(rows[0]["Required"], "● required")

    def test_a_quote_shows_its_sentence_and_one_not_exact_the_model_s_words(self):
        entry = {"value": 25, "status": "filled", "considered": [_option(25, "ev_3")]}
        [row] = rows_of("temperature", entry, LEDGER)
        self.assertEqual(row["Quote"], "reared at 25 degrees")
        entry["considered"][0]["inexact_quotes"] = {"ev_3": "reared at 25 °C"}
        [row] = rows_of("temperature", entry, LEDGER)
        self.assertEqual((row["Source"], row["Quote"]), ("¶ document · readme#10-40", "reared at 25 °C"))
        [option] = offered_values(entry, LEDGER)
        self.assertFalse(option.source.exact)
        # A column's values quote nothing.
        entry = {"value": 20, "status": "filled", "considered": [_option(20, "ev_1")]}
        self.assertEqual(rows_of("temperature", entry, LEDGER)[0]["Quote"], "")

    def test_a_field_a_source_says_does_not_apply_shows_that_source(self):
        entry = {"status": "not_applicable", "evidence": ["ev_3"], "citation": "¶ document · readme#10-40",
                 "reason": "not applicable, as a source says"}
        [row] = rows_of("acclimation_temperature", entry, LEDGER)
        self.assertEqual((row["Status"], row["Value"], row["Source"], row["Quote"]),
                         ("⊘ not applicable", "", "¶ document · readme#10-40", "reared at 25 degrees"))
        self.assertEqual(rows_of("t", {"status": "not_applicable"}, LEDGER)[0]["Source"], "")

    def test_each_source_is_its_place_as_the_ledger_read_it(self):
        entry = {"value": 25, "status": "filled", "considered": [_option(25, "ev_3")]}
        [option] = offered_values(entry, LEDGER)
        self.assertEqual((option.source.kind, option.source.span, option.source.quote),
                         (QUOTE, (10, 40), "reared at 25 degrees"))
        entry = {"value": 20, "status": "filled", "considered": [_option(20, "ev_1")]}
        [option] = offered_values(entry, LEDGER)
        self.assertEqual((option.source.kind, option.source.name), (COLUMN, "temp"))

    def test_a_looked_up_value_s_source_is_the_registry_and_what_it_was_asked(self):
        option = {**_option("Gammarus", "ev_4"), "support": "looked_up"}
        [row] = rows_of("genus", {"value": "Gammarus", "status": "filled",
                                  "considered": [option]}, LEDGER)
        self.assertEqual(row["Source"],
                         "◎ registry · Catalogue of Life COL26.10: Gammarus duebeni")

    def test_a_value_not_taken_is_greyed(self):
        entry = {"value": 20, "status": "filled",
                 "considered": [_option(20, "ev_1"), _option(25, "ev_3")]}
        table = _greyed(rows_of("t", upgrade_field_value(entry), LEDGER))
        table._compute()                     # the styles each cell is drawn with
        greyed = {row for (row, _), styles in table.ctx.items()
                  if ("color", "#8a8f98") in styles}
        self.assertEqual(greyed, {1})        # the value not taken, its whole row

    def test_a_field_that_varies_holds_each_of_its_values(self):
        entry = {"value": [20, 25], "status": "varies",
                 "considered": [_option(20, "ev_1"), _option(25, "ev_3")]}
        self.assertEqual([r["Chosen"] for r in rows_of("t", upgrade_field_value(entry), LEDGER)],
                         ["★ chosen", "★ chosen"])

    def test_a_field_holding_no_single_value_chose_none(self):
        """Its sources in conflict: no value is chosen, so none is marked not taken."""
        entry = {"value": None, "status": "conflict",
                 "considered": [_option(20, "ev_1"), _option(25, "ev_3")]}
        self.assertEqual([r["Chosen"] for r in rows_of("t", entry, LEDGER)], ["", ""])

    def test_a_value_whose_read_is_not_in_the_ledger_shows_its_citation(self):
        entry = {"value": 4, "status": "filled",
                 "considered": [_option(4, "ev_9", citation="get_item_count(obs)")]}
        [row] = rows_of("n", entry, LEDGER)
        self.assertEqual(row["Source"], "get_item_count(obs)")

    def test_a_field_no_source_gave_a_value_for_is_one_row(self):
        entry = {"value": None, "status": "not_stated", "required": False,
                 "reason": "nothing in the bundle answers this field", "considered": []}
        [row] = rows_of("doi", entry, LEDGER)
        self.assertEqual((row["Status"], row["Value"], row["Source"], row["Confidence"]),
                         ("∅ not stated", "", "", "—"))
        self.assertEqual(row["Required"], "○ optional")


class RoleTest(unittest.TestCase):
    """The record cites one source for its value; others giving it are the same."""

    def entry(self, *roles, status="filled", verdict=""):
        values = {"chosen": 20, "same": 20, "not_taken": 25}
        evidence = {"chosen": "ev_1", "same": "ev_2", "not_taken": "ev_3"}
        cited = {"chosen": "growth::temp", "same": "swim::temp", "not_taken": "readme#10-40"}
        return {"value": 20, "status": status, "citation": "growth::temp", "verdict": verdict,
                "considered": [{**_option(values[r], evidence[r], citation=cited[r]), "role": r}
                               for r in roles]}

    def test_the_cited_source_is_chosen_those_agreeing_the_same(self):
        rows = rows_of("temperature", self.entry("same", "not_taken", "chosen"), LEDGER)
        self.assertEqual([(r["Chosen"], r["Source"]) for r in rows], [
            ("★ chosen", "▦ column · growth#temp"), ("= same", "▦ column · swim#temp"),
            ("☆ not taken", "¶ document · readme#10-40"),
        ])

    def test_a_record_saved_before_roles_chooses_only_the_source_it_cites(self):
        entry = {"value": 20, "status": "filled", "citation": "swim::temp",
                 "considered": [_option(20, "ev_1", citation="growth::temp"),
                                _option(20, "ev_2", citation="swim::temp")]}
        self.assertEqual([(r["Chosen"], r["Source"]) for r in rows_of("t", upgrade_field_value(entry), LEDGER)],
                         [("★ chosen", "▦ column · swim#temp"), ("= same", "▦ column · growth#temp")])

    def test_a_field_in_conflict_marks_none(self):
        rows = rows_of("t", self.entry("not_taken", "not_taken", status="conflict"), LEDGER)
        self.assertEqual([r["Chosen"] for r in rows], ["", ""])

    def test_fields_several_sources_spoke_to_are_collapsed_with_the_arbiter_s_verdict(self):
        from streamlit.testing.v1 import AppTest

        def page(record):
            from demo.components.record_tables import render_record_tables
            render_record_tables(record, key="r")

        record = {"schema": "s", "evidence": list(LEDGER.values()), "values": {
            "temperature": self.entry("chosen", "same", "not_taken", verdict="choose"),
            "depth": {"value": 3, "status": "filled", "considered": [
                {**_option(3, "ev_1"), "role": "chosen"}]},
        }}
        at = AppTest.from_function(page, args=(record,), default_timeout=30).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [section] = [e for e in at.expander if e.label.startswith("Corroboration")]
        self.assertEqual(section.label, "Corroboration, conflicts and alternatives · 1 fields")
        texts = [m.value for m in section.markdown]
        self.assertIn("**temperature** · ✓ filled · arbiter: choose", texts)
        self.assertTrue(any(t.startswith("✓ **20**") for t in texts))
        self.assertTrue(any(t.startswith("= 20") for t in texts))
        self.assertTrue(any(t.startswith("≠ 25") for t in texts))


class CoverageTest(unittest.TestCase):
    """How many fields the record answers, how, and what it could not say."""

    def test_answered_fields_are_counted_by_status_confidence_and_source_type(self):
        from demo.components.record_tables import coverage_lines

        record = {"values": {
            "temperature": {"value": 20, "status": "filled", "assurance": "high",
                            "considered": [{**_option(20, "ev_1"), "role": "chosen"}]},
            "site": {"value": ["a", "b"], "status": "varies", "assurance": "medium",
                     "considered": [{**_option("a", "ev_3"), "role": "chosen"}]},
            "doi": {"value": None, "status": "not_stated", "required": True,
                    "reason": "nothing states it"},
        }, "gaps": [{"field": "doi", "why": "required by the schema, and nothing states it"}]}
        self.assertEqual(coverage_lines(record, LEDGER), [
            "**Fields answered** · 2 of 3",
            "**Fields by status** · ✓ filled 1 · ≈ varies 1 · ∅ not stated 1",
            "**Fields answered by confidence** · 🟢 high 1 · 🟡 medium 1",
            "**Fields answered from each type of source** · ▦ column 1 · ¶ document 1",
            "**Gaps** · 1",
            "`doi` · required by the schema, and nothing states it",
        ])

    def test_fields_answered_are_counted_by_property_its_own_properties_within_it(self):
        from demo.components.record_tables import coverage_lines

        def field(status, group):
            return {"value": 1 if status == "filled" else None, "status": status, "group": group}

        record = {"values": {
            "doi": field("filled", "identifier"),
            "temperature": field("filled", "condition/test"),
            "humidity": field("not_stated", "condition/test"),
            "photoperiod": field("filled", "condition"),
            "notes": field("not_stated", None),
        }, "gaps": []}
        lines = coverage_lines(record, LEDGER)
        start = lines.index("**Fields answered by property**")
        self.assertEqual(lines[start + 1:start + 5], [
            "identifier · 1 of 1",
            "condition · 2 of 3",
            "\u2003› test · 1 of 2",
            "no property · 0 of 1",
        ])

    def test_a_record_whose_fields_are_not_grouped_counts_no_property(self):
        from demo.components.record_tables import coverage_lines

        record = {"values": {"t": {"value": 1, "status": "filled"}}, "gaps": []}
        self.assertNotIn("**Fields answered by property**", coverage_lines(record, LEDGER))

    def test_a_record_saved_without_its_gaps_gives_its_required_fields_unanswered(self):
        from demo.components.record_tables import coverage_lines

        record = {"values": {"doi": {"value": None, "status": "not_stated", "required": True,
                                     "reason": "nothing states it"}}}
        self.assertEqual(coverage_lines(record, LEDGER)[-2:], [
            "**Gaps** · 1", "`doi` · required by the schema, and nothing states it"])


if __name__ == "__main__":
    unittest.main()


class IdentifierTest(unittest.TestCase):
    """The entry a value is linked to: its id in the table, in full below it."""

    ENTRY = {"registry": "Catalogue of Life", "id": "6JWXK", "curie": "col:6JWXK",
             "uri": "https://www.catalogueoflife.org/data/taxon/6JWXK",
             "name": "Gammarus duebeni", "authorship": "Lilljeborg, 1852",
             "status": "accepted", "release": "COL26.10", "release_doi": "10.48580/dgzh4",
             "frozen": "https://www.checklistbank.org/dataset/316595/taxon/6JWXK",
             "looked_up": "2026-10-28"}

    def test_an_entry_is_its_link_in_a_cell_and_in_full_on_its_line(self):
        from demo.components.record_tables import identifier_line, identifier_links

        self.assertEqual(identifier_links([self.ENTRY]), [self.ENTRY["uri"]])
        line = identifier_line(self.ENTRY)
        for part in ("(https://www.catalogueoflife.org/data/taxon/6JWXK)",
                     "Gammarus duebeni Lilljeborg, 1852 (accepted)",
                     "(https://doi.org/10.48580/dgzh4)",
                     "(https://www.checklistbank.org/dataset/316595/taxon/6JWXK)",
                     "looked up 2026-10-28"):
            self.assertIn(part, line)

    def test_each_entry_is_a_link_a_row_each(self):
        other = {**self.ENTRY, "id": "7P34G", "uri": "https://www.catalogueoflife.org/data/taxon/7P34G"}
        entry = {"value": 20, "status": "filled", "considered": [_option(20, "ev_1")],
                 "lookup": "linked", "identifier": [self.ENTRY, other]}
        rows = rows_of("taxa", entry, LEDGER)
        self.assertEqual([r["Identifier"] for r in rows], [self.ENTRY["uri"], other["uri"]])
        # The second row holds the link alone.
        self.assertEqual((rows[1]["Field"], rows[1]["Value"], rows[1]["Source"]), ("", "", ""))
        entry["identifier"] = []
        self.assertEqual([r["Identifier"] for r in rows_of("taxa", entry, LEDGER)], [None])

    def test_a_record_saved_with_bare_links_shows_its_link(self):
        from demo.components.record_tables import identifier_line, identifier_links

        link = "https://www.geonames.org/3895114"
        self.assertEqual(identifier_links([link]), [link])
        self.assertEqual(identifier_line(link), f"[{link.replace(':', chr(92) + ':')}]({link})")

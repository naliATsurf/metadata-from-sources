"""Tests for reading files saved by older versions (see metasource/old_saved_files.py).

Each old shape is read as the current version writes it, and data already in the
current shape comes back unchanged.
"""

import unittest

from metasource.extract.arbiter import Candidate
from metasource.extract.record import FieldValue
from metasource.old_saved_files import (
    upgrade_column,
    upgrade_field_value,
    upgrade_linked_entry,
    upgrade_lookups,
    upgrade_looked_up_field,
    upgrade_record,
    upgrade_routing,
    upgrade_standard_field,
)


class StandardFieldTest(unittest.TestCase):
    def test_lookup_reads_as_the_key_it_stands_for(self):
        self.assertEqual(upgrade_standard_field("s.yaml", "species", {"lookup": True}),
                         {"link_to": True})
        self.assertEqual(
            upgrade_standard_field("s.yaml", "genus", {"lookup": {"from": "species",
                                                                  "take": "genus"}}),
            {"fill_from": {"field": "species", "take": "genus"}})
        self.assertEqual(upgrade_standard_field("s.yaml", "title", {"lookup": False}), {})

    def test_lookup_beside_a_current_key_is_refused(self):
        with self.assertRaisesRegex(ValueError, "'species' has link_to and lookup; give it one"):
            upgrade_standard_field("s.yaml", "species", {"link_to": True, "lookup": True})

    def test_a_field_without_it_is_unchanged(self):
        field = {"type": "str", "link_to": True}
        self.assertIs(upgrade_standard_field("s.yaml", "species", field), field)


class RoutingTest(unittest.TestCase):
    def test_the_grade_named_assurance_is_its_match(self):
        self.assertEqual(upgrade_routing({"field_path": "t", "assurance": "high"})["match"],
                         "high")

    def test_a_field_routed_to_a_registry_is_unanswered(self):
        read = upgrade_routing({"field_path": "species", "match": "high", "candidates": [
            {"resource": "", "locator": "col", "kind": "registry_lookup"}]})
        self.assertEqual((read["status"], read["match"]), ("unanswered", "none"))
        self.assertIn("route again", read["judge_note"])

    def test_ungraded_candidates_take_the_grades_the_plan_recorded(self):
        read = upgrade_routing({
            "field_path": "title", "match": "medium",
            "candidates": [
                {"resource": "obs", "locator": "title", "kind": "computed_column"},
                {"resource": "readme", "locator": [0, 17], "kind": "quoted_span"},
            ],
            "judge_values": [{"citations": ["readme#0-17"], "confidence": "high"}],
        })
        self.assertEqual([c["match"] for c in read["candidates"]], ["medium", "high"])


class ColumnTest(unittest.TestCase):
    def test_an_unconfirmed_quote_among_the_conflicts_is_its_own_note(self):
        read = upgrade_column({
            "link_method": "prose_read",
            "conflicts": ["reader evidence unconfirmed: quote not found", "units differ"],
            "alternatives": [{"evidence": "a#1-2", "conflict": "quote not found"}],
        })
        self.assertEqual(read["link_unconfirmed"], "reader evidence unconfirmed: quote not found")
        self.assertEqual(read["conflicts"], ["units differ"])
        self.assertEqual(read["alternatives"][0]["unconfirmed"], "quote not found")
        self.assertNotIn("conflict", read["alternatives"][0])

    def test_a_claim_agrees_when_it_corroborates(self):
        read = upgrade_column({"link_method": "prose_read", "corroborated_by": ["a#1-2"],
                               "alternatives": [{"evidence": "a#1-2"}, {"evidence": "b#3-4"}]})
        self.assertEqual([c["agrees"] for c in read["alternatives"]], [True, False])

    def test_a_contested_column_s_claims_are_left_as_they_are(self):
        read = upgrade_column({"link_method": "contested",
                               "alternatives": [{"evidence": "a#1-2", "contending": True}]})
        self.assertEqual(read["alternatives"], [{"evidence": "a#1-2", "contending": True}])


def _considered(value, citation):
    return {"value": value, "citation": citation, "support": "computed",
            "evidence": [f"ev_{citation}"], "match": "high", "assurance": "high"}


class FieldValueTest(unittest.TestCase):
    def test_a_varying_field_without_its_values_gets_them_back(self):
        read = upgrade_field_value({"field": "t", "status": "varies", "value": None,
                                    "considered": [_considered(20, "a"), _considered(25, "b")]})
        self.assertEqual(read["value"], [20, 25])
        self.assertEqual(read["citation"], "a; b")

    def test_values_considered_without_a_role_are_given_theirs(self):
        read = upgrade_field_value({
            "field": "t", "status": "filled", "value": 20, "citation": "b",
            "considered": [_considered(20, "a"), _considered(20, "b"), _considered(25, "c")]})
        self.assertEqual([c["role"] for c in read["considered"]],
                         ["same", "chosen", "not_taken"])

    def test_the_lookup_outcome_same_is_confirmed(self):
        self.assertEqual(upgrade_field_value({"field": "t", "lookup": "same"})["lookup"],
                         "confirmed")

    def test_the_lookup_outcome_filled_is_added_and_the_status_filled_stays(self):
        read = upgrade_field_value({"field": "t", "status": "filled", "lookup": "filled"})
        self.assertEqual((read["status"], read["lookup"]), ("filled", "added"))
        looked = upgrade_lookups({"fields": {"t": {"field": "t", "outcome": "filled"}}})
        self.assertEqual(looked["fields"]["t"]["outcome"], "added")

    def test_a_linked_entry_kept_as_its_link_is_an_entry(self):
        read = upgrade_field_value({"field": "t", "identifier": ["https://example.org/1"]})
        self.assertEqual(read["identifier"], [{"uri": "https://example.org/1"}])
        self.assertEqual(upgrade_linked_entry({"uri": "x"}), {"uri": "x"})

    def test_a_current_value_is_unchanged(self):
        chosen = Candidate(20, "a", "computed", ("ev_a",), "high")
        current = FieldValue.settled("t", status="filled", chosen=chosen, reason="",
                                     considered=(chosen,), match="high").to_dict()
        self.assertEqual(upgrade_field_value(current), current)


class RecordAndLookupsTest(unittest.TestCase):
    def test_a_record_drops_its_routing_and_upgrades_every_value(self):
        read = upgrade_record({
            "standard": "s", "routing": {"title": {}},
            "values": {"t": {"field": "t", "lookup": "same"}},
            "records": {"condition": {"records": [{"t": {"field": "t", "lookup": "same"}}],
                                      "shared": {"t": {"field": "t", "lookup": "same"}}}},
        })
        self.assertNotIn("routing", read)
        self.assertEqual(read["values"]["t"]["lookup"], "confirmed")
        group = read["records"]["condition"]
        self.assertEqual((group["records"][0]["t"]["lookup"], group["shared"]["t"]["lookup"]),
                         ("confirmed", "confirmed"))

    def test_the_lookups_upgrade_every_field(self):
        read = upgrade_lookups({"standard": "s", "fields": {"t": {
            "field": "t", "outcome": "same", "found": {"field": "t", "lookup": "same"},
            "identifier": ["https://example.org/1"]}}})
        looked = read["fields"]["t"]
        self.assertEqual((looked["outcome"], looked["found"]["lookup"]),
                         ("confirmed", "confirmed"))
        self.assertEqual(looked["identifier"], [{"uri": "https://example.org/1"}])
        self.assertEqual(upgrade_looked_up_field({"field": "t", "outcome": "linked"}),
                         {"field": "t", "outcome": "linked"})


if __name__ == "__main__":
    unittest.main()

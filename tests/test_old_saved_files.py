"""Tests for reading files saved by older versions (see metasource/old_saved_files.py).

Each old shape is read as the current version writes it, and data already in the
current shape comes back unchanged.
"""

import unittest

from metasource.extract.arbiter import Candidate
from metasource.extract.record import FieldValue
from metasource.old_saved_files import (
    upgrade_batch,
    upgrade_column,
    upgrade_field_value,
    upgrade_linked_entry,
    upgrade_lookups,
    upgrade_looked_up_field,
    upgrade_plan,
    upgrade_record,
    upgrade_routing,
    upgrade_schema_field,
    with_schema_key,
)


class SchemaFieldTest(unittest.TestCase):
    def test_lookup_reads_as_the_key_it_stands_for(self):
        self.assertEqual(upgrade_schema_field("s.yaml", "species", {"lookup": True}),
                         {"link_to": True})
        self.assertEqual(
            upgrade_schema_field("s.yaml", "genus", {"lookup": {"from": "species",
                                                                  "take": "genus"}}),
            {"fill_from": {"field": "species", "take": "genus"}})
        self.assertEqual(upgrade_schema_field("s.yaml", "title", {"lookup": False}), {})

    def test_lookup_beside_a_current_key_is_refused(self):
        with self.assertRaisesRegex(ValueError, "'species' has link_to and lookup; give it one"):
            upgrade_schema_field("s.yaml", "species", {"link_to": True, "lookup": True})

    def test_a_field_without_it_is_unchanged(self):
        field = {"type": "str", "link_to": True}
        self.assertIs(upgrade_schema_field("s.yaml", "species", field), field)


class RoutingTest(unittest.TestCase):
    def test_the_grade_named_assurance_is_its_match(self):
        self.assertEqual(upgrade_routing({"field_path": "t", "assurance": "high"})["match"],
                         "high")

    def test_a_field_routed_to_a_registry_is_unanswered(self):
        read = upgrade_routing({"field_path": "species", "match": "high", "candidates": [
            {"resource": "", "locator": "col", "kind": "registry_lookup"}]})
        self.assertEqual((read["status"], read["match"]), ("unanswered", "none"))
        self.assertIn("route again", read["unanswered_note"])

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

    def test_the_values_a_passage_reader_read_are_its_passage_values(self):
        stated = [{"value": "Foo", "citations": ["readme#0-17"], "confidence": "high"}]
        read = upgrade_routing({"field_path": "title", "judge_values": stated})
        self.assertEqual(read["passage_values"], stated)
        self.assertNotIn("judge_values", read)

    def test_one_judge_s_note_is_the_column_matcher_s_when_a_column_led(self):
        read = upgrade_routing({
            "field_path": "ph", "judge_choice": "obs::pH", "judge_note": "the pH column",
            "judge_grounded": None,
            "candidates": [{"resource": "obs", "locator": "pH", "kind": "computed_column"}],
        })
        self.assertEqual((read["column_choice"], read["column_note"]),
                         ("obs::pH", "the pH column"))
        self.assertFalse({"judge_choice", "judge_note", "judge_grounded"} & set(read))

    def test_one_judge_s_note_for_a_passage_or_a_tool_is_dropped(self):
        """It repeated a passage's reason, or the tool's note, which are kept already."""
        for kind in ("quoted_span", "tool"):
            read = upgrade_routing({
                "field_path": "title", "judge_choice": "doc::readme", "judge_note": "says so",
                "candidates": [{"resource": "readme", "locator": [0, 9], "kind": kind}],
            })
            self.assertNotIn("column_note", read)
            self.assertNotIn("judge_note", read)

    def test_an_unanswered_field_s_note_is_the_router_s(self):
        read = upgrade_routing({"field_path": "t", "status": "unanswered",
                                "judge_note": "no column or passage answers this field"})
        self.assertEqual(read["unanswered_note"], "no column or passage answers this field")


class PlanTest(unittest.TestCase):
    def test_a_plan_whose_judge_chose_a_passage_was_read_by_a_passage_reader(self):
        """Saved before the reader read values: extraction refuses it, so it says so."""
        read = upgrade_plan({"routings": {"title": {
            "field_path": "title", "judge_choice": "doc::readme",
            "candidates": [{"resource": "readme", "locator": [0, 9], "kind": "quoted_span"}],
        }}})
        self.assertTrue(read["passages_read"])

    def test_a_plan_with_no_judge_s_passage_was_not(self):
        read = upgrade_plan({"routings": {"title": {
            "field_path": "title",
            "candidates": [{"resource": "readme", "locator": [0, 9], "kind": "quoted_span"}],
        }}})
        self.assertFalse(read["passages_read"])

    def test_a_plan_that_says_is_left_alone(self):
        self.assertEqual(upgrade_plan({"passages_read": False, "routings": {}}),
                         {"passages_read": False, "routings": {}})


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
        self.assertEqual((read["schema"], "standard" in read), ("s", False))
        self.assertEqual(read["values"]["t"]["lookup"], "confirmed")
        group = read["records"]["condition"]
        self.assertEqual((group["records"][0]["t"]["lookup"], group["shared"]["t"]["lookup"]),
                         ("confirmed", "confirmed"))

    def test_the_lookups_upgrade_every_field(self):
        read = upgrade_lookups({"standard": "s", "fields": {"t": {
            "field": "t", "outcome": "same", "found": {"field": "t", "lookup": "same"},
            "identifier": ["https://example.org/1"]}}})
        self.assertEqual(read["schema"], "s")
        looked = read["fields"]["t"]
        self.assertEqual((looked["outcome"], looked["found"]["lookup"]),
                         ("confirmed", "confirmed"))
        self.assertEqual(looked["identifier"], [{"uri": "https://example.org/1"}])
        self.assertEqual(upgrade_looked_up_field({"field": "t", "outcome": "linked"}),
                         {"field": "t", "outcome": "linked"})


class SchemaKeyTest(unittest.TestCase):
    """Files saved before schemas were called that name theirs under ``standard``, and
    the shipped ones in ``data/standards``, where they no longer are."""

    def test_the_schema_is_named_under_its_new_key_and_in_its_new_folder(self):
        self.assertEqual(with_schema_key({"standard": "data/standards/s.yaml", "v": 1}),
                         {"schema": "data/schemas/s.yaml", "v": 1})
        self.assertEqual(with_schema_key({"standard": "quickstart"}), {"schema": "quickstart"})

    def test_a_file_in_the_current_shape_comes_back_unchanged(self):
        data = {"schema": "quickstart"}
        self.assertIs(with_schema_key(data), data)
        self.assertIs(with_schema_key({"v": 1}).get("schema"), None)

    def test_a_batch_names_its_schema_under_its_new_key(self):
        read = upgrade_batch({"deposits": "d", "standard": "s", "settings": "batch"})
        self.assertEqual((read["schema"], read["settings"]), ("s", "batch"))


if __name__ == "__main__":
    unittest.main()

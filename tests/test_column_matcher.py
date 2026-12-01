"""Tests for the column matcher (metasource/router/column_matcher.py).

Merging, cards, splitting, and what the referee refuses to believe. Every test drives a
stub ``invoke``; no model is contacted.
"""

import json
import unittest
from typing import List

from metasource.router.catalog import ResolvedColumn
from metasource.router.column_matcher import (
    ColumnMatcher,
    LLMColumnMatcher,
    group_card,
    merge_columns,
    split_cards,
    table_card,
)
from metasource.router.judge import Verdict
from metasource.schemas import FieldSpec


def _column(resource, name, description=None, units=None, value_range=None,
            distinct_count=None, distinct_values=None):
    return ResolvedColumn(resource=resource, name=name, dtype="float64",
                          description=description, units=units, value_range=value_range,
                          distinct_count=distinct_count, distinct_values=distinct_values)


def _field(path):
    return FieldSpec(path=path, description=f"the {path}", type="str", required=False)


def _scripted(reply):
    prompts: List[str] = []

    def invoke(prompt):
        prompts.append(prompt)
        return reply(prompt) if callable(reply) else reply

    invoke.prompts = prompts
    return invoke


CARDS = [{"ref": "t::a", "kind": "column", "meaning": "fish mass"},
         {"ref": "t::b", "kind": "column", "meaning": "tank id"}]


class MergeTest(unittest.TestCase):
    def test_same_meaning_and_units_merge_across_tables(self):
        groups = merge_columns([
            _column("growth", "pH", "Acclimation pH treatment level"),
            _column("swim", "pH", "acclimation  pH treatment level"),
            _column("swim", "ucrit", "Critical swimming speed", "cm s-1"),
        ])
        self.assertEqual([len(g.members) for g in groups], [2, 1])
        self.assertEqual(groups[0].ref, "growth::pH")

    def test_different_units_do_not_merge(self):
        groups = merge_columns([
            _column("a", "mass", "fish mass", "g"),
            _column("b", "masskg", "fish mass", "kg"),
        ])
        self.assertEqual(len(groups), 2)

    def test_undescribed_columns_never_merge(self):
        """Two columns nobody described share only their silence."""
        groups = merge_columns([_column("a", "x"), _column("b", "x")])
        self.assertEqual(len(groups), 2)

    def test_a_merged_card_names_every_table_and_the_combined_range(self):
        group = merge_columns([
            _column("growth", "pH", "pH level", value_range=(4.0, 7.0)),
            _column("swim", "pH", "pH level", value_range=(4.0, 7.2)),
        ])[0]
        card = group_card(group)
        self.assertEqual(card["table"], ["growth", "swim"])
        self.assertEqual(card["column"], "pH")
        self.assertEqual(card["value_range"], "4 to 7.2")

    def test_the_card_shows_units_and_drops_what_is_unknown(self):
        """Units and range are what a name alone cannot convey."""
        card = group_card(merge_columns([_column("g", "days", "acclimation", "days")])[0])
        self.assertEqual(card["units"], "days")
        self.assertNotIn("value_range", card)
        self.assertNotIn("distinct_values", card)
        self.assertNotIn("distinct_count", card)


class DistinctValuesCardTest(unittest.TestCase):
    """A column holding one value is that value — the card has to be able to say so."""

    def test_a_constant_column_lists_its_one_value(self):
        card = group_card(merge_columns([
            _column("g", "species", "species name", distinct_count=1,
                    distinct_values=["Salmo trutta"]),
        ])[0])
        self.assertEqual(card["distinct_values"], ["Salmo trutta"])

    def test_merged_columns_join_their_values(self):
        card = group_card(merge_columns([
            _column("a", "pH", "pH level", distinct_count=2, distinct_values=["7.6", "8"]),
            _column("b", "pH", "pH level", distinct_count=2, distinct_values=["8", "7.2"]),
        ])[0])
        self.assertEqual(card["distinct_values"], ["7.6", "8", "7.2"])

    def test_too_many_values_show_as_a_count(self):
        card = group_card(merge_columns([
            _column("a", "mass", "fish mass", distinct_count=36),
            _column("b", "mass", "fish mass", distinct_count=3, distinct_values=["1", "2", "3"]),
        ])[0])
        self.assertEqual(card["distinct_count"], 36)
        self.assertNotIn("distinct_values", card)

    def test_a_table_card_names_its_columns(self):
        card = table_card("growth", [_column("growth", "mass"), _column("growth", " tank ")])
        self.assertEqual(card, {"ref": "table::growth", "kind": "table",
                                "columns": ["mass", "tank"]})


class SplitTest(unittest.TestCase):
    def test_a_small_catalog_is_one_slice(self):
        self.assertEqual(len(split_cards(CARDS, 10_000)), 1)

    def test_a_large_catalog_splits_and_every_slice_carries_the_tables(self):
        table = {"ref": "table::t", "kind": "table", "columns": ["a", "b"]}
        slices = split_cards([table] + CARDS, max_chars=60)
        self.assertEqual(len(slices), 2)
        self.assertTrue(all(s[0] == table for s in slices))

    def test_splitting_issues_one_call_per_slice_and_keeps_the_strongest_pick(self):
        def reply(prompt):
            if "t::b" in prompt:
                return json.dumps({"one": {"choice": "t::b", "confidence": "high"}})
            return json.dumps({"one": {"choice": "t::a", "confidence": "low"}})

        invoke = _scripted(reply)
        verdicts = LLMColumnMatcher(invoke, max_chars=60).match_many(
            requests=[([_field("one")], CARDS)]
        )
        self.assertEqual(len(invoke.prompts), 2)
        self.assertEqual(verdicts["one"].choice, "t::b")

    def test_a_pick_in_one_slice_beats_an_abstention_in_another(self):
        def reply(prompt):
            if "t::a" in prompt:
                return json.dumps({"one": {"choice": "t::a", "confidence": "low"}})
            return json.dumps({"one": {"choice": None}})

        verdicts = LLMColumnMatcher(_scripted(reply), max_chars=60).match_many(
            requests=[([_field("one")], CARDS)]
        )
        self.assertEqual(verdicts["one"].choice, "t::a")


class FieldGroupingTest(unittest.TestCase):
    def _fields(self):
        return [_field(p) for p in ("one", "two", "three")]

    def test_fields_sharing_a_catalog_share_a_call(self):
        invoke = _scripted(json.dumps({}))
        LLMColumnMatcher(invoke).match_many(requests=[(self._fields(), CARDS)])
        self.assertEqual(len(invoke.prompts), 1)

    def test_batching_off_is_one_call_per_field(self):
        invoke = _scripted(json.dumps({}))
        LLMColumnMatcher(invoke, batch=False).match_many(requests=[(self._fields(), CARDS)])
        self.assertEqual(len(invoke.prompts), 3)

    def test_the_field_cap_splits_a_group(self):
        invoke = _scripted(json.dumps({}))
        LLMColumnMatcher(invoke, max_fields=2).match_many(requests=[(self._fields(), CARDS)])
        self.assertEqual(len(invoke.prompts), 2)

    def test_a_split_is_even_rather_than_filling_the_first_call(self):
        from metasource.router.judge import in_groups
        self.assertEqual([len(g) for g in in_groups(list(range(27)), 20)], [14, 13])
        self.assertEqual([len(g) for g in in_groups(list(range(20)), 20)], [20])
        self.assertEqual(in_groups([], 20), [])

    def test_concurrent_dispatch_returns_every_verdict(self):
        verdicts = LLMColumnMatcher(_scripted("{}"), batch=False, max_workers=4).match_many(
            requests=[(self._fields(), CARDS)]
        )
        self.assertEqual(set(verdicts), {"one", "two", "three"})

    def test_the_catalog_precedes_the_fields_for_prefix_caching(self):
        invoke = _scripted("{}")
        LLMColumnMatcher(invoke).match(fields=[_field("one")], cards=CARDS)
        self.assertLess(invoke.prompts[0].index("CATALOG:"), invoke.prompts[0].index("FIELDS:"))

    def test_the_default_entrypoint_loops_match(self):
        class Single(ColumnMatcher):
            def __init__(self):
                self.seen = []

            def match(self, *, fields, cards):
                self.seen.append([f.path for f in fields])
                return {f.path: Verdict(choice=None) for f in fields}

        matcher = Single()
        matcher.match_many(requests=[([_field("one")], CARDS), ([_field("two")], CARDS)])
        self.assertEqual(matcher.seen, [["one"], ["two"]])


class RefereeTest(unittest.TestCase):
    """What the code refuses to believe, regardless of how confident the model is."""

    def _verdict(self, reply):
        return LLMColumnMatcher(_scripted(reply)).match(fields=[_field("f")], cards=CARDS)["f"]

    def test_a_ref_that_was_not_shown_is_discarded(self):
        v = self._verdict(json.dumps({"f": {"choice": "t::invented", "confidence": "high"}}))
        self.assertTrue(v.abstained)
        self.assertIn("not in the catalog shown", v.because)

    def test_a_pick_keeps_its_confidence_and_needs_no_quote(self):
        v = self._verdict(json.dumps({"f": {"choice": "t::a", "confidence": "high"}}))
        self.assertEqual(v.choice, "t::a")
        self.assertEqual(v.confidence, "high")
        self.assertIsNone(v.grounded)

    def test_null_choice_is_a_first_class_abstention(self):
        v = self._verdict(json.dumps({"f": {"choice": None, "because": "nothing measures it"}}))
        self.assertTrue(v.abstained)
        self.assertEqual(v.because, "nothing measures it")

    def test_silence_about_a_field_is_not_a_pick(self):
        self.assertTrue(self._verdict(json.dumps({"other": {"choice": "t::a"}})).abstained)

    def test_garbled_output_abstains_rather_than_crashes(self):
        self.assertTrue(self._verdict("I think it's probably column A?").abstained)

    def test_a_raising_model_stops_the_run(self):
        def boom(_prompt):
            raise RuntimeError("connection reset")

        with self.assertRaisesRegex(RuntimeError, "connection reset"):
            LLMColumnMatcher(boom).match(fields=[_field("f")], cards=CARDS)

    def test_an_identical_call_is_asked_once(self):
        invoke = _scripted("{}")
        matcher = LLMColumnMatcher(invoke)
        for _ in range(3):
            matcher.match(fields=[_field("f")], cards=CARDS)
        self.assertEqual(len(invoke.prompts), 1)


#: A trait column, described by a data dictionary: what it measures, and in what unit.
DESCRIBED = [
    {"ref": "growth::dev_time", "kind": "column", "column": "dev_time",
     "meaning": "development time from egg hatching to adult emergence", "units": "days",
     "source_text": "dev_time — development time from egg hatching to adult emergence [days]",
     "value_range": "10 to 25"},
    {"ref": "growth::tank", "kind": "column", "column": "tank", "value_range": "1 to 6"},
]


class DescriptionTest(unittest.TestCase):
    """A field asking about a column, not for its values: the value is in what the
    catalog says the column is, and the matcher says so."""

    def _verdict(self, answer, cards=DESCRIBED):
        reply = json.dumps({"trait_unit": answer})
        return LLMColumnMatcher(_scripted(reply)).match(
            fields=[_field("trait_unit")], cards=cards)["trait_unit"]

    def test_a_value_read_in_the_description_keeps_it_and_its_quote(self):
        v = self._verdict({"choice": "growth::dev_time", "from": "description",
                           "value": "days", "quote": "[days]", "confidence": "high"})
        self.assertEqual((v.choice, v.reads, v.value), ("growth::dev_time", "description", "days"))
        self.assertEqual((v.quotes, v.grounded, v.confidence), (("[days]",), True, "high"))

    def test_without_a_quote_the_value_itself_must_be_on_the_card(self):
        v = self._verdict({"choice": "growth::dev_time", "from": "description",
                           "value": "development time", "confidence": "high"})
        self.assertTrue(v.grounded)
        self.assertEqual(v.confidence, "high")

    def test_words_not_on_the_card_cap_the_pick_at_low(self):
        v = self._verdict({"choice": "growth::dev_time", "from": "description",
                           "value": "hours", "quote": "measured in hours", "confidence": "high"})
        self.assertEqual((v.choice, v.grounded, v.confidence), ("growth::dev_time", False, "low"))

    def test_a_description_pick_with_no_value_abstains(self):
        v = self._verdict({"choice": "growth::dev_time", "from": "description",
                           "confidence": "high"})
        self.assertTrue(v.abstained)
        self.assertIn("gave no value", v.because)

    def test_a_column_nothing_describes_has_no_description_to_read(self):
        v = self._verdict({"choice": "growth::tank", "from": "description", "value": "tank",
                           "confidence": "high"})
        self.assertTrue(v.abstained)
        self.assertIn("nothing describes", v.because)

    def test_a_pick_without_from_reads_the_cells(self):
        v = self._verdict({"choice": "growth::dev_time", "value": "days", "confidence": "high"})
        self.assertEqual((v.reads, v.value, v.grounded), ("cells", None, None))

    def test_a_tool_s_argument_is_the_column_whatever_the_answer_says(self):
        """A tool runs on a column's cells: an argument answered as a description,
        even with no value, still names its column."""
        line = FieldSpec(path="mean_time[column]", type="column", required=True,
                         description="the column holding the times")
        reply = json.dumps({"mean_time[column]": {"choice": "growth::dev_time",
                                                  "from": "description", "confidence": "high"}})
        v = LLMColumnMatcher(_scripted(reply)).match(fields=[line], cards=DESCRIBED)[line.path]
        self.assertEqual((v.choice, v.reads, v.value), ("growth::dev_time", "cells", None))

    def test_the_prompt_asks_where_the_value_is(self):
        invoke = _scripted("{}")
        LLMColumnMatcher(invoke).match(fields=[_field("trait_unit")], cards=DESCRIBED)
        self.assertIn('"from": "cells"|"description"', invoke.prompts[0])

    def test_the_prompt_says_a_field_of_names_is_not_a_column_of_numbers(self):
        """A field asking which kind of quantity was measured is answered by what the
        column measures, not by its measurements."""
        invoke = _scripted("{}")
        LLMColumnMatcher(invoke).match(fields=[_field("trait_unit")], cards=DESCRIBED)
        self.assertIn("never answered by cells that are numbers", invoke.prompts[0])


if __name__ == "__main__":
    unittest.main()

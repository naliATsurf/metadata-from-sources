"""Tests for the passage reader (metasource/router/passage_reader.py).

Every test drives a stub ``invoke``; no model is contacted.
"""

import json
import unittest
from typing import List

from metasource.router.judge import Verdict
from metasource.router.passage_reader import LLMPassageReader, PassageReader
from metasource.schemas import FieldSpec

PASSAGE = {"ref": "doc::readme",
           "text": "Fish were held at 21.5 °C under a 12:12-h light–dark cycle."}


def _field(path):
    return FieldSpec(path=path, description=f"the {path}", type="str", required=False)


def _scripted(reply):
    prompts: List[str] = []

    def invoke(prompt):
        prompts.append(prompt)
        return reply(prompt) if callable(reply) else reply

    invoke.prompts = prompts
    return invoke


class RefereeTest(unittest.TestCase):
    """What the code refuses to believe, regardless of how confident the model is."""

    def _verdict(self, **answer) -> Verdict:
        reply = json.dumps({"f": answer})
        return LLMPassageReader(_scripted(reply)).read(fields=[_field("f")], passage=PASSAGE)["f"]

    def test_a_located_quote_keeps_its_confidence(self):
        v = self._verdict(stated=True, quotes=["held at 21.5 °C"], confidence="high")
        self.assertEqual(v.choice, "doc::readme")
        self.assertEqual(v.quotes, ("held at 21.5 °C",))
        self.assertTrue(v.grounded)
        self.assertEqual(v.confidence, "high")

    def test_an_unlocatable_quote_caps_confidence_at_low(self):
        # Shortened: "..." stands for words the passage has between the two.
        v = self._verdict(stated=True, quotes=["held at ... under a 12:12-h light–dark cycle"],
                          confidence="high")
        self.assertEqual(v.choice, "doc::readme")
        self.assertFalse(v.grounded)
        self.assertEqual(v.confidence, "low")

    def test_a_passage_saying_the_field_does_not_apply_is_a_finding_with_its_quote(self):
        v = self._verdict(stated=False, not_applicable=True, value="ignored",
                          quotes=["held at 21.5 °C"], confidence="high")
        self.assertEqual((v.choice, v.not_applicable, v.value, v.grounded),
                         ("doc::readme", True, None, True))
        # With no sentence to show for it, it is silence.
        self.assertTrue(self._verdict(stated=False, not_applicable=True, quotes=[]).abstained)
        # A value stated wins over "not applicable" in the same answer.
        v = self._verdict(stated=True, not_applicable=True, value="21.5",
                          quotes=["held at 21.5 °C"], confidence="high")
        self.assertEqual((v.not_applicable, v.value), (False, "21.5"))

    def test_every_quote_must_be_found(self):
        """One real sentence does not vouch for an invented one beside it."""
        v = self._verdict(stated=True, confidence="high",
                          quotes=["held at 21.5 °C", "kept in 30 psu seawater"])
        self.assertFalse(v.grounded)
        self.assertEqual(v.confidence, "low")

    def test_several_located_quotes_are_all_kept_once(self):
        v = self._verdict(stated=True, confidence="high",
                          quotes=["held at 21.5 °C", "12:12-h light–dark cycle", "held at 21.5 °C"])
        self.assertEqual(v.quotes, ("held at 21.5 °C", "12:12-h light–dark cycle"))
        self.assertTrue(v.grounded)

    def test_a_full_stop_added_where_a_sentence_was_cut_is_forgiven(self):
        v = self._verdict(stated=True, quotes=["Fish were held at 21.5 °C."], confidence="high")
        self.assertTrue(v.grounded)
        v = self._verdict(stated=True, quotes=["Fish were kept at 21.5 °C."], confidence="high")
        self.assertFalse(v.grounded)

    def test_a_single_quote_string_is_read_as_one_quote(self):
        v = self._verdict(stated=True, quote="held at 21.5 °C", confidence="high")
        self.assertEqual(v.quotes, ("held at 21.5 °C",))
        self.assertTrue(v.grounded)

    def test_an_answer_with_no_quote_is_kept_ungrounded(self):
        """A value with no sentence to show it in is often one a model names from what
        it knows — a species' family. It is kept, to study, graded low."""
        v = self._verdict(stated=True, value="Percidae", quotes=[], confidence="high",
                          because="silver perch belong to the family Percidae")
        self.assertFalse(v.abstained)
        self.assertFalse(v.grounded)
        self.assertEqual((v.value, v.confidence), ("Percidae", "low"))

    def test_the_value_is_read_with_its_quotes(self):
        v = self._verdict(stated=True, value=21.5, quotes=["held at 21.5 °C"],
                          confidence="high")
        self.assertEqual(v.value, 21.5)
        self.assertEqual(v.quotes, ("held at 21.5 °C",))

    def test_a_stated_field_without_a_value_still_routes(self):
        """Whether the passage states the field is the routing's question; the value is
        extraction's to find missing."""
        for missing in ({}, {"value": None}, {"value": "  "}):
            with self.subTest(missing=missing):
                v = self._verdict(stated=True, quotes=["held at 21.5 °C"], **missing)
                self.assertFalse(v.abstained)
                self.assertIsNone(v.value)

    def test_a_value_given_for_a_field_not_stated_is_ignored(self):
        v = self._verdict(stated=False, value=21.5)
        self.assertTrue(v.abstained)
        self.assertIsNone(v.value)

    def test_an_entry_is_a_statement(self):
        """The answer lists only the fields the passage states, so an entry with no
        ``stated`` is one."""
        v = self._verdict(value="21.5 °C", quotes=["held at 21.5 °C"], confidence="high")
        self.assertEqual((v.choice, v.value, v.grounded), ("doc::readme", "21.5 °C", True))

    def test_an_entry_saying_the_field_does_not_apply_is_not_a_statement_of_its_value(self):
        v = self._verdict(not_applicable=True, quotes=["held at 21.5 °C"], confidence="high")
        self.assertEqual((v.choice, v.not_applicable, v.value), ("doc::readme", True, None))

    def test_a_field_left_out_is_not_stated(self):
        v = LLMPassageReader(_scripted("{}")).read(fields=[_field("f")], passage=PASSAGE)["f"]
        self.assertTrue(v.abstained)
        self.assertEqual(v.because, "")

    def test_the_prompt_asks_only_for_the_fields_the_passage_states(self):
        invoke = _scripted("{}")
        LLMPassageReader(invoke).read(fields=[_field("f")], passage=PASSAGE)
        self.assertIn("a field left out is one the passage does not state", invoke.prompts[0])
        self.assertNotIn('"stated"', invoke.prompts[0])

    def test_the_prompt_asks_for_the_value_in_the_fields_type(self):
        invoke = _scripted("{}")
        LLMPassageReader(invoke).read(fields=[_field("f")], passage=PASSAGE)
        self.assertIn('"value"', invoke.prompts[0])
        self.assertIn("in the field's type", invoke.prompts[0])

    def test_not_stated_is_a_first_class_abstention(self):
        v = self._verdict(stated=False, because="the passage gives no title")
        self.assertTrue(v.abstained)
        self.assertEqual(v.because, "the passage gives no title")

    def test_silence_about_a_field_is_not_an_answer(self):
        reply = json.dumps({"other": {"stated": True, "quote": "21.5"}})
        v = LLMPassageReader(_scripted(reply)).read(fields=[_field("f")], passage=PASSAGE)["f"]
        self.assertTrue(v.abstained)

    def test_garbled_output_abstains_rather_than_crashes(self):
        v = LLMPassageReader(_scripted("it says 21.5")).read(
            fields=[_field("f")], passage=PASSAGE
        )["f"]
        self.assertTrue(v.abstained)

    def test_a_raising_model_stops_the_run(self):
        """Taken as an abstention, an endpoint that cannot be reached reads as a reader
        that found nothing, in a run that finishes."""
        def boom(_prompt):
            raise RuntimeError("connection reset")

        with self.assertRaisesRegex(RuntimeError, "connection reset"):
            LLMPassageReader(boom).read(fields=[_field("f")], passage=PASSAGE)


class ReadManyTest(unittest.TestCase):
    OTHER = {"ref": "doc::methods", "text": "Fish were fed bloodworms."}

    def _requests(self):
        return [
            ([_field("one"), _field("two")], PASSAGE),
            ([_field("one")], self.OTHER),       # the same field, a second passage
        ]

    def test_one_call_per_passage_and_results_align_with_requests(self):
        def reply(prompt):
            if "bloodworms" in prompt:
                return json.dumps({"one": {"stated": True, "quote": "fed bloodworms"}})
            return json.dumps({"one": {"stated": False}, "two": {"stated": True,
                                                              "quote": "12:12-h"}})

        invoke = _scripted(reply)
        results = LLMPassageReader(invoke).read_many(requests=self._requests())
        self.assertEqual(len(invoke.prompts), 2)
        self.assertTrue(results[0]["one"].abstained)
        self.assertEqual(results[0]["two"].choice, "doc::readme")
        self.assertEqual(results[1]["one"].choice, "doc::methods")

    def test_batching_off_is_one_call_per_field_per_passage(self):
        invoke = _scripted("{}")
        LLMPassageReader(invoke, batch=False).read_many(requests=self._requests())
        self.assertEqual(len(invoke.prompts), 3)

    def test_concurrent_dispatch_keeps_results_aligned(self):
        results = LLMPassageReader(_scripted("{}"), batch=False, max_workers=4).read_many(
            requests=self._requests()
        )
        self.assertEqual([set(r) for r in results], [{"one", "two"}, {"one"}])

    def test_the_passage_precedes_the_fields_for_prefix_caching(self):
        invoke = _scripted("{}")
        LLMPassageReader(invoke).read(fields=[_field("one")], passage=PASSAGE)
        self.assertLess(invoke.prompts[0].index("PASSAGE"), invoke.prompts[0].index("FIELDS:"))

    def test_the_default_entrypoint_loops_read(self):
        class Single(PassageReader):
            def read(self, *, fields, passage):
                return {f.path: Verdict(choice=None) for f in fields}

        results = Single().read_many(requests=self._requests())
        self.assertEqual(len(results), 2)


if __name__ == "__main__":
    unittest.main()

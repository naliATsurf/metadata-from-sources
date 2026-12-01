"""Tests for the arbiter (metasource/extract/arbiter.py) — the one open seam.

The policy that runs today is "the strongest evidence wins". What these pin down is
where it *stops*: a tie it will not break, and one source's several values it will not
treat as a disagreement. Both are the cases a debating or human arbiter would be given,
so the seam has to leave them visible rather than resolve them by accident.
"""

import unittest

import json
from dataclasses import replace

from metasource import cancel, thresholds
from metasource.extract.arbiter import (
    Arbiter,
    ByAssurance,
    Candidate,
    LLMArbiter,
    Settlement,
    same_value,
)
from metasource.schemas import FieldSpec

SPEC = FieldSpec(path="site", description="The site", type="str", required=False,
                 annotation=str)


def candidate(value, citation, support="computed", match="high", context="") -> Candidate:
    return Candidate(value=value, citation=citation, support=support,
                     evidence=(f"ev_{citation}",), match=match, context=context)


class AssuranceTest(unittest.TestCase):
    def setUp(self):
        self.arbiter = ByAssurance()

    def settle(self, *candidates) -> Settlement:
        return self.arbiter.settle(spec=SPEC, candidates=list(candidates))

    def test_a_values_grade_is_the_weaker_of_its_match_and_its_support(self):
        """Being sure of the source says nothing about having read it right."""
        self.assertEqual(candidate("x", "a", "computed", "high").assurance, "high")
        self.assertEqual(candidate("x", "a", "quoted", "high").assurance, "high")
        self.assertEqual(candidate("x", "a", "quoted", "medium").assurance, "medium")
        self.assertEqual(candidate("x", "a", "computed", "low").assurance, "low")
        self.assertEqual(candidate("x", "a", "interpreted", "high").assurance, "low")

    def test_nothing_offered_is_not_a_value(self):
        self.assertEqual(self.settle().status, "not_stated")

    def test_one_candidate_is_the_value(self):
        settled = self.settle(candidate("Clew Bay", "obs::site"))
        self.assertEqual(settled.status, "filled")
        self.assertEqual(settled.chosen.value, "Clew Bay")

    def test_two_sources_saying_the_same_thing_corroborate(self):
        settled = self.settle(
            candidate("Clew Bay", "obs::site"),
            candidate("Clew Bay", "doc#0-9", "quoted"),
        )
        self.assertEqual(settled.status, "filled")
        self.assertEqual(settled.chosen.citation, "obs::site")   # the better backed of the two
        self.assertIn("2 sources: the data and the documents", settled.reason)

    def test_one_source_with_several_values_varies_rather_than_disagreeing(self):
        """A column holding two treatment levels does not state one of them."""
        settled = self.settle(
            candidate("ABC", "obs::taxon"), candidate("DEF", "obs::taxon")
        )
        self.assertEqual(settled.status, "varies")
        self.assertIsNone(settled.chosen)
        self.assertEqual(len(settled.considered), 2)

    def test_sources_that_disagree_are_ranked_by_assurance(self):
        settled = self.settle(
            candidate("Clew Bay", "obs::site", "computed", "high"),
            candidate("Killary", "get_first(obs)", "computed", "medium"),
        )
        self.assertEqual(settled.status, "filled")
        self.assertEqual(settled.chosen.value, "Clew Bay")
        self.assertIn("by assurance", settled.reason)

    def test_the_data_and_the_documents_that_disagree_conflict(self):
        """A grade says how far a value is backed, not which source is right about the
        field — so the data's higher grade does not outvote a sentence."""
        settled = self.settle(
            candidate("Clew Bay", "obs::site", "computed", "high"),
            candidate("Killary", "doc#0-9", "quoted", "high"),
        )
        self.assertEqual(settled.status, "conflict")
        self.assertIsNone(settled.chosen)
        self.assertIn("the data and the documents give different values", settled.reason)

    def test_a_document_against_the_datas_several_values_is_a_conflict_not_variation(self):
        """One source holding two values varies; a sentence stating a third is a dispute."""
        settled = self.settle(
            candidate("4", "t::pH"), candidate("7", "t::pH"),
            candidate("7.5", "doc#0-9", "quoted"),
        )
        self.assertEqual(settled.status, "conflict")

    def test_sources_giving_the_same_several_values_agree_that_the_field_varies(self):
        """A column holding two photoperiods and two sentences naming the same two."""
        settled = self.settle(
            candidate("16L:8D", "t::photo"), candidate("12L:12D", "t::photo"),
            candidate("16L: 8D", "doc#0-9", "quoted"), candidate("12L: 12D", "doc#0-9", "quoted"),
            candidate("12L: 12D", "methods#5-40", "quoted"),
            candidate("16L: 8D", "methods#5-40", "quoted"),
        )
        self.assertEqual(settled.status, "varies")
        self.assertIn("3 sources give the same 2 values — the data and the documents",
                      settled.reason)
        self.assertEqual(len(settled.considered), 6)

    def test_a_tie_at_the_top_is_a_conflict_not_a_coin_flip(self):
        """Assurance has nothing left to choose with, and neither has a tie-break."""
        settled = self.settle(
            candidate("Clew Bay", "obs::site"), candidate("Killary", "other::site")
        )
        self.assertEqual(settled.status, "conflict")
        self.assertIsNone(settled.chosen)
        self.assertIn("nothing distinguishes them", settled.reason)

    def test_every_candidate_is_kept_whatever_is_decided(self):
        """What a later arbiter — a debate, a reviewer — would be handed again."""
        for settled in (
            self.settle(candidate("A", "x"), candidate("B", "y")),
            self.settle(candidate("A", "x"), candidate("B", "y", "quoted")),
        ):
            self.assertEqual({c.value for c in settled.considered}, {"A", "B"})

    def test_an_unhashable_value_still_groups_by_equality(self):
        settled = self.settle(
            candidate(["ABC", "DEF"], "obs::taxon"), candidate(["ABC", "DEF"], "other::taxon")
        )
        self.assertEqual(settled.status, "filled")


class SeamTest(unittest.TestCase):
    """An arbiter of one's own decides, and never invents."""

    def test_the_seam_takes_any_arbiter(self):
        class First(Arbiter):
            def settle(self, *, spec, candidates):
                return Settlement(status="filled", chosen=candidates[0],
                                  reason="a reviewer chose it", considered=tuple(candidates))

        settled = First().settle(
            spec=SPEC, candidates=[candidate("Killary", "b"), candidate("Clew Bay", "a")]
        )
        self.assertEqual(settled.chosen.value, "Killary")
        self.assertEqual(settled.reason, "a reviewer chose it")

    def test_the_base_seam_is_not_a_default(self):
        with self.assertRaises(NotImplementedError):
            Arbiter().settle(spec=SPEC, candidates=[])

    def test_an_arbiter_of_one_field_settles_many_one_by_one(self):
        settled = ByAssurance().settle_all(disputes=[
            (SPEC, [candidate("Killary", "a")]),
            (LICENSE, [candidate("CC BY 4.0", "b")]),
        ])
        self.assertEqual([s.chosen.value for s in settled], ["Killary", "CC BY 4.0"])


LICENSE = FieldSpec(path="license", description="The reuse licence", type="str",
                    required=False, annotation=str)
OXYGEN = FieldSpec(path="oxygen", description="oxygen level during the condition",
                   type="float", required=False, annotation=float)


class SameValueTest(unittest.TestCase):
    """Two values written differently are one value; two different values are not."""

    def test_case_spacing_hyphens_and_a_full_stop_do_not_make_two_values(self):
        settled = ByAssurance().settle(spec=LICENSE, candidates=[
            candidate("CC BY 4.0", "readme"), candidate("cc-by  4.0.", "article"),
        ])
        self.assertEqual(settled.status, "filled")
        self.assertEqual(settled.reason, "the same value from 2 sources")

    def test_a_space_beside_punctuation_separates_nothing(self):
        self.assertEqual(same_value("16L: 8D"), same_value("16L:8D"))
        self.assertEqual(same_value("12 L : 12 D"), same_value("12 L:12 D"))
        self.assertNotEqual(same_value("16 L"), same_value("16L"))

    def test_a_list_in_another_order_is_the_same_list(self):
        self.assertEqual(same_value(["cod", "Haddock"]), same_value(["haddock", "cod"]))

    def test_digits_are_never_merged(self):
        self.assertNotEqual(same_value("1.5"), same_value("15"))
        self.assertNotEqual(same_value("CC BY 4.0"), same_value("CC BY-NC 4.0"))


def scripted(reply):
    """A stand-in model: records each prompt, answers ``reply`` (or raises it)."""
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        if isinstance(reply, BaseException):
            raise reply
        return reply(prompt) if callable(reply) else json.dumps(reply)

    invoke.prompts = prompts
    return invoke


class ModelArbiterTest(unittest.TestCase):
    """Code settles what it can; the model is asked about the rest, in one call."""

    def conflict(self, spec=LICENSE, values=("CC BY 4.0", "CC0 1.0")):
        return (spec, [candidate(value, f"doc{index}#0-10", support="quoted", match="low")
                       for index, value in enumerate(values)])

    def settle(self, reply, *disputes):
        invoke = scripted(reply)
        return LLMArbiter(invoke).settle_all(disputes=list(disputes)), invoke.prompts

    def test_what_code_settles_never_reaches_the_model(self):
        settled, prompts = self.settle({}, (SPEC, [candidate("Killary", "a")]))
        self.assertEqual(prompts, [])
        self.assertEqual(settled[0].chosen.value, "Killary")

    def test_every_conflict_goes_in_one_call(self):
        site = (SPEC, [candidate("Killary", "a"), candidate("Clew Bay", "b")])
        _, prompts = self.settle({}, self.conflict(), site)
        self.assertEqual(len(prompts), 1)
        self.assertIn("- license (str)", prompts[0])
        self.assertIn("- site (str)", prompts[0])

    def test_the_model_sees_where_each_value_came_from(self):
        spec, candidates = self.conflict()
        candidates = [replace(c, context=f"read in the sentence {i}")
                      for i, c in enumerate(candidates)]
        _, prompts = self.settle({}, (spec, candidates))
        self.assertIn("    from doc0#0-10 (quoted): read in the sentence 0\n"
                      "        [v1] 'CC BY 4.0'\n", prompts[0])

    def column_and_sentence(self, count=30):
        """A column of ``count`` measurements beside a sentence stating the condition."""
        return (OXYGEN, [candidate(float(n), "eq::p50", context="the values of column p50")
                         for n in range(1, count + 1)]
                + [candidate(100.0, "doc#5-60", support="quoted", match="high",
                             context='read in "Fish were held at 100% air saturation."')])

    def test_the_data_against_the_documents_is_asked_however_many_values_it_holds(self):
        _, prompts = self.settle({}, self.column_and_sentence())
        self.assertEqual(len(prompts), 1)
        self.assertNotIn('never "choose"', prompts[0])
        self.assertIn("    from eq::p50 (computed): the values of column p50\n", prompts[0])
        self.assertIn("[v8] '8', … and 22 more, from 1 to 30\n", prompts[0])
        self.assertIn("    from doc#5-60 (quoted)", prompts[0])
        self.assertIn("[v31] '100'", prompts[0])

    def test_choosing_the_documents_value_fills_the_field(self):
        """The column measured the fish, not the water: a choice code would never make."""
        settled, _ = self.settle(
            {"oxygen": {"decision": "choose", "id": "v31", "confidence": "high",
                        "because": "p50 is a response, not a condition"}},
            self.column_and_sentence(),
        )
        self.assertEqual((settled[0].status, settled[0].chosen.value), ("filled", 100.0))
        self.assertEqual(settled[0].chosen.support, "quoted")
        self.assertEqual(len(settled[0].considered), 31)

    def test_one_of_the_datas_several_values_cannot_be_chosen_over_a_document(self):
        """A sentence naming one treatment level does not make the other one wrong."""
        dispute = (OXYGEN, [candidate(4.0, "t::pH"), candidate(7.0, "t::pH"),
                            candidate(4.0, "doc#0-9", support="quoted")])
        settled, prompts = self.settle(
            {"oxygen": {"decision": "choose", "id": "v1", "confidence": "high"}}, dispute
        )
        self.assertIn("never choose one of them", prompts[0])
        self.assertEqual(settled[0].status, "conflict")
        self.assertIn("one of several values a source holds", settled[0].reason)

        settled, _ = self.settle({"oxygen": {"decision": "several", "confidence": "high"}},
                                 dispute)
        self.assertEqual(settled[0].status, "varies")

    def test_a_value_left_unlisted_cannot_be_chosen(self):
        settled, _ = self.settle(
            {"oxygen": {"decision": "choose", "id": "v20", "confidence": "high"}},
            self.column_and_sentence(),
        )
        self.assertEqual(settled[0].status, "conflict")
        self.assertIn("which it was not shown", settled[0].reason)

    def test_a_value_named_by_what_it_says_rather_than_its_id_is_the_one_shown(self):
        """A model may write the value it chose, not its id: the one value shown
        written so is the one it named."""
        settled, _ = self.settle(
            {"oxygen": {"decision": "choose", "id": "100", "confidence": "high",
                        "because": "p50 is a response, not a condition"}},
            self.column_and_sentence(),
        )
        self.assertEqual((settled[0].status, settled[0].chosen.value), ("filled", 100.0))
        settled, _ = self.settle(
            {"license": {"decision": "choose", "id": "'cc0 1.0'", "confidence": "high"}},
            self.conflict(),
        )
        self.assertEqual(settled[0].chosen.value, "CC0 1.0")

    def test_a_value_named_by_what_it_says_must_be_one_shown(self):
        """20 is one of the column's values the prompt did not list: still not shown."""
        settled, _ = self.settle(
            {"oxygen": {"decision": "choose", "id": "20", "confidence": "high"}},
            self.column_and_sentence(),
        )
        self.assertEqual(settled[0].status, "conflict")
        self.assertIn("named '20', which it was not shown", settled[0].reason)

    def test_a_value_two_sources_give_is_listed_under_both(self):
        _, prompts = self.settle({}, (OXYGEN, [
            candidate(float(n), "eq::p50") for n in range(1, 20)
        ] + [candidate(15.0, "doc#5-60", support="quoted")]))
        self.assertIn("[v15] '15'", prompts[0].split("from eq::p50")[1].split("from doc")[0])
        self.assertIn("[v15] '15'", prompts[0].split("from doc#5-60")[1])

    def test_a_choice_fills_the_field_and_says_who_chose(self):
        settled, _ = self.settle(
            {"license": {"decision": "choose", "id": "v2", "confidence": "high",
                         "because": "the article is newer"}},
            self.conflict(),
        )
        self.assertEqual((settled[0].status, settled[0].chosen.value), ("filled", "CC0 1.0"))
        self.assertIn("the arbiter chose it", settled[0].reason)
        self.assertEqual(settled[0].by, "arbiter")
        self.assertEqual(len(settled[0].considered), 2)

    def test_the_model_is_shown_the_field_s_note(self):
        spec, candidates = self.conflict()
        spec = replace(spec, note="The licence of the data, not of the article.")
        _, prompts = self.settle({}, (spec, candidates))
        self.assertIn("    Note: The licence of the data, not of the article.", prompts[0])

    def test_the_same_value_written_differently_fills_the_field(self):
        settled, _ = self.settle(
            {"license": {"decision": "same", "id": "v1", "confidence": "high"}},
            self.conflict(values=("CC BY 4.0", "Creative Commons Attribution 4.0")),
        )
        self.assertEqual((settled[0].status, settled[0].chosen.value), ("filled", "CC BY 4.0"))
        self.assertIn("the same", settled[0].reason)

    def test_values_all_true_at_once_vary(self):
        settled, _ = self.settle(
            {"license": {"decision": "several", "confidence": "high"}}, self.conflict()
        )
        self.assertEqual(settled[0].status, "varies")
        self.assertIsNone(settled[0].chosen)

    def test_what_is_not_acted_on_stays_in_conflict_and_says_why(self):
        for answer, why in (
            ({"decision": "undecided", "because": "both look current"}, "could not decide"),
            ({"decision": "choose", "id": "v1", "confidence": "low"}, "was not sure"),
            ({"decision": "choose", "id": "v9", "confidence": "high"}, "was not shown"),
            ({"decision": "pick", "id": "v1", "confidence": "high"}, "could not decide"),
            (None, "did not answer"),
        ):
            with self.subTest(answer=answer):
                settled, _ = self.settle({"license": answer} if answer else {}, self.conflict())
                self.assertEqual(settled[0].status, "conflict")
                self.assertIsNone(settled[0].chosen)
                self.assertIn(why, settled[0].reason)
                self.assertEqual(settled[0].by, "")

    def test_a_failed_call_stops_the_run_rather_than_looking_undecided(self):
        with self.assertRaisesRegex(RuntimeError, "connection reset"):
            self.settle(RuntimeError("connection reset"), self.conflict())

    def test_a_request_to_stop_is_not_a_failed_call(self):
        with self.assertRaises(cancel.Cancelled):
            self.settle(cancel.Cancelled(), self.conflict())

    def test_a_few_values_one_source_holds_are_only_asked_whether_they_are_one(self):
        """They are the data's values, not rivals: same or several, never a choice."""
        varying = (SPEC, [candidate("G. pulex", "t::species"),
                          candidate("Gammarus pulex", "t::species")])
        settled, prompts = self.settle(
            {"site": {"decision": "choose", "id": "v2", "confidence": "high"}}, varying
        )
        self.assertIn('never "choose"', prompts[0])
        self.assertEqual(settled[0].status, "varies")
        self.assertIn("not a rival to the others", settled[0].reason)

        settled, _ = self.settle(
            {"site": {"decision": "same", "id": "v2", "confidence": "high"}}, varying
        )
        self.assertEqual((settled[0].status, settled[0].chosen.value),
                         ("filled", "Gammarus pulex"))

    def test_many_values_one_source_holds_are_not_asked_about(self):
        many = (SPEC, [candidate(f"S{n:02}", "t::site") for n in range(8)])
        settled, prompts = self.settle({}, many)
        self.assertEqual(prompts, [])
        self.assertEqual(settled[0].status, "varies")

    def test_the_call_is_split_at_the_character_budget(self):
        limits = replace(thresholds.current(), extract_arbiter_call_max_chars=10)
        with thresholds.use(limits):
            _, prompts = self.settle({}, self.conflict(), self.conflict(spec=SPEC))
        self.assertEqual(len(prompts), 2)


class RoleTest(unittest.TestCase):
    """Each value considered says what it is to the record: chosen, the same value, or
    not taken — and a field the arbiter settled keeps its verdict."""

    def field(self, settlement: Settlement):
        from metasource.extract.record import FieldValue

        return FieldValue.settled(
            "site", status=settlement.status, chosen=settlement.chosen,
            reason=settlement.reason, considered=settlement.considered, match="high",
            settled_by=settlement.by, verdict=settlement.verdict,
        )

    def roles(self, value) -> list:
        return [(c["value"], c["citation"], c["role"]) for c in value.considered]

    def test_the_cited_source_is_chosen_and_others_giving_its_value_are_the_same(self):
        settled = ByAssurance().settle(spec=SPEC, candidates=[
            candidate("Lymnaea_stagnalis", "t::species", match="medium"),
            candidate("Lymnaea stagnalis", "readme#0-9", support="quoted"),
            candidate("Lymnaea stagnalis", "paper#5-14", support="quoted"),
        ])
        value = self.field(settled)
        self.assertEqual(self.roles(value), [
            ("Lymnaea_stagnalis", "t::species", "same"),
            ("Lymnaea stagnalis", "readme#0-9", "chosen"),
            ("Lymnaea stagnalis", "paper#5-14", "same"),
        ])
        self.assertEqual(value.verdict, "")

    def test_a_value_chosen_over_others_leaves_them_not_taken(self):
        settled = ByAssurance().settle(spec=SPEC, candidates=[
            candidate("Killary", "a"), candidate("Clew Bay", "b", match="low"),
        ])
        self.assertEqual([r for _, _, r in self.roles(self.field(settled))],
                         ["chosen", "not_taken"])

    def test_values_the_arbiter_judged_the_same_are_the_same_and_its_verdict_kept(self):
        spec = ModelArbiterTest().conflict(values=("Lymnaea stagnalis", "L. stagnalis"))
        [settled] = LLMArbiter(scripted(
            {"license": {"decision": "same", "id": "v1", "confidence": "high"}}
        )).settle_all(disputes=[spec])
        value = self.field(settled)
        self.assertEqual(value.verdict, "same")
        self.assertEqual([r for _, _, r in self.roles(value)], ["chosen", "same"])

    def test_a_varying_field_credits_each_value_it_holds_to_one_source(self):
        settled = ByAssurance().settle(spec=SPEC, candidates=[
            candidate("Killary", "t::site"), candidate("Clew Bay", "t::site"),
            candidate("Killary", "u::site"), candidate("Clew Bay", "u::site"),
        ])
        value = self.field(settled)
        self.assertEqual(value.status, "varies")
        self.assertEqual([r for _, _, r in self.roles(value)],
                         ["chosen", "chosen", "same", "same"])

    def test_a_conflict_takes_none_of_its_values(self):
        settled = ByAssurance().settle(spec=SPEC, candidates=[
            candidate("Killary", "a"), candidate("Clew Bay", "b"),
        ])
        value = self.field(settled)
        self.assertEqual(value.status, "conflict")
        self.assertEqual([r for _, _, r in self.roles(value)], ["not_taken", "not_taken"])


if __name__ == "__main__":
    unittest.main()

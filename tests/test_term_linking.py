"""Tests for linking values to ontology terms (metasource/vocabularies/,
metasource/external_lookup/terms.py), on OLS's saved replies, never the network.

A value is searched for in OLS — lexical and dense search, within the branch the field
names — and linked to a term whose label or synonym it is, written alike; otherwise to the
one a model chooses, or to none. What is worth testing is what linking will not do: link
a term outside the branch, take the top-scored candidate because it is first, act on a
choice the model was not sure of or did not have to choose from, or drop the candidates
a choice was made among.
"""

import json
import tempfile
import unittest
from pathlib import Path

from ols_replies import saved_ols, unreachable_ols

from metasource.external_lookup import final_record, look_up_record
from metasource.external_lookup.terms import (
    Choice,
    LLMTermChooser,
    NoChooser,
    TermAsk,
    TermChooser,
    exact,
    prompt_for,
)
from metasource.extract import CLASSIFIED, LOOKED_UP, FieldValue, MetadataRecord
from metasource.llm_roles import role
from metasource.registries import RegistryUnavailable
from metasource.standards import read_standard
from metasource.vocabularies import Ols


def _uris(entries):
    """The IRIs of the terms values are linked to."""
    return [entry.uri for entry in entries]

BIOME = "ENVO:00000428"

STANDARD = """
name: terms_test
vocabularies:
  UO: https://www.ebi.ac.uk/ols4/ontologies/uo
groups:
  environment:
    description: Environment properties
    vocabularies:
      ENVO: https://www.ebi.ac.uk/ols4/ontologies/envo
fields:
  realm_general:
    type: str
    description: indicates where species inhabit
    group: environment
    link_to: {vocabulary: ENVO, under: ENVO:00000428}
  realm_specific:
    type: str
    description: specific details of the habitat
    group: environment
    note: The habitat the animals were collected in.
    link_to: {vocabulary: ENVO}
  elevation_unit:
    type: str
    description: standard unit of elevation value
    link_to: {vocabulary: UO}
  depth_unit:
    type: str
    description: standard unit of the depth value
    link_to: {vocabulary: UO}
  oxygen_units:
    type: str
    description: units used to express the oxygen during the condition
    link_to: {vocabulary: UO}
  carbon_dioxide_units:
    type: str
    description: units used to express the carbon dioxide during the condition
    link_to: {vocabulary: UO}
  temperature_units:
    type: str
    description: units the temperature is given in
    link_to: {vocabulary: UO}
"""


class Scripted(TermChooser):
    """A chooser that answers as a test says, by value: a term's label, ``none``, or an
    unsure choice; and notes what it was asked."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def choose_all(self, asks):
        self.asked += [ask.value for ask in asks]
        choices = []
        for ask in asks:
            answer = self.answers.get(ask.value, "none")
            term = next((t for t in ask.search.terms if t.label == answer), None)
            choices.append(Choice(term=term, how="chosen", because="it names it",
                                  confidence="high") if term else
                           Choice(how=answer if answer == "unsure" else "none",
                                  because="none fits"))
        return choices


class OlsTest(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.ols = Ols(saved_ols(self.asked))

    def test_both_searches_are_made_and_each_term_says_which_found_it(self):
        found = self.ols.search("envo", "freshwater river")
        first = found.terms[0]
        self.assertEqual((first.curie, first.label), ("ENVO:01001910",
                                                      "freshwater river ecosystem"))
        self.assertEqual(first.found_by, ("lexical", "dense"))
        self.assertIsNotNone(first.score)
        urls = [url for url, _ in self.asked]
        self.assertIn(f"{Ols.API}/search", urls)
        self.assertIn(f"{Ols.API}/v2/ontologies/envo/classes/llm_search", urls)
        dense = next(p for u, p in self.asked if u.endswith("llm_search"))
        self.assertEqual((dense["model"], dense["isDefiningOntology"]),
                         ("llama-embed-nemotron-8b_pca512", "true"))

    def test_a_branch_keeps_only_the_terms_under_it(self):
        found = self.ols.search("envo", "freshwater river", BIOME)
        self.assertEqual(found.terms[0].label, "freshwater river biome")
        self.assertNotIn("freshwater river ecosystem", [t.label for t in found.terms])
        self.assertTrue(all("biome" in t.label or "zone" in t.label or t.found_by == ("lexical",)
                            for t in found.terms))
        lexical = next(p for u, p in self.asked if u.endswith("/search"))
        self.assertEqual(lexical["allChildrenOf"], "http://purl.obolibrary.org/obo/ENVO_00000428")

    def test_the_release_is_the_edition(self):
        edition = self.ols.edition("envo")
        self.assertEqual(edition.label, "ENVO 2026-10-23")
        self.assertTrue(edition.key.endswith("releases/2026-10-23/envo.owl"))

    def test_one_search_failing_is_said_and_the_other_answers(self):
        saved = saved_ols()

        def fetch(url, params):
            if url.endswith("/search"):
                raise RegistryUnavailable(f"{url} replied 500 Internal Server Error")
            return saved(url, params)

        found = Ols(fetch).search("uo", "ppm")
        self.assertEqual(found.terms[0].label, "parts per million")
        self.assertIn("lexical search:", found.problems[0])

    def test_both_failing_is_unavailable(self):
        with self.assertRaisesRegex(RegistryUnavailable, "no network"):
            Ols(unreachable_ols()).search("uo", "ppm")


class ExactTest(unittest.TestCase):
    def test_a_label_or_a_synonym_written_alike_is_the_term(self):
        ols = Ols(saved_ols())
        self.assertEqual(exact("meter", ols.search("uo", "meter").terms).curie, "UO:0000008")
        self.assertEqual(exact("PPM", ols.search("uo", "ppm").terms).curie, "UO:0000169")

    def test_a_value_no_label_is_has_no_exact_term(self):
        ols = Ols(saved_ols())
        self.assertIsNone(exact("°C", ols.search("uo", "°C").terms))
        self.assertIsNone(exact("freshwater river",
                                ols.search("envo", "freshwater river", BIOME).terms))


class LinkingTest(unittest.TestCase):
    """The external lookup, linking a record's values to the terms of its vocabularies."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "standard.yaml").write_text(STANDARD)
        self.standard = str(self.dir / "standard.yaml")
        self.asked = []

    def _record(self, **values) -> MetadataRecord:
        record = MetadataRecord("terms_test", {
            path: FieldValue(path, value=values.get(path), assurance="high", match="high",
                             status="filled" if values.get(path) is not None else "not_stated",
                             citation=f"data.csv::{path}", support="computed")
            for path in ("realm_general", "realm_specific", "elevation_unit", "depth_unit",
                         "oxygen_units", "carbon_dioxide_units", "temperature_units")
        })
        return record

    def _link(self, chooser=None, fetch=None, **values):
        record = self._record(**values)
        lookups = look_up_record(record, {}, self.standard,
                                 ols=Ols(fetch or saved_ols(self.asked)), chooser=chooser)
        return lookups, final_record(record, lookups)

    def test_a_label_or_synonym_written_alike_links_without_a_model(self):
        chooser = Scripted({})
        lookups, final = self._link(chooser, elevation_unit="meter",
                                    carbon_dioxide_units="ppm")
        meter = lookups.fields["elevation_unit"]
        self.assertEqual((meter.outcome, _uris(meter.identifier)),
                         ("linked", ["http://purl.obolibrary.org/obo/UO_0000008"]))
        self.assertEqual((meter.found.support, meter.found.assurance), (LOOKED_UP, "high"))
        self.assertIn("'meter' → meter (UO:0000008), its label or a synonym", meter.note)
        self.assertEqual(lookups.fields["carbon_dioxide_units"].found.value, "parts per million")
        # The record keeps the value as the files state it, with the term's IRI.
        self.assertEqual(final.values["carbon_dioxide_units"].value, "ppm")
        self.assertEqual(_uris(final.values["carbon_dioxide_units"].identifier),
                         ["http://purl.obolibrary.org/obo/UO_0000169"])
        self.assertEqual(chooser.asked, [])
        # A term is kept by its IRI and id, with the release of the ontology it was in.
        [entry] = meter.identifier
        self.assertEqual((entry.registry, entry.curie, entry.name),
                         ("UO", "UO:0000008", "meter"))
        self.assertTrue(entry.release.startswith("UO "), entry.release)
        self.assertTrue(entry.looked_up)

    def test_a_term_the_model_chooses_is_graded_medium_and_keeps_every_candidate(self):
        chooser = Scripted({"freshwater river": "freshwater river biome",
                            "°C": "degree Celsius"})
        lookups, final = self._link(chooser, realm_general="freshwater river",
                                    temperature_units="°C")
        realm = lookups.fields["realm_general"]
        self.assertEqual(realm.outcome, "linked")
        self.assertEqual(_uris(realm.identifier), ["http://purl.obolibrary.org/obo/ENVO_01000253"])
        self.assertEqual((realm.found.support, realm.found.assurance), (CLASSIFIED, "medium"))
        self.assertIn("chosen by the term chooser from", realm.note)
        chosen = [e for e in realm.entries if e["status"] == "chosen"]
        self.assertEqual([e["id"] for e in chosen], ["ENVO:01000253"])
        self.assertGreater(len(realm.entries), 1)
        self.assertTrue(all(e["registry"] == "ENVO 2026-10-23" for e in realm.entries))
        self.assertEqual(final.values["realm_general"].lookup, "linked")
        self.assertEqual(lookups.fields["temperature_units"].found.value, "degree Celsius")

    def test_a_value_no_candidate_names_is_not_found_its_candidates_kept(self):
        lookups, final = self._link(Scripted({}), oxygen_units="kPa")
        kpa = lookups.fields["oxygen_units"]
        self.assertEqual((kpa.outcome, _uris(kpa.identifier)), ("not_found", []))
        self.assertIn("'kPa': no candidate names it", kpa.note)
        self.assertTrue(kpa.entries)
        self.assertEqual(final.values["oxygen_units"].value, "kPa")

    def test_without_a_model_nothing_beyond_an_exact_match_is_linked(self):
        lookups, _ = self._link(NoChooser(), realm_general="freshwater river",
                                elevation_unit="meter")
        self.assertEqual(lookups.fields["elevation_unit"].outcome, "linked")
        realm = lookups.fields["realm_general"]
        self.assertEqual(realm.outcome, "several")
        self.assertIn("no model to choose among them", realm.note)

    def test_a_choice_the_model_was_unsure_of_is_not_acted_on(self):
        lookups, _ = self._link(Scripted({"freshwater river": "unsure"}),
                                realm_general="freshwater river")
        self.assertEqual(lookups.fields["realm_general"].outcome, "several")

    def test_without_the_branch_a_term_written_alike_is_taken_before_any_model(self):
        chooser = Scripted({})
        lookups, _ = self._link(chooser, realm_specific="freshwater river")
        self.assertEqual(_uris(lookups.fields["realm_specific"].identifier),
                         ["http://purl.obolibrary.org/obo/ENVO_01000297"])
        self.assertEqual(chooser.asked, [])

    def test_a_value_two_fields_give_is_searched_once(self):
        self._link(Scripted({}), elevation_unit="meter", depth_unit="meter")
        dense = [p["q"] for u, p in self.asked if u.endswith("llm_search")]
        self.assertEqual(dense.count("meter"), 1)

    def test_each_search_is_evidence_with_the_release(self):
        lookups, _ = self._link(Scripted({}), elevation_unit="meter")
        [entry] = [e for e in lookups.evidence if e["tool"] == "search_terms"]
        self.assertEqual((entry["resource"], entry["args"]["query"]), ("ols:uo", "meter"))
        self.assertTrue(entry["args"]["edition"].endswith("uo.owl"))
        self.assertEqual(lookups.fields["elevation_unit"].found.evidence, [entry["id"]])

    def test_ols_out_of_reach_says_the_link_was_not_made(self):
        lookups, _ = self._link(Scripted({}), fetch=unreachable_ols(),
                                elevation_unit="meter")
        meter = lookups.fields["elevation_unit"]
        self.assertEqual(meter.outcome, "not_made")
        self.assertIn("could not be made", meter.note)

    def test_a_field_with_no_value_asks_nothing(self):
        lookups, _ = self._link(Scripted({}))
        self.assertEqual({f.outcome for f in lookups.fields.values()}, {"not_made"})
        self.assertEqual(self.asked, [])

    def test_the_lookups_round_trip(self):
        from metasource.external_lookup import ExternalLookups

        lookups, _ = self._link(Scripted({"°C": "degree Celsius"}), temperature_units="°C")
        again = ExternalLookups.load(lookups.save(self.dir / "lookups.json"))
        self.assertEqual(again.to_dict(), lookups.to_dict())


class TermChooserTest(unittest.TestCase):
    """The model's choice, refereed."""

    def setUp(self):
        spec = {s.path: s for s in read_standard(self._standard()).fields}
        ols = Ols(saved_ols())
        self.ask = TermAsk(spec["realm_specific"], "freshwater river", "ENVO",
                           ols.search("envo", "freshwater river"))

    def _standard(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "standard.yaml").write_text(STANDARD)
        return str(folder / "standard.yaml")

    def _chosen(self, reply):
        return LLMTermChooser(lambda prompt: reply).choose_all([self.ask])[0]

    def test_the_prompt_shows_the_field_its_note_and_each_candidate(self):
        prompt = prompt_for([self.ask])
        self.assertIn("v1: 'freshwater river', in ENVO", prompt)
        self.assertIn("- realm_specific (Optional[str]) — specific details of the habitat",
                      prompt)
        self.assertIn("Note: The habitat the animals were collected in.", prompt)
        self.assertIn("t2: freshwater river biome (ENVO:01000253)", prompt)
        self.assertIn("definition: A freshwater river ecosystem", prompt)
        self.assertEqual(role("term_chooser").prompt.split("{values}")[0][:40], prompt[:40])

    def test_a_candidate_chosen_with_confidence_is_the_term(self):
        choice = self._chosen(json.dumps({"v1": {"choice": "t2", "because": "the biome",
                                                 "confidence": "medium"}}))
        self.assertEqual((choice.how, choice.term.curie), ("chosen", "ENVO:01000253"))

    def test_what_is_not_acted_on(self):
        for reply, how, said in (
            ({"v1": {"choice": "t2", "confidence": "low"}}, "unsure", "low confidence"),
            ({"v1": {"choice": "t99", "confidence": "high"}}, "unsure", "not a candidate"),
            ({"v1": {"choice": "none", "because": "a river is no realm"}}, "none", "no realm"),
            ({}, "unsure", "gave no answer"),
            ("not json", "unsure", "not JSON"),
        ):
            with self.subTest(reply=reply):
                choice = self._chosen(reply if isinstance(reply, str) else json.dumps(reply))
                self.assertIsNone(choice.term)
                self.assertEqual(choice.how, how)
                self.assertIn(said, choice.because)


if __name__ == "__main__":
    unittest.main()

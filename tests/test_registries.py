"""Tests for the registry clients (metasource/registries/), on saved replies.

A client asks one fixed query and says what came back: one record, several, or none.
What is worth testing is that it never turns several into one, that every query of a
run is answered from the same edition, and that a registry out of reach is said to be.
"""

import unittest
import urllib.error
from unittest import mock

from registry_replies import NCBI_UPDATED, RELEASE_KEY, RELEASE_LABEL, saved_replies

from metasource.registries import (
    REGISTRIES,
    CatalogueOfLife,
    GeoNames,
    NcbiTaxonomy,
    RegistryUnavailable,
    fetch_text,
    open_registries,
)


class CatalogueOfLifeTest(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.client = CatalogueOfLife(saved_replies(self.asked))

    def test_the_edition_is_the_latest_release_by_its_own_key(self):
        edition = self.client.edition()
        self.assertEqual((edition.label, edition.key), (RELEASE_LABEL, RELEASE_KEY))
        self.assertEqual(edition.issued, "2026-10-14")
        self.assertEqual(edition.doi, "10.48580/dgzh4")

    def test_a_name_is_matched_in_that_release_and_the_release_asked_once(self):
        self.client.look_up("Gammarus duebeni")
        self.client.look_up("Baetis rhodani")
        urls = [url for url, _ in self.asked]
        self.assertEqual(urls.count(f"{CatalogueOfLife.API}/dataset/3LR"), 1)
        self.assertEqual(
            urls[1:], [f"{CatalogueOfLife.API}/dataset/{RELEASE_KEY}/match/nameusage"] * 2
        )
        self.assertEqual(self.asked[1][1], {"q": "Gammarus duebeni", "verbose": "true"})

    def test_a_matched_name_is_one_record_with_the_ranks_above_it(self):
        answer = self.client.look_up("Gammarus duebeni")
        self.assertEqual(len(answer.records), 1)
        record = answer.records[0]
        self.assertEqual(record.id, "6JWXK")
        self.assertEqual(
            {rank: record.parts[rank] for rank in ("genus", "family", "order", "class", "phylum")},
            {"genus": "Gammarus", "family": "Gammaridae", "order": "Amphipoda",
             "class": "Malacostraca", "phylum": "Arthropoda"},
        )
        self.assertEqual(record.parts["taxon_id"], "6JWXK")

    def test_each_rank_keeps_its_own_entry_and_each_entry_is_a_link(self):
        record = self.client.look_up("Gammarus duebeni").records[0]
        self.assertEqual((record.ids["name"], record.ids["genus"], record.ids["family"]),
                         ("6JWXK", "7P34G", "9J9GM"))
        self.assertEqual(CatalogueOfLife.link("7P34G"),
                         "https://www.catalogueoflife.org/data/taxon/7P34G")
        self.assertEqual(record.accepted, "")

    def test_a_synonym_is_the_record_matched_with_its_accepted_names_ranks(self):
        # The matcher names two more records beside the one it matched; it matched one.
        answer = self.client.look_up("Asellus aquaticus")
        self.assertEqual([r.id for r in answer.records], ["C5LSS"])
        self.assertEqual(answer.records[0].status, "synonym")
        self.assertEqual(answer.records[0].accepted, "Asellus (Asellus) aquaticus aquaticus")
        self.assertEqual(answer.records[0].parts["genus"], "Asellus")
        self.assertEqual(answer.records[0].parts["family"], "Asellidae")

    def test_an_ambiguous_name_is_every_record_it_names(self):
        answer = self.client.look_up("Morus")
        self.assertEqual(answer.match, "ambiguous")
        self.assertEqual([r.id for r in answer.records], ["5VCQ", "5VCR"])
        self.assertEqual({r.parts["family"] for r in answer.records}, {"Moraceae", "Sulidae"})
        # A record that is a genus is its own genus.
        self.assertEqual({r.parts["genus"] for r in answer.records}, {"Morus"})

    def test_a_name_no_record_has_is_no_record(self):
        answer = self.client.look_up("Notaname fictitius")
        self.assertEqual((answer.match, answer.records), ("none", ()))

    def test_a_reply_that_names_no_release_is_unavailable(self):
        client = CatalogueOfLife(lambda url, params: '{"error": "busy"}')
        with self.assertRaisesRegex(RegistryUnavailable, "which release"):
            client.look_up("Gammarus duebeni")


class NcbiTaxonomyTest(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.client = NcbiTaxonomy(saved_replies(self.asked), spacing=0)

    def test_the_edition_is_when_the_database_was_last_updated(self):
        edition = self.client.edition()
        self.assertEqual((edition.label, edition.key, edition.issued),
                         ("updated 2026-10-23", NCBI_UPDATED, "2026-10-23"))

    def test_a_taxon_s_authorship_is_its_authority_without_its_name(self):
        [record] = self.client.look_up("Gammarus duebeni").records
        self.assertEqual(record.authorship["name"], "Lilljeborg, 1852")
        # NCBI names no authority for the ranks above.
        self.assertNotIn("genus", record.authorship)

    def test_a_name_is_searched_as_a_scientific_name_and_its_records_fetched(self):
        answer = self.client.look_up("Gammarus duebeni")
        searched = next(params for url, params in self.asked if url.endswith("esearch.fcgi"))
        self.assertEqual(searched["term"], '"Gammarus duebeni"[Scientific Name]')
        self.assertTrue(all(params["tool"] == "metasource" for _, params in self.asked))
        [record] = answer.records
        self.assertEqual(record.id, "178002")
        self.assertEqual(
            {rank: record.parts[rank] for rank in ("kingdom", "phylum", "class", "order",
                                                    "family", "genus")},
            {"kingdom": "Metazoa", "phylum": "Arthropoda", "class": "Malacostraca",
             "order": "Amphipoda", "family": "Gammaridae", "genus": "Gammarus"},
        )

    def test_each_rank_keeps_its_own_entry_and_each_entry_is_a_link(self):
        record = self.client.look_up("Asellus aquaticus").records[0]
        self.assertEqual((record.ids["name"], record.ids["genus"], record.ids["family"]),
                         ("92525", "92524", "63227"))
        self.assertEqual(NcbiTaxonomy.link("92524"),
                         "http://purl.obolibrary.org/obo/NCBITaxon_92524")

    def test_a_name_several_taxa_have_is_every_one_of_them(self):
        answer = self.client.look_up("Morus")
        self.assertEqual([r.id for r in answer.records], ["37577", "3497"])
        self.assertEqual({r.parts["family"] for r in answer.records}, {"Sulidae", "Moraceae"})
        self.assertEqual({r.parts["genus"] for r in answer.records}, {"Morus"})

    def test_a_name_no_taxon_has_is_no_record_and_nothing_is_fetched(self):
        self.assertEqual(self.client.look_up("Notaname fictitius").records, ())
        self.assertFalse(any(url.endswith("efetch.fcgi") for url, _ in self.asked))

    def test_requests_are_spaced(self):
        import time

        sent = []
        client = NcbiTaxonomy(lambda url, params: sent.append(time.monotonic())
                              or saved_replies()(url, params), spacing=0.05)
        client.look_up("Gammarus duebeni")
        self.assertEqual(len(sent), 3)
        self.assertTrue(all(b - a >= 0.045 for a, b in zip(sent, sent[1:])))

    def test_a_reply_that_is_not_an_answer_is_unavailable(self):
        client = NcbiTaxonomy(lambda url, params: "<html>busy</html>", spacing=0)
        with self.assertRaisesRegex(RegistryUnavailable, "not JSON"):
            client.look_up("Gammarus duebeni")


class GeoNamesTest(unittest.TestCase):
    def setUp(self):
        import datetime

        self.asked = []
        self.client = GeoNames(saved_replies(self.asked), today=lambda: datetime.date(2026, 10, 28))

    def test_a_country_is_its_entry_with_its_continent_s_own(self):
        [record] = self.client.look_up("Chile").records
        self.assertEqual((record.id, record.name), ("3895114", "Chile"))
        self.assertEqual((record.parts["continent"], record.ids["continent"]),
                         ("South America", "6255150"))
        self.assertEqual(GeoNames.link(record.id), "https://sws.geonames.org/3895114/")

    def test_a_country_is_found_by_its_codes_and_its_name_written_otherwise(self):
        for query in ("the netherlands", "Netherlands", "NL", "NLD"):
            with self.subTest(query=query):
                self.assertEqual([r.id for r in self.client.look_up(query).records],
                                 ["2750405"])
        self.assertEqual(self.client.look_up("United States of America").records[0].id,
                         "6252001")

    def test_a_place_that_is_no_country_matches_nothing(self):
        answer = self.client.look_up("Lesina_Italy")
        self.assertEqual((answer.records, answer.match), ((), "none"))

    def test_the_list_is_read_once_and_its_edition_says_when_and_what(self):
        self.client.look_up("Chile")
        self.client.look_up("Italy")
        self.assertEqual(len(self.asked), 1)
        edition = self.client.edition()
        self.assertEqual((edition.label, edition.issued),
                         ("country list read 2026-10-28", "2026-10-28"))
        self.assertTrue(edition.key.startswith("sha256:"))

    def test_a_reply_with_no_country_is_unavailable(self):
        with self.assertRaisesRegex(RegistryUnavailable, "held no country"):
            GeoNames(lambda url, params: "# nothing here\n").look_up("Chile")


class FetchTest(unittest.TestCase):
    def test_no_network_is_unavailable_and_says_why(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=urllib.error.URLError("no route to host")):
            with self.assertRaisesRegex(RegistryUnavailable, "could not be reached: no route"):
                fetch_text("https://registry.invalid/x", {"q": "a"})

    def test_an_error_reply_is_unavailable_with_its_status(self):
        error = urllib.error.HTTPError("https://registry.invalid/x", 503, "Unavailable", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(RegistryUnavailable, "503"):
                fetch_text("https://registry.invalid/x", {})


class RegistryListTest(unittest.TestCase):
    def test_every_registry_opens_with_the_fetch_given(self):
        opened = open_registries(saved_replies())
        self.assertEqual(set(opened), set(REGISTRIES))
        self.assertEqual(opened["catalogue_of_life"].edition().key, RELEASE_KEY)


if __name__ == "__main__":
    unittest.main()

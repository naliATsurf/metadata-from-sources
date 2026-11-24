"""Tests for external lookup (metasource/external_lookup/).

A record's values are asked of the registries its standard names — on saved replies
here, never the network: a value is linked to the entry it names, and a field taking a
part of that entry is filled where the record is empty and checked where it is not.
What is worth testing is what a lookup will not do: change the record, overwrite what
it states, give some names' answers as if they were all, resolve a name that matches
several records to one, or grade a value above the one it started from.
"""

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from registry_replies import (
    NCBI_UPDATED,
    RELEASE_KEY,
    both_registries,
    catalogue_of_life,
    saved_replies,
    unreachable,
)

from metasource.extract import LOOKED_UP, FieldValue, MetadataRecord
from metasource.external_lookup import ExternalLookups, final_record, look_up_record
from metasource.registries import CatalogueOfLife, NcbiTaxonomy

STANDARD = """
name: lookup_test
groups:
  taxonomy: The taxonomic hierarchy of the species recorded
fields:
  species:
    type: list[str]
    description: The scientific name of every species recorded
    group: taxonomy
    link_to: catalogue_of_life
  genera:
    type: list[str]
    required: true
    description: The genus of every species recorded
    group: taxonomy
    fill_from: {field: species, take: genus}
  families:
    type: list[str]
    description: The family of every species recorded
    fill_from: {field: species, take: family}
  family:
    type: str
    description: The family the species recorded belong to
    fill_from: {field: species, take: family}
  notes:
    type: str
    description: Anything else
"""

COL = "https://www.catalogueoflife.org/data/taxon/"


def _uris(entries):
    """The persistent URIs of the entries values are linked to."""
    return [entry.uri for entry in entries]


class _LookingUp(unittest.TestCase):
    """Look up a record whose species the files gave, its other fields as ``stated``."""
    #: The standard the record was extracted for, and the registries a run is given.
    STANDARD = STANDARD
    REGISTRIES = staticmethod(catalogue_of_life)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "standard.yaml").write_text(self.STANDARD)
        self.standard = str(self.dir / "standard.yaml")
        self.asked = []

    def _record(self, species, *, assurance="high", **stated) -> MetadataRecord:
        """A record whose ``species`` the files gave (none when ``None``), graded
        ``assurance``, and whose other fields hold ``stated``, or nothing."""
        values = {"species": FieldValue(
            "species", group="taxonomy", value=species,
            status="filled" if species else "not_stated", citation="taxa.csv::species",
            match=assurance, support="computed", assurance=assurance,
            considered=[{"value": species, "role": "chosen"}] if species else [],
            evidence=["ev-1"] if species else [],
        )}
        for spec in ("genera", "families", "family", "notes"):
            value = stated.get(spec)
            values[spec] = FieldValue(
                spec, value=value, status="filled" if value is not None else "not_stated",
                required=spec == "genera", group="taxonomy" if spec == "genera" else None,
                reason="" if value is not None else "nothing in the bundle answers this field",
                assurance="high" if value is not None else "none",
            )
        return MetadataRecord("lookup_test", values)

    def _look_up(self, species, *, assurance="high", fetch=None, **stated):
        """The lookups made about the record, and the final record they make."""
        record = self._record(species, assurance=assurance, **stated)
        lookups = look_up_record(record, self.REGISTRIES(fetch or saved_replies(self.asked)),
                                 self.standard)
        return lookups, final_record(record, lookups)

    def _matches_asked(self):
        return [params["q"] for url, params in self.asked if url.endswith("/nameusage")]


class LookupTest(_LookingUp):
    # -- link ------------------------------------------------------------------------

    def test_a_value_is_linked_to_the_entry_it_names(self):
        lookups, final = self._look_up(["Gammarus duebeni"])
        species = lookups.fields["species"]
        self.assertEqual((species.outcome, _uris(species.identifier)), ("linked", [COL + "6JWXK"]))
        # The record's value is kept as the files gave it, now with its identifier.
        self.assertEqual(final.values["species"].value, ["Gammarus duebeni"])
        self.assertEqual(final.values["species"].citation, "taxa.csv::species")
        self.assertEqual(_uris(final.values["species"].identifier), [COL + "6JWXK"])

    def test_a_linked_entry_keeps_what_finds_it_again_and_tells_it_apart(self):
        import datetime

        from metasource.extract import FieldValue
        from metasource.registries import LinkedEntry

        lookups, final = self._look_up(["Gammarus duebeni"])
        [entry] = final.values["species"].identifier
        self.assertEqual(entry.to_dict(), {
            "registry": "Catalogue of Life", "id": "6JWXK", "curie": "col:6JWXK",
            "uri": COL + "6JWXK", "name": "Gammarus duebeni",
            "authorship": "Lilljeborg, 1852", "status": "accepted", "release": "COL26.10",
            "release_doi": "10.48580/dgzh4",
            "frozen": "https://www.checklistbank.org/dataset/316595/taxon/6JWXK",
            "looked_up": datetime.date.today().isoformat(),
        })
        # A rank above is an entry of its own, with its own authorship; its status is the
        # species record's, not its own.
        [family] = lookups.fields["family"].identifier
        self.assertEqual((family.curie, family.name, family.authorship, family.status),
                         ("col:9J9GM", "Gammaridae", "Latreille, 1802", ""))
        # Read back as saved, and a record saved with bare links reads as their links.
        saved = final.values["species"].to_dict()
        self.assertEqual(FieldValue.from_dict(saved).identifier, [entry])
        old = FieldValue.from_dict({**saved, "identifier": [COL + "6JWXK"]})
        self.assertEqual(old.identifier, [LinkedEntry("", "", "", COL + "6JWXK", "")])
        self.assertEqual(str(old.identifier[0]), COL + "6JWXK")

    def test_a_synonym_is_linked_and_says_what_it_is_a_synonym_of(self):
        species = self._look_up(["Asellus aquaticus"])[0].fields["species"]
        self.assertEqual(species.outcome, "linked")
        self.assertIn("holds 'Asellus aquaticus' as a synonym of "
                      "'Asellus (Asellus) aquaticus aquaticus'", species.note)
        self.assertEqual(species.entries[0]["status"], "synonym")

    def test_a_name_naming_several_entries_is_linked_to_none(self):
        species = self._look_up(["Morus"])[0].fields["species"]
        self.assertEqual((species.outcome, _uris(species.identifier)), ("several", []))
        self.assertIn("'Morus' names 2 entries in Catalogue of Life COL26.10 (5VCQ, 5VCR)",
                      species.note)

    # -- fill ------------------------------------------------------------------------

    def test_an_empty_field_is_filled_from_the_registrys_record(self):
        lookups, final = self._look_up(["Asellus aquaticus", "Gammarus duebeni"])
        genera = final.values["genera"]
        self.assertEqual((genera.status, genera.value), ("filled", ["Asellus", "Gammarus"]))
        self.assertEqual((genera.support, genera.lookup), (LOOKED_UP, "added"))
        # It cites the registry and its edition, each query, and the record it found.
        self.assertEqual(
            genera.citation,
            "Catalogue of Life COL26.10: Asellus aquaticus (C5LSS), Gammarus duebeni (6JWXK)",
        )
        # Each genus is its own entry, not the species'.
        self.assertEqual(_uris(genera.identifier), [COL + "7NPTT", COL + "7P34G"])
        # A required field the registries filled is no longer a gap.
        self.assertNotIn("genera", [gap.field for gap in final.gaps])

    def test_each_value_keeps_the_property_its_field_is_in(self):
        final = self._look_up(["Gammarus duebeni"])[1]
        self.assertEqual((final.values["species"].group, final.values["genera"].group,
                          final.values["family"].group), ("taxonomy", "taxonomy", None))

    def test_the_lookups_keep_each_answer_as_evidence(self):
        lookups = self._look_up(["Gammarus duebeni"])[0]
        genera = lookups.fields["genera"].found
        entries = [e for e in lookups.evidence if e["id"] in genera.evidence]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual((entry["tool"], entry["resource"]), ("look_up", "catalogue_of_life"))
        self.assertEqual(entry["args"], {"query": "Gammarus duebeni", "edition": RELEASE_KEY})
        self.assertEqual([r["id"] for r in entry["result"]["records"]], ["6JWXK"])
        self.assertEqual(entry["result"]["edition"]["label"], "COL26.10")

    def test_a_lookup_is_graded_no_higher_than_the_value_it_starts_from(self):
        genera = self._look_up(["Gammarus duebeni"], assurance="medium")[1].values["genera"]
        self.assertEqual((genera.match, genera.assurance), ("medium", "medium"))

    def test_each_name_is_asked_once_a_run_whichever_fields_take_it(self):
        lookups, final = self._look_up(["Asellus aquaticus", "Gammarus duebeni"])
        self.assertEqual(self._matches_asked(), ["Asellus aquaticus", "Gammarus duebeni"])
        self.assertEqual(final.values["families"].value, ["Asellidae", "Gammaridae"])
        entry = next(e for e in lookups.evidence if e["args"].get("query") == "Gammarus duebeni")
        self.assertEqual([use["field"] for use in entry["used_by"]],
                         ["species", "genera", "families", "family"])

    def test_a_field_taking_one_value_varies_over_the_names_it_is_asked_about(self):
        family = self._look_up(["Asellus aquaticus", "Gammarus duebeni"])[1].values["family"]
        self.assertEqual((family.status, family.value), ("varies", ["Asellidae", "Gammaridae"]))

    def test_each_value_cites_the_query_that_gave_it_not_every_query(self):
        lookups = self._look_up(["Asellus aquaticus", "Gammarus duebeni", "Morus"])[0]
        query = {e["id"]: e["args"]["query"] for e in lookups.evidence if e["tool"] == "look_up"}
        cited = {c["value"]: [query[i] for i in c["evidence"]]
                 for c in lookups.fields["family"].found.considered}
        self.assertEqual(cited, {
            "Asellidae": ["Asellus aquaticus"], "Gammaridae": ["Gammarus duebeni"],
            "Moraceae": ["Morus"], "Sulidae": ["Morus"],
        })

    # -- check -----------------------------------------------------------------------

    def test_a_stated_value_the_registry_gives_too_is_the_same_and_linked(self):
        lookups, final = self._look_up(["Gammarus duebeni"], family="gammaridae")
        self.assertEqual(lookups.fields["family"].outcome, "confirmed")
        family = final.values["family"]
        # The record's value stands, as the files state it, with its entry.
        self.assertEqual((family.value, family.lookup, _uris(family.identifier)),
                         ("gammaridae", "confirmed", [COL + "9J9GM"]))
        # A run saved before called it the same.
        from metasource.external_lookup import LookedUpField
        saved = {**lookups.fields["family"].to_dict(), "outcome": "same"}
        self.assertEqual(LookedUpField.from_dict(saved).outcome, "confirmed")
        self.assertEqual(type(family).from_dict({**family.to_dict(), "lookup": "same"}).lookup,
                         "confirmed")

    def test_a_stated_value_the_registry_does_not_give_is_flagged_never_overwritten(self):
        lookups, final = self._look_up(["Gammarus duebeni"], family="Talitridae")
        family = final.values["family"]
        self.assertEqual((family.value, family.lookup, _uris(family.identifier)),
                         ("Talitridae", "differs", []))
        self.assertIn("gives Gammaridae", family.lookup_note)
        self.assertEqual(lookups.fields["family"].stated, "Talitridae")

    # -- what a lookup will not do ---------------------------------------------------

    def test_the_record_looked_up_is_not_changed(self):
        record = self._record(["Gammarus duebeni"])
        before = record.to_dict()
        look_up_record(record, catalogue_of_life(saved_replies()), self.standard)
        self.assertEqual(record.to_dict(), before)

    def test_a_field_not_looked_up_is_the_extracted_one_without_its_working(self):
        record = self._record(["Gammarus duebeni"], notes="kept in jars")
        final = final_record(record)
        self.assertEqual(final.values["notes"].value, "kept in jars")
        self.assertEqual((final.values["species"].considered, final.values["species"].evidence),
                         ([], []))
        self.assertEqual(final.evidence, [])
        self.assertEqual(final.values["species"].lookup, "")
        # With nothing looked up, the required field is still a gap.
        self.assertIn("genera", [gap.field for gap in final.gaps])

    def test_a_registry_out_of_reach_says_the_lookup_was_not_made_and_is_asked_once(self):
        lookups = self._look_up(["Gammarus duebeni"], fetch=unreachable(self.asked))[0]
        genera = lookups.fields["genera"]
        self.assertEqual((genera.outcome, genera.found.value), ("not_made", None))
        self.assertIn("could not be made", genera.note)
        self.assertIn("no network", genera.note)
        self.assertEqual(len(self.asked), 1)

    def test_a_name_no_record_has_gives_nothing_for_any_name(self):
        lookups, final = self._look_up(["Gammarus duebeni", "Notaname fictitius"])
        genera = lookups.fields["genera"]
        self.assertEqual((genera.outcome, final.values["genera"].value), ("not_found", None))
        self.assertIn("'Notaname fictitius' matches no record in Catalogue of Life COL26.10",
                      genera.note)
        self.assertEqual(lookups.fields["species"].outcome, "not_found")

    def test_a_name_matching_records_that_differ_is_never_resolved_to_one(self):
        lookups, final = self._look_up(["Morus"])
        # The two records agree on the genus, so that is its value.
        self.assertEqual(final.values["genera"].value, ["Morus"])
        # A field taking one value varies over their families.
        family = final.values["family"]
        self.assertEqual((family.status, family.value), ("varies", ["Moraceae", "Sulidae"]))
        self.assertIn("Morus (5VCQ, 5VCR) holds 2 values", lookups.fields["family"].found.reason)
        # A field taking several cannot list them without choosing a record.
        families = lookups.fields["families"]
        self.assertEqual((families.outcome, final.values["families"].value), ("several", None))
        self.assertIn("the lookup does not choose one", families.note)

    def test_a_field_with_no_value_to_look_up_asks_nothing(self):
        lookups = self._look_up(None)[0]
        self.assertEqual({f.outcome for f in lookups.fields.values()}, {"not_made"})
        self.assertIn("species has no value to look up", lookups.fields["genera"].note)
        self.assertEqual(self.asked, [])

    def test_the_lookups_and_the_final_record_round_trip(self):
        lookups, final = self._look_up(["Gammarus duebeni"], family="Talitridae")
        again = ExternalLookups.load(lookups.save(self.dir / "external_lookups.json"))
        self.assertEqual(again.to_dict(), lookups.to_dict())
        read = MetadataRecord.load(final.save(self.dir / "record.json"))
        self.assertEqual(read.values["genera"].to_dict(), final.values["genera"].to_dict())
        self.assertEqual(read.values["family"].lookup, "differs")


PREFERRING = STANDARD.replace(
    "link_to: catalogue_of_life", "link_to: [catalogue_of_life, ncbi_taxonomy]")


class PreferenceTest(LookupTest):
    """Two registries in order: each name is asked of the preferred one, and of the
    other only when the preferred holds no record for it, or cannot be asked."""

    STANDARD = PREFERRING
    REGISTRIES = staticmethod(both_registries)

    def _asked_of(self, registry):
        return [url for url, _ in self.asked if url.startswith(registry.API)]

    def test_the_preferred_registry_answers_and_the_other_is_not_asked(self):
        genera = self._look_up(["Gammarus duebeni"])[1].values["genera"]
        self.assertEqual(genera.value, ["Gammarus"])
        self.assertTrue(genera.citation.startswith("Catalogue of Life COL26.10"))
        self.assertEqual(self._asked_of(NcbiTaxonomy), [])

    def test_a_name_the_preferred_does_not_hold_is_asked_of_the_next(self):
        saved = saved_replies(self.asked)

        def fetch(url, params):
            # Catalogue of Life holding no record for Gammarus duebeni.
            if url.startswith(CatalogueOfLife.API) and params.get("q") == "Gammarus duebeni":
                params = {**params, "q": "Notaname fictitius"}
            return saved(url, params)

        lookups, final = self._look_up(["Asellus aquaticus", "Gammarus duebeni"], fetch=fetch)
        genera = final.values["genera"]
        self.assertEqual(genera.value, ["Asellus", "Gammarus"])
        self.assertEqual(genera.citation,
                         "Catalogue of Life COL26.10: Asellus aquaticus (C5LSS); "
                         "NCBI Taxonomy updated 2026-10-23: Gammarus duebeni (178002)")
        self.assertEqual(_uris(genera.identifier), [
            COL + "7NPTT", "http://purl.obolibrary.org/obo/NCBITaxon_45625"])
        # NCBI keeps no releases: its entry is as it stood the day it was looked up.
        ncbi = genera.identifier[1]
        self.assertEqual((ncbi.registry, ncbi.curie, ncbi.name, ncbi.release, ncbi.frozen),
                         ("NCBI Taxonomy", "NCBITaxon:45625", "Gammarus", "", ""))
        self.assertTrue(ncbi.looked_up)
        entry = next(e for e in lookups.evidence if e["resource"] == "ncbi_taxonomy")
        self.assertEqual(entry["args"], {"query": "Gammarus duebeni", "edition": NCBI_UPDATED})
        self.assertEqual(final.values["family"].value, ["Asellidae", "Gammaridae"])

    def test_the_next_registry_answers_when_the_preferred_cannot_be_asked(self):
        genera = self._look_up(["Gammarus duebeni"], fetch=unreachable(
            self.asked, only=CatalogueOfLife.API))[1].values["genera"]
        self.assertEqual(genera.value, ["Gammarus"])
        self.assertTrue(genera.citation.startswith("NCBI Taxonomy updated 2026-10-23"))
        # Catalogue of Life is tried once a run, not once a field.
        self.assertEqual(len(self._asked_of(CatalogueOfLife)), 1)

    def test_a_name_matching_several_records_is_an_answer_not_a_reason_to_ask_on(self):
        family = self._look_up(["Morus"])[1].values["family"]
        self.assertEqual((family.status, family.value), ("varies", ["Moraceae", "Sulidae"]))
        self.assertEqual(self._asked_of(NcbiTaxonomy), [])

    def test_a_name_no_registry_holds_says_where_it_was_looked_for(self):
        genera = self._look_up(["Notaname fictitius"])[0].fields["genera"]
        self.assertEqual(genera.outcome, "not_found")
        self.assertIn("'Notaname fictitius' matches no record in Catalogue of Life COL26.10, "
                      "and matches no record in NCBI Taxonomy updated 2026-10-23", genera.note)

    def test_a_registry_out_of_reach_says_the_lookup_was_not_made_and_is_asked_once(self):
        genera = self._look_up(["Gammarus duebeni"],
                               fetch=unreachable(self.asked))[0].fields["genera"]
        self.assertEqual(genera.outcome, "not_made")
        self.assertIn("the lookup in Catalogue of Life, else NCBI Taxonomy could not be made",
                      genera.note)
        self.assertEqual(len(self.asked), 2)    # each registry tried once


TIERED = """
name: tier_test
fields:
  species:
    type: list[str]
    description: The scientific name of every species recorded
    link_to: [[catalogue_of_life, ncbi_taxonomy]]
  genus:
    type: str
    description: The genus of the species recorded
    fill_from: {field: species, take: genus}
  kingdom:
    type: str
    description: The kingdom of the species recorded
    fill_from: {field: species, take: kingdom}
"""


class TierTest(_LookingUp):
    """Registries sharing an order: asked together, equals — they corroborate where they
    agree, and give nothing where they differ."""

    STANDARD = TIERED
    REGISTRIES = staticmethod(both_registries)

    def _record(self, species, *, assurance="high", **stated):
        record = super()._record(species, assurance=assurance)
        return MetadataRecord("tier_test", {
            "species": record.values["species"],
            "genus": FieldValue("genus", reason="nothing in the bundle answers this field"),
            "kingdom": FieldValue("kingdom", reason="nothing in the bundle answers this field"),
        })

    def test_registries_of_one_tier_that_agree_corroborate(self):
        lookups, final = self._look_up(["Gammarus duebeni"])
        genus = lookups.fields["genus"].found
        self.assertEqual((genus.status, genus.value), ("filled", "Gammarus"))
        self.assertEqual([(c["citation"].split(" ")[0], c["role"]) for c in genus.considered],
                         [("Catalogue", "chosen"), ("NCBI", "same")])
        self.assertIn("the same value from 2 sources", genus.reason)
        # Its entry in each registry.
        self.assertEqual(len(final.values["genus"].identifier), 2)
        # The value linked is in both registries.
        self.assertEqual(len(lookups.fields["species"].identifier), 2)

    def test_registries_of_one_tier_that_differ_give_nothing(self):
        lookups, final = self._look_up(["Gammarus duebeni"])
        kingdom = lookups.fields["kingdom"]
        self.assertEqual((kingdom.outcome, kingdom.found.status, final.values["kingdom"].value),
                         ("several", "conflict", None))
        self.assertIn("Catalogue of Life COL26.10 gives Animalia; "
                      "NCBI Taxonomy updated 2026-10-23 gives Metazoa", kingdom.note)
        self.assertEqual({c["value"] for c in kingdom.found.considered}, {"Animalia", "Metazoa"})

    def test_a_registry_of_the_tier_that_holds_no_record_leaves_the_other_to_answer(self):
        saved = saved_replies(self.asked)

        def fetch(url, params):
            if url.startswith(CatalogueOfLife.API) and params.get("q") == "Gammarus duebeni":
                params = {**params, "q": "Notaname fictitius"}
            return saved(url, params)

        genus = self._look_up(["Gammarus duebeni"], fetch=fetch)[1].values["genus"]
        self.assertEqual(genus.value, "Gammarus")
        self.assertTrue(genus.citation.startswith("NCBI Taxonomy"))


class CommandTest(_LookingUp):
    """``metasource external-lookup``: an extracted record in, two files out."""

    def test_it_writes_the_lookups_and_the_final_record(self):
        extracted = self._record(["Gammarus duebeni"]).save(self.dir / "x_extracted.json")
        out, record = self.dir / "x_external_lookups.json", self.dir / "x_record.json"
        from metasource.cli import external_lookup

        with mock.patch("metasource.registries.base.fetch_text", saved_replies(self.asked)), \
                mock.patch("sys.stdout", io.StringIO()):
            external_lookup.main(["--extracted", str(extracted), "--standard", self.standard,
                                  "--out", str(out), "--record", str(record)])
        lookups = ExternalLookups.load(out)
        self.assertEqual(lookups.fields["genera"].outcome, "added")
        final = MetadataRecord.load(record)
        self.assertEqual(final.values["genera"].value, ["Gammarus"])
        # The extracted record is left as extraction wrote it.
        self.assertIsNone(MetadataRecord.load(extracted).values["genera"].value)

    def test_without_an_extracted_record_it_says_how_to_make_one(self):
        from metasource.cli import external_lookup

        with self.assertRaisesRegex(SystemExit, "metasource extract --out"):
            external_lookup.main(["--extracted", str(self.dir / "none.json")])


COUNTRIES = """
name: country_test
groups:
  location:
    description: Location
    registry: geonames
fields:
  country_name:
    type: str
    description: the country where the place is located
    group: location
    link_to: true
  continent_name:
    type: str
    description: geographical collection of countries known as main continent
    group: location
    fill_from: {field: country_name, take: continent}
"""


class CountryTest(unittest.TestCase):
    """A country linked to its GeoNames entry, and its continent filled or checked."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "standard.yaml").write_text(COUNTRIES)
        self.standard = str(self.dir / "standard.yaml")

    def _look_up(self, country, continent=None):
        from metasource.registries import GeoNames

        def values(path, value):
            return FieldValue(path, value=value, assurance="high", match="high",
                              status="filled" if value else "not_stated", support="computed")

        record = MetadataRecord("country_test", {
            "country_name": values("country_name", country),
            "continent_name": values("continent_name", continent),
        })
        lookups = look_up_record(record, {"geonames": GeoNames(saved_replies())}, self.standard)
        return lookups, final_record(record, lookups)

    def test_a_country_is_linked_and_its_continent_filled_each_with_its_entry(self):
        lookups, final = self._look_up("Chile")
        self.assertEqual(_uris(final.values["country_name"].identifier),
                         ["https://sws.geonames.org/3895114/"])
        continent = final.values["continent_name"]
        self.assertEqual((continent.value, continent.lookup), ("South America", "added"))
        self.assertEqual(_uris(continent.identifier), ["https://sws.geonames.org/6255150/"])

    def test_a_stated_continent_is_checked(self):
        self.assertEqual(self._look_up("Chile", "South America")[0]
                         .fields["continent_name"].outcome, "confirmed")
        differs = self._look_up("Chile", "Europe")[0].fields["continent_name"]
        self.assertEqual(differs.outcome, "differs")
        self.assertIn("gives South America", differs.note)

    def test_a_place_that_is_no_country_is_not_found(self):
        lookups, final = self._look_up("Lesina_Italy")
        self.assertEqual(lookups.fields["country_name"].outcome, "not_found")
        self.assertIsNone(final.values["continent_name"].value)


class SampleDepositTest(unittest.TestCase):
    """The standard written for the sample deposit looks up what the deposit states: its
    species and its country linked, the families and the continent added from their
    entries — on saved replies, as its record would be."""

    def test_the_sample_standard_links_its_species_and_country_and_fills_the_rest(self):
        from metasource.registries import open_registries
        from metasource.standards import read_standard

        stated = {"species": ["Gammarus duebeni", "Baetis rhodani", "Asellus aquaticus",
                              "Simulium ornatum"],
                  "country": "Ireland"}
        record = MetadataRecord("quickstart", {
            spec.path: FieldValue(
                spec.path, group=spec.group, value=stated.get(spec.path),
                status="filled" if spec.path in stated else "not_stated",
                match="high", support="computed", assurance="high",
            ) for spec in read_standard("quickstart").fields
        })
        lookups = look_up_record(record, open_registries(saved_replies()), "quickstart")
        final = final_record(record, lookups)
        outcomes = {path: looked.outcome for path, looked in lookups.fields.items()}
        self.assertEqual(
            {path: outcomes[path] for path in ("species", "families", "country", "continent")},
            {"species": "linked", "families": "added", "country": "linked",
             "continent": "added"})
        self.assertEqual(final.values["families"].value,
                         ["Gammaridae", "Baetidae", "Asellidae", "Simuliidae"])
        self.assertEqual(final.values["continent"].value, "Europe")
        # The vocabulary links have nothing to link in this record, so OLS is not asked.
        self.assertEqual({outcomes[path] for path in
                          ("habitats_sampled", "thermal_limit_units", "body_mass_units")},
                         {"not_made"})


if __name__ == "__main__":
    unittest.main()

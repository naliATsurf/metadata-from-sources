"""Tests for the field router — source types, coverage, the two-hop match."""

import json
import os
import tempfile
import unittest
from typing import Optional

import pandas as pd
from inline_schema import inline_schema

from metasource.context import create_context
from metasource.router import resolve_catalog, route_fields
from metasource.tools.base import clear_registry
from metasource.router.route import FieldPlan, FieldRouting, source_type


def _led_by(routing) -> str:
    """The type of a routing's leading source."""
    return source_type(routing.lead) if routing.lead else "none"


Meta = inline_schema(
    "Meta",
    title=(str, "The title of the dataset"),
    record_count=(Optional[int], "The number of records in the data"),
    lat_field=(Optional[float], "the latitude coordinate column"),
    mystery=(Optional[str], "qzzx wvvq blorp"),
)


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        pd.DataFrame({"la": [53.1, 53.2, 53.3]}).to_csv(
            os.path.join(self.dir, "obs.csv"), index=False
        )
        pd.DataFrame({"variable": ["la"], "label": ["Latitude of the point"]}).to_csv(
            os.path.join(self.dir, "cb.csv"), index=False
        )
        with open(os.path.join(self.dir, "doc.md"), "w") as f:
            f.write("# Dataset\n\nThe dataset title is Foo Survey.\n\nCollected by a team.\n")

        self.tab = create_context(os.path.join(self.dir, "obs.csv"), name="obs")
        self.cb = create_context(os.path.join(self.dir, "cb.csv"), name="cb")
        self.doc = create_context(os.path.join(self.dir, "doc.md"), name="doc")

    def tearDown(self):
        clear_registry()

    def _plan(self, with_codebook=True):
        sources = [self.cb] if with_codebook else []
        catalog = resolve_catalog(self.tab, sources=sources)
        return route_fields(Meta, catalog=catalog, docs=[self.doc])

    def test_structural_field_binds_to_a_tool(self):
        r = self._plan().routings["record_count"]
        self.assertEqual(_led_by(r), "tool")
        self.assertEqual(r.match, "high")
        self.assertEqual(r.candidates[0].locator, "get_item_count")

    def test_structural_binding_is_schema_agnostic(self):
        """A differently-worded count field still binds — no keyword table.

        The leading source comes from ranking the field's query against the tool's own
        description, so wording the fixture never anticipated ("the row count of
        the table") routes structurally all the same.
        """

        Other = inline_schema(
            "Other",
            n_rows=(Optional[int], "The row count of the table"),
        )

        catalog = resolve_catalog(self.tab, sources=[self.cb])
        r = route_fields(Other, catalog=catalog, docs=[self.doc]).routings["n_rows"]
        self.assertEqual(_led_by(r), "tool")
        self.assertEqual(r.candidates[0].locator, "get_item_count")

    def test_ambiguous_structural_routes_to_a_column(self):
        r = self._plan().routings["lat_field"]
        self.assertEqual(_led_by(r), "column")
        self.assertEqual(r.candidates[0].locator, "la")

    def test_narrative_routes_to_a_document_span(self):
        r = self._plan().routings["title"]
        self.assertEqual(_led_by(r), "document")
        self.assertTrue(r.candidates)
        self.assertEqual(r.candidates[0].kind, "quoted_span")

    def test_unresolved_field_is_flagged(self):
        plan = self._plan()
        r = plan.routings["mystery"]
        self.assertEqual(r.status, "unanswered")
        self.assertEqual(r.status, "unanswered")
        self.assertEqual(r.match, "none")
        self.assertIn("mystery", plan.unanswered())

    def test_the_match_inherits_the_catalog_confidence(self):
        """Two-hop: a column a codebook describes → high; one nothing describes, matched
        on its name and values alone → low."""
        self.assertEqual(self._plan(with_codebook=True).routings["lat_field"].match, "high")
        self.assertEqual(self._plan(with_codebook=False).routings["lat_field"].match, "low")

    def test_coverage_report(self):
        cov = self._plan().coverage()
        self.assertEqual(cov["total"], 4)
        self.assertEqual(cov["routed"], 3)
        self.assertEqual(cov["unanswered"], ["mystery"])
        self.assertEqual(cov["by_source_type"]["tool"], 1)

    def test_each_candidate_is_graded_and_kept_in_the_plan(self):
        plan = self._plan()
        routing = plan.routings["record_count"]
        self.assertTrue(all(c.match for r in plan.routings.values() for c in r.candidates))
        again = FieldPlan.from_dict(json.loads(json.dumps(plan.to_dict())))
        self.assertEqual([c.match for c in again.routings["record_count"].candidates],
                         [c.match for c in routing.candidates])
        self.assertNotIn("bucket", plan.to_dict()["routings"]["record_count"])

    def test_a_plan_saved_before_candidates_were_graded_gives_each_the_field_s_grade(self):
        saved = self._plan().to_dict()
        for routing in saved["routings"].values():
            routing["bucket"] = "column"
            for candidate in routing["candidates"]:
                candidate.pop("match", None)
        again = FieldPlan.from_dict(saved)
        for routing in again.routings.values():
            self.assertTrue(all(c.match == routing.match for c in routing.candidates))

    def test_an_old_plan_s_sentences_take_their_passage_s_confidence(self):
        """Saved with the value each passage gives; a passage kept whole, its quote not
        located, matched in order to the value citing nothing."""
        def candidate(resource, locator, kind):
            return {"resource": resource, "locator": locator, "kind": kind,
                    "snippet": "", "score": 0}

        routing = FieldRouting.from_dict({
            "field_path": "title", "query": "", "bucket": "column", "match": "medium",
            "candidates": [candidate("growth", "title", "computed_column"),
                           candidate("readme", [0, 9], "quoted_span"),
                           candidate("paper", [0, 500], "quoted_span")],
            "judge_values": [
                {"value": "Foo", "quotes": ["Foo"], "citations": ["readme#0-9"],
                 "confidence": "high"},
                {"value": "Bar", "quotes": ["reworded"], "citations": [None],
                 "confidence": "low"},
            ],
        })
        self.assertEqual([c.match for c in routing.candidates], ["medium", "high", "low"])

    def test_plan_is_serializable(self):
        d = self._plan().to_dict()
        self.assertEqual(d["schema_name"], "MetaMetadata")
        self.assertIn("coverage", d)
        self.assertIn("record_count", d["routings"])

    def test_a_plan_saved_before_the_match_was_named_keeps_its_grade(self):
        """Older plans call the routing's grade ``assurance``."""
        from metasource.router import FieldPlan

        d = self._plan().to_dict()
        for routing in d["routings"].values():
            routing["assurance"] = routing.pop("match")
        again = FieldPlan.from_dict(d)
        self.assertEqual(again.routings["record_count"].match, "high")


SurveyMeta = inline_schema(
    "SurveyMeta",
    title=(str, "The title of the dataset"),
    abstract=(Optional[str], "An overview of the survey and what it records"),
    methods=(Optional[str], "How the sampling was carried out"),
    license=(Optional[str], "The licence under which the data is released"),
    min_latitude=(Optional[float], "The southernmost latitude sampled"),
    max_longitude=(Optional[float], "The easternmost longitude sampled"),
    sampling_dates=(Optional[str], "The date range over which sampling occurred"),
    species_variable=(Optional[str], "The recorded species taxon"),
    individual_count=(Optional[str], "The number of individuals recorded per observation"),
    water_temperature=(Optional[str], "The water temperature measured at each station"),
    row_count=(Optional[int], "The row count of the observations table"),
    provenance_notes=(Optional[str], "zzzq wxyv unmatchable"),
)


class RouterRealisticTest(unittest.TestCase):
    """A multi-column bundle: routing must pick the right column among competitors."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        pd.DataFrame({
            "station_id": list(range(1, 9)),
            "lat": [50.1, 50.5, 51.0, 51.4, 52.0, 52.6, 53.1, 53.8],
            "lon": [-9.5, -9.1, -8.7, -8.2, -7.8, -7.3, -6.9, -6.4],
            "obs_date": ["2021-05-0%d" % d for d in range(1, 9)],
            "taxon": ["ABC", "DEF", "GHI", "ABC", "DEF", "GHI", "ABC", "DEF"],
            "abundance": [3, 7, 12, 5, 9, 2, 14, 6],
            "water_temp": [11.2, 12.5, 10.8, 13.1, 12.0, 11.7, 13.4, 12.9],
        }).to_csv(os.path.join(self.dir, "observations.csv"), index=False)
        pd.DataFrame({
            "variable": ["station_id", "lat", "lon", "obs_date", "taxon", "abundance", "water_temp"],
            "description": [
                "Monitoring station identifier",
                "Latitude in decimal degrees",
                "Longitude in decimal degrees",
                "Date of the observation",
                "Taxon code for the recorded species",
                "Number of individuals observed",
                "Water temperature at the station",
            ],
            "units": ["", "degrees", "degrees", "", "", "count", "degrees Celsius"],
        }).to_csv(os.path.join(self.dir, "codebook.csv"), index=False)
        with open(os.path.join(self.dir, "README.md"), "w") as f:
            f.write(
                "# Coastal Rockpool Survey 2021\n\n"
                "## Overview\n\nThe Coastal Rockpool Survey dataset records species "
                "abundance across intertidal stations.\n\n"
                "## Methods\n\nSampling was carried out by timed searches at each "
                "station during low tide.\n\n"
                "## Access\n\nReleased under the Open Data Commons Attribution licence.\n"
            )
        self.tab = create_context(os.path.join(self.dir, "observations.csv"), name="obs")
        self.cb = create_context(os.path.join(self.dir, "codebook.csv"), name="cb")
        self.readme = create_context(os.path.join(self.dir, "README.md"), name="readme")

    def tearDown(self):
        clear_registry()

    def _plan(self):
        catalog = resolve_catalog(self.tab, sources=[self.cb, self.readme])
        return route_fields(SurveyMeta, catalog=catalog, docs=[self.readme])

    def test_disambiguates_latitude_from_longitude(self):
        r = self._plan().routings
        self.assertEqual(r["min_latitude"].candidates[0].locator, "lat")
        self.assertEqual(r["max_longitude"].candidates[0].locator, "lon")

    def test_routes_each_measurement_to_its_own_column(self):
        r = self._plan().routings
        self.assertEqual(r["sampling_dates"].candidates[0].locator, "obs_date")
        self.assertEqual(r["species_variable"].candidates[0].locator, "taxon")
        self.assertEqual(r["individual_count"].candidates[0].locator, "abundance")

    def test_column_wins_over_a_same_word_competitor(self):
        """`water_temperature` mentions "station" but must resolve to water_temp."""
        self.assertEqual(self._plan().routings["water_temperature"].candidates[0].locator, "water_temp")

    def test_source_types_across_the_schema(self):
        r = self._plan().routings
        self.assertEqual(_led_by(r["row_count"]), "tool")
        self.assertEqual(_led_by(r["title"]), "document")
        self.assertEqual(r["provenance_notes"].status, "unanswered")

    def test_codebook_resolved_columns_are_a_high_match(self):
        r = self._plan().routings
        for f in ("min_latitude", "sampling_dates", "water_temperature"):
            self.assertEqual(r[f].match, "high")

    def test_coverage_over_a_full_schema(self):
        cov = self._plan().coverage()
        self.assertEqual(cov["total"], 12)
        self.assertEqual(cov["unanswered"], ["provenance_notes"])
        self.assertEqual(cov["routed"], 11)


LOOKED_UP = """\
name: taxa
fields:
  species:
    type: list[str]
    description: The scientific name of every species recorded
    link_to: catalogue_of_life
  genera:
    type: list[str]
    description: The genus of every species recorded
    fill_from: {field: species, take: genus}
"""


class _Asked:
    """A column matcher and a passage reader that answer nothing, and note what they
    were asked about."""

    def __init__(self):
        self.fields = set()

    def match_many(self, *, requests):
        self.fields |= {spec.path for fields, _ in requests for spec in fields}
        return {}

    def read_many(self, *, requests):
        self.fields |= {spec.path for fields, _ in requests for spec in fields}
        return [{} for _ in requests]


class LookupRoutingTest(unittest.TestCase):
    """A field the schema looks up in a registry is routed like any other: routing
    plans only the deposit's sources, and the registries are asked after extraction."""

    def setUp(self):
        from metasource.schemas import read_schema

        self.dir = tempfile.mkdtemp()
        pd.DataFrame({"species": ["Gammarus duebeni"], "genus": ["Gammarus"]}).to_csv(
            os.path.join(self.dir, "obs.csv"), index=False
        )
        with open(os.path.join(self.dir, "taxa.yaml"), "w") as f:
            f.write(LOOKED_UP)
        with open(os.path.join(self.dir, "doc.md"), "w") as f:
            f.write("# Taxa\n\nEvery animal is of the genus Gammarus.\n")
        self.schema_read = read_schema(os.path.join(self.dir, "taxa.yaml"))
        self.catalog = resolve_catalog(create_context(os.path.join(self.dir, "obs.csv"), name="obs"))
        self.doc = create_context(os.path.join(self.dir, "doc.md"), name="doc")

    def tearDown(self):
        clear_registry()

    def test_a_looked_up_field_is_routed_to_the_files_like_any_other(self):
        routing = route_fields(self.schema_read, catalog=self.catalog, docs=[self.doc]).routings["genera"]
        self.assertNotIn("registry_lookup", [c.kind for c in routing.candidates])
        self.assertEqual(routing.status, "routed")
        self.assertIn(routing.source_types()[0], ("column", "document"))

    def test_the_judges_are_asked_about_a_looked_up_field(self):
        asked = _Asked()
        route_fields(self.schema_read, catalog=self.catalog, docs=[self.doc],
                     matcher=asked, reader=asked)
        self.assertEqual(asked.fields, {"species", "genera"})

    def test_a_plan_that_routed_a_field_to_a_registry_reads_it_as_unanswered(self):
        old = FieldRouting.from_dict({
            "field_path": "genera", "query": "The genus", "status": "routed",
            "match": "high", "lookup": {"registry": "catalogue_of_life", "from": "species",
                                        "take": "genus"},
            "candidates": [{"resource": "catalogue_of_life", "locator": "species",
                            "kind": "registry_lookup", "snippet": "the genus of species",
                            "score": 0.0, "match": "high"}],
        })
        self.assertEqual((old.status, old.candidates), ("unanswered", []))
        self.assertIn("route again", old.why_unanswered())


if __name__ == "__main__":
    unittest.main()

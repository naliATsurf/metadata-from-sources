"""A field read in a column's description, not its cells: from the matcher to the record.

A field can ask about a column rather than for its values — the name of the trait a
column measures, the unit it is measured in. The column matcher picks the trait column
for it and says the value is in the column's description; routing keeps the value with
the source the description was read from; extraction reads that source back, a data
dictionary's row by its key or a document's sentence by its offsets, and the record
cites it. The measurements in the column's cells are never the value.

Every model is a stub; no model is contacted.
"""

import json
import tempfile
import unittest
from pathlib import Path
from typing import List

import pandas as pd

from metasource.context import create_context
from metasource.extract import extract_fields
from metasource.router import FieldPlan, ResolvedBundle, StatedValue, resolve_catalog, route_fields
from metasource.router.column_matcher import LLMColumnMatcher
from metasource.router.passage_reader import LLMPassageReader
from metasource.router.route import FieldRouting, source_type
from metasource.schemas import read_schema
from metasource.tools.base import clear_registry
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside

SCHEMA = """
name: description_test
fields:
  trait_name:
    type: str
    description: The name of the trait measured
  trait_unit:
    type: str
    description: The unit the trait is measured in
  dev_time:
    type: float
    description: The development time measured
"""

README = "# Growth\n\nDevelopment time is counted in days from hatching.\n"


def _scripted(reply: str):
    prompts: List[str] = []

    def invoke(prompt: str) -> str:
        prompts.append(prompt)
        return reply

    invoke.prompts = prompts
    return invoke


#: The matcher's answer: the unit and the name in the trait column's description, and
#: the development times in its cells.
MATCHED = json.dumps({
    "trait_unit": {"choice": "growth::dev_time", "from": "description", "value": "days",
                   "quote": "[days]", "confidence": "high"},
    "trait_name": {"choice": "growth::dev_time", "from": "description",
                   "value": "development time", "quote": "development time from egg hatching",
                   "confidence": "high"},
    "dev_time": {"choice": "growth::dev_time", "from": "cells", "confidence": "high"},
})


class DescriptionBase(unittest.TestCase):
    """A table of development times, a data dictionary describing it, and a README."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        pd.DataFrame({"dev_time": [12.5, 13.1, 14.0], "tank": [1, 2, 3]}).to_csv(
            self.dir / "growth.csv", index=False)
        pd.DataFrame({
            "variable": ["dev_time", "tank"],
            "description": ["development time from egg hatching to adult emergence",
                            "tank number"],
            "units": ["days", ""],
        }).to_csv(self.dir / "codebook.csv", index=False)
        (self.dir / "readme.md").write_text(README)
        (self.dir / "schema.yaml").write_text(SCHEMA)
        self.schema = str(self.dir / "schema.yaml")
        self.catalog = resolve_catalog(
            create_context(str(self.dir / "growth.csv"), name="growth"),
            sources=[create_context(str(self.dir / "codebook.csv"), name="codebook")])

    def tearDown(self):
        clear_registry()

    def _plan(self, matched: str = MATCHED) -> FieldPlan:
        return route_fields(
            read_schema(self.schema), catalog=self.catalog,
            docs=[create_context(str(self.dir / "readme.md"), name="readme")],
            matcher=LLMColumnMatcher(_scripted(matched)),
            reader=LLMPassageReader(_scripted("{}")),
        )

    def _resolved(self, *, codebooks=True) -> ResolvedBundle:
        return ResolvedBundle(
            root=self.dir, tables=[self.dir / "growth.csv"],
            codebooks=[self.dir / "codebook.csv"] if codebooks else [],
            documents=[self.dir / "readme.md"], reader="off", catalog=self.catalog,
        )


class RoutingTest(DescriptionBase):
    def test_a_description_pick_is_a_description_source_stated_where_the_catalog_read_it(self):
        routing = self._plan().routings["trait_unit"]
        self.assertEqual(routing.lead.kind, "column_description")
        self.assertEqual(source_type(routing.lead), "description")
        [stated] = routing.description_values
        self.assertEqual(stated.value, "days")
        self.assertEqual(stated.citations, ("codebook row 'dev_time'",))
        self.assertEqual(stated.quotes,
                         ("dev_time — development time from egg hatching to adult emergence [days]",))
        # The catalog was sure of the description, and the matcher of reading it.
        self.assertEqual((stated.confidence, routing.match), ("high", "high"))

    def test_a_pick_of_the_cells_still_reads_the_column(self):
        routing = self._plan().routings["dev_time"]
        self.assertEqual(routing.lead.kind, "computed_column")
        self.assertEqual(routing.description_values, [])

    def test_the_plan_keeps_the_description_and_an_older_plan_reads_without_one(self):
        plan = self._plan()
        again = FieldPlan.from_dict(json.loads(json.dumps(plan.to_dict(), default=str)))
        self.assertEqual(again.routings["trait_unit"].description_values,
                         plan.routings["trait_unit"].description_values)
        self.assertNotIn("description_values", plan.routings["dev_time"].to_dict())
        older = plan.routings["dev_time"].to_dict()
        self.assertEqual(FieldRouting.from_dict(older).description_values, [])

    def test_the_coverage_counts_the_description_as_a_type_of_its_own(self):
        self.assertEqual(self._plan().coverage()["by_source_type"]["description"], 2)


class ExtractionTest(DescriptionBase):
    def test_the_value_is_read_from_the_data_dictionary_s_row_not_the_cells(self):
        record = extract_fields(self._plan(), self._resolved(), self.schema)
        unit = record.values["trait_unit"]
        self.assertEqual((unit.value, unit.status), ("days", "filled"))
        self.assertEqual(unit.citation, "codebook row 'dev_time'")
        self.assertEqual((unit.support, unit.assurance), ("quoted", "high"))
        [read] = [entry for entry in record.evidence if entry["id"] in unit.evidence]
        self.assertEqual(read["tool"], "read_row")
        self.assertEqual(read["result"]["units"], "days")
        self.assertEqual(record.values["trait_name"].value, "development time")
        # The cells are still read for the field that asks for them.
        self.assertEqual(sorted(record.values["dev_time"].value), [12.5, 13.1, 14.0])

    def test_a_description_read_in_a_document_is_read_by_its_offsets(self):
        start = README.index("Development time")
        end = README.index("hatching.") + len("hatching.")
        plan = self._plan()
        plan.routings["trait_unit"].description_values = [StatedValue(
            value="days", quotes=(README[start:end],), citations=(f"readme#{start}-{end}",),
            confidence="high")]
        unit = extract_fields(plan, self._resolved(), self.schema).values["trait_unit"]
        self.assertEqual(unit.value, "days")
        self.assertEqual(unit.citation, f"readme#{start}-{end}")

    def test_a_description_with_no_source_cited_is_not_taken(self):
        plan = self._plan()
        plan.routings["trait_unit"].description_values = [StatedValue(
            value="days", quotes=("",), citations=(None,), confidence="high")]
        unit = extract_fields(plan, self._resolved(), self.schema).values["trait_unit"]
        self.assertIsNone(unit.value)
        self.assertIn("catalog cites no source", unit.reason)

    def test_without_the_data_dictionary_the_row_cannot_be_read(self):
        unit = extract_fields(self._plan(), self._resolved(codebooks=False),
                              self.schema).values["trait_unit"]
        self.assertIsNone(unit.value)
        self.assertIn("no data dictionary", unit.reason)


class AppTest(DescriptionBase):
    def test_the_routing_tab_shows_the_value_and_the_row_it_is_read_in(self):
        from demo.components.routing_tables import mapped_sources, rows_of

        routing = self._plan().routings["trait_unit"]
        [mapped] = mapped_sources(routing)
        self.assertEqual((mapped.type, mapped.value), ("description", "days"))
        self.assertEqual(str(mapped.source), "codebook#row 'dev_time'")
        [row] = rows_of("trait_unit", routing, judged=True)
        self.assertEqual(row["Mapped source"],
                         "▤ column description · codebook#row 'dev_time'")

    def test_a_row_read_shows_as_the_data_dictionary_s_row(self):
        from demo.components.sources import of_evidence

        source = of_evidence({"tool": "read_row", "resource": "codebook",
                              "args": {"key": "dev_time"}, "result": {"units": "days"}})
        self.assertEqual(str(source), "codebook#row 'dev_time'")


if __name__ == "__main__":
    unittest.main()

"""Tests for repeating properties (metasource/standards.py's ``repeats``, and
metasource/extract/repeating.py): a study's conditions found in the data, a record per
combination, each filled as a whole, and what the standard says a record found there is."""

import json
import tempfile
import textwrap
import unittest
from pathlib import Path

import pandas as pd

from metasource.context.base_context import EvidenceRef
from metasource.extract import extract_fields
from metasource.extract.record import MetadataRecord
from metasource.router import FieldPlan, FieldRouting
from metasource.router.bundle import ResolvedBundle
from metasource.router.catalog import Catalog
from metasource.router.route import DescribedRecord, StatedValue
from metasource.standards import read_standard
from metasource.tools.base import clear_registry
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside

STANDARD = """\
groups:
  condition:
    description: The conditions the animals were kept and tested in.
    repeats: true
    identified_by: [condition_label, temperature, photoperiod]
    records_from_data: {condition_label: test}
fields:
  title:
    type: str
    description: The title.
  condition_label:
    type: str
    group: condition
    description: The phase of the condition.
    values: [maintenance, acclimation, test]
  temperature:
    type: float
    required: true
    group: condition
    description: The temperature.
  photoperiod:
    type: str
    group: condition
    description: The photoperiod.
  food_type:
    type: str
    group: condition
    description: The food.
"""


def _column(resource, name):
    return EvidenceRef(resource=resource, locator=name, kind="computed_column",
                       snippet=name, score=0.0, match="high")


class StandardTest(unittest.TestCase):
    """A repeating property is read, and refused when it cannot be filled per record."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def _file(self, text):
        path = self.dir / "s.yaml"
        path.write_text(textwrap.dedent(text))
        return path

    def _refused(self, text):
        with self.assertRaises(ValueError) as caught:
            read_standard(self._file(text))
        return str(caught.exception)

    def test_its_fields_know_their_record_group(self):
        path = self._file(STANDARD)
        [group] = read_standard(path).repeating.values()
        self.assertEqual((group.path, group.name, group.identified_by, group.records_from_data),
                         ("condition", "condition",
                          ("condition_label", "temperature", "photoperiod"),
                          {"condition_label": "test"}))
        walked = {s.path: s for s in read_standard(path).fields}
        self.assertEqual(walked["temperature"].record_group, "condition")
        self.assertIsNone(walked["title"].record_group)

    def test_it_needs_the_fields_that_identify_a_record(self):
        self.assertIn("give `identified_by`", self._refused(STANDARD.replace(
            "    identified_by: [condition_label, temperature, photoperiod]\n", "")))
        self.assertIn("give `identified_by`", self._refused(STANDARD.replace(
            "[condition_label, temperature, photoperiod]", "[title]")))

    def test_what_a_record_found_in_the_data_takes_must_be_listed(self):
        self.assertIn("one of maintenance, acclimation, test", self._refused(
            STANDARD.replace("{condition_label: test}", "{condition_label: trial}")))

    def test_identified_by_without_repeats_is_refused(self):
        self.assertIn("add `repeats: true`", self._refused(
            STANDARD.replace("    repeats: true\n", "")))

    def test_a_field_of_a_record_is_not_looked_up_nor_decides(self):
        self.assertIn("not looked up yet", self._refused(STANDARD.replace(
            "    description: The food.\n",
            "    description: The food.\n    link_to: [catalogue_of_life]\n")))
        self.assertIn("a field of a record", self._refused(STANDARD.replace(
            "  title:\n    type: str\n",
            "  title:\n    type: str\n    applies_when: {condition_label: test}\n")))


class _Bundle:
    """A table of growth measurements under three temperatures and two photoperiods, a
    readme, and the standard; routings made by hand."""

    TEXT = "Animals were fed lettuce."

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        pd.DataFrame({
            "temp": [28, 28, 23, 23, 18, 18, 28],
            "light": ["16L:8D", "12L:12D"] * 3 + ["16L:8D"],
            "mass": range(7),
        }).to_csv(self.dir / "growth.csv", index=False)
        (self.dir / "readme.md").write_text(self.TEXT)
        (self.dir / "standard.yaml").write_text(STANDARD)
        self.standard = str(self.dir / "standard.yaml")
        self.schema = read_standard(self.standard)
        self.resolved = ResolvedBundle(
            root=self.dir, tables=[self.dir / "growth.csv"], codebooks=[],
            documents=[self.dir / "readme.md"], reader="off",
            catalog=Catalog(resource="growth", columns=[]),
        )

    def tearDown(self):
        clear_registry()

    def _extract(self, described=(), **routed) -> MetadataRecord:
        routings = {spec.path: routed.get(spec.path) or FieldRouting(
            field_path=spec.path, query="", status="unanswered", judge_note="nothing")
            for spec in self.schema.fields}
        plan = FieldPlan(schema_name=self.schema.schema_name, routings=routings, judged=True,
                         described={"condition": list(described)} if described else {})
        return extract_fields(plan, self.resolved, self.standard)

    def _columns(self, **columns):
        return {field: FieldRouting(field_path=field, query="", status="routed", match="high",
                                    candidates=[_column("growth", column)])
                for field, column in columns.items()}

    def _food(self):
        end = len(self.TEXT)
        return FieldRouting(
            field_path="food_type", query="", status="routed", match="high",
            candidates=[EvidenceRef("readme", (0, end), "quoted_span", "", 0.0, "high")],
            judge_choice="doc::readme", judge_grounded=True,
            judge_values=[StatedValue("lettuce", (self.TEXT,), (f"readme#0-{end}",), "high", "")])

    def _told(self, **values):
        """A record a passage describes: each field's value, and the sentence stating it."""
        stated = {}
        for path, (value, quote) in values.items():
            start = self.TEXT.index(quote)
            stated[path] = StatedValue(value, (quote,), (f"readme#{start}-{start + len(quote)}",),
                                       "high", "", (True,))
        return DescribedRecord("doc::readme", stated)


class ExtractTest(_Bundle, unittest.TestCase):
    """A record per combination the data holds, each filled as a whole."""

    def test_a_record_per_combination_the_data_holds(self):
        record = self._extract(**self._columns(temperature="temp", photoperiod="light"),
                               food_type=self._food())
        group = record.records["condition"]
        self.assertEqual(group.found_in, "growth: temp × light")
        self.assertEqual([(r["temperature"].value, r["photoperiod"].value) for r in group.records],
                         [(28.0, "16L:8D"), (28.0, "12L:12D"), (23.0, "16L:8D"),
                          (23.0, "12L:12D"), (18.0, "16L:8D"), (18.0, "12L:12D")])
        first = group.records[0]
        self.assertEqual((first["temperature"].status, first["temperature"].citation,
                          first["temperature"].support), ("filled", "growth::temp", "computed"))
        # The record's evidence is the one read of the table, kept in the record.
        self.assertTrue(first["temperature"].evidence)
        self.assertTrue(any(e["tool"] == "get_distinct_rows" for e in record.evidence))
        # Found in the data, a test until a source says otherwise: assumed, graded low.
        label = first["condition_label"]
        self.assertEqual((label.value, label.support, label.assurance),
                         ("test", "assumed", "low"))
        # The food the text states is the property's, not one record's; a field the
        # sources are silent on is no shared value, each record saying so of itself.
        self.assertEqual(group.shared["food_type"].value, "lettuce")
        self.assertEqual(set(group.shared), {"food_type"})
        self.assertEqual(first["food_type"].status, "not_stated")
        # Its fields are no longer fields of the record itself.
        self.assertEqual(set(record.values), {"title"})

    def test_metadata_lists_the_records_and_gaps_name_them(self):
        record = self._extract(**self._columns(photoperiod="light", temperature="temp"))
        plain = record.metadata()
        self.assertEqual(len(plain["condition"]), 6)
        self.assertEqual(plain["condition"][0],
                         {"condition_label": "test", "temperature": 28.0, "photoperiod": "16L:8D"})
        self.assertEqual(record.coverage()["records"], {"condition": 6})
        self.assertEqual([gap.field for gap in record.gaps], [])

    def test_without_a_column_for_an_identifying_field_every_field_is_shared(self):
        record = self._extract(food_type=self._food())
        group = record.records["condition"]
        self.assertEqual((group.records, group.found_in), ([], ""))
        self.assertIn("no column of the data", group.note)
        self.assertEqual(group.shared["food_type"].value, "lettuce")
        # A required field of the property, unanswered and shared, is a gap as any field.
        self.assertIn("temperature", [gap.field for gap in record.gaps])

    def test_a_column_for_the_phase_overrides_what_the_standard_says(self):
        frame = pd.read_csv(self.dir / "growth.csv")
        frame["phase"] = ["maintenance"] + ["test"] * 6
        frame.to_csv(self.dir / "growth.csv", index=False)
        record = self._extract(**self._columns(
            temperature="temp", photoperiod="light", condition_label="phase"))
        labels = [(r["condition_label"].value, r["condition_label"].support)
                  for r in record.records["condition"].records]
        self.assertEqual(labels[0], ("maintenance", "computed"))
        self.assertTrue(all(label == ("test", "computed") for label in labels[1:]))

    def test_the_record_is_saved_and_read_back(self):
        record = self._extract(**self._columns(temperature="temp", photoperiod="light"),
                               food_type=self._food())
        again = MetadataRecord.from_dict(json.loads(json.dumps(record.to_dict(), default=str)))
        self.assertEqual(again.to_dict(), json.loads(json.dumps(record.to_dict(), default=str)))
        self.assertEqual(len(again.records["condition"].records), 6)


def _record_page(record):
    from demo.components.record_tables import render_record_tables
    render_record_tables(record, key="record")


def _metadata_page(metadata):
    from demo.components.json_tables import render_json_tables
    render_json_tables(metadata, key="metadata")


class PageTest(_Bundle, unittest.TestCase):
    """The Record tab shows a repeating property's records side by side."""

    def test_the_records_are_a_table_of_their_own_and_shared_values_rows(self):
        from streamlit.testing.v1 import AppTest

        record = self._extract(**self._columns(temperature="temp", photoperiod="light"),
                               food_type=self._food())
        saved = json.loads(json.dumps(record.to_dict(), default=str))
        at = AppTest.from_function(_record_page, args=(saved,), default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        fields, records = at.dataframe[0].value, at.dataframe[1].value
        self.assertIn("food_type", list(fields["Field"]))
        self.assertEqual(list(records.columns), ["Record", "Found in", "condition_label",
                                                 "temperature", "photoperiod", "food_type"])
        self.assertEqual(list(records.iloc[0]),
                         ["#1", "data", "test (assumed)", "28", "16L:8D", "∅"])
        self.assertTrue(any("6 records, found in growth" in m.value
                            for m in at.markdown))
        at = AppTest.from_function(_metadata_page, args=(record.metadata(),),
                                   default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))

    def test_the_final_record_keeps_the_records_without_their_working(self):
        from metasource.external_lookup import final_record

        record = self._extract(**self._columns(temperature="temp", photoperiod="light"))
        final = final_record(record)
        first = final.records["condition"].records[0]
        self.assertEqual((first["temperature"].value, first["temperature"].evidence), (28.0, []))
        self.assertEqual(final.metadata()["condition"], record.metadata()["condition"])


ACCLIMATED = "Animals were acclimated at 23 °C for two weeks."
TESTED = "They were tested at 28 °C under 16L:8D"
TESTED_ALSO = "and at 18 °C"
FED = "fed lettuce"


class DocumentsTest(_Bundle, unittest.TestCase):
    """Records the documents describe, matched with those found in the data."""

    TEXT = f"{ACCLIMATED} {TESTED} {TESTED_ALSO}, and {FED}."

    def _group(self, *told, **columns):
        routed = self._columns(**(columns or {"temperature": "temp", "photoperiod": "light"}))
        return self._extract(described=told, **routed).records["condition"]

    def test_a_described_record_joins_the_one_found_in_the_data(self):
        group = self._group(self._told(condition_label=("test", TESTED), temperature=(28, TESTED),
                                       photoperiod=("16L:8D", TESTED), food_type=("lettuce", FED)))
        self.assertEqual(len(group.records), 6)
        first = group.records[0]
        # Its phase is stated now, not assumed; its food is this record's.
        self.assertEqual((first["condition_label"].value, first["condition_label"].support),
                         ("test", "quoted"))
        self.assertEqual((first["food_type"].value, first["food_type"].support),
                         ("lettuce", "quoted"))
        self.assertIn("the data and the documents", first["temperature"].reason)
        self.assertEqual(group.sources[:2], [["data", "documents"], ["data"]])
        self.assertEqual(group.records[1]["condition_label"].support, "assumed")

    def test_an_acclimation_the_documents_alone_describe_is_a_record_of_its_own(self):
        record = self._extract(
            described=[self._told(condition_label=("acclimation", ACCLIMATED),
                                  temperature=(23, ACCLIMATED))],
            **self._columns(temperature="temp", photoperiod="light"))
        group = record.records["condition"]
        self.assertEqual((len(group.records), group.sources[6]), (7, ["documents"]))
        own = group.records[6]
        self.assertEqual((own["condition_label"].value, own["condition_label"].support),
                         ("acclimation", "classified"))
        self.assertEqual(own["temperature"].value, 23.0)
        self.assertIn("passage describing the record", own["photoperiod"].reason)
        # The tests at 23 °C stay tests: an acclimation at their temperature is not them.
        self.assertEqual([r["condition_label"].support for r in group.records[2:4]],
                         ["assumed", "assumed"])
        self.assertEqual(record.metadata()["condition"][6],
                         {"condition_label": "acclimation", "temperature": 23.0})
        # The quote it cites is read, and kept in the record's evidence.
        self.assertTrue(own["temperature"].evidence)
        self.assertTrue(set(own["temperature"].evidence) <= {e["id"] for e in record.evidence})

    def test_documents_telling_the_phases_apart_override_what_the_standard_assumes(self):
        group = self._group(
            self._told(condition_label=("test", TESTED), temperature=(28, TESTED)),
            self._told(condition_label=("test", TESTED), temperature=(18, TESTED_ALSO)),
            self._told(condition_label=("acclimation", ACCLIMATED), temperature=(23, ACCLIMATED)))
        self.assertEqual([r["condition_label"].value for r in group.records],
                         ["test", "test", "acclimation", "acclimation", "test", "test"])
        self.assertNotIn("assumed", [r["condition_label"].support for r in group.records])
        self.assertEqual(len(group.records), 6)

    def test_a_field_the_data_and_a_document_give_differently_is_a_conflict(self):
        frame = pd.read_csv(self.dir / "growth.csv")
        frame["diet"] = "pellets"
        frame.to_csv(self.dir / "growth.csv", index=False)
        group = self._group(
            self._told(temperature=(28, TESTED), photoperiod=("16L:8D", TESTED),
                       food_type=("lettuce", FED)),
            temperature="temp", photoperiod="light", food_type="diet")
        self.assertEqual(group.records[0]["food_type"].status, "conflict")
        self.assertEqual(group.records[1]["food_type"].value, "pellets")

    def test_two_passages_describing_one_record_make_one(self):
        told = self._told(condition_label=("acclimation", ACCLIMATED), temperature=(23, ACCLIMATED))
        self.assertEqual(len(self._group(told, told).records), 7)

    def test_a_described_record_with_no_identifying_value_is_no_record(self):
        group = self._group(self._told(food_type=("lettuce", FED)))
        self.assertEqual(group.sources, [["data"]] * 6)

    def test_without_data_the_described_records_are_the_records(self):
        group = self._extract(described=[
            self._told(condition_label=("acclimation", ACCLIMATED), temperature=(23, ACCLIMATED)),
            self._told(condition_label=("test", TESTED), temperature=(28, TESTED)),
        ]).records["condition"]
        self.assertEqual([r["temperature"].value for r in group.records], [23.0, 28.0])
        self.assertEqual(group.sources, [["documents"], ["documents"]])
        self.assertIn("no column of the data", group.note)

    def test_numbers_alone_name_the_same_photoperiod(self):
        from metasource.extract.repeating import _same

        self.assertTrue(_same("12L:12D", "12:12"))
        self.assertTrue(_same("16L: 8D", "16L:8D"))
        self.assertFalse(_same("16L:8D", "8:16"))
        self.assertFalse(_same("tank 1", "tank 1b"))


def _scripted(reply):
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        return reply(prompt) if callable(reply) else reply

    invoke.prompts = prompts
    return invoke


class ReadRecordsTest(unittest.TestCase):
    """The passage reader lists the records a passage describes, each value refereed."""

    PASSAGE = {"ref": "doc::readme", "text": f"{ACCLIMATED} {TESTED}."}

    def setUp(self):
        path = Path(tempfile.mkdtemp()) / "s.yaml"
        path.write_text(STANDARD)
        self.group = read_standard(path).repeating["condition"]
        self.fields = [spec for spec in read_standard(path).fields
                       if spec.record_group == "condition"]

    def _read(self, reply):
        from metasource.router.passage_reader import LLMPassageReader, RecordRequest

        invoke = _scripted(reply if isinstance(reply, str) else json.dumps(reply))
        request = RecordRequest("condition", self.group.description, self.group.identified_by,
                                self.fields, self.PASSAGE)
        return LLMPassageReader(invoke).read_records(request=request), invoke.prompts

    def test_each_record_is_its_values_with_their_quotes(self):
        records, prompts = self._read({"records": [
            {"condition_label": {"value": "acclimation", "quote": ACCLIMATED},
             "temperature": {"value": 23, "quote": ACCLIMATED}},
            {"temperature": {"value": 28, "quote": TESTED},
             "photoperiod": {"value": "16L:8D", "quote": TESTED}},
        ], "confidence": "high"})
        self.assertEqual([{path: v.value for path, v in r.items()} for r in records],
                         [{"condition_label": "acclimation", "temperature": 23},
                          {"temperature": 28, "photoperiod": "16L:8D"}])
        self.assertEqual((records[0]["temperature"].confidence, records[0]["temperature"].grounded),
                         ("high", True))
        self.assertIn("condition — The conditions the animals were kept and tested in.", prompts[0])
        self.assertIn("told apart by condition_label, temperature, photoperiod", prompts[0])

    def test_what_cannot_be_cited_is_dropped_and_an_unfound_quote_capped(self):
        records, _ = self._read({"records": [
            {"temperature": {"value": 23}, "title": {"value": "x", "quote": ACCLIMATED},
             "photoperiod": {"value": "12:12", "quote": "under a 12:12 cycle"}},
            {"temperature": {"value": 28}},
        ], "confidence": "high"})
        [record] = records
        self.assertEqual(list(record), ["photoperiod"])
        self.assertEqual((record["photoperiod"].confidence, record["photoperiod"].grounded),
                         ("low", False))

    def test_a_garbled_reply_is_no_record(self):
        self.assertEqual(self._read("not json")[0], [])


class RouteRecordsTest(unittest.TestCase):
    """Routing reads a passage stating a field of the property for its records too."""

    TEXT = f"# Methods\n\n{ACCLIMATED} {TESTED}.\n"

    def setUp(self):
        from metasource.context import create_context

        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "readme.md").write_text(self.TEXT)
        (self.dir / "s.yaml").write_text(STANDARD)
        self.standard = self.dir / "s.yaml"
        self.doc = create_context(str(self.dir / "readme.md"), name="readme")

    def tearDown(self):
        clear_registry()

    def _route(self, repeating):
        from metasource.router import route_fields
        from metasource.router.passage_reader import LLMPassageReader

        def reply(prompt):
            if "for what it describes of one property" in prompt:
                return json.dumps({"records": [
                    {"condition_label": {"value": "acclimation", "quote": ACCLIMATED},
                     "temperature": {"value": 23, "quote": ACCLIMATED}}], "confidence": "high"})
            return json.dumps({"temperature": {"stated": True, "value": 28, "quotes": [TESTED],
                                               "confidence": "high"}})

        invoke = _scripted(reply)
        plan = route_fields(read_standard(self.standard), docs=[self.doc],
                            reader=LLMPassageReader(invoke), repeating=repeating)
        return plan, [p for p in invoke.prompts if "for what it describes" in p]

    def test_a_passage_stating_a_field_of_the_property_is_read_for_its_records(self):
        plan, asked = self._route(read_standard(self.standard).repeating)
        self.assertEqual(len(asked), 1)
        [told] = plan.described["condition"]
        temperature = told.values["temperature"]
        self.assertEqual((told.passage, temperature.value), ("doc::readme", 23))
        self.assertTrue(temperature.citations[0].startswith("readme#"))
        self.assertEqual(temperature.exact, (True,))
        again = FieldPlan.from_dict(json.loads(json.dumps(plan.to_dict(), default=str)))
        self.assertEqual(again.described, plan.described)

    def test_without_a_repeating_property_no_passage_is_read_for_records(self):
        plan, asked = self._route(None)
        self.assertEqual((plan.described, asked), ({}, []))
        self.assertNotIn("described_records", plan.to_dict())


if __name__ == "__main__":
    unittest.main()

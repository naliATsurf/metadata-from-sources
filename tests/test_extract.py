"""Tests for extraction (metasource/extract/): reading a routed plan into a record.

What is worth testing here is not that a value arrives — it is everything extraction
refuses to do. A plan no judge decided is not extracted from; a column holding two
values does not answer a single-valued field with the first of them; a value that
cannot be the field's type does not become a string; and a field nothing states is
empty and *said* to be empty rather than quietly missing.
"""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import pandas as pd

from metasource import thresholds
from metasource.context.base_context import EvidenceRef
from metasource.extract import (
    FilesChanged,
    MetadataRecord,
    PlanWithoutValues,
    UnjudgedRouting,
    extract_fields,
    open_bundle,
    support_of,
    to_field_type,
)
from metasource.router import Catalog, FieldPlan, FieldRouting, ResolvedBundle, StatedValue
from metasource.router.bundle import fingerprints_of
from metasource.schemas import read_schema
from metasource.tools.base import clear_registry

SCHEMA = """
name: extraction_test
fields:
  title:
    type: str
    required: true
    description: Title of the dataset
  depth:
    type: float
    description: The depth the samples were taken at
  site:
    type: str
    description: The site sampled
  taxa:
    type: list[str]
    description: Every taxon recorded
  sample_size:
    type: int
    description: The number of records
  collected_on:
    type: str
    description: The date the data was collected
"""


def _column(resource: str, name: str) -> EvidenceRef:
    return EvidenceRef(resource=resource, locator=name, kind="computed_column",
                       snippet=name, score=0.0)


def _tool(resource: str, name: str) -> EvidenceRef:
    return EvidenceRef(resource=resource, locator=name, kind="tool", snippet=name, score=0.0)


def _span(resource: str, start: int, end: int) -> EvidenceRef:
    return EvidenceRef(resource=resource, locator=(start, end), kind="quoted_span",
                       snippet="", score=0.0)


class ExtractionTestBase(unittest.TestCase):
    """A two-table bundle with a document, and a schema written for it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        pd.DataFrame({
            "site": ["Clew Bay"] * 4,
            "depth": [2.5, 2.5, 2.5, 2.5],
            "taxon": ["ABC", "DEF", "ABC", "GHI"],
            "note": ["clear", "murky", "clear", "calm"],
        }).to_csv(self.dir / "obs.csv", index=False)
        pd.DataFrame({"site": ["Killary"], "depth": [9.0]}).to_csv(
            self.dir / "other.csv", index=False
        )
        (self.dir / "doc.md").write_text(
            "# Clew Bay Benthos\n\nSampling ran for four weeks in June 2021.\n"
        )
        (self.dir / "schema.yaml").write_text(SCHEMA)
        self.schema = str(self.dir / "schema.yaml")
        self.schema_read = read_schema(self.schema)
        self.resolved = ResolvedBundle(
            root=self.dir,
            tables=[self.dir / "obs.csv", self.dir / "other.csv"],
            codebooks=[],
            documents=[self.dir / "doc.md"],
            reader="off",
            catalog=Catalog(resource="obs", columns=[]),
        )

    def tearDown(self):
        clear_registry()

    def _plan(self, passages_read: bool = False, **routings: FieldRouting) -> FieldPlan:
        """A judged plan routing only the fields named; the rest are unanswered."""

        filled = dict(routings)
        for spec in self.schema_read.fields:
            filled.setdefault(spec.path, FieldRouting(
                field_path=spec.path, query=spec.description, status="unanswered", unanswered_note="nothing answers this field",
            ))
        return FieldPlan(
            schema_name=self.schema_read.schema_name,
            routings={s.path: filled[s.path] for s in self.schema_read.fields},
            judged=True, passages_read=passages_read,
        )

    def _extract(self, plan: FieldPlan, **kwargs) -> MetadataRecord:
        return extract_fields(plan, self.resolved, self.schema, **kwargs)


class RefusalTest(ExtractionTestBase):
    def test_an_unjudged_plan_is_refused(self):
        """Without judges the router's pick is BM25's rank 1, which over-answers."""
        plan = self._plan()
        plan.judged = False
        with self.assertRaises(UnjudgedRouting) as caught:
            self._extract(plan)
        self.assertIn("metasource route --llm", str(caught.exception))

    def test_a_plan_routed_for_another_schema_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            extract_fields(self._plan(), self.resolved, "quickstart")
        self.assertIn("routed for", str(caught.exception))


class ChangedFilesTest(ExtractionTestBase):
    """A file changed since the catalog was made makes the catalog, the plan and its
    quotes stale — none of it the routing's fault — so extraction stops and says so."""

    def setUp(self):
        super().setUp()
        files = [*self.resolved.tables, *self.resolved.documents]
        self.resolved = replace(self.resolved, fingerprints=fingerprints_of(files))

    def test_unchanged_files_are_extracted(self):
        self.assertIsInstance(self._extract(self._plan()), MetadataRecord)

    def test_a_changed_file_is_refused_by_name(self):
        doc = self.dir / "doc.md"
        doc.write_text(doc.read_text().replace("June 2021", "July 2022"))
        with self.assertRaises(FilesChanged) as caught:
            self._extract(self._plan())
        self.assertIn("doc.md changed since the catalog", str(caught.exception))
        self.assertIn("resolve and route the folder again", str(caught.exception))

    def test_a_changed_table_is_refused_too(self):
        """A column is read when extracting: a changed table would give new values
        under an old routing."""
        (self.dir / "other.csv").write_text("site,depth\nKillary,12.0\n")
        with self.assertRaises(FilesChanged) as caught:
            self._extract(self._plan())
        self.assertIn("other.csv", str(caught.exception))

    def test_a_file_that_is_gone_is_refused(self):
        (self.dir / "doc.md").unlink()
        with self.assertRaises(FilesChanged):
            self._extract(self._plan())

    def test_a_catalog_saved_without_fingerprints_is_not_checked(self):
        self.resolved = replace(self.resolved, fingerprints={})
        (self.dir / "other.csv").write_text("site,depth\nKillary,12.0\n")
        self.assertIsInstance(self._extract(self._plan()), MetadataRecord)

    def test_an_unknown_schema_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            extract_fields(self._plan(), self.resolved, "no_such_schema")
        self.assertIn("Unknown schema", str(caught.exception))

    def test_a_plan_routed_before_the_passage_reader_read_values_is_refused(self):
        """Its document fields carry quotes and no value; extracting would call them silent."""
        plan = self._plan(passages_read=True, collected_on=FieldRouting(
            field_path="collected_on", query="", status="routed",
            match="medium", candidates=[_span("doc", 20, 61)],
        ))
        with self.assertRaises(PlanWithoutValues) as caught:
            self._extract(plan)
        self.assertIn("collected_on", str(caught.exception))
        self.assertIn("metasource route --llm", str(caught.exception))

    def test_a_plan_saved_in_that_shape_by_an_older_version_is_refused(self):
        """Its judge chose a passage and kept no value: a passage reader read it."""
        old = self._plan().to_dict()
        del old["passages_read"]
        old["routings"]["collected_on"] = {
            "field_path": "collected_on", "status": "routed", "match": "medium",
            "judge_choice": "doc::doc", "candidates": [_span("doc", 20, 61).to_dict()]}
        with self.assertRaises(PlanWithoutValues):
            self._extract(FieldPlan.from_dict(old))

    def test_a_field_nothing_answers_says_why_in_the_matchers_words(self):
        plan = self._plan(collected_on=FieldRouting(
            field_path="collected_on", query="", status="unanswered",
            column_note="no column holds a date",
            unanswered_note="none of the 2 passages read states it"))
        value = self._extract(plan).values["collected_on"]
        self.assertEqual((value.status, value.reason), (
            "not_stated", "no column holds a date; none of the 2 passages read states it"))


class ColumnValueTest(ExtractionTestBase):
    def _routed(self, field: str, *columns) -> FieldPlan:
        return self._plan(**{field: FieldRouting(
            field_path=field, query="", status="routed",
            match="high", candidates=list(columns),
        )})

    def test_a_column_holding_one_value_answers_the_field(self):
        value = self._extract(self._routed("site", _column("obs", "site"))).values["site"]
        self.assertEqual(value.value, "Clew Bay")
        self.assertEqual(value.status, "filled")
        self.assertEqual(value.support, "computed")
        self.assertEqual(value.assurance, "high")
        self.assertEqual(value.citation, "obs::site")

    def test_a_column_holding_several_values_makes_the_field_vary(self):
        """Rule 1: a single-valued field is not answered by the first of several. It
        varies, and the record holds every value — in the metadata too — rather than
        a gap."""
        record = self._extract(self._routed("site", _column("obs", "taxon")))
        value = record.values["site"]
        self.assertEqual(value.status, "varies")
        self.assertEqual(sorted(value.value), ["ABC", "DEF", "GHI"])
        self.assertEqual(value.citation, "obs::taxon")
        self.assertEqual(value.assurance, "high")
        self.assertEqual(
            sorted(c["value"] for c in value.considered), ["ABC", "DEF", "GHI"]
        )
        self.assertNotIn("site", [gap.field for gap in record.gaps])
        self.assertEqual(sorted(record.metadata()["site"]), ["ABC", "DEF", "GHI"])
        coverage = record.coverage()
        self.assertEqual((coverage["varies"], coverage["answered"] - coverage["filled"]), (1, 1))

    def test_a_field_that_holds_many_takes_every_value(self):
        value = self._extract(self._routed("taxa", _column("obs", "taxon"))).values["taxa"]
        self.assertEqual(value.status, "filled")
        self.assertEqual(sorted(value.value), ["ABC", "DEF", "GHI"])

    def test_a_varying_field_saved_without_its_values_gets_them_back(self):
        """A record saved before varying fields kept their values reads as a new one."""
        record = self._extract(self._routed("site", _column("obs", "taxon")))
        saved = record.to_dict()
        saved["values"]["site"]["value"] = None          # as an older record holds it
        read = MetadataRecord.from_dict(saved).values["site"]
        self.assertEqual(sorted(read.value), ["ABC", "DEF", "GHI"])
        self.assertEqual(read.considered, saved["values"]["site"]["considered"])
        self.assertTrue(read.answered)

    def test_a_column_with_more_values_than_the_cap_is_not_listed(self):
        """Reporting 2 000 distinct values as metadata is reporting the data."""
        with thresholds.use(thresholds.Thresholds(extract_column_distinct_max=2)):
            record = self._extract(self._routed("taxa", _column("obs", "taxon")))
        value = record.values["taxa"]
        self.assertEqual(value.status, "varies")
        self.assertIsNone(value.value)
        self.assertIn("more than 2 distinct values", value.reason)
        # Values that could not all be listed are not recorded: the field is a gap.
        self.assertIn("taxa", [gap.field for gap in record.gaps])
        self.assertNotIn("taxa", record.metadata())

    def test_a_value_that_cannot_be_the_fields_type_is_invalid(self):
        """Rule 3: `"clear"` does not quietly become a float."""
        record = self._extract(self._routed("depth", _column("obs", "note")))
        value = record.values["depth"]
        self.assertEqual(value.status, "invalid")
        self.assertIsNone(value.value)
        self.assertEqual([c["value"] for c in value.considered][:1], ["clear"])
        self.assertIn("depth", [gap.field for gap in record.gaps])

    def test_a_string_that_can_be_the_fields_type_is_converted(self):
        value = self._extract(self._routed("depth", _column("obs", "depth"))).values["depth"]
        self.assertEqual(value.value, 2.5)
        self.assertIsInstance(value.value, float)

    def test_the_same_column_in_two_tables_is_one_source_that_varies(self):
        """One variable read in two tables: their values are the data's, not rivals."""
        record = self._extract(
            self._routed("site", _column("obs", "site"), _column("other", "site"))
        )
        value = record.values["site"]
        self.assertEqual(value.status, "varies")
        self.assertEqual(sorted(value.value), ["Clew Bay", "Killary"])
        self.assertEqual(value.citation, "obs::site; other::site")
        self.assertEqual(
            sorted(c["value"] for c in value.considered), ["Clew Bay", "Killary"]
        )

    def test_a_value_the_arbiter_settles_says_so_in_the_record(self):
        """Two spellings of one site across two tables, judged one value by a model."""
        import json

        from metasource.extract import LLMArbiter

        answer = {"site": {"decision": "same", "id": "v1", "confidence": "high",
                           "because": "one bay"}}
        arbiter = LLMArbiter(lambda prompt: json.dumps(answer))
        value = self._extract(
            self._routed("site", _column("obs", "site"), _column("other", "site")),
            arbiter=arbiter,
        ).values["site"]
        self.assertEqual((value.status, value.value, value.settled_by),
                         ("filled", "Clew Bay", "arbiter"))
        self.assertIn("the same", value.reason)

    def test_a_field_holding_many_takes_every_tables_values(self):
        value = self._extract(
            self._routed("taxa", _column("obs", "site"), _column("other", "site"))
        ).values["taxa"]
        self.assertEqual(value.value, ["Clew Bay", "Killary"])
        self.assertEqual(value.citation, "obs::site; other::site")


class ToolValueTest(ExtractionTestBase):
    def _routed(self) -> FieldPlan:
        return self._plan(sample_size=FieldRouting(
            field_path="sample_size", query="", status="routed",
            match="high", candidates=[_tool("obs", "get_item_count")],
            tool_choice="tool::get_item_count", tool_arguments=[{"resource": "obs"}],
        ))

    def test_a_tool_runs_on_the_arguments_the_router_bound(self):
        value = self._extract(self._routed()).values["sample_size"]
        self.assertEqual(value.value, 4)
        self.assertEqual(value.support, "computed")
        self.assertEqual(value.assurance, "high")
        self.assertEqual(value.citation, "get_item_count(obs)")

    def test_the_value_cites_the_ledger_entry_that_produced_it(self):
        record = self._extract(self._routed())
        cited = record.values["sample_size"].evidence
        self.assertTrue(cited)
        by_id = {entry["id"]: entry for entry in record.evidence}
        self.assertEqual(by_id[cited[0]]["tool"], "get_item_count")
        self.assertEqual(by_id[cited[0]]["result"], 4)

    def _per_table(self, field: str, tool: str) -> FieldPlan:
        return self._plan(**{field: FieldRouting(
            field_path=field, query="", status="routed", match="high",
            candidates=[_tool("obs", tool), _tool("other", tool)],
            tool_choice=f"tool::{tool}",
            tool_arguments=[{"resource": "obs"}, {"resource": "other"}],
        )})

    def test_runs_on_several_tables_make_one_value_where_the_tool_says_how(self):
        """Each table's column names, together: the dataset's variables."""
        value = self._extract(self._per_table("taxa", "get_field_names")).values["taxa"]
        self.assertEqual(value.value, ["site", "depth", "taxon", "note"])
        self.assertEqual(value.citation,
                         "get_field_names(obs); get_field_names(other)")

    def test_runs_that_differ_without_a_way_to_combine_vary(self):
        """Row counts of two tables are not parts of one count, and not rivals either."""
        value = self._extract(self._per_table("sample_size", "get_item_count")).values["sample_size"]
        self.assertEqual(value.status, "varies")
        self.assertEqual(sorted(c["value"] for c in value.considered), [1, 4])

    def test_a_count_answers_a_field_the_schema_types_as_text(self):
        """`site` is text; the row count is 4, and the record says "4", computed."""
        plan = self._plan(site=FieldRouting(
            field_path="site", query="", status="routed",
            match="high", candidates=[_tool("obs", "get_item_count")],
            tool_choice="tool::get_item_count", tool_arguments=[{"resource": "obs"}],
        ))
        value = self._extract(plan).values["site"]
        self.assertEqual((value.status, value.value, value.support), ("filled", "4", "computed"))

    def test_a_tool_the_plan_names_but_the_registry_does_not_have_is_a_gap(self):
        plan = self._plan(sample_size=FieldRouting(
            field_path="sample_size", query="", status="routed",
            match="high", candidates=[_tool("obs", "count_the_fish")],
            tool_choice="tool::count_the_fish", tool_arguments=[{"resource": "obs"}],
        ))
        value = self._extract(plan).values["sample_size"]
        self.assertEqual(value.status, "not_stated")
        self.assertIn("not registered", value.reason)


class DocumentValueTest(ExtractionTestBase):
    """A document field: the passage reader read the value, extraction checks its quotes."""

    SENTENCE = "Sampling ran for four weeks in June 2021."
    HEADING = "# Clew Bay Benthos"

    def setUp(self):
        super().setUp()
        text = (self.dir / "doc.md").read_text()
        self.start = text.index(self.SENTENCE)
        self.end = self.start + len(self.SENTENCE)
        self.citation = f"doc#{self.start}-{self.end}"

    def _routed(self, field: str, *values: StatedValue) -> FieldPlan:
        """A document routing, its values as the passage reader read them."""
        return self._plan(**{field: FieldRouting(
            field_path=field, query="", status="routed",
            match="medium", candidates=[_span("doc", self.start, self.end)],
            passage_values=list(values),
        )})

    def _read(self, value, *, quote: str = SENTENCE, citation: str = "") -> StatedValue:
        """A value read from one quote, located at ``citation`` (the sentence's by default)."""
        return StatedValue(value, (quote,), (citation or self.citation,), "high", "")

    def test_a_value_as_written_in_its_quote_is_graded_quoted(self):
        value = self._extract(
            self._routed("collected_on", self._read("June 2021"))
        ).values["collected_on"]
        self.assertEqual(value.value, "June 2021")
        self.assertEqual(value.support, "quoted")
        self.assertEqual(value.citation, self.citation)

    def test_a_value_the_reader_converted_is_graded_lowest(self):
        """`28` is not in "four weeks", so the value is interpreted, never quoted."""
        value = self._extract(self._routed("sample_size", self._read(28))).values["sample_size"]
        self.assertEqual(value.value, 28)
        self.assertEqual(value.support, "interpreted")
        self.assertEqual(value.assurance, "low")

    def test_a_document_value_is_graded_by_how_sure_its_reader_was(self):
        """Two hops: the reader was sure the passage states it, and the value is in the
        sentence as written — re-readable from the file, as a column is recomputable."""
        value = self._extract(
            self._routed("collected_on", self._read("June 2021"))
        ).values["collected_on"]
        self.assertEqual(value.match, "high")
        self.assertEqual(value.support, "quoted")
        self.assertEqual(value.assurance, "high")

    def test_a_value_its_reader_was_unsure_of_stays_low(self):
        unsure = StatedValue("June 2021", (self.SENTENCE,), (self.citation,), "low", "")
        value = self._extract(self._routed("collected_on", unsure)).values["collected_on"]
        self.assertEqual((value.match, value.assurance), ("low", "low"))

    def test_the_quote_is_re_read_from_the_file_and_recorded(self):
        record = self._extract(self._routed("collected_on", self._read("June 2021")))
        entry = next(e for e in record.evidence if e["tool"] == "read_span")
        self.assertEqual(entry["result"], self.SENTENCE)
        self.assertEqual(entry["args"], {"start": self.start, "end": self.end})

    def test_a_value_read_across_two_sentences_cites_both(self):
        both = StatedValue(
            "Clew Bay Benthos, June 2021", (self.HEADING, self.SENTENCE),
            (f"doc#0-{len(self.HEADING)}", self.citation), "high", "",
        )
        value = self._extract(self._routed("title", both)).values["title"]
        self.assertEqual(value.citation, f"doc#0-{len(self.HEADING)}; {self.citation}")
        self.assertEqual(len(value.evidence), 2)

    def test_a_quote_that_is_not_exact_says_so_and_keeps_the_reader_s_words(self):
        loose = StatedValue("June 2021", ("Sampling ran for four-weeks in June 2021",),
                            (self.citation,), "high", "", exact=(False,))
        value = self._extract(self._routed("collected_on", loose)).values["collected_on"]
        self.assertEqual(value.value, "June 2021")
        # The final record keeps only the citation, so the citation says so.
        self.assertEqual(value.citation, f"{self.citation} (not exact)")
        [option] = value.considered
        self.assertEqual(list(option["inexact_quotes"].values()),
                         ["Sampling ran for four-weeks in June 2021"])
        self.assertEqual(list(option["inexact_quotes"]), value.evidence)
        exact = self._extract(self._routed("collected_on", self._read("June 2021")))
        self.assertNotIn("inexact_quotes", exact.values["collected_on"].considered[0])

    def test_a_passage_saying_the_field_does_not_apply_makes_it_not_applicable(self):
        denial = StatedValue(None, (self.SENTENCE,), (self.citation,), "high",
                             "sampling was not done", not_applicable=True)
        record = self._extract(self._routed("collected_on", denial))
        value = record.values["collected_on"]
        self.assertEqual((value.status, value.value, value.citation),
                         ("not_applicable", None, self.citation))
        self.assertEqual(value.reason, "not applicable, as a source says: sampling was not done")
        self.assertTrue(value.evidence)
        self.assertNotIn("collected_on", [gap.field for gap in record.gaps])
        # Its quote stays in the record's evidence, for a reader to check.
        self.assertTrue(any(entry["id"] in value.evidence for entry in record.evidence))

    def test_a_value_stated_elsewhere_wins_over_does_not_apply(self):
        denial = StatedValue(None, (self.HEADING,), (f"doc#0-{len(self.HEADING)}",), "high",
                             "", not_applicable=True)
        value = self._extract(
            self._routed("collected_on", self._read("June 2021"), denial)
        ).values["collected_on"]
        self.assertEqual((value.status, value.value), ("filled", "June 2021"))
        self.assertIn(f"a source says it does not apply: doc#0-{len(self.HEADING)}", value.reason)

    def test_a_quote_not_in_the_passage_as_written_says_so(self):
        """The reader ran, so the note must not tell anyone to run it."""
        paraphrase = StatedValue("June 2021", ("Sampling was in June 2021.",), (None,), "low", "")
        value = self._extract(self._routed("collected_on", paraphrase)).values["collected_on"]
        self.assertFalse(value.filled)
        self.assertIn("not in the passage as written", value.reason)
        self.assertNotIn("route again", value.reason)

    def test_a_passage_stating_several_numbers_for_one_makes_the_field_vary(self):
        """Two treatment levels in one sentence, for a field taking one number."""
        value = self._extract(
            self._routed("depth", self._read([2.5, 9.0]))
        ).values["depth"]
        self.assertEqual(value.status, "varies")
        self.assertEqual(sorted(c["value"] for c in value.considered), [2.5, 9.0])

    def test_a_passage_stated_without_a_value_is_not_filled(self):
        value = self._extract(
            self._routed("collected_on", self._read(None))
        ).values["collected_on"]
        self.assertEqual(value.status, "not_stated")
        self.assertIn("gave no value", value.reason)

    def test_a_passage_no_reader_read_says_to_route_with_it(self):
        plan = self._plan(collected_on=FieldRouting(
            field_path="collected_on", query="", status="routed",
            match="low", candidates=[_span("doc", 0, self.end)],
        ))
        value = self._extract(plan).values["collected_on"]
        self.assertEqual(value.status, "not_stated")
        self.assertIn("no passage reader read it", value.reason)

    def test_two_passages_giving_the_same_value_corroborate(self):
        heading = StatedValue(
            "Clew Bay Benthos", (self.HEADING,), (f"doc#0-{len(self.HEADING)}",), "high", ""
        )
        value = self._extract(self._routed("title", heading, heading)).values["title"]
        self.assertEqual(value.status, "filled")
        self.assertEqual(value.support, "quoted")


class VocabularyTest(DocumentValueTest):
    """A field with a controlled vocabulary takes one of its terms: the term a sentence
    means, graded classified, unless it states it as written."""

    VOCABULARY = SCHEMA + """  activity:
    type: str
    description: What the sampling was
    values:
      sampling: collecting animals in the field
      development: time or rate of development
      metabolic_rate: rate of energy use
"""

    def setUp(self):
        super().setUp()
        (self.dir / "schema.yaml").write_text(self.VOCABULARY)
        self.schema_read = read_schema(self.schema)

    def activity(self, value):
        return self._extract(self._routed("activity", self._read(value))).values["activity"]

    def test_a_term_the_sentence_states_as_written_is_quoted(self):
        value = self.activity("sampling")
        self.assertEqual((value.value, value.support, value.assurance),
                         ("sampling", "quoted", "high"))

    def test_a_term_the_sentence_means_is_classified_and_graded_medium(self):
        value = self.activity("Development")
        self.assertEqual((value.value, value.support, value.assurance),
                         ("development", "classified", "medium"))

    def test_a_term_written_differently_is_written_as_listed(self):
        self.assertEqual(self.activity("metabolic rate").value, "metabolic_rate")

    def test_a_value_outside_the_vocabulary_is_invalid_and_kept(self):
        value = self.activity("growth")
        self.assertEqual((value.status, value.value), ("invalid", None))
        self.assertIn("'growth' is not one of the values the field takes: sampling, "
                      "development, metabolic_rate", value.reason)
        self.assertEqual(value.considered[0]["value"], "growth")


class FilledByARegistryTest(DocumentValueTest):
    """A field a registry fills (``fill_from``) takes from the files only a value they
    write: one read from a sentence that does not write it is a guess — a species'
    family named from what a model knows — and is left for the registry, kept to read
    back."""

    REGISTRY_FILLED = SCHEMA + """  species:
    type: str
    description: The species sampled
    link_to: catalogue_of_life
  family:
    type: str
    description: The family of the species sampled
    fill_from: {field: species, take: family}
"""

    def setUp(self):
        super().setUp()
        (self.dir / "schema.yaml").write_text(self.REGISTRY_FILLED)
        self.schema_read = read_schema(self.schema)

    def test_a_value_the_files_do_not_write_is_left_for_the_registry_and_kept(self):
        value = self._extract(self._routed("family", self._read("Gadidae"))).values["family"]
        self.assertEqual((value.status, value.value), ("not_stated", None))
        self.assertIn("the files do not write it: 'Gadidae'", value.reason)
        self.assertIn("species's registry entry", value.reason)
        [guess] = value.considered
        self.assertEqual((guess["value"], guess["role"], guess["support"]),
                         ("Gadidae", "not_taken", "interpreted"))
        self.assertIn("not written in the files", guess["why"])

    def test_a_value_the_files_write_is_taken_and_a_guess_beside_it_is_not(self):
        heading = f"doc#0-{len(self.HEADING)}"
        value = self._extract(self._routed(
            "family", self._read("Benthos", quote=self.HEADING, citation=heading),
            self._read("Gadidae"),
        )).values["family"]
        self.assertEqual((value.status, value.value, value.support),
                         ("filled", "Benthos", "quoted"))
        self.assertEqual([(c["value"], c["role"]) for c in value.considered],
                         [("Benthos", "chosen"), ("Gadidae", "not_taken")])


class PdfValueTest(ExtractionTestBase):
    """A value quoted from a PDF: cited by offsets into its text, and by its page."""

    SENTENCE = "Sampling ran for four weeks in June 2021."

    def setUp(self):
        import dataclasses

        from minimal_pdf import Line, write_pdf

        super().setUp()
        write_pdf(self.dir / "paper.pdf", [
            [Line(72, 100, "Methods", 11, True), Line(72, 120, "Benthos was sampled by grab.")],
            [Line(72, 100, self.SENTENCE)],
        ])
        self.resolved = dataclasses.replace(self.resolved, documents=[self.dir / "paper.pdf"])
        with open_bundle(self.resolved) as opened:
            text = opened.documents.read_text("paper")
        self.start = text.index(self.SENTENCE)
        self.citation = f"paper#{self.start}-{self.start + len(self.SENTENCE)}"

    def test_the_record_cites_the_page_the_quote_is_on(self):
        plan = self._plan(collected_on=FieldRouting(
            field_path="collected_on", query="", status="routed",
            match="medium",
            candidates=[_span("paper", self.start, self.start + len(self.SENTENCE))],
            passage_values=[StatedValue("June 2021", (self.SENTENCE,), (self.citation,),
                                      "high", "")],
        ))
        value = self._extract(plan).values["collected_on"]
        self.assertEqual((value.value, value.support), ("June 2021", "quoted"))
        self.assertEqual(value.citation, f"{self.citation} (page 2)")


class WrittenForTheFieldTest(unittest.TestCase):
    """A value is written the way its field takes it, losing nothing, before it is typed."""

    def _typed(self, type_name: str, value):
        from metasource.schemas import read_schema

        folder = Path(tempfile.mkdtemp())
        (folder / "s.yaml").write_text(
            f"name: s\nfields:\n  f:\n    type: {type_name}\n    description: a field\n"
        )
        [spec] = read_schema(str(folder / "s.yaml")).fields
        return to_field_type(spec, value)

    def test_a_count_fills_a_text_field(self):
        """A tool counting individuals answers a field the schema types as text."""
        self.assertEqual(self._typed("str", 36), ("36", None))

    def test_a_whole_number_read_as_a_float_loses_its_point(self):
        self.assertEqual(self._typed("str", 12.0), ("12", None))

    def test_a_date_is_written_in_iso_8601(self):
        import datetime

        self.assertEqual(self._typed("str", datetime.datetime(2021, 6, 3)), ("2021-06-03", None))
        self.assertEqual(self._typed("str", datetime.datetime(2021, 6, 3, 9, 30)),
                         ("2021-06-03T09:30:00", None))

    def test_a_tools_dict_is_written_as_its_keys_and_values(self):
        value, why = self._typed("str", {"start": "2021-06-03", "end": "2021-06-28"})
        self.assertEqual((value, why), ("start: 2021-06-03, end: 2021-06-28", None))

    def test_a_list_is_written_as_its_items(self):
        self.assertEqual(self._typed("str", ["obs_id", "site_id"]), ("obs_id, site_id", None))

    def test_a_list_field_takes_a_lone_value_as_a_list_of_one(self):
        self.assertEqual(self._typed("list[str]", "GAMDUE"), (["GAMDUE"], None))
        self.assertEqual(self._typed("list[str]", [2020, 2021]), (["2020", "2021"], None))

    def test_nothing_is_read_out_of_text(self):
        """A number with its units is text; taking 21.5 from it would be interpreting."""
        value, why = self._typed("float", "21.5 °C")
        self.assertIsNone(value)
        self.assertIn("is not Optional[float]", why)

    def test_no_value_is_not_a_null_value(self):
        value, why = self._typed("str", None)
        self.assertIsNone(value)
        self.assertIsNotNone(why)


class SupportTest(unittest.TestCase):
    """How a value read from quotes follows from them."""

    def test_a_value_in_one_of_the_quotes_is_quoted(self):
        self.assertEqual(support_of("CC BY 4.0", ["Intro.", "Released under CC BY 4.0."]),
                         "quoted")

    def test_a_list_is_quoted_when_every_item_is_in_a_quote(self):
        quotes = ["Cod were caught.", "So were haddock."]
        self.assertEqual(support_of(["cod", "haddock"], quotes), "quoted")
        self.assertEqual(support_of(["cod", "plaice"], quotes), "interpreted")

    def test_a_whole_number_read_as_a_float_is_as_written(self):
        self.assertEqual(support_of(12.0, ["Kept at 12 °C."]), "quoted")

    def test_a_converted_value_is_interpreted(self):
        self.assertEqual(support_of(28, ["It ran for four weeks."]), "interpreted")


class DisagreementTest(ExtractionTestBase):
    """A column beside a tool — the router's unsettled case, settled here."""

    def test_a_tool_and_a_column_that_agree_corroborate(self):
        plan = self._plan(site=FieldRouting(
            field_path="site", query="", status="routed",
            match="high", candidates=[_column("obs", "site"), _column("obs", "site")],
        ))
        value = self._extract(plan).values["site"]
        self.assertEqual(value.status, "filled")
        self.assertEqual(value.value, "Clew Bay")

    def _column_and_count(self, column: str, count: str) -> FieldPlan:
        """``sample_size`` answered by ``other::depth`` (9) and a row count of ``obs``
        (4), graded ``column`` and ``count`` by the router."""
        return self._plan(sample_size=FieldRouting(
            field_path="sample_size", query="", status="routed", match=column,
            candidates=[replace(_column("other", "depth"), match=column),
                        replace(_tool("obs", "get_item_count"), match=count)],
            tool_choice="tool::get_item_count", tool_arguments=[{"resource": "obs"}],
        ))

    def test_a_tool_and_a_column_are_each_weighed_by_their_own_grade(self):
        value = self._extract(self._column_and_count("low", "medium")).values["sample_size"]
        self.assertEqual((value.status, value.value), ("filled", 4))
        self.assertEqual({c["citation"]: c["match"] for c in value.considered},
                         {"other::depth": "low", "get_item_count(obs)": "medium"})

    def test_a_tool_and_a_column_graded_alike_conflict(self):
        value = self._extract(self._column_and_count("medium", "medium")).values["sample_size"]
        self.assertEqual(value.status, "conflict")

    def _beside_a_sentence(self, field: str, column: EvidenceRef, stated) -> FieldPlan:
        """A field the data answers with ``column``, and a sentence stating ``stated``."""
        text = (self.dir / "doc.md").read_text()
        start = text.index("Sampling")
        quote, citation = text[start:start + 20], f"doc#{start}-{start + 20}"
        return self._plan(**{field: FieldRouting(
            field_path=field, query="", status="routed",
            match="high",
            candidates=[column, _span("doc", start, start + 20)],
            passage_values=[StatedValue(stated, (quote,), (citation,), "high", "")],
        )})

    def test_the_data_and_a_document_that_agree_corroborate(self):
        value = self._extract(
            self._beside_a_sentence("site", _column("obs", "site"), "Clew Bay")
        ).values["site"]
        self.assertEqual((value.status, value.value), ("filled", "Clew Bay"))
        self.assertEqual(value.support, "computed")
        self.assertIn("the data and the documents", value.reason)

    def test_the_data_and_a_document_that_disagree_conflict(self):
        """The column grades higher, but a grade does not say which source is right."""
        value = self._extract(
            self._beside_a_sentence("site", _column("obs", "site"), "Killary")
        ).values["site"]
        self.assertEqual(value.status, "conflict")
        self.assertIsNone(value.value)
        self.assertIn("the data and the documents give different values", value.reason)
        self.assertEqual(
            {(c["value"], c["support"]) for c in value.considered},
            {("Clew Bay", "computed"), ("Killary", "interpreted")},
        )

    def test_a_sentence_listing_the_values_a_column_holds_corroborates_them(self):
        """Two photoperiods in a column, and a sentence naming the same two: the field
        varies over those values — not a third that lists them, and no dispute."""
        value = self._extract(self._beside_a_sentence(
            "site", _column("obs", "note"), ["Clear", "murky", "calm"],
        )).values["site"]
        self.assertEqual(value.status, "varies")
        self.assertEqual(
            {c["value"].casefold() for c in value.considered}, {"clear", "murky", "calm"}
        )
        self.assertIn("the same 3 values — the data and the documents", value.reason)

    def test_a_sentence_listing_a_value_the_data_does_not_hold_is_one_text(self):
        """A list for a text field is one answer, written out, unless the data holds
        every item: here it is a rival to the column's values."""
        value = self._extract(self._beside_a_sentence(
            "site", _column("obs", "note"), ["clear", "sunny"],
        )).values["site"]
        self.assertEqual(value.status, "conflict")
        self.assertIn("clear, sunny", [c["value"] for c in value.considered])

    def test_a_document_beside_a_column_of_several_values_is_disputed(self):
        """Without the sentence the field would vary; with it, a source may be wrong."""
        value = self._extract(
            self._beside_a_sentence("site", _column("obs", "taxon"), "Killary")
        ).values["site"]
        self.assertEqual(value.status, "conflict")
        self.assertEqual(len(value.considered), 4)

    def test_the_arbiter_may_choose_the_documents_value_over_the_datas(self):
        import json

        from metasource.extract import LLMArbiter

        def answer(prompt):
            chosen = next(line.split("]")[0].strip(" [") for line in prompt.splitlines()
                          if "'Killary'" in line)
            return json.dumps({"site": {"decision": "choose", "id": chosen,
                                        "confidence": "high", "because": "taxa are no site"}})

        value = self._extract(
            self._beside_a_sentence("site", _column("obs", "taxon"), "Killary"),
            arbiter=LLMArbiter(answer),
        ).values["site"]
        self.assertEqual((value.status, value.value, value.settled_by),
                         ("filled", "Killary", "arbiter"))

    def test_a_column_read_to_its_cap_still_disputes_a_document(self):
        """Its values read are the data's side, though none would fill the field alone."""
        with thresholds.use(thresholds.Thresholds(extract_column_distinct_max=2)):
            value = self._extract(
                self._beside_a_sentence("site", _column("obs", "taxon"), "Killary")
            ).values["site"]
        self.assertEqual(value.status, "conflict")
        self.assertIn("Killary", [c["value"] for c in value.considered])

    def test_a_list_against_a_column_read_to_its_cap_is_a_conflict(self):
        """A list cut short at the cap is no value to weigh a stated list against."""
        with thresholds.use(thresholds.Thresholds(extract_column_distinct_max=2)):
            value = self._extract(
                self._beside_a_sentence("taxa", _column("obs", "taxon"), ["ABC", "DEF"])
            ).values["taxa"]
        self.assertEqual(value.status, "conflict")
        self.assertIn("more distinct values than are read", value.reason)


class GapsAndRecordTest(ExtractionTestBase):
    def test_a_required_field_nothing_states_is_a_gap_not_an_error(self):
        """Rule 4: the record is not validated against the schema's model."""
        record = self._extract(self._plan())
        self.assertIsNone(record.values["title"].value)
        gap = next(g for g in record.gaps if g.field == "title")
        self.assertIn("required", gap.why)

    def test_each_value_says_whether_the_schema_requires_it(self):
        record = self._extract(self._plan())
        self.assertTrue(record.values["title"].required)
        self.assertFalse(record.values["depth"].required)
        read = MetadataRecord.from_dict(record.to_dict())
        self.assertTrue(read.values["title"].required)

    def test_an_optional_field_nothing_states_is_not_a_gap(self):
        record = self._extract(self._plan())
        self.assertNotIn("depth", [gap.field for gap in record.gaps])
        self.assertEqual(record.values["depth"].status, "not_stated")

    def test_the_record_holds_no_copy_of_the_routing_it_was_extracted_from(self):
        """The routing is the field plan, saved on its own; a record saved with a copy
        before it was dropped still reads back."""
        record = self._extract(self._plan())
        self.assertNotIn("routing", record.to_dict())
        saved_with_a_copy = {**record.to_dict(), "routing": self._plan().to_dict()}
        self.assertEqual(
            MetadataRecord.from_dict(saved_with_a_copy).to_dict(), record.to_dict()
        )

    def test_the_record_round_trips_through_a_file(self):
        record = self._extract(self._plan(site=FieldRouting(
            field_path="site", query="", status="routed",
            match="high", candidates=[_column("obs", "site")],
        )))
        path = record.save(self.dir / "record.json")
        self.assertEqual(MetadataRecord.load(path).to_dict(), record.to_dict())

    def test_the_plain_mapping_holds_only_filled_fields(self):
        record = self._extract(self._plan(site=FieldRouting(
            field_path="site", query="", status="routed",
            match="high", candidates=[_column("obs", "site")],
        )))
        self.assertEqual(record.metadata(), {"site": "Clew Bay"})

    def test_coverage_counts_what_was_filled_and_how_well(self):
        record = self._extract(self._plan(site=FieldRouting(
            field_path="site", query="", status="routed",
            match="high", candidates=[_column("obs", "site")],
        )))
        coverage = record.coverage()
        self.assertEqual(coverage["total"], 6)
        self.assertEqual(coverage["filled"], 1)
        self.assertEqual(coverage["by_assurance"], {"high": 1})
        # A count: the gaps themselves are the record's own, not copied here.
        self.assertEqual(coverage["gaps"], len(record.gaps))


class OpenBundleTest(ExtractionTestBase):
    def test_both_modalities_are_open_at_once(self):
        """The one-context assumption is what made extraction impossible before."""
        with open_bundle(self.resolved) as opened:
            self.assertEqual(sorted(opened.tables.resources), ["obs", "other"])
            self.assertEqual(opened.documents.resources, ["doc"])

    def test_the_contexts_are_released_with_the_block(self):
        from metasource.tools.base import get_context

        with open_bundle(self.resolved) as opened:
            key = opened.tables_key
            self.assertIsNotNone(get_context(key))
        with self.assertRaises(KeyError):
            get_context(key)

    def test_read_span_refuses_a_span_the_document_does_not_have(self):
        from metasource.tools.text import read_span

        with open_bundle(self.resolved) as opened:
            with self.assertRaises(Exception):
                read_span(opened.documents_key, resource="doc", start=0, end=10_000)


if __name__ == "__main__":
    unittest.main()


class ApplicabilityTest(ExtractionTestBase):
    """Extraction applies the schema's rules once every field is read: a field the
    rule says does not apply, and nothing states, is not applicable, not a gap."""

    HEADING = "# Clew Bay Benthos"

    def setUp(self):
        super().setUp()
        ruled = SCHEMA.replace(
            "  depth:\n    type: float\n",
            "  depth:\n    type: float\n    required: true\n    applies_when: {realm: marine}\n",
        ) + ("  realm:\n    type: str\n    description: The realm sampled\n"
             "    values: [terrestrial, marine]\n")
        (self.dir / "schema.yaml").write_text(ruled)
        self.schema_read = read_schema(self.schema)

    def _realm(self, realm):
        return self._plan(realm=FieldRouting(
            field_path="realm", query="", status="routed", match="high",
            candidates=[_span("doc", 0, len(self.HEADING))],
            passage_values=[StatedValue(realm, (self.HEADING,),
                                      (f"doc#0-{len(self.HEADING)}",), "high", "")],
        ))

    def test_a_field_whose_rule_fails_is_not_applicable_and_no_gap(self):
        record = self._extract(self._realm("terrestrial"))
        depth = record.values["depth"]
        self.assertEqual(depth.status, "not_applicable")
        self.assertIn("realm is terrestrial; the schema applies it when realm is marine",
                      depth.reason)
        self.assertNotIn("depth", [gap.field for gap in record.gaps])
        self.assertEqual(record.coverage()["by_status"]["not_applicable"], 1)
        self.assertNotIn("depth", record.metadata())

    def test_a_field_whose_rule_holds_is_a_gap_as_before(self):
        record = self._extract(self._realm("marine"))
        self.assertEqual(record.values["depth"].status, "not_stated")
        self.assertIn("depth", [gap.field for gap in record.gaps])

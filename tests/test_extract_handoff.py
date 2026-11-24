"""The routing is produced once and extracted separately — in memory or from a file.

The stages hand on artifacts, not objects: `route --catalog … ` writes a field plan and
`extract --plan …` reads it back, so a routing can be inspected, kept, and extracted
later or elsewhere. What is tested here is that the artifact survives the trip, and
that the command's refusals reach the terminal as refusals.
"""

import argparse
import io
import tempfile
import unittest
from pathlib import Path

from rich.console import Console

from metasource.cli import extract as extract_command
from metasource.cli import resolve as resolve_command
from metasource.pipelines import route
from metasource.pipelines.models import Judges
from metasource.router import ColumnMatcher, FieldPlan, PassageReader, ResolvedBundle, ToolMatcher
from metasource.router.judge import TOOL_PREFIX, Verdict, contains
from metasource.tools.base import clear_registry

BUNDLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"
STANDARD = "quickstart"


def _quiet() -> Console:
    return Console(file=io.StringIO())


class _Tools(ToolMatcher):
    """Only the record count is computed — what the test bundle's table can answer."""

    def match(self, *, fields, cards):
        return {
            f.path: Verdict(choice=f"{TOOL_PREFIX}get_item_count",
                            because="the row count", confidence="high")
            for f in fields if f.path == "record_count"
        }


class _Columns(ColumnMatcher):
    def match_many(self, *, requests):
        picks = {}
        for fields, cards in requests:
            refs = [card["ref"] for card in cards]
            for f in fields:
                if f.path == "record_count[resource]":
                    table = next((r for r in refs if r.startswith("table::")), None)
                    picks[f.path] = Verdict(choice=table, because="the one table",
                                            confidence="high")
        return picks


TITLE = "Thermal tolerance of stream macroinvertebrates in the west of Ireland, 2021"


class _Passages(PassageReader):
    """What a reader finds in the bundle's two documents, and nothing else.

    The README and the article both state the title, and agree; both state the licence,
    and disagree; the README states the funding across two sentences. A field is stated
    in a passage holding every one of its quotes.
    """

    READINGS = {
        "title": [(TITLE, (TITLE,))],
        "license": [
            ("CC BY 4.0", ("Released under the Creative Commons Attribution 4.0 "
                           "International licence (CC BY 4.0).",)),
            ("CC0 1.0", ("The data are openly available under a CC0 1.0 public domain "
                         "dedication, with no conditions on reuse.",)),
        ],
        "funding": [("Irish Research Council, grant 19/FFP/6789", (
            "The sampling was funded by the Irish Research Council.",
            "Its grant reference is 19/FFP/6789.",
        ))],
    }

    def read(self, *, fields, passage):
        text = passage.get("text", "")
        verdicts = {}
        for f in fields:
            for value, quotes in self.READINGS.get(f.path, []):
                if all(contains(text, quote) for quote in quotes):
                    verdicts[f.path] = Verdict(
                        choice=passage["ref"], quotes=quotes, confidence="high",
                        grounded=True, because="the passage says so", value=value,
                    )
                    break
        return verdicts


def _judges() -> Judges:
    return Judges(tools=_Tools(), columns=_Columns(), passages=_Passages(), label="fake")


def _resolve() -> ResolvedBundle:
    args = resolve_command.build_parser().parse_args(["--bundle", str(BUNDLE)])
    return resolve_command.run(args, _quiet())


def _args(catalog: Path, plan: Path | None = None) -> argparse.Namespace:
    argv = ["--catalog", str(catalog), "--standard", STANDARD]
    if plan is not None:
        argv += ["--plan", str(plan)]
    return extract_command.build_parser().parse_args(argv)


def _shape(record) -> dict:
    """A record without its ledger ids, which are fresh per run and name no source: a
    quote that is not exact by the words quoted alone."""
    def strip(data: dict) -> dict:
        kept = {k: v for k, v in data.items() if k != "evidence"}
        if "inexact_quotes" in kept:
            kept["inexact_quotes"] = sorted(kept["inexact_quotes"].values())
        return kept

    return {
        path: {
            **strip(value.to_dict()),
            "considered": [strip(c) for c in value.considered],
        }
        for path, value in record.values.items()
    }


class ExtractionConsumesRoutingTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        self.resolved = _resolve()
        self.plan = route(self.resolved, STANDARD, judges=_judges())

    def tearDown(self):
        clear_registry()

    def test_extracting_from_a_file_matches_extracting_in_memory(self):
        catalog = self.resolved.save(self.out / "catalog.json")
        plan = self.out / "plan.yaml"
        self.plan.save(plan)

        from_file = extract_command.run(_args(catalog, plan), _quiet())
        in_memory = extract_command.run(
            _args(catalog), _quiet(), resolved=self.resolved, field_plan=self.plan
        )
        self.assertEqual(_shape(from_file.extracted), _shape(in_memory.extracted))

    def test_a_field_plan_survives_its_yaml(self):
        plan = self.out / "plan.yaml"
        self.plan.save(plan)
        self.assertEqual(FieldPlan.load(plan).to_dict(), self.plan.to_dict())
        as_json = self.plan.save(self.out / "plan.json")
        self.assertEqual(FieldPlan.load(as_json).to_dict(), self.plan.to_dict())

    def test_the_test_bundle_extracts_what_the_judges_routed(self):
        record = extract_command.run(
            _args(self.out / "unused.json"), _quiet(),
            resolved=self.resolved, field_plan=self.plan,
        ).extracted
        self.assertEqual(record.values["record_count"].value, 180)
        self.assertEqual(record.values["record_count"].support, "computed")
        self.assertEqual(record.values["abstract"].status, "not_stated")

    def test_two_passages_giving_one_value_corroborate(self):
        """The README's heading and the article both name the dataset."""
        title = self._record().values["title"]
        self.assertEqual((title.status, title.value, title.support), ("filled", TITLE, "quoted"))
        self.assertEqual(title.reason, "the same value from 2 sources")

    def test_two_passages_giving_two_values_are_a_conflict(self):
        """The README says CC BY 4.0, the article CC0: nothing here can choose."""
        license = self._record().values["license"]
        self.assertEqual(license.status, "conflict")
        self.assertIsNone(license.value)
        self.assertEqual(sorted(c["value"] for c in license.considered), ["CC BY 4.0", "CC0 1.0"])

    def test_a_value_stated_across_two_sentences_cites_both(self):
        funding = self._record().values["funding"]
        self.assertEqual(funding.value, "Irish Research Council, grant 19/FFP/6789")
        self.assertEqual(len(funding.citation.split("; ")), 2)
        self.assertEqual(len(funding.evidence), 2)
        self.assertEqual(funding.support, "interpreted")      # composed, not copied

    def _record(self):
        return extract_command.run(
            _args(self.out / "unused.json"), _quiet(),
            resolved=self.resolved, field_plan=self.plan,
        ).extracted

    def test_every_filled_value_cites_evidence_the_record_carries(self):
        record = extract_command.run(
            _args(self.out / "unused.json"), _quiet(),
            resolved=self.resolved, field_plan=self.plan,
        ).extracted
        carried = {entry["id"] for entry in record.evidence}
        for path, value in record.values.items():
            if value.filled:
                with self.subTest(field=path):
                    self.assertTrue(value.evidence)
                    self.assertTrue(set(value.evidence) <= carried)

    def test_an_unjudged_plan_stops_the_command(self):
        unjudged = route(self.resolved, STANDARD)
        with self.assertRaises(SystemExit) as caught:
            extract_command.run(
                _args(self.out / "unused.json"), _quiet(),
                resolved=self.resolved, field_plan=unjudged,
            )
        self.assertIn("without judges", str(caught.exception))

    def test_a_plan_routed_before_values_were_read_stops_the_command(self):
        from dataclasses import replace

        old = FieldPlan.from_dict(self.plan.to_dict())
        old.routings["title"] = replace(old.routings["title"], judge_values=[])
        with self.assertRaises(SystemExit) as caught:
            extract_command.run(
                _args(self.out / "unused.json"), _quiet(),
                resolved=self.resolved, field_plan=old,
            )
        self.assertIn("Route it again", str(caught.exception))

    def test_the_commands_one_model_is_the_arbiter(self):
        """A value stated in prose was read while routing; extraction's model only settles."""
        dests = {a.dest for a in extract_command.build_parser()._actions}
        self.assertEqual({d for d in dests if d.endswith("_model")}, {"arbiter_model"})

    def test_a_missing_resolution_says_how_to_make_one(self):
        with self.assertRaises(SystemExit) as caught:
            extract_command.run(_args(self.out / "absent.json"), _quiet())
        self.assertIn("metasource resolve --out", str(caught.exception))

    def test_a_missing_plan_says_how_to_route_one(self):
        catalog = self.resolved.save(self.out / "catalog.json")
        with self.assertRaises(SystemExit) as caught:
            extract_command.run(_args(catalog, self.out / "absent.yaml"), _quiet())
        self.assertIn("metasource route", str(caught.exception))

    def test_the_command_has_no_routing_arguments(self):
        """It extracts a routing; it does not make one."""
        dests = {a.dest for a in extract_command.build_parser()._actions}
        self.assertTrue(
            {"candidates", "search_doc", "column_matcher_model", "bundle"}.isdisjoint(dests)
        )


if __name__ == "__main__":
    unittest.main()

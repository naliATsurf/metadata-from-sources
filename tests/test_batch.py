"""``metasource batch``: every deposit in a folder, each stage's file saved as it is made,
a summary row per deposit, and a rerun that resumes where the last one stopped.

Nothing here reaches a model or the network: the judges are written in code, and the
registries answer from saved replies.
"""

import argparse
import csv
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest import mock

from registry_replies import saved_replies

from metasource.cli import batch as batch_command
from metasource.pipelines import batch
from metasource.pipelines.external_lookup import look_up
from metasource.pipelines.models import Judges
from metasource.router import ColumnMatcher, ToolMatcher
from metasource.router.judge import TOOL_PREFIX, Verdict
from metasource.run_settings import configured_runs

SAMPLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"
STANDARD = "quickstart"
FILES = ("catalog", "plan", "extracted", "external_lookups", "metadata", "record", "run")


class CountsRows(ToolMatcher):
    """A judge written in code, so a judged routing costs no model call."""

    def match(self, *, fields, cards):
        return {
            f.path: Verdict(choice=f"{TOOL_PREFIX}get_item_count",
                            because="the row count", confidence="high")
            for f in fields if f.path == "record_count"
        }


class PicksColumns(ColumnMatcher):
    """The table the count runs on, and the species column for `variables`."""

    def match_many(self, *, requests):
        picks = {}
        for fields, cards in requests:
            refs = [card["ref"] for card in cards]
            for f in fields:
                if f.path == "record_count[resource]":
                    choice = next((r for r in refs if r.startswith("table::")), None)
                elif f.path == "variables":
                    choice = next((r for r in refs if r.endswith("::sp")), None)
                else:
                    continue
                picks[f.path] = Verdict(choice=choice, because="the obvious one",
                                        confidence="high")
        return picks


def _runs(look_up_too: bool = True) -> dict:
    """The run settings in force, with the external lookup on."""
    runs = configured_runs()
    runs["external_lookup"] = {**runs["external_lookup"], "run": look_up_too}
    return runs


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.deposits = self.root / "deposits"
        for name in ("alpha", "beta"):
            shutil.copytree(SAMPLE, self.deposits / name)
        (self.deposits / "empty").mkdir()
        (self.deposits / "empty" / ".DS_Store").write_text("")
        (self.deposits / "notes").mkdir()                     # a deposit with no table
        (self.deposits / "notes" / "README.md").write_text("Fish reared at 20 C.\n")
        (self.deposits / "manifest.json").write_text("[]")    # a file, not a deposit
        self.out = self.root / "out"
        self.lines: list[str] = []

    @contextmanager
    def _offline(self, failing: str = ""):
        """The batch with code for judges, saved registry replies, and ``failing``'s
        extraction raising."""
        real_extract = batch.extract

        def extract(field_plan, resolved, standard, **kwargs):
            if resolved.root.name == failing:
                raise RuntimeError("the model could not be reached")
            return real_extract(field_plan, resolved, standard, **kwargs)

        judges = Judges(tools=CountsRows(), columns=PicksColumns(), label="fake")
        with mock.patch.object(batch, "build_judges", return_value=judges), \
                mock.patch.object(batch, "configured_runs", _runs), \
                mock.patch.object(batch, "extract", side_effect=extract), \
                mock.patch.object(batch, "look_up", side_effect=lambda record, standard,
                                  chooser=None: look_up(record, standard,
                                                        fetch=saved_replies())):
            yield

    def _run(self, the_batch=None, failing: str = ""):
        the_batch = the_batch or batch.Batch.start(self.deposits, self.out, STANDARD, "test")
        with self._offline(failing):
            rows = batch.run_batch(the_batch, self.lines.append)
        return the_batch, rows

    def _summary(self, the_batch) -> dict:
        with open(the_batch.folder / batch.SUMMARY_FILE) as f:
            return {row["deposit"]: row for row in csv.DictReader(f)}

    def test_each_deposit_has_every_stage_file_and_a_summary_row(self):
        the_batch, _ = self._run()
        self.assertTrue(the_batch.folder.name.startswith("deposits_results_"))
        for name in ("alpha", "beta"):
            for file in FILES:
                with self.subTest(deposit=name, file=file):
                    self.assertTrue((the_batch.folder / name / f"{name}_{file}.json").is_file())
        self.assertFalse(list(the_batch.folder.rglob("*.part")))
        self.assertFalse((the_batch.folder / "empty").exists())
        self.assertFalse((the_batch.folder / "notes").exists())
        self.assertFalse((the_batch.folder / "manifest.json").exists())

        summary = self._summary(the_batch)
        self.assertEqual({name: row["status"] for name, row in summary.items()},
                         {"alpha": "done", "beta": "done", "empty": "empty",
                          "notes": "no table"})
        self.assertIn("No table, so not run: notes", self.lines)
        record = json.loads((the_batch.folder / "alpha" / "alpha_record.json").read_text())
        self.assertEqual(int(summary["alpha"]["filled"]), record["coverage"]["filled"])
        self.assertEqual(int(summary["alpha"]["fields"]), record["coverage"]["total"])

        run = json.loads((the_batch.folder / "alpha" / "alpha_run.json").read_text())
        self.assertEqual([s["stage"] for s in run["stages"]],
                         ["resolve", "route", "extract", "external-lookup"])
        described = the_batch.described
        self.assertEqual((described["standard"], described["settings"]), (STANDARD, "test"))
        self.assertTrue(described["finished"])
        self.assertTrue(the_batch.done)

    def test_a_deposit_that_fails_is_recorded_and_the_batch_goes_on(self):
        the_batch, _ = self._run(failing="alpha")
        summary = self._summary(the_batch)
        self.assertEqual(summary["alpha"]["status"], "failed")
        self.assertIn("the model could not be reached", summary["alpha"]["error"])
        self.assertEqual(summary["beta"]["status"], "done")
        # What it saved before failing stays.
        folder = the_batch.folder / "alpha"
        self.assertTrue((folder / "alpha_catalog.json").is_file())
        self.assertTrue((folder / "alpha_plan.json").is_file())
        self.assertFalse((folder / "alpha_record.json").exists())
        self.assertFalse(the_batch.done)

    def test_a_rerun_runs_only_what_is_not_saved(self):
        the_batch, _ = self._run(failing="alpha")
        beta_record = (the_batch.folder / "beta" / "beta_record.json").read_text()
        with mock.patch.object(batch, "resolve_directory") as resolve, \
                mock.patch.object(batch, "route") as route:
            self._run(the_batch)
        # alpha's resolution and routing are read back, and beta is not run again.
        resolve.assert_not_called()
        route.assert_not_called()
        self.assertEqual((the_batch.folder / "beta" / "beta_record.json").read_text(),
                         beta_record)
        self.assertEqual(self._summary(the_batch)["alpha"]["status"], "done")
        self.assertTrue(the_batch.done)
        self.assertIn("  resolve: read back from alpha_catalog.json", self.lines)

    def test_the_batch_zips_into_a_folder_of_its_name(self):
        the_batch, _ = self._run()
        with zipfile.ZipFile(the_batch.zip()) as archive:
            names = archive.namelist()
        self.assertIn(f"{the_batch.folder.name}/alpha/alpha_record.json", names)
        self.assertIn(f"{the_batch.folder.name}/summary.csv", names)
        self.assertIn(f"{the_batch.folder.name}/batch.json", names)


class OpenBatchTest(unittest.TestCase):
    """Which batch the command runs: the last one when it did not finish and runs the
    same way, else a new one."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.deposits = self.root / "deposits"
        self.deposits.mkdir()
        self.out = self.root / "out"
        self.console = mock.Mock()
        # A second apart, as two runs would be, so each batch has a folder of its own.
        ticks = (datetime(2026, 11, 11, 10, 0, second) for second in range(60))
        clock = mock.patch.object(batch, "datetime", mock.Mock(now=lambda: next(ticks)))
        clock.start()
        self.addCleanup(clock.stop)

    def _args(self, **changed):
        return argparse.Namespace(**{"deposits": self.deposits, "out": self.out,
                                     "standard": STANDARD, "new": False, **changed})

    def _start(self, **kwargs):
        return batch_command.open_batch(self._args(**kwargs), self.console)

    def test_an_unfinished_batch_is_resumed(self):
        first = self._start()
        self.assertEqual(self._start().folder, first.folder)

    def test_a_finished_batch_another_standard_or_new_start_a_new_one(self):
        first = self._start()
        self.assertNotEqual(self._start(standard="other").folder, first.folder)
        second = batch.Batch.latest(self.deposits, self.out)
        self.assertNotEqual(self._start(new=True).folder, second.folder)
        third = batch.Batch.latest(self.deposits, self.out)
        third.finish()
        self.assertNotEqual(self._start().folder, third.folder)


class CommandTest(unittest.TestCase):
    """What the command makes beside the batch's folder: the run's log, and the zip
    only when ``--zip`` asks for it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "deposits").mkdir()
        self.out = self.root / "out"

    def _run(self, run_batch=None, **changed):
        args = argparse.Namespace(**{"deposits": self.root / "deposits", "out": self.out,
                                     "standard": STANDARD, "new": False, "zip": False,
                                     **changed})
        with mock.patch.object(batch_command, "run_batch",
                               side_effect=run_batch or (lambda batch, tell: {})):
            return batch_command.run(args, mock.Mock())

    def _zip_of(self, the_batch) -> Path:
        return the_batch.folder.with_name(f"{the_batch.folder.name}.zip")

    def test_no_zip_without_the_flag(self):
        self.assertFalse(self._zip_of(self._run()).exists())

    def test_a_zip_with_the_flag(self):
        self.assertTrue(self._zip_of(self._run(zip=True)).is_file())

    def test_the_run_writes_its_log_beside_the_batch_named_as_it_is(self):
        def run_batch(batch, tell):
            tell("[1/1] alpha")
            return {}

        the_batch = self._run(run_batch)
        (log,) = self.out.glob("*.log")
        self.assertRegex(log.name, r"^deposits_batch_\d{4}-\d\d-\d\d_\d{6}\.log$")
        text = log.read_text()
        self.assertIn(f"Starting {the_batch.folder}", text)
        self.assertIn("[1/1] alpha", text)
        self.assertIn("summary: ", text)

    def test_a_crash_s_traceback_is_kept_in_the_log(self):
        def run_batch(batch, tell):
            raise RuntimeError("the disk is full")

        with self.assertRaises(RuntimeError):
            self._run(run_batch)
        (log,) = self.out.glob("*.log")
        self.assertIn("RuntimeError: the disk is full", log.read_text())


class SummaryFormatTest(unittest.TestCase):
    def test_the_summary_has_its_columns_in_order(self):
        rows = {"a": batch.summary_row(Path("a"), batch.EMPTY)}
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        batch.write_summary(mock.Mock(folder=folder), rows)
        header = next(csv.reader(io.StringIO((folder / batch.SUMMARY_FILE).read_text())))
        self.assertEqual(tuple(header), batch.SUMMARY_COLUMNS)


if __name__ == "__main__":
    unittest.main()

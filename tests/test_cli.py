"""Tests for the shipped command line (metasource/cli/).

The commands are the surface two callers share — the terminal and the app's forms — so
what is tested here is the shape they both rely on, and that the generated reference
cannot fall behind it.
"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "_ext")))

from rich.console import Console

from metasource.cli import COMMANDS, main, schema, usage
from metasource.cli import display
from metasource.config import LLMSettings
from metasource.pipelines import DEFAULT_BUNDLE, models, resolve_directory
from metasource.router import FieldPlan
from metasource.tools.base import clear_registry


class CommandSurfaceTest(unittest.TestCase):
    def test_every_command_exposes_a_parser_and_an_entry_point(self):
        """A form can be built from any command, and the terminal can run it."""
        for name, module in COMMANDS.items():
            with self.subTest(command=name):
                parser = module.build_parser()
                self.assertTrue(parser.description)
                self.assertTrue(callable(module.main))
                self.assertEqual(parser.prog, f"metasource {name}")

    def test_usage_names_every_command(self):
        for name in COMMANDS:
            self.assertIn(name, usage())

    def test_an_unknown_command_prints_the_usage_and_fails(self):
        with self.assertRaises(SystemExit) as caught:
            main(["nonsense"])
        self.assertEqual(caught.exception.code, 2)


class FailedModelCallTest(unittest.TestCase):
    """A model call that fails stops the run and says so, rather than reading as a role
    that found nothing."""

    def test_the_error_names_the_role_and_its_model(self):
        class Unreachable:
            def invoke(self, prompt):
                raise ConnectionError("Connection error.")

        logged = []
        with mock.patch.object(models, "create_llm", return_value=Unreachable()), \
                mock.patch.object(models, "named_endpoint", return_value=None):
            invoke, _ = models.invoker(
                "passage_reader", models={"passage_reader": LLMSettings("m1", 0.0, "local")},
                log=lambda call: logged.append((call.role, call.done, call.error is not None)),
            )
            with self.assertRaises(models.ModelCallFailed) as caught:
                invoke("a prompt")
        self.assertIn("the passage reader's call to local:m1", str(caught.exception))
        self.assertIn("ConnectionError('Connection error.')", str(caught.exception))
        # Told when it is sent, then once more with its error.
        self.assertEqual(logged, [("passage_reader", False, False), ("passage_reader", True, True)])

    def test_calls_made_at_once_print_each_prompt_with_its_own_answer(self):
        """Three calls at once, the first to be sent the last to finish: each is printed
        whole once done, its prompt then its answer, numbered by when it was sent."""
        import re
        import time

        from rich.console import Console

        from metasource.cli.options import console_log
        from metasource.router.judge import dispatch

        class Slow:
            def invoke(self, prompt):
                time.sleep({"one": 0.3, "two": 0.15, "three": 0.0}[prompt])
                return mock.Mock(content=f"answer to {prompt}")

        console = Console(file=io.StringIO(), width=100, color_system=None)
        with mock.patch.object(models, "create_llm", return_value=Slow()), \
                mock.patch.object(models, "named_endpoint", return_value=None):
            invoke, _ = models.invoker(
                "passage_reader", models={"passage_reader": LLMSettings("m1", 0.0, "local")},
                log=console_log(console),
            )
            answers = dispatch(invoke, ["one", "two", "three"], max_workers=3)
        self.assertEqual(answers, ["answer to one", "answer to two", "answer to three"])
        lines = [line.strip("─ ") for line in console.file.getvalue().splitlines()]
        sent = [line for line in lines if line.startswith("→")]
        self.assertEqual(len(sent), 3)
        number = {re.search(r"#(\d)", line).group(1): line for line in sent}
        self.assertEqual(sorted(number), ["1", "2", "3"])
        # Each block: its rule, its prompt, its rule, its own answer — nothing between.
        blocks = [lines[i:i + 4] for i, line in enumerate(lines) if line.endswith(": prompt")]
        self.assertEqual(len(blocks), 3)
        for rule, prompt, answered, answer in blocks:
            self.assertEqual((answered.split(":")[0], answer),
                             (rule.split(":")[0], f"answer to {prompt}"))
        # Printed as they finished: the last sent first.
        self.assertEqual([block[1] for block in blocks], ["three", "two", "one"])

    def test_the_command_stops_with_what_failed(self):
        class Failing:
            @staticmethod
            def main(argv):
                raise models.ModelCallFailed("the prose reader's call to m1 failed: boom")

        errors = io.StringIO()
        with mock.patch.dict(COMMANDS, {"resolve": Failing}), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as caught:
                main(["resolve"])
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("metasource resolve: stopped, the prose reader's call", errors.getvalue())


class ReferenceTest(unittest.TestCase):
    """The generated page is read off the parsers, so it cannot drift from them."""

    def setUp(self):
        import clidocs

        self.page = "\n".join(
            line
            for name, module in COMMANDS.items()
            for line in clidocs._command_section(name, module)
        )

    def test_every_flag_of_every_command_is_documented(self):
        for name, module in COMMANDS.items():
            for action in module.build_parser()._actions:
                for flag in action.option_strings:
                    if flag in ("-h", "--help"):
                        continue
                    with self.subTest(command=name, flag=flag):
                        self.assertIn(f"`{flag}`", self.page)

    def test_a_required_flag_and_a_choice_list_are_visible(self):
        import argparse

        import clidocs

        self.assertIn("**required**", self.page)              # route --catalog
        choice = argparse.ArgumentParser().add_argument("--tier", choices=["off", "llm"])
        self.assertIn("one of `llm`, `off`", clidocs._notes(choice))


class SavedArtifactsTest(unittest.TestCase):
    """Each command saves its own output where ``--out`` says, so stages chain through files."""

    def tearDown(self):
        clear_registry()

    def test_route_saves_the_plan_where_asked_in_either_format_extract_reads(self):
        with tempfile.TemporaryDirectory() as work:
            catalog = resolve_directory(DEFAULT_BUNDLE).save(Path(work) / "catalog.json")
            default_plan = display.plan_path("quickstart")
            before = default_plan.stat().st_mtime_ns if default_plan.exists() else None
            for name in ("plan.yaml", "plan.json"):
                with self.subTest(name), redirect_stdout(io.StringIO()):
                    main(["route", "--catalog", str(catalog), "--out", f"{work}/{name}"])
                plan = FieldPlan.load(Path(work) / name)
                self.assertEqual(len(plan.routings), 30)
            after = default_plan.stat().st_mtime_ns if default_plan.exists() else None
            self.assertEqual(before, after)   # the default location was left alone


class SchemaCommandTest(unittest.TestCase):
    """What ``route`` will look for can be read before routing."""

    def _output(self, argv: list[str]) -> str:
        console = Console(record=True, width=160)
        schema.run(schema.build_parser().parse_args(argv), console)
        return console.export_text()

    def test_with_no_name_it_lists_the_schemas(self):
        self.assertIn("quickstart  (30 fields, 2 required)", self._output([]))

    def test_it_shows_each_field_its_requirement_and_its_description(self):
        output = self._output(["quickstart"])
        self.assertIn("thermal_limit_units", output)
        self.assertIn("persistent identifier, as a DOI", output)   # doi's description

    def test_an_unknown_schema_fails_with_the_reason(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            schema.main(["no_such_schema"])
        self.assertEqual(caught.exception.code, 1)


if __name__ == "__main__":
    unittest.main()


class WorkingTest(unittest.TestCase):
    """``--working`` prints each candidate with its reason, and each passage with its own."""

    def _printed(self, routings) -> str:
        console = Console(record=True, width=200, file=io.StringIO())
        display.print_working(FieldPlan("S", routings, judged=True), console)
        return console.export_text()

    def test_each_source_is_printed_with_the_reason_it_was_taken_on(self):
        from metasource.context.base_context import EvidenceRef
        from metasource.router import FieldRouting, StatedValue

        printed = self._printed({"pH": FieldRouting(
            field_path="pH", query="the pH", match="high",
            column_choice="growth::pH", column_note="the only pH column",
            candidates=[EvidenceRef("growth", "pH", "computed_column", "", 0.0, "high"),
                        EvidenceRef("readme", (0, 90), "quoted_span", "", 0.0, "low")],
            passage_values=[StatedValue("7", ("pH was 7.",), (None,), "low", "it says so")],
        )})
        self.assertIn("reason the only pH column", printed)
        self.assertIn("because it says so", printed)
        self.assertIn("quote not found", printed)

    def test_a_field_nothing_answers_is_printed_with_why(self):
        from metasource.router import FieldRouting

        printed = self._printed({"doi": FieldRouting(
            field_path="doi", query="the DOI", status="unanswered",
            column_note="no column holds a DOI",
            unanswered_note="none of the 3 passages read states it")})
        self.assertIn("column_note no column holds a DOI", printed)
        self.assertIn("unanswered_note none of the 3 passages read states it", printed)
        self.assertNotIn("no candidates retrieved", printed)

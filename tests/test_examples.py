"""The examples are documentation that runs, so they are held to running.

The Python examples drive the deterministic path — no model, no credentials — so a broken
import or a renamed artifact field fails here rather than in front of a reader. Of the
command-line examples in ``examples/cli``, the ones that need no model run end to end;
the ones that do are checked for syntax and for flags the commands no longer take,
which is how they would otherwise break unnoticed.

All of them run on the default bundle, the test bundle in ``data/tests``, which is in
git, so a fresh clone exercises them end to end.
"""

import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from examples import (
    describe_columns,
    extract_with_your_own_arbiter,
    route_with_your_own_judge,
)
from metasource.cli import COMMANDS
from metasource.tools.base import clear_registry

SHELL_EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "cli"


class ExampleTest(unittest.TestCase):
    def tearDown(self):
        clear_registry()

    def _output(self, main) -> str:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            main()
        return buffer.getvalue()

    def test_describe_columns_prints_the_resolution_its_evidence_and_the_payoff(self):
        output = self._output(describe_columns.main)
        self.assertIn("dataset: 16 columns", output)
        self.assertIn("Latitude of the sampling site", output)    # a resolved meaning
        self.assertIn("codebook row 'samp_dt'", output)           # the citation behind it
        self.assertIn("'critical thermal maximum' → measurements::ctmax", output)  # enriched search
        # Without the codebook, a date column the values alone describe is left for the
        # reader: they say it is a date, not which date.
        self.assertIn("nothing describes:", output)
        self.assertIn("samp_dt", output.split("nothing describes:")[1].splitlines()[0])
        self.assertIn("1 conflict(s) recorded", output)

    def test_routing_with_a_hand_written_judge_needs_no_model(self):
        output = self._output(route_with_your_own_judge.main)
        self.assertIn("routed", output)
        self.assertIn("Answered by the name matcher:", output)
        self.assertIn("[passage reader] call 1", output)  # the stub, not a model

    def test_extracting_with_a_hand_written_arbiter_shows_the_seam(self):
        """The two policies differ on the same evidence, which is the point of the seam."""
        output = self._output(extract_with_your_own_arbiter.main)
        self.assertIn("sampling_phase       varies", output)       # by assurance
        self.assertIn("sampling_phase       filled    pre-spate", output)  # by a reviewer
        self.assertIn("2 values to choose between", output)
        self.assertIn("asked about 1 field(s)", output)


class ShellExampleTest(unittest.TestCase):
    def _run(self, script: str, work: str) -> str:
        """Run a script as a reader would, with this environment's ``metasource`` on the path.

        The width is fixed because the output is wrapped to the terminal's.
        """
        env = {**os.environ, "COLUMNS": "100",
               "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]}
        done = subprocess.run(["bash", str(SHELL_EXAMPLES / script), "", work],
                              env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_every_script_parses_and_can_be_run_directly(self):
        for script in sorted(SHELL_EXAMPLES.glob("*.sh")):
            with self.subTest(script.name):
                done = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(os.access(script, os.X_OK), f"{script.name} is not executable")

    def test_every_flag_a_script_passes_is_one_its_command_takes(self):
        """What catches a renamed flag in the scripts that need a model to run."""
        for script in sorted(SHELL_EXAMPLES.glob("*.sh")):
            text = script.read_text().replace("\\\n", " ")
            for command, rest in re.findall(r"\bmetasource ([\w-]+)(.*)", text):
                known = COMMANDS[command].build_parser()._option_string_actions
                for flag in re.findall(r"(?<!\S)--[a-z][a-z-]*", rest):
                    with self.subTest(script=script.name, command=command, flag=flag):
                        self.assertIn(flag, known)

    def test_resolving_takes_the_sources_away_and_saves_the_resolution(self):
        with tempfile.TemporaryDirectory() as work:
            output = self._run("resolve_a_bundle.sh", work)
            self.assertIn("15/16 columns resolved", output)
            self.assertIn("3/16 columns resolved", output)   # without the codebooks
            self.assertTrue((Path(work) / "catalog.json").is_file())

    def test_routing_varies_over_one_resolution_and_extraction_refuses_it(self):
        with tempfile.TemporaryDirectory() as work:
            output = self._run("route_a_bundle.sh", work)
            self.assertIn("coverage: 30/30 routed", output)
            self.assertIn("unanswered=['title'", output)     # no documents searched
            self.assertIn("Refused, as expected.", output)
            saved = {p.name for p in Path(work).iterdir()}
            self.assertLessEqual(
                {"catalog.json", "plan.yaml", "my_standard_plan.yaml",
                 "plan_without_documents.yaml"}, saved)
            self.assertNotIn("extracted.json", saved)


if __name__ == "__main__":
    unittest.main()

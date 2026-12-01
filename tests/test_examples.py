"""The examples are documentation that runs, so they are held to running.

Each example is the code of a section of the quickstart or a guide, and the section
shows its lines (``{literalinclude}``). So a broken import, a renamed artifact field or
a flag a command no longer takes fails here rather than in front of a reader.

- The Python examples run: those that need no model as they are, and the quickstart's
  with every model call answered "nothing stated" and the network shut.
- The shell examples that need no model run end to end, in a copy of the sample deposit,
  as a reader runs them from the repository's root. Those that do are checked for their
  syntax and their flags.
- Every page's include of an example finds the lines it shows.
"""

import ast
import io
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest import mock

from examples import (
    add_a_registry,
    describe_columns,
    extract_with_a_reviewer,
    route_with_a_judge_in_code,
)
from metasource.cli import COMMANDS
from metasource.config import llm_settings
from metasource.registries import RegistryUnavailable
from metasource.tools.base import clear_registry

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = REPO / "examples"
SHELL_EXAMPLES = EXAMPLES / "cli"
DOCS = REPO / "docs"


@contextmanager
def _sample_copy():
    """A folder laid out as the repository's root is for the examples: the sample
    deposit and its schema. What an example saves in ``data/output`` lands here."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        shutil.copytree(REPO / "data" / "quickstart", root / "data" / "quickstart")
        (root / "data" / "schemas").mkdir()
        shutil.copy(REPO / "data" / "schemas" / "quickstart.yaml", root / "data" / "schemas")
        yield root


def _offline(url, params, **_):
    raise RegistryUnavailable(f"no network in the tests: {url}")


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

    def test_routing_with_a_judge_in_code_needs_no_model(self):
        output = self._output(route_with_a_judge_in_code.main)
        self.assertIn("routed", output)
        self.assertIn("Answered by the name matcher:", output)
        self.assertIn("[passage reader] call 1", output)  # the stub, not a model

    def test_extracting_with_a_reviewer_shows_the_seam(self):
        """The two policies differ on the same evidence, which is the point of the seam."""
        output = self._output(extract_with_a_reviewer.main)
        self.assertIn("sampling_phase       varies", output)       # by assurance
        self.assertIn("sampling_phase       filled    pre-spate", output)  # by a reviewer
        self.assertIn("2 values to choose between", output)
        self.assertIn("asked about 1 field(s)", output)

    def test_a_tool_added_is_routed_to_and_run(self):
        """Run apart: the tool it adds is registered for the process that runs it."""
        done = subprocess.run([sys.executable, str(EXAMPLES / "add_a_tool.py")],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("elevation_range is routed to get_value_range", done.stdout)
        self.assertIn("value_column: elev_m is the sites' elevation", done.stdout)
        self.assertIn("{'min': 9.0, 'max': 214.0} (filled, high)", done.stdout)

    def test_a_registry_added_links_the_values_and_fills_a_field_from_them(self):
        with mock.patch("metasource.registries.base.fetch_text", _offline):
            output = self._output(add_a_registry.main)
        self.assertIn("catchments, read from the data: not_stated", output)
        self.assertIn("site_names  linked", output)
        self.assertIn("labsite:LS-005", output)
        self.assertIn("catchments  added    ['Corrib', 'Bunowen', 'Burrishoole']", output)
        from metasource.registries import REGISTRIES
        self.assertNotIn("lab_sites", REGISTRIES)          # added for the run only

    def test_the_quickstart_s_python_runs_and_saves_every_stage(self):
        """Every model call is answered "nothing stated", so the answers are empty, but
        every line the page shows runs, and every file is saved."""
        def stub(key, **_):
            return (lambda prompt: "{}"), llm_settings(key)

        here = os.getcwd()
        with _sample_copy() as root:
            os.chdir(root)
            try:
                with mock.patch("metasource.pipelines.models.invoker", stub), \
                        mock.patch("metasource.registries.base.fetch_text", _offline), \
                        mock.patch("metasource.vocabularies.ols.fetch_text", _offline):
                    output = self._output(lambda: runpy.run_path(
                        str(EXAMPLES / "quickstart.py"), run_name="__main__"))
            finally:
                os.chdir(here)
            saved = {path.name for path in (root / "data" / "output").iterdir()}
        self.assertIn("Critical thermal maximum structured_dictionary codebook row 'ctmax'",
                      output)
        self.assertEqual(saved, {"catalog.json", "plan.yaml", "extracted.json",
                                 "external_lookups.json", "record.json"})


class ShellExampleTest(unittest.TestCase):
    def _run(self, script: str) -> str:
        """Run a script as a reader would, from a root holding the sample deposit, with
        this environment's ``metasource`` on the path. The width is fixed because the
        output is wrapped to the terminal's."""
        env = {**os.environ, "COLUMNS": "100",
               "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]}
        with _sample_copy() as root:
            done = subprocess.run(["bash", str(SHELL_EXAMPLES / script)], cwd=root,
                                  env=env, capture_output=True, text=True)
            self.saved = {p.name for p in (root / "data" / "output").iterdir()}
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

    def test_a_script_run_from_elsewhere_says_where_to_run_it(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            done = subprocess.run(["bash", str(SHELL_EXAMPLES / "describe_the_columns.sh")],
                                  cwd=elsewhere, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Run it from the repository's root.", done.stderr)

    def test_the_quickstart_without_a_model_resolves_and_routes(self):
        output = self._run("quickstart_without_a_model.sh")
        self.assertIn("15/16 columns resolved", output)
        self.assertIn("coverage: 30/30 routed", output)
        self.assertEqual(self.saved, {"catalog.json", "plan.yaml"})

    def test_describing_the_columns_takes_the_sources_away_then_saves(self):
        output = self._run("describe_the_columns.sh")
        self.assertIn("15/16 columns resolved", output)
        self.assertIn("3/16 columns resolved", output)    # without the codebooks
        self.assertIn("13/16 columns resolved", output)   # without the documents
        self.assertEqual(self.saved, {"catalog.json"})

    def test_routing_varies_over_one_resolution_and_extraction_refuses_it(self):
        output = self._run("route_a_schema.sh")
        self.assertIn("coverage: 30/30 routed", output)
        self.assertIn("coverage: 18/30 routed, unanswered=['title'", output)  # no documents
        self.assertIn("Refused, as expected.", output)
        self.assertLessEqual({"catalog.json", "plan.yaml", "no_docs_plan.yaml",
                              "three_candidates_plan.yaml", "readme_plan.yaml"}, self.saved)
        self.assertNotIn("extracted.json", self.saved)


#: A page's include of an example: its path, and the options that choose the lines.
_INCLUDE = re.compile(r"```\{literalinclude\} (\S+)\n((?::[a-z-]+:.*\n)*)```")


def _includes():
    """Every include in the published pages: the page, the file and its options."""
    for page in sorted(DOCS.rglob("*.md")):
        if "development" in page.relative_to(DOCS).parts or "_build" in page.parts:
            continue
        for path, options in _INCLUDE.findall(page.read_text()):
            yield page, (page.parent / path).resolve(), {
                key: _unquoted(value)
                for key, value in re.findall(r"^:([a-z-]+): (.*)$", options, re.M)}


def _unquoted(value: str) -> str:
    """An option's value as the page's parser reads it: one in quotes — a value starting
    with ``#`` or holding a colon must be — without them."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


class DocsShowTheExamplesTest(unittest.TestCase):
    def test_every_include_finds_the_lines_it_shows(self):
        found = list(_includes())
        self.assertGreater(len(found), 10)
        for page, path, options in found:
            with self.subTest(page=page.name, path=path.name, options=options):
                self.assertTrue(path.is_file())
                text = path.read_text()
                if "pyobject" in options:
                    names = {node.name for node in ast.walk(ast.parse(text))
                             if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
                    self.assertIn(options["pyobject"], names)
                start = 0
                for key in ("start-after", "start-at"):
                    if key in options:
                        self.assertIn(options[key], text)
                        start = text.index(options[key])
                for key in ("end-before", "end-at"):
                    if key in options:
                        self.assertIn(options[key], text[start:])

    def test_every_example_is_listed_beside_the_section_it_runs(self):
        listed = (DOCS / "guides" / "examples.md").read_text()
        for path in sorted(EXAMPLES.rglob("*")):
            if path.suffix in (".py", ".sh") and path.name != "__init__.py":
                with self.subTest(path.name):
                    self.assertIn(f"`{path.relative_to(REPO)}`", listed)


if __name__ == "__main__":
    unittest.main()

"""Tests for settings profiles (metasource/settings.py).

A profile holds what a run does — the model each LLM role runs on, the thresholds it
decides by — so that ``.env`` need hold only what is secret. What matters: a profile is
read wherever the environment is, the environment still wins and says so, a key the
profile does not know is refused, and a command's ``--settings`` picks the profile before
its defaults are read.
"""

import os
import re
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

from metasource import settings
from metasource.cli import route
from metasource.cli.options import parse_args
from metasource.config import llm_settings
from metasource.llm_roles import MODEL_FIELDS, ROLES
from metasource.run_settings import RUN_SETTINGS, run_setting
from metasource.run_settings import env_name as run_env_name
from metasource.thresholds import Thresholds, env_name, specs

PROFILE = """\
llm:
  model: general-model
  column_matcher:
    endpoint: cluster
    model: judge-model
    temperature: 0.2
thresholds:
  router_read_all_max_passages: 3
"""


def environment_without_settings() -> dict:
    """The environment minus every variable a profile stands in for, so the profile is
    what gets read — whatever the developer's own ``.env`` holds."""
    names = {"LLM_ENDPOINT", "LLM_MODEL", settings.ENV_VAR}
    names |= {r.variable(field) for r in ROLES for field in MODEL_FIELDS}
    names |= {env_name(spec.name) for spec in specs()}
    names |= {run_env_name(command, name)
              for command, known in RUN_SETTINGS.items() for name in known}
    return {key: value for key, value in os.environ.items() if key not in names}


class SettingsProfileTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.environment = patch.dict(os.environ, environment_without_settings(), clear=True)
        self.environment.start()
        self.folder = patch.object(settings, "SETTINGS_DIR", self.dir)
        self.folder.start()
        settings.select(None)

    def tearDown(self):
        settings.select(None)
        self.folder.stop()
        self.environment.stop()

    def write(self, text: str, name: str = "profile.yaml") -> str:
        path = self.dir / name
        path.write_text(text)
        return str(path)

    def test_a_profile_sets_each_roles_model_and_the_thresholds(self):
        settings.select(self.write(PROFILE))
        matcher = llm_settings("column_matcher")
        self.assertEqual((matcher.endpoint, matcher.model, matcher.temperature),
                         ("cluster", "judge-model", 0.2))
        # A role that names nothing, of this stage or another, runs on the global model.
        self.assertEqual(llm_settings("tool_matcher").model, "general-model")
        self.assertEqual(llm_settings("prose_reader").model, "general-model")
        self.assertEqual(Thresholds.configured().router_read_all_max_passages, 3)

    def test_the_environment_wins_and_says_so(self):
        settings.select(self.write(PROFILE))
        with patch.dict(os.environ, {"LLM_MODEL_COLUMN_MATCHER": "env-model"}), \
                warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.assertEqual(llm_settings("column_matcher").model, "env-model")
        self.assertTrue(any("LLM_MODEL_COLUMN_MATCHER" in str(w.message) for w in caught))

    def test_the_profile_is_the_selected_one_else_the_variable_else_default(self):
        self.assertIsNone(settings.profile_path())                  # nothing to read
        self.write("llm:\n  model: from-default\n", "default.yaml")
        self.write("llm:\n  model: from-variable\n", "variable.yaml")
        self.write("llm:\n  model: from-flag\n", "flag.yaml")
        self.assertEqual(settings.value("llm", "model"), "from-default")
        with patch.dict(os.environ, {settings.ENV_VAR: "variable"}):
            self.assertEqual(settings.value("llm", "model"), "from-variable")
            settings.select("flag")
            self.assertEqual(settings.value("llm", "model"), "from-flag")

    def test_a_key_the_profile_does_not_know_is_refused_when_selected(self):
        for number, (text, expected) in enumerate((
            ("google_api_key: secret\n", "unknown setting google_api_key"),
            ("llm:\n  modle: judge-model\n", "unknown setting llm.modle"),
            ("llm:\n  provider: some-host\n", "unknown setting llm.provider"),
            ("llm:\n  column_matcher:\n    modle: judge-model\n",
             "unknown setting llm.column_matcher.modle"),
            # A stage is not a role: its roles are set one by one.
            ("llm:\n  source_matcher:\n    model: judge-model\n",
             "unknown setting llm.source_matcher"),
            ("thresholds:\n  router_read_all: 3\n", "unknown setting thresholds.router_read_all"),
        )):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, re.escape(expected)):
                    settings.select(self.write(text, f"bad{number}.yaml"))

    def test_an_unknown_profile_is_refused_with_the_ones_there_are(self):
        self.write(PROFILE, "known.yaml")
        with self.assertRaisesRegex(ValueError, "No settings profile 'nope'.*known"):
            settings.select("nope")

    def test_a_threshold_must_be_a_number_of_its_type(self):
        settings.select(self.write("thresholds:\n  router_max_fields_per_call: 2.5\n"))
        with self.assertRaisesRegex(ValueError, "router_max_fields_per_call"):
            Thresholds.configured()

    def test_a_profile_extends_another_and_holds_only_what_it_changes(self):
        self.write(PROFILE, "base.yaml")
        settings.select(self.write(
            "extends: base\nthresholds:\n  router_max_fields_per_call: 5\n", "child.yaml"))
        configured = Thresholds.configured()
        self.assertEqual(configured.router_max_fields_per_call, 5)       # the child's
        self.assertEqual(configured.router_read_all_max_passages, 3)     # the base's
        self.assertEqual(llm_settings("column_matcher").model, "judge-model")

    def test_an_empty_section_keeps_the_base(self):
        self.write(PROFILE, "base.yaml")
        settings.select(self.write("extends: base\nllm:\nthresholds:\n", "child.yaml"))
        self.assertEqual(llm_settings("column_matcher").model, "judge-model")

    def test_extending_in_a_circle_or_a_missing_profile_is_refused(self):
        self.write("extends: second\n", "first.yaml")
        self.write("extends: first\n", "second.yaml")
        with self.assertRaisesRegex(ValueError, "in a circle: first -> second -> first"):
            settings.select("first")
        with self.assertRaisesRegex(ValueError, "extends 'nowhere'"):
            settings.select(self.write("extends: nowhere\n", "orphan.yaml"))

    def test_every_profile_builds_on_default_yaml(self):
        self.write("llm:\n  model: shared-model\nthresholds:\n  catalog_prose_read_k: 4\n",
                   "default.yaml")
        settings.select(self.write("thresholds:\n  router_max_fields_per_call: 5\n"))
        configured = Thresholds.configured()
        self.assertEqual(configured.router_max_fields_per_call, 5)      # the profile's
        self.assertEqual(configured.catalog_prose_read_k, 4)            # default.yaml's
        self.assertEqual(configured.catalog_profile_sample,             # built in
                         Thresholds().catalog_profile_sample)
        self.assertEqual(llm_settings("prose_reader").model, "shared-model")

    def test_overriding_a_built_in_default_is_quiet_and_overriding_a_profile_is_not(self):
        override = {env_name("router_max_fields_per_call"): "7"}
        for profile, warned in (("thresholds: {}\n", False),
                                ("thresholds:\n  router_max_fields_per_call: 5\n", True)):
            with self.subTest(warned=warned), patch.dict(os.environ, override), \
                    warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                settings.select(self.write(profile, f"p{int(warned)}.yaml"))
                self.assertEqual(Thresholds.configured().router_max_fields_per_call, 7)
                self.assertEqual(bool(caught), warned)

    def test_a_profile_sets_a_commands_switches_and_budgets(self):
        settings.select(self.write(
            "route:\n  llm: true\n  llm_workers: 8\n"))
        args = route.build_parser().parse_args(["--catalog", "c.json"])
        self.assertEqual((args.llm, args.llm_workers, args.candidates),
                         (True, 8, RUN_SETTINGS["route"]["candidates"].default))
        turned_off = route.build_parser().parse_args(["--catalog", "c.json", "--no-llm"])
        self.assertFalse(turned_off.llm)

    def test_the_environment_beats_a_commands_profile_setting(self):
        settings.select(self.write("resolve:\n  llm: false\nroute:\n  candidates: 3\n"))
        with patch.dict(os.environ, {"RESOLVE_LLM": "yes", "ROUTE_CANDIDATES": "9"}), \
                warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertIs(run_setting("resolve", "llm"), True)
            self.assertEqual(run_setting("route", "candidates"), 9)

    def test_a_command_setting_of_the_wrong_kind_or_name_is_refused(self):
        settings.select(self.write("route:\n  llm_workers: many\n"))
        with self.assertRaisesRegex(ValueError, "route.llm_workers"):
            run_setting("route", "llm_workers")
        with self.assertRaisesRegex(ValueError, "unknown setting route.judge_wrkers"):
            settings.select(self.write("route:\n  judge_wrkers: 2\n", "typo.yaml"))

    def test_a_commands_settings_flag_sets_the_defaults_it_shows(self):
        args = parse_args(route.build_parser,
                          ["--catalog", "catalog.json", "--settings", self.write(PROFILE)])
        self.assertEqual(
            (args.column_matcher_endpoint, args.column_matcher_model,
             args.column_matcher_temperature),
            ("cluster", "judge-model", 0.2),
        )
        self.assertEqual(args.tool_matcher_model, "general-model")


class TemplateTest(unittest.TestCase):
    """``settings/template.yaml`` lists what a profile can hold, so it must not fall behind
    the code that declares it."""

    TEMPLATE = Path(settings.SETTINGS_DIR) / f"{settings.TEMPLATE}.yaml"

    def test_it_is_what_the_code_writes(self):
        self.assertEqual(self.TEMPLATE.read_text(), settings.render_template(),
                         "settings/template.yaml is behind the code: run "
                         "`python -m metasource.settings`")

    def test_it_lists_every_role_and_threshold_at_its_default(self):
        text = self.TEMPLATE.read_text()
        for r in ROLES:
            with self.subTest(role=r.key):
                self.assertIn(f"# {r.key}:", text)
                self.assertIn(r.variable("temperature"), text)
        for spec in specs():
            with self.subTest(threshold=spec.name):
                self.assertRegex(text, rf"# {spec.name}: {spec.default}\s")
        for command, known in RUN_SETTINGS.items():
            for name, spec in known.items():
                with self.subTest(setting=f"{command}.{name}"):
                    named = ", ".join(filter(None, [spec.flag, run_env_name(command, name)]))
                    self.assertIn(f"{named}: ", text)

    def test_it_is_not_a_profile_and_selecting_it_changes_nothing(self):
        self.assertNotIn(settings.TEMPLATE, settings.profile_names())
        unselected = (settings.value("llm"), settings.value("thresholds"))
        try:
            settings.select(str(self.TEMPLATE))
            self.assertEqual((settings.value("llm"), settings.value("thresholds")), unselected)
        finally:
            settings.select(None)

    def test_every_shipped_profile_reads(self):
        for name in settings.profile_names():
            with self.subTest(profile=name):
                try:
                    settings.select(name)
                    Thresholds.configured()
                finally:
                    settings.select(None)


class SettingsReferenceTest(unittest.TestCase):
    """The generated reference page documents every setting a profile can hold."""

    def test_every_role_and_threshold_has_its_key_variable_and_help(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "docs", "_ext"))
        import settingsdocs

        page = "\n".join(settingsdocs._page())
        for r in ROLES:
            with self.subTest(role=r.key):
                self.assertIn(f"#### `llm.{r.key}`", page)
                self.assertIn(f"`{r.variable('model')}`", page)
        for command, known in RUN_SETTINGS.items():
            for name in known:
                with self.subTest(setting=f"{command}.{name}"):
                    self.assertIn(f"`{command}.{name}`", page)
                    self.assertIn(f"`{run_env_name(command, name)}`", page)
        for spec in specs():
            with self.subTest(threshold=spec.name):
                self.assertIn(f"`thresholds.{spec.name}`", page)
                self.assertIn(f"`{env_name(spec.name)}`", page)
                self.assertIn(spec.metadata["help"], page)


if __name__ == "__main__":
    unittest.main()

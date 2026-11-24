"""Tests for the LLM role registry (metasource/llm_roles.py).

The registry is only worth having if it cannot fall behind the code, so the load-bearing
test is the one that fails when a role is added and not registered.
"""

import importlib
import inspect
import os
import pkgutil
import sys
import unittest
from string import Formatter

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "_ext")))

import metasource.external_lookup
import metasource.extract
import metasource.router
from metasource.llm_roles import ROLES, STAGES, named, role, roles

#: Every package a single-call role can live in. A role added to one of these and not
#: registered fails the test below, which is the point of listing them rather than
#: scanning the router alone.
PACKAGES = (metasource.router, metasource.extract, metasource.external_lookup)


def _llm_classes() -> set:
    """Every ``LLM*`` class the pipeline's layers define — one per single-call role."""
    found = set()
    for package in PACKAGES:
        for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            module = importlib.import_module(info.name)
            for name, obj in vars(module).items():
                if (
                    inspect.isclass(obj)
                    and name.startswith("LLM")
                    and obj.__module__ == module.__name__
                ):
                    found.add(f"{obj.__module__}.{name}")
    return found


class RegistryTest(unittest.TestCase):
    def test_every_llm_class_in_the_pipeline_is_registered(self):
        """A role nobody registered is a prompt nobody can see."""
        self.assertEqual(_llm_classes(), {r.implemented_by for r in ROLES})

    def test_each_role_belongs_to_a_command_that_runs_it(self):
        for r in ROLES:
            with self.subTest(role=r.key):
                self.assertIn(r.command, STAGES)

    def test_keys_are_unique_and_addressable(self):
        keys = [r.key for r in ROLES]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(role("column_matcher").title, "Column matcher")
        with self.assertRaisesRegex(ValueError, "column_matcher"):
            role("source_matcher")             # a stage's roles, not a role

    def test_roles_can_be_read_per_command(self):
        self.assertEqual(
            [r.key for r in roles("route")],
            ["tool_matcher", "column_matcher", "passage_reader"],
        )
        self.assertEqual(named("resolve"), "prose reader, claim comparer and claim arbiter")
        self.assertEqual(named("extract"), "arbiter")
        self.assertEqual(len(roles()), len(ROLES))

    def test_each_role_is_a_model_setting_under_its_own_key(self):
        """The registry is the source: the variable, the profile key, the template and
        the flags all carry the role's key."""
        import argparse

        from metasource.cli.options import add_model_options
        from metasource.settings import render_template

        template = render_template()
        for command in STAGES:
            parser = argparse.ArgumentParser()
            add_model_options(parser, command)
            dests = {action.dest for action in parser._actions}
            for r in roles(command):
                with self.subTest(role=r.key):
                    self.assertEqual(r.variable("model"), f"LLM_MODEL_{r.key.upper()}")
                    self.assertIn(f"  # {r.key}:", template)
                    self.assertLessEqual(
                        {f"{r.key}_endpoint", f"{r.key}_model", f"{r.key}_temperature"},
                        dests,
                    )

    def test_every_role_states_its_prompt_its_calls_and_its_referee(self):
        for r in ROLES:
            with self.subTest(role=r.key):
                self.assertTrue(r.prompt.strip())
                self.assertTrue(r.decides.strip() and r.calls.strip() and r.checked.strip())
                # The prompt is a str.format template; a stray brace would crash the call.
                fields = [name for _, name, _, _ in Formatter().parse(r.prompt) if name]
                self.assertTrue(fields, "a prompt with no placeholders takes no input")


class PromptDocsTest(unittest.TestCase):
    """The generated page publishes every registered prompt."""

    def test_each_role_gets_a_section_with_its_prompt(self):
        import promptdocs

        page = "\n".join(promptdocs._single_call_sections())
        for r in ROLES:
            with self.subTest(role=r.key):
                self.assertIn(f"### `{r.key}`", page)
                self.assertIn(r.implemented_by, page)
                self.assertIn(r.prompt.splitlines()[0].replace("{{", "{"), page)


if __name__ == "__main__":
    unittest.main()

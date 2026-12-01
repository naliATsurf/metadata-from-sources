"""Tests for the LLM role registry (metasource/llm_roles.py).

The registry is only worth having if it cannot fall behind the code, so the load-bearing
test is the one that fails when a role is added and not registered.
"""

import importlib
import inspect
import os
import pkgutil
import re
import sys
import unittest
from pathlib import Path
from string import Formatter

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "_ext")))

import metasource.external_lookup
import metasource.extract
import metasource.router
from metasource.llm_roles import ROLES, STAGES, named, role, roles
from metasource.schemas import SCHEMAS_DIR, read_schema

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


def _prompts() -> dict:
    """Every prompt a model is sent, by where it is: each role's, and every other
    ``*PROMPT`` beside it, such as the passage reader's prompt for a property's records."""
    found = {r.prompt_at: r.prompt for r in ROLES}
    for module in {importlib.import_module(r.prompt_at.rpartition(".")[0]) for r in ROLES}:
        for name, value in vars(module).items():
            if name.endswith("PROMPT") and isinstance(value, str):
                found.setdefault(f"{module.__name__}.{name}", value)
    return found


#: Words a field's name may share with a prompt: what the fields of any schema are made
#: of — what a value is, where it is from, how it is written — not what one schema is
#: about.
_ANY_SCHEMA = {
    "count", "data", "dataset", "date", "definition", "describe", "description", "final",
    "general", "initial", "label", "level", "measure", "measured", "method", "methods", "name",
    "names", "rate", "record", "recorded", "records", "source", "specific", "type", "unit",
    "units", "value", "values",
}


def _alike(word: str, other: str) -> bool:
    """One word, written as it is or inflected: the same, or sharing their first seven
    letters (``acclimation``, ``acclimated``; not ``authority``, ``authors``)."""
    return word == other or (len(word) >= 7 and len(other) >= 7 and word[:7] == other[:7])


class SchemaAgnosticTest(unittest.TestCase):
    """Every prompt is the same for any schema. None names a field of a schema in
    data/schemas, nor uses a word of a field's name that is about that schema's subject:
    an example a prompt needs comes from a subject no schema here has. Writing one from
    the schema the tool is measured on would tell the model what to do for that schema
    alone, and the measure would say nothing of any other."""

    def test_no_prompt_uses_a_schema_s_field_names(self):
        prompts = {key: set(re.findall(r"[a-z]+", text.lower()))
                   for key, text in _prompts().items()}
        texts = {key: text.lower() for key, text in _prompts().items()}

        def names_field(path: str, text: str) -> bool:
            """Whether ``text`` names the field at ``path``, as a word of its own."""
            return path not in _ANY_SCHEMA and bool(
                re.search(rf"(?<![a-z_]){re.escape(path)}(?![a-z_])", text))

        schemas = sorted(Path(SCHEMAS_DIR).glob("*.yaml"))
        self.assertTrue(schemas)
        for path in schemas:
            for spec in read_schema(path).fields:
                named = {word for word in re.findall(r"[a-z]+", spec.path.lower())
                         if len(word) >= 4} - _ANY_SCHEMA
                for key, words in prompts.items():
                    with self.subTest(schema=path.stem, field=spec.path, prompt=key):
                        self.assertFalse(names_field(spec.path.lower(), texts[key]))
                        used = sorted(word for word in words
                                      if any(_alike(word, name) for name in named))
                        self.assertFalse(used, f"{key} uses {used}, from the field "
                                               f"{spec.path} of {path.name}")


if __name__ == "__main__":
    unittest.main()

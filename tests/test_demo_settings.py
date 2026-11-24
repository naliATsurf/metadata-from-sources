"""Tests for the demo's pipeline settings (see demo/settings.py).

The settings panel is only useful if a choice made in it reaches the stage it names.
The module pages call a command's ``run()`` directly and configure it with flags, so
the tests that matter here are the translation from settings to arguments, and that
the defaults follow the environment.
"""

import argparse
import os
import unittest
from contextlib import contextmanager

from demo.components.arg_form import Defaults
from demo.settings import PipelineSettings, defaults
from metasource.cli import extract as extraction
from metasource.cli import resolve as resolve_catalog
from metasource.cli import route as field_router_plan
from metasource.config import LLMSettings
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside


@contextmanager
def environment(**overrides):
    """Run the block with ``overrides`` set, then restore what was there."""
    previous = {name: os.environ.get(name) for name in overrides}
    os.environ.update({name: str(value) for name, value in overrides.items()})
    try:
        yield
    finally:
        for name, value in previous.items():
            os.environ.pop(name, None) if value is None else os.environ.update(
                {name: value}
            )


def settings(runs=None, **overrides) -> PipelineSettings:
    """Settings naming a different model per role, so mix-ups are visible, with ``runs``
    changing some command settings: ``{"route": {"llm": True}}``."""
    base = {
        "models": {
            "prose_reader": LLMSettings("prose-model", 0.2),
            "claim_comparer": LLMSettings("comparer-model", 0.1),
            "tool_matcher": LLMSettings("tool-model", 0.0),
            "column_matcher": LLMSettings("column-model", 0.3),
            "passage_reader": LLMSettings("passage-model", 0.5),
            "arbiter": LLMSettings("arbiter-model", 0.4),
        },
    }
    return PipelineSettings(**{**base, **overrides}).with_runs(runs or {})


class TestDefaults(unittest.TestCase):
    """The settings the panel starts from."""

    def test_defaults_follow_the_environment(self):
        with environment(LLM_MODEL_COLUMN_MATCHER="from-env"):
            configured = defaults()
        self.assertEqual(configured.model_for("column_matcher").model, "from-env")


class TestExampleArguments(unittest.TestCase):
    """The settings a module page's form starts from.

    Each mapping is checked by *parsing* it, so an argument renamed in an example
    fails here rather than silently ceasing to be configurable.
    """

    def parse(
        self, parser: argparse.ArgumentParser, arguments: dict, required: tuple = ()
    ) -> argparse.Namespace:
        """The example's defaults, overridden by ``arguments``, as it would see them.

        ``required`` supplies the command-line arguments the parser insists on.
        """
        namespace = parser.parse_args(list(required))
        for dest, value in arguments.items():
            self.assertTrue(
                hasattr(namespace, dest), f"no argument named {dest!r}"
            )
            setattr(namespace, dest, value)
        return namespace

    def test_the_catalog_carries_each_of_its_roles_model(self):
        parser = resolve_catalog.build_parser()
        for on in (False, True):
            with self.subTest(llm=on):
                args = self.parse(parser, settings({"resolve": {"llm": on}}).catalog_arguments())
                self.assertEqual(args.llm, on)
                self.assertEqual(args.prose_reader_model, "prose-model")
                self.assertEqual(args.claim_comparer_model, "comparer-model")
                self.assertEqual(args.claim_comparer_temperature, 0.1)

    def test_catalog_debug_needs_the_llm_roles(self):
        """Prompt logging is a property of the LLM roles; without them, nothing logs."""
        chosen = settings({"resolve": {"llm": False}}, catalog_debug=True)
        self.assertFalse(chosen.catalog_arguments()["debug"])

    def test_router_carries_only_its_own_stage(self):
        chosen = settings(
            {"resolve": {"llm": True},
             "route": {"candidates": 8, "llm": True, "llm_workers": 4, "llm_batch": False}},
            router_refresh_tool_cache=True,
        )
        args = self.parse(
            field_router_plan.build_parser(), chosen.router_arguments(),
            required=("--catalog", "catalog.json"),
        )
        # Catalog resolution is the resolver page's: the router routes its catalog, not its settings.
        self.assertFalse(hasattr(args, "prose_reader_model"))
        # The judges: each role's model, and how their calls are issued.
        self.assertTrue(args.llm)
        self.assertEqual(
            (args.tool_matcher_model, args.column_matcher_model, args.passage_reader_model),
            ("tool-model", "column-model", "passage-model"),
        )
        self.assertEqual(args.passage_reader_temperature, 0.5)
        self.assertEqual(args.candidates, 8)
        self.assertEqual(args.llm_workers, 4)
        self.assertFalse(args.llm_batch)
        self.assertTrue(args.refresh_tool_cache)

    def test_extraction_carries_only_its_own_stage(self):
        chosen = settings({"route": {"llm": True}, "extract": {"llm": True}})
        args = self.parse(
            extraction.build_parser(), chosen.extraction_arguments(),
            required=("--catalog", "catalog.json"),
        )
        # Routing is the router page's: extraction reads its plan, not its settings.
        self.assertFalse(hasattr(args, "column_matcher_model"))
        self.assertTrue(args.llm)
        self.assertEqual(args.arbiter_model, "arbiter-model")
        self.assertEqual(args.arbiter_temperature, 0.4)

    def test_batching_is_stated_positively(self):
        """The panel offers batching, and so does the flag: --llm-batch / --no-llm-batch."""
        chosen = settings({"route": {"llm_batch": True}})
        self.assertTrue(chosen.router_arguments()["llm_batch"])


class TestToken(unittest.TestCase):
    """The digest that keys cached results and the widgets showing these values."""

    def test_same_settings_same_token(self):
        self.assertEqual(settings().token(), settings().token())

    def test_any_change_is_visible(self):
        baseline = settings().token()
        for change in (
            {"runs": {"resolve": {"llm": True}}},
            {"runs": {"route": {"candidates": 7}}},
            {"router_refresh_tool_cache": True},
            {"models": {"column_matcher": LLMSettings("other-model", 0.1)}},
        ):
            with self.subTest(change=change):
                self.assertNotEqual(settings(**change).token(), baseline)


class TestCommandLine(unittest.TestCase):
    """The command a form stands for says which way a profile-backed switch went."""

    def test_a_switch_is_written_either_way_once_it_differs_from_its_default(self):
        from demo.components.arg_form import command_line

        parser = field_router_plan.build_parser()
        args = parser.parse_args(["--catalog", "c.json"])
        args.llm = not args.llm
        args.llm_batch = not args.llm_batch
        line = command_line(parser, args, script="metasource route")
        judge = "--llm" if args.llm else "--no-llm"
        batch = "--llm-batch" if args.llm_batch else "--no-llm-batch"
        self.assertIn(judge, line.split())
        self.assertIn(batch, line.split())


class TestFormDefaults(unittest.TestCase):
    """Widgets must be new widgets once the answer behind them changes."""

    def test_only_overridden_arguments_are_versioned(self):
        form = Defaults({"model": "other-model"}, token="abc")
        self.assertEqual(form.key("catalog", "model"), "catalog.abc.model")
        self.assertEqual(form.key("catalog", "bundle"), "catalog.bundle")

    def test_an_argument_left_alone_keeps_its_own_default(self):
        action = resolve_catalog.build_parser()._actions[-1]
        self.assertEqual(Defaults().default_for(action), action.default)


def _panel():
    """The settings panel alone, as a script AppTest can run."""
    import sys
    sys.path.insert(0, ".")
    from demo import settings
    settings.render()


class TestEndpointChoice(unittest.TestCase):
    """The panel offers the endpoints .env defines by name, beside each role's model."""

    def test_a_named_endpoint_is_offered_and_reaches_the_settings(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from streamlit.testing.v1 import AppTest

        from metasource import settings as profiles

        # No profile: the endpoints default.yaml names are the user's, and would add
        # their own names to the menu.
        folder = Path(tempfile.mkdtemp())
        # And only the endpoint this test defines: the developer's .env may define more,
        # or choose a profile.
        environment = {k: v for k, v in os.environ.items()
                       if not k.startswith(("LLM_", profiles.ENV_VAR))}
        environment["LLM_ENDPOINT_CLUSTER_URL"] = "https://cluster/v1"
        with patch.object(profiles, "SETTINGS_DIR", folder), \
                patch.dict(os.environ, environment, clear=True):
            app = AppTest.from_function(_panel, default_timeout=60)
            app.run()
            app.checkbox(key="pipeline.routing.llm@module").check().run()
            menu = app.selectbox(key="pipeline.column_matcher.endpoint@module")
            # Only the endpoints .env names, and none chosen until one is: an endpoint
            # is named, not assumed.
            self.assertEqual(menu.options, ["cluster"])
            self.assertIsNone(menu.value)
            menu.set_value("cluster").run()
            chosen = app.session_state["pipeline.settings"]
        # One role on the cluster, and the other roles of the stage where they were.
        self.assertEqual(chosen.model_for("column_matcher").endpoint, "cluster")
        self.assertIsNone(chosen.model_for("tool_matcher").endpoint)


def _switch_with_a_model():
    """The landing page's model switch alone, with an endpoint and a model to call."""
    from demo import settings
    settings.render_model_switch(key="switch", configured=True)


def _switch_without_a_model():
    """The same switch where no endpoint or model is configured."""
    from demo import settings
    settings.render_model_switch(key="switch", configured=False)


class TestModelSwitchSeed(unittest.TestCase):
    """The landing page's switch starts where the profile does, as the panel does."""

    ROLES = ("pipeline.catalog.llm", "pipeline.routing.llm", "pipeline.extraction.llm")

    def _seeded(self, script, profile: str):
        """The stages' switches and the one switch after a first run, under ``profile``."""
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from streamlit.testing.v1 import AppTest

        from metasource import settings as profiles

        folder = Path(tempfile.mkdtemp())
        (folder / "default.yaml").write_text(profile)
        # Only this profile: the developer's .env may choose another, or set a switch.
        environment = {k: v for k, v in os.environ.items()
                       if not k.startswith(("LLM_", "RESOLVE_", "ROUTE_", "EXTRACT_",
                                            profiles.ENV_VAR))}
        with patch.object(profiles, "SETTINGS_DIR", folder), \
                patch.dict(os.environ, environment, clear=True):
            app = AppTest.from_function(script, default_timeout=60)
            app.run()
        self.assertEqual(list(app.exception), [])
        roles = tuple(app.session_state[key] for key in self.ROLES)
        return roles, app.checkbox(key="switch").value, app.session_state["pipeline.settings"]

    def test_only_the_roles_the_profile_turns_on_start_on(self):
        roles, switch, published = self._seeded(_switch_with_a_model, "route:\n  llm: true\n")
        self.assertEqual(roles, (False, True, False))
        self.assertTrue(switch)                 # one stage on reads as "a model is used"
        self.assertTrue(published.run("route", "llm"))
        self.assertFalse(published.run("extract", "llm"))

    def test_a_profile_that_leaves_the_models_off_starts_off(self):
        """A configured endpoint is not a reason to turn on what the profile left off."""
        roles, switch, _ = self._seeded(_switch_with_a_model, "thresholds: {}\n")
        self.assertEqual(roles, (False, False, False))
        self.assertFalse(switch)

    def test_without_a_model_every_role_starts_off(self):
        roles, switch, published = self._seeded(
            _switch_without_a_model,
            "resolve:\n  llm: true\nroute:\n  llm: true\n",
        )
        self.assertEqual(roles, (False, False, False))
        self.assertFalse(switch)
        self.assertFalse(published.run("resolve", "llm"))


class TestPanelStaysOpen(unittest.TestCase):
    """Streamlit knows an expander by its label: one that changed with the settings was a
    new, closed panel after every change."""

    def test_the_label_does_not_change_with_the_settings(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_function(_panel, default_timeout=60)
        app.run()
        before = [e.label for e in app.expander]
        app.checkbox(key="pipeline.routing.llm@module").check().run()
        self.assertEqual([e.label for e in app.expander], before)

    def test_whether_it_is_open_is_kept_and_survives_reset(self):
        from demo import settings

        self.assertFalse(settings._PANEL_KEY.startswith(f"{settings._WIDGET_PREFIX}."))


class TestOverviewSync(unittest.TestCase):
    """The overview and a module's tab are two views of one set of values."""

    def setUp(self):
        from streamlit.testing.v1 import AppTest

        self.app = AppTest.from_function(_panel, default_timeout=60)
        self.app.run()

    def value(self, kind, key):
        return getattr(self.app, kind)(key=key).value

    def test_a_change_in_the_overview_shows_in_the_module_tab(self):
        self.app.number_input(key="pipeline.routing.candidates@overview").set_value(9).run()
        self.assertEqual(self.value("number_input", "pipeline.routing.candidates@module"), 9)
        self.assertEqual(self.app.session_state["pipeline.settings"].run("route", "candidates"), 9)

    def test_a_change_in_the_module_tab_shows_in_the_overview(self):
        self.app.checkbox(key="pipeline.routing.llm@module").check().run()
        self.assertTrue(self.value("checkbox", "pipeline.routing.llm@overview"))
        # Every one of the stage's models follows, in both views, not just the one clicked.
        for key in ("tool_matcher", "column_matcher", "passage_reader"):
            for view in ("overview", "module"):
                with self.subTest(role=key, view=view):
                    self.assertFalse(
                        self.app.text_input(key=f"pipeline.{key}.model@{view}").disabled
                    )

    def test_the_term_chooser_has_its_switch_and_its_model_under_external_lookup(self):
        self.app.checkbox(key="pipeline.external_lookup.llm@module").check().run()
        self.assertTrue(self.value("checkbox", "pipeline.external_lookup.llm@overview"))
        self.assertFalse(self.app.text_input(key="pipeline.term_chooser.model@module").disabled)
        self.assertTrue(self.app.session_state["pipeline.settings"].run("external_lookup", "llm"))

    def test_no_warning_about_defaults_and_session_state(self):
        self.app.text_input(key="pipeline.column_matcher.model@module").set_value("m").run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(list(self.app.warning), [])


if __name__ == "__main__":
    unittest.main()

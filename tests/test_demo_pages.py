"""Every module page renders, at each point in the session it can be reached at.

A page is assembled from a command's argument groups, so a group left out of a page's
layout, a widget override naming an argument that was renamed, or a missing upstream
result are all page-load crashes that no unit test of the underlying stage would catch.
These render each page headlessly instead: before its upstream has run, and after.
"""

import os
import csv
import functools
import io
import json
import re
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl
import yaml
from streamlit.runtime.media_file_manager import MediaFileManager
from streamlit.testing.v1 import AppTest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from minimal_pdf import Line, write_pdf
from local_demo import setUpModule  # noqa: F401 — the workspace is data/

from demo import navigation, workspace
from demo import settings as pipeline_settings
from demo.settings import PipelineSettings
from demo.components import bundle_controls
from demo.components.bundle_controls import REPO, bundle_label
from demo.components.console_view import console_text, recording_console
from demo.components.catalog_view import spoken_to
from demo.components.marks import escape_markdown
from demo.components.result_tabs import TABS
from demo.components.routing_tables import rows_of
from demo.pages import (
    catalog_resolver,
    data_explorer,
    external_lookup,
    extraction,
    field_router,
    modules,
    pipeline,
    result_viewer,
    standard_viewer,
    tool_explorer,
)
from demo.components import runner
from metasource.context.workbook import read_workbook
from metasource.llm_roles import named
from metasource.pipelines import resolve_directory, route
from metasource.pipelines.models import Judges
from metasource.extract import MetadataRecord
from metasource.result_files import (
    catalog_artifact,
    dataset_file_name,
    metadata_artifact,
    plan_artifact,
    record_artifact,
    run_metrics,
)
from metasource.router import ColumnMatcher, FieldPlan, ResolvedBundle, ToolMatcher
from metasource.router.judge import TOOL_PREFIX, Verdict
from metasource import standards
from metasource.tools.base import all_tools, clear_registry

BUNDLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"
STANDARD = "quickstart"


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


def _upstream(judged: bool):
    """A resolution and a routing, as the pages hand them on in memory."""
    resolved = resolve_directory(BUNDLE)
    judges = (
        Judges(tools=CountsRows(), columns=PicksColumns(), label="fake")
        if judged else Judges()
    )
    return resolved, route(resolved, STANDARD, judges=judges)


def _session(page, state: dict | None = None) -> AppTest:
    """Render ``page`` with ``state`` already in session state.

    Both are passed as arguments rather than closed over: ``AppTest`` re-executes the
    function's source in a namespace of its own, where a closure's variables do not
    exist.
    """
    def run(render, values):
        import streamlit as st

        # Seeded once, not on every rerun: a test that clicks something needs its
        # click to survive, and re-applying the seed would put the page back.
        if not st.session_state.get("_seeded"):
            st.session_state.update(values)
            st.session_state["_seeded"] = True
        render()

    return AppTest.from_function(
        run, args=(page, state or {}), default_timeout=60
    ).run()


class PageRenderTest(unittest.TestCase):
    def tearDown(self):
        clear_registry()

    def _renders(self, page, state=None) -> AppTest:
        at = _session(page, state)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    # -- before anything has run -------------------------------------------

    def test_the_resolver_renders_from_a_cold_session(self):
        self._renders(catalog_resolver.main)

    def _saved_run(self) -> Path:
        """A workspace holding a resolved catalog and its judged plan, as Download
        results saves them."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resolved, plan = _upstream(judged=True)
        resolved.save(folder / "run" / "dataset_catalog.json")
        plan.save(folder / "run" / "dataset_plan.json")
        self.enterContext(mock.patch.object(workspace, "LOCAL", folder))
        return folder

    def test_without_a_resolver_run_the_router_routes_a_saved_catalog(self):
        self._saved_run()
        at = self._renders(field_router.main)
        self.assertTrue(at.selectbox(key=f"{field_router.INPUT_KEY}.file").value
                        .endswith("dataset_catalog.json"))
        self.assertIn("Run", [b.label for b in at.button])
        self.assertTrue(any("--catalog" in c.value and "dataset_catalog.json" in c.value
                            for c in at.code))

    def test_without_a_router_run_extraction_reads_a_saved_plan_and_its_catalog(self):
        self._saved_run()
        at = self._renders(extraction.main)
        self.assertTrue(at.selectbox(key=f"{extraction.PLAN_KEY}.file").value
                        .endswith("dataset_plan.json"))
        # The catalog beside the plan is offered first.
        self.assertTrue(at.selectbox(key=f"{extraction.CATALOG_KEY}.file").value
                        .endswith("dataset_catalog.json"))
        self.assertIn("Run", [b.label for b in at.button])
        command = next(c.value for c in at.code if "metasource extract" in c.value)
        self.assertIn("dataset_plan.json", command)
        # The standard is the one the plan was routed for, found by its schema's name.
        self.assertTrue(any(m.value == f"**Standard** — `{STANDARD}`" for m in at.markdown))

    def test_with_nothing_saved_the_router_says_so(self):
        empty = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(workspace, "LOCAL", empty))
        at = self._renders(field_router.main)
        self.assertTrue(any("No saved catalog" in info.value for info in at.info))

    def test_without_an_extraction_run_the_external_lookup_reads_a_saved_record(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resolved, plan = _upstream(judged=True)
        _record(resolved, plan).save(folder / "run" / "dataset_extracted.json")
        self.enterContext(mock.patch.object(workspace, "LOCAL", folder))
        at = self._renders(external_lookup.main)
        self.assertTrue(at.selectbox(key=f"{external_lookup.INPUT_KEY}.file").value
                        .endswith("dataset_extracted.json"))
        self.assertTrue(any(m.value == f"**Extracted record** — `{STANDARD}`"
                            for m in at.markdown))
        self.assertIn("Run", [b.label for b in at.button])
        command = next(c.value for c in at.code if "metasource external-lookup" in c.value)
        self.assertIn("--extracted", command)

    def test_each_module_offers_the_viewers_of_what_it_reads(self):
        """A module's buttons open each viewer on what it reads: the dataset, the
        standard, and the run a saved file belongs to."""
        folder = self._saved_run()
        expected = {
            catalog_resolver.main: ["Open in Data explorer"],
            field_router.main: ["Open in Data explorer", "Open in Standard viewer",
                                "Open in Result viewer"],
            extraction.main: ["Open in Data explorer", "Open in Standard viewer",
                              "Open in Result viewer"],
        }
        (folder / "run" / "dataset_record.json").write_text(
            json.dumps({"standard": STANDARD, "values": {}}))
        for page, labels in expected.items():
            with self.subTest(page=page.__module__):
                at = self._renders(page)
                self.assertEqual([b.label for b in at.button if b.label.startswith("Open in")],
                                 labels)
        at = self._renders(extraction.main)
        next(b for b in at.button if b.label == "Open in Result viewer").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        kept = at.session_state["kept_values"]
        self.assertEqual(kept[result_viewer.OPENED], str((folder / "run").resolve()))
        self.assertEqual(kept[result_viewer.PICKED], str((folder / "run").resolve()))
        # The Result viewer, opened so, shows that run.
        viewer = _session(result_viewer.main, {"kept_values": dict(kept)})
        self.assertFalse(viewer.exception, viewer.exception and str(viewer.exception[0]))
        self.assertEqual([tab.label for tab in viewer.tabs][-len(TABS):], list(TABS.values()))
        self.assertFalse(viewer.warning)
        next(b for b in at.button if b.label == "Open in Standard viewer").click().run()
        self.assertEqual(at.session_state["kept_values"][standard_viewer.STANDARD_KEY],
                         STANDARD)

    def test_the_external_lookup_is_a_module(self):
        self.assertIs(modules.MODULES["External lookup"], external_lookup)

    def test_the_landing_page_asks_three_questions_up_front(self):
        """The tool, not a tour of it: a folder, a standard, and whether to use a model."""
        at = self._renders(pipeline.main)
        self.assertFalse(at.title)    # the top bar names the page
        self.assertEqual([s.label for s in at.selectbox][:2], ["Folder", "Standard"])
        self.assertIn("Use LLM", [c.label for c in at.checkbox])
        self.assertIn("Extract metadata", [b.label for b in at.button])

    def test_lookups_are_offered_only_for_a_standard_that_looks_fields_up(self):
        """The sample's standard looks fields up, so the switch is offered, and turning it
        on sets the panel's; one that looks nothing up greys it out."""
        at = self._renders(pipeline.main)
        switch = next(c for c in at.checkbox if c.label == "Look up in public registries")
        self.assertFalse(switch.disabled)
        switch.check().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(at.session_state["pipeline.settings"].run("external_lookup", "run"))

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(standards.standard_path(STANDARD), folder / f"{STANDARD}.yaml")
        (folder / "plain.yaml").write_text(
            "fields:\n"
            "  title:\n"
            "    type: str\n"
            "    description: Title of the dataset\n"
        )
        self.enterContext(mock.patch.object(standards, "STANDARDS_DIR", folder))
        at = self._renders(pipeline.main)
        at.selectbox(key=f"{pipeline.KEY}.standard").set_value("plain").run()
        switch = next(c for c in at.checkbox if c.label == "Look up in public registries")
        self.assertTrue(switch.disabled)

    def test_a_bundle_is_offered_by_its_folder_name_first(self):
        """A picker cuts a long label off at its end, so the name that tells bundles
        apart leads, and the path they share follows."""
        default = BUNDLE.relative_to(REPO)
        for page, label in ((pipeline.main, "Folder"), (catalog_resolver.main, "Bundle")):
            picker = next(s for s in self._renders(page).selectbox if s.label == label)
            self.assertEqual(picker.value, str(default))
            self.assertIn(f"{default.name} · {default.parent}", picker.options)

    def test_the_settings_panel_is_on_the_page_that_runs_the_pipeline(self):
        """Collapsed: the three questions are the page, this is the same answers in full."""
        at = self._renders(pipeline.main)
        panel = [e for e in at.expander if e.label.startswith("⚙️")]
        self.assertEqual(len(panel), 1)
        self.assertIn("Detailed settings", panel[0].label)

    def test_the_modules_page_no_longer_owns_the_settings(self):
        at = self._renders(modules.main)
        self.assertEqual([e for e in at.expander if e.label.startswith("⚙️")], [])

    def test_the_modules_page_renders_its_first_module(self):
        self._renders(modules.main)

    def test_a_module_s_form_is_as_it_was_left_after_another_module_showed(self):
        """Streamlit forgets a widget it does not draw: switching modules and back put
        every control to its default, so the form no longer said what had been run."""
        at = self._renders(modules.main)
        [c for c in at.checkbox if c.label == "LLM"][0].check().run()
        [t for t in at.text_input if t.label == "Prose reader model"][0].set_value("my-model").run()

        for module in ("Field router", "Catalog resolver"):
            at.segmented_control(key=modules.SELECTION_KEY).set_value(module).run()
            self.assertFalse(at.exception, at.exception and str(at.exception[0]))

        self.assertTrue([c for c in at.checkbox if c.label == "LLM"][0].value)
        self.assertEqual(
            [t for t in at.text_input if t.label == "Prose reader model"][0].value, "my-model"
        )

    # -- with an upstream result -------------------------------------------

    def test_the_router_renders_on_a_resolution(self):
        resolved, _ = _upstream(judged=False)
        self._renders(field_router.main, {
            catalog_resolver.OUTPUT_KEY: {
                "result": resolved, "command": "metasource resolve"
            }
        })

    def test_extraction_renders_on_a_judged_routing(self):
        """The form is built from every one of the command's argument groups."""
        resolved, plan = _upstream(judged=True)
        at = self._renders(extraction.main, {
            field_router.OUTPUT_KEY: {
                "result": _run(resolved, plan), "command": "metasource route"
            }
        })
        self.assertTrue(any("metasource extract" in code.value for code in at.code))

    def test_extraction_warns_on_an_unjudged_routing(self):
        resolved, plan = _upstream(judged=False)
        at = self._renders(extraction.main, {
            field_router.OUTPUT_KEY: {
                "result": _run(resolved, plan), "command": "metasource route"
            }
        })
        self.assertTrue(any("LLM roles" in w.value for w in at.warning))

    # -- the split view ----------------------------------------------------

    def _split(self, state=None) -> AppTest:
        at = self._renders(modules.main, state)
        at.toggle(key=modules.SPLIT_KEY).set_value(True).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_the_split_view_says_what_each_pane_is_waiting_for(self):
        at = self._split()
        infos = [info.value for info in at.info]
        self.assertTrue(any(i.startswith("Nothing routed yet") for i in infos))
        self.assertTrue(any(i.startswith("Nothing extracted yet") for i in infos))

    def test_the_split_view_shows_the_routing_beside_its_record(self):
        resolved, plan = _upstream(judged=True)
        at = self._split(_outputs(resolved, plan, _record(resolved, plan)))
        self.assertEqual(_metric(at, "Standard"), STANDARD)
        self.assertTrue(_metric(at, "Filled"))
        self.assertFalse(at.warning)

    def test_the_split_view_says_when_the_record_was_read_from_another_routing(self):
        resolved, plan = _upstream(judged=True)
        state = _outputs(resolved, plan, _record(resolved, plan))
        _, again = _upstream(judged=True)
        state[field_router.OUTPUT_KEY]["result"] = _run(resolved, again)
        at = self._split(state)
        self.assertTrue(any("routed again" in w.value for w in at.warning))

    def test_a_pane_can_show_any_module(self):
        resolved, plan = _upstream(judged=True)
        at = self._split(_outputs(resolved, plan, _record(resolved, plan)))
        at.segmented_control(key=f"{modules.SPLIT_KEY}.left").set_value("Catalog resolver").run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(_metric(at, "Resolved"), "15/16")
        self.assertTrue(_metric(at, "Filled"))

    def test_turning_the_split_view_off_returns_to_the_module_that_was_showing(self):
        at = self._renders(modules.main)
        at.segmented_control(key=modules.SELECTION_KEY).set_value("Extraction").run()
        at.toggle(key=modules.SPLIT_KEY).set_value(True).run()
        at.toggle(key=modules.SPLIT_KEY).set_value(False).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.segmented_control(key=modules.SELECTION_KEY).value, "Extraction")


class LandingPageTest(unittest.TestCase):
    """The landing page runs the whole path and shows the record, or why there is none."""

    def tearDown(self):
        clear_registry()

    def _extracted(self, state: dict | None = None) -> AppTest:
        """Press Extract with every model-backed role off, so no run reaches a model endpoint.

        Seeded through the settings the switch is a view of, not through the switch's
        own widget key — that key is written *from* those settings on every run, so
        setting it would be overwritten and the run would quietly call a model.
        """
        at = _session(
            pipeline.main, {**pipeline_settings.llm_switches_state(False), **(state or {})}
        )
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [b for b in at.button if b.label == "Extract metadata"][0].click().run()
        _until_finished(at)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_without_a_model_the_run_stops_before_reading_values(self):
        """Not a failure: choosing between lexical guesses is what it declines to do."""
        at = self._extracted()
        self.assertTrue(any("were not read" in w.value for w in at.warning))
        self.assertEqual(at.session_state[pipeline.OUTPUT_KEY]["error"], "unjudged")
        self.assertFalse(at.error)

    def test_a_read_record_heads_the_answer_with_what_it_filled_and_how_well(self):
        """What the run came to, then what it cost: the Result viewer's headline too."""
        from metasource.pipelines.field_driven import FieldDrivenRun

        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        run = FieldDrivenRun(resolved, plan, STANDARD, record,
                             {"resolve": 1.0, "route": 2.0, "extract": 3.0},
                             {"resolve": 0, "route": 5, "extract": 1})
        at = _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": run, "error": None, "llm_calls": 6, "standard": STANDARD,
        }})
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        # Drawn, not figures: the run's time and calls by stage, where the fields ended
        # and their assurance — each part numbered in its legend.
        self.assertEqual(len(at.metric), 0)
        self.assertEqual(len(at.get("vega_lite_chart")), 4)
        captions = [c.value for c in at.caption]
        for title in ("Took 6.0 s", "6 model calls", "Metadata fields", "Assurance"):
            self.assertIn(title, captions)
        coverage = record.coverage()
        self.assertTrue(any(f"✓ filled · {coverage['filled']}" in m.value for m in at.markdown))
        self.assertTrue(any("Field router · 5" in m.value for m in at.markdown))
        self.assertEqual(_stage_cards(at), ["Catalog resolver", "Field router", "Extraction"])

    def test_the_answer_says_how_long_each_stage_took_and_its_model_calls(self):
        """Even a run that stopped before reading values resolved and routed, and says
        how long each took, how many model calls it made, and what it came to."""
        at = self._extracted()
        # Its time, drawn by stage; no model, so no calls to draw; a card per stage
        # saying what it came to; no record, so no fields to draw.
        captions = [c.value for c in at.caption]
        self.assertTrue(any(c.startswith("Took ") for c in captions))
        self.assertIn("0 model calls", captions)
        self.assertIn("Every stage ran without a model.", captions)
        self.assertEqual(len(at.get("vega_lite_chart")), 1)
        self.assertEqual(_stage_cards(at), ["Catalog resolver", "Field router"])
        self.assertTrue(any("columns described" in c for c in captions))
        self.assertTrue(any("fields have a source" in c for c in captions))
        run = at.session_state[pipeline.OUTPUT_KEY]["result"]
        self.assertEqual(set(run.seconds), {"resolve", "route"})
        # Counted per stage: none, with every model-backed role off.
        self.assertEqual(run.llm_calls, {"resolve": 0, "route": 0})

    def test_the_stages_report_themselves_as_progress(self):
        """Narrated, not rendered: the run is on a thread, and the page draws the lines.

        So this asks the run what it reported, which is also the only place the wording
        lives — the progress box is gone by the time the record is on the page.
        """
        reported: list[str] = []
        no_model = PipelineSettings().with_runs(
            {"resolve": {"llm": False}, "route": {"llm": False}, "extract": {"llm": False}})
        pipeline._stages(BUNDLE, STANDARD, no_model, reported.append)
        narration = " ".join(reported)
        self.assertIn("Describing the columns", narration)
        self.assertIn("Finding what answers each field", narration)
        self.assertIn("Reading the values", narration)
        self.assertIn("15 of 16 columns described", narration)

    def test_the_switch_and_the_panel_cannot_disagree(self):
        """One question standing for three settings, and a view of them, not a rival."""
        at = _session(pipeline.main, pipeline_settings.llm_switches_state(True))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        switch = [c for c in at.checkbox if c.label == "Use LLM"][0]
        switch.uncheck().run()
        self.assertFalse(pipeline_settings.llm_switches_on())
        for label in (f"Run the {named('route')}", f"Run the {named('extract')}"):
            with self.subTest(setting=label):
                self.assertFalse(
                    any(c.value for c in at.checkbox if c.label == label)
                )
        # …and back the other way: one role on reads as "a model is being used".
        [c for c in at.checkbox if c.label == f"Run the {named('route')}"][0].check().run()
        self.assertTrue(
            [c for c in at.checkbox if c.label == "Use LLM"][0].value
        )

    def test_concurrent_calls_are_asked_with_a_model_and_agree_with_the_panel(self):
        """The field router's LLM workers, asked up front: a view of the panel's setting."""
        page = "pipeline.routing.llm_workers@pipeline"
        off = _session(pipeline.main, pipeline_settings.llm_switches_state(False))
        self.assertNotIn(page, [n.key for n in off.slider])

        at = _session(pipeline.main, pipeline_settings.llm_switches_state(True))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        at.slider(key=page).set_value(6).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.session_state["pipeline.settings"].run("route", "llm_workers"), 6)
        panel = at.slider(key="pipeline.routing.llm_workers@overview")
        self.assertEqual(panel.value, 6)
        # …and back the other way.
        panel.set_value(3).run()
        self.assertEqual(at.slider(key=page).value, 3)

        # With the router's model off, it changes nothing, and is greyed out.
        [c for c in at.checkbox if c.label == f"Run the {named('route')}"][0].uncheck().run()
        self.assertTrue(at.slider(key=page).disabled)

    def test_a_stopped_run_still_offers_the_way_inside(self):
        at = self._extracted()
        inspect = next(b for b in at.button if b.label == "Inspect in Modules")
        self.assertFalse(inspect.disabled)

    def test_the_way_inside_sits_beside_extract_greyed_out_until_a_run(self):
        at = _session(pipeline.main, pipeline_settings.llm_switches_state(False))
        inspect = next(b for b in at.button if b.label == "Inspect in Modules")
        self.assertTrue(inspect.disabled)

    def test_debug_is_greyed_out_without_a_model(self):
        """Without a model there are no calls for the terminal to show."""
        at = _session(pipeline.main, pipeline_settings.llm_switches_state(False))
        self.assertTrue(at.checkbox(key=pipeline.DEBUG_KEY).disabled)

    def test_with_debug_the_stages_are_printed_to_the_terminal_as_they_run(self):
        console = recording_console()
        reported: list[str] = []
        run = pipeline._stages(
            BUNDLE, STANDARD, PipelineSettings(), reported.append, console=console,
        )
        printed = console_text(console)
        for line in reported:
            self.assertIn(line.replace("**", ""), printed)
        self.assertIn("Describing the columns", printed)
        self.assertIsNone(run.record)            # no model: the values are not read

    def test_a_failed_run_opens_its_terminal_under_the_error(self):
        failed = {"result": None, "error": "ModelCallFailed: the endpoint is down",
                  "llm_calls": 0, "standard": STANDARD,
                  "terminal": "<pre>LLM error · passage reader</pre>"}
        at = _session(pipeline.main, {
            **pipeline_settings.llm_switches_state(False), pipeline.OUTPUT_KEY: failed,
        })
        self.assertTrue(any("endpoint is down" in e.value for e in at.error))
        [terminal] = [s for s in at.status if s.label == "Terminal"]
        self.assertTrue(terminal.proto.expanded)
        self.assertTrue(any("LLM error" in h.proto.body for h in at.get("html")))

    def test_a_new_run_clears_the_last_one_s_results(self):
        """Left below a run in flight, they read as its results."""
        stale = {"result": None, "error": "an old run's failure", "llm_calls": 0,
                 "standard": STANDARD}
        at = _session(pipeline.main, {
            **pipeline_settings.llm_switches_state(False), pipeline.OUTPUT_KEY: stale,
        })
        self.assertTrue(any("an old run's failure" in e.value for e in at.error))
        # Started but never finished: what the page shows while a run is in flight.
        with mock.patch.object(runner, "start"):
            next(b for b in at.button if b.label == "Extract metadata").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertNotIn(pipeline.OUTPUT_KEY, at.session_state)
        self.assertFalse(any("an old run's failure" in e.value for e in at.error))

    def test_the_dataset_and_the_standard_open_in_their_viewers(self):
        """Each page opens on what was picked here."""
        at = _session(pipeline.main, pipeline_settings.llm_switches_state(False))
        next(b for b in at.button if b.label == "Open in Data explorer").click().run()
        next(b for b in at.button if b.label == "Open in Standard viewer").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        kept = at.session_state["kept_values"]
        self.assertEqual(kept[f"{data_explorer.KEY}.bundle"], str(BUNDLE.relative_to(REPO)))
        self.assertEqual(kept[standard_viewer.STANDARD_KEY], STANDARD)

    def test_inspecting_hands_the_run_to_the_module_pages(self):
        at = self._extracted()
        [b for b in at.button if b.label == "Inspect in Modules"][0].click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertIn(catalog_resolver.OUTPUT_KEY, at.session_state)
        self.assertIn(field_router.OUTPUT_KEY, at.session_state)
        self.assertEqual(at.session_state[modules.SELECTION_KEY], "Catalog resolver")

    def test_a_run_that_looked_fields_up_hands_its_lookups_to_the_module_page(self):
        resolved, plan = _upstream(judged=True)
        run = _run(resolved, plan, _record(resolved, plan), _lookups())
        at = _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": run, "error": None, "llm_calls": 0, "standard": STANDARD,
        }})
        [b for b in at.button if b.label == "Inspect in Modules"][0].click().run()
        handed = at.session_state[external_lookup.OUTPUT_KEY]["result"]
        self.assertIs(handed.lookups, run.lookups)
        # The module page shows it, the final record with its working and the lookups.
        page = _session(functools.partial(external_lookup.render_last_result, "pane"), {
            external_lookup.OUTPUT_KEY: at.session_state[external_lookup.OUTPUT_KEY]})
        self.assertFalse(page.exception, page.exception and str(page.exception[0]))
        self.assertEqual([tab.label for tab in page.tabs], ["Record", "External lookups"])

    def test_a_run_that_looked_fields_up_shows_what_the_registries_said(self):
        """The final record holds what the registries filled, marked so, with the entry
        it is; the lookups have a tab of their own, and a file in the zip."""
        resolved, plan = _upstream(judged=True)
        run = _run(resolved, plan, _record(resolved, plan), _lookups())
        at = _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": run, "error": None, "llm_calls": 0, "standard": STANDARD,
        }})
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        tabs = _result_tabs(at)
        self.assertFalse(any(tab.info for tab in tabs.values()))
        values = tabs["Record"].dataframe[0].value
        self.assertIn("External lookup", list(values.columns))
        taxa = values[values["Field"] == "taxa_recorded"].iloc[0]
        self.assertEqual((taxa["Status"], taxa["External lookup"], taxa["Value"]),
                         ("✓ filled", "＋ added", "Gammarus duebeni"))
        self.assertEqual(taxa["Identifier"], "https://www.catalogueoflife.org/data/taxon/6JWXK")
        # Its source is the registry's answer, read from the lookups beside the record.
        self.assertEqual(taxa["Source type"], "◎ registry")
        looked = tabs["External lookups"].dataframe[0].value
        self.assertEqual(list(looked["Field"]), ["taxa_recorded", "doi"])
        self.assertEqual(list(looked["Outcome"]), ["＋ added", "– not made"])
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(run))) as archive:
            self.assertIn("dataset_external_lookups.json", archive.namelist())
            final = json.loads(archive.read("dataset_record.json"))
        # The final record keeps each field's outcome, not the working behind it.
        self.assertEqual(final["values"]["taxa_recorded"]["lookup"], "added")
        self.assertEqual((final["values"]["taxa_recorded"]["considered"], final["evidence"]),
                         ([], []))

    def test_a_field_linked_to_a_vocabulary_shows_the_candidates_the_choice_was_made_among(self):
        from metasource.external_lookup import ExternalLookups, LookedUpField
        from metasource.extract import FieldValue
        from metasource.registries import LinkedEntry

        biome = "http://purl.obolibrary.org/obo/ENVO_01000253"
        lookups = ExternalLookups(STANDARD, {"habitats_sampled": LookedUpField(
            "habitats_sampled", "linked", source="habitats_sampled",
            registries="ENVO under ENVO:00000428 (OLS)", stated="freshwater river",
            note="'freshwater river' → freshwater river biome (ENVO:01000253), chosen by "
                 "the term chooser from 2 candidates",
            found=FieldValue("habitats_sampled", value="freshwater river biome",
                             status="filled", support="classified", assurance="medium"),
            identifier=[LinkedEntry("ENVO", "ENVO:01000253", "ENVO:01000253", biome,
                                    "freshwater river biome", release="ENVO 2026-10-23",
                                    looked_up="2026-10-28")],
            entries=[
                {"query": "freshwater river", "registry": "ENVO 2026-10-23",
                 "id": "ENVO:01000253", "identifier": biome, "name": "freshwater river biome",
                 "status": "chosen", "accepted": "", "score": 0.929,
                 "found_by": "lexical+dense", "definition": "A freshwater river ecosystem…"},
                {"query": "freshwater river", "registry": "ENVO 2026-10-23",
                 "id": "ENVO:03605008", "identifier": "http://purl.obolibrary.org/obo/ENVO_03605008",
                 "name": "freshwater stream biome", "status": "", "accepted": "",
                 "score": 0.907, "found_by": "dense", "definition": ""},
            ])})
        resolved, plan = _upstream(judged=True)
        at = _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": _run(resolved, plan, _record(resolved, plan), lookups),
            "error": None, "llm_calls": 0, "standard": STANDARD,
        }})
        tab = _result_tabs(at)["External lookups"]
        looked = tab.dataframe[0].value
        self.assertEqual(list(looked["Outcome"]), ["🔗 linked"])
        self.assertEqual(list(looked["Looks up"]), ["its own value"])
        self.assertEqual(list(looked["Identifier"]), [biome])
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        # A selected row lists every candidate, the chosen one marked, with its score.
        from demo.components.lookup_tables import entries_frame

        frame = entries_frame(lookups.fields["habitats_sampled"].entries)
        self.assertEqual(list(frame["Status"]), ["chosen", ""])
        self.assertEqual(list(frame["Score"]), [0.929, 0.907])
        self.assertEqual(list(frame["Found by"]), ["lexical+dense", "dense"])

    def test_a_run_stopped_before_its_values_still_offers_what_it_found(self):
        """No record, but the catalog and the plan were made, and are what to look at."""
        at, names = _offered(self._extracted)
        # Named after the dataset and the time the run finished.
        self.assertTrue(any(re.fullmatch(r"dataset_results_\d{4}-\d\d-\d\d_\d{6}\.zip", name)
                            for name in names), names)
        self.assertFalse(_download(at).disabled)
        run = at.session_state[pipeline.OUTPUT_KEY]["result"]
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(run))) as archive:
            self.assertEqual(
                sorted(archive.namelist()), ["dataset_catalog.json", "dataset_plan.json"]
            )
        tabs = _result_tabs(at)
        self.assertEqual(list(tabs), ["Record", "Metadata", "Catalog", "Routing", "Extracted", "External lookups"])
        for name in ("Record", "Metadata", "Extracted", "External lookups"):
            with self.subTest(tab=name):
                self.assertTrue(
                    any("values were not read" in i.value for i in tabs[name].info)
                )
        self.assertTrue(tabs["Routing"].dataframe)
        self.assertTrue(tabs["Catalog"].dataframe)

    def test_one_download_beside_extract_greyed_out_until_a_run_has_finished(self):
        """Before any run there is nothing to download; while one is in flight the last
        run's results are greyed out too, and Extract metadata is its Stop button."""
        cold = _session(pipeline.main)
        self.assertFalse(cold.exception, cold.exception and str(cold.exception[0]))
        self.assertEqual([d.proto.label for d in cold.get("download_button")],
                         ["Download results"])
        self.assertTrue(_download(cold).disabled)
        self.assertEqual(_download(cold).type, "primary")
        self.assertFalse(_extract_button(cold).disabled)

        resolved, plan = _upstream(judged=True)
        last = {pipeline.OUTPUT_KEY: {
            "result": _run(resolved, plan, _record(resolved, plan)),
            "error": None, "llm_calls": 0, "standard": STANDARD,
        }}
        done = _session(pipeline.main, last)
        self.assertFalse(_download(done).disabled)

        # A run in flight, with the last one's results kept: they are not shown below
        # it, neither how that run went nor its files.
        job = runner.Job("Reading")
        busy = _session(pipeline.main, {**last, f"{pipeline.KEY}.job": job})
        self.assertFalse(busy.exception, busy.exception and str(busy.exception[0]))
        self.assertTrue(_download(busy).disabled)
        self.assertIsNone(_metric(busy, "Took"))
        self.assertNotIn("Record", [tab.label for tab in busy.tabs])
        [stop] = [b for b in busy.button if b.label in ("Stop", "Extract metadata")]
        self.assertEqual((stop.label, stop.disabled), ("Stop", False))
        stop.click().run()
        self.assertTrue(job.stop.is_set())

    def test_inspecting_opens_the_module_forms_on_the_run_s_inputs(self):
        """They opened on what they were last left at — another folder, another
        standard, some sources off — beside results run on this one."""
        # The repository ships one standard; any other in data/standards is a local
        # copy's, git-ignored. So the run's standard and another are given here.
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in (STANDARD, "other"):
            shutil.copy(standards.standard_path(STANDARD), folder / f"{name}.yaml")
        self.enterContext(mock.patch.object(standards, "STANDARDS_DIR", folder))
        other = "other"
        at = self._extracted({"kept_values": {
            f"{catalog_resolver.KEY}.bundle": "data/elsewhere",
            f"{catalog_resolver.KEY}.dictionary@{BUNDLE}": [],
            f"{field_router.KEY}.standard": other,
        }})
        [b for b in at.button if b.label == "Inspect in Modules"][0].click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))

        handed = {
            key: at.session_state[key]
            for key in ("kept_values", modules.SELECTION_KEY,
                        catalog_resolver.OUTPUT_KEY, field_router.OUTPUT_KEY)
        }
        inside = _session(modules.main, handed)
        self.assertFalse(inside.exception, inside.exception and str(inside.exception[0]))
        bundle = next(s for s in inside.selectbox if s.label == "Bundle")
        self.assertEqual(bundle.value, str(BUNDLE.relative_to(REPO)))
        codebooks = next(m for m in inside.multiselect if m.label == "Codebooks")
        self.assertTrue(codebooks.value)

        inside.segmented_control(key=modules.SELECTION_KEY).set_value("Field router").run()
        self.assertFalse(inside.exception, inside.exception and str(inside.exception[0]))
        standard = next(s for s in inside.selectbox if s.label == "Metadata standard")
        self.assertEqual(standard.value, STANDARD)

    def test_the_results_are_shown_as_the_result_viewer_shows_them(self):
        """The judged path, reached with a judge written in code rather than a model: a
        tab per file, the record's every part but the evidence, marked, as its saved
        file is shown."""
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        at = _session(pipeline.main, {
            pipeline.OUTPUT_KEY: {
                "result": _run(resolved, plan, record),
                "error": None, "llm_calls": 0, "standard": STANDARD,
            }
        })
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        tabs = _result_tabs(at)
        self.assertEqual(list(tabs), ["Record", "Metadata", "Catalog", "Routing", "Extracted", "External lookups"])
        # Only the lookups are missing: the run did not ask the registries.
        self.assertEqual([name for name, tab in tabs.items() if tab.info], ["External lookups"])
        values = tabs["Record"].dataframe[0].value
        self.assertEqual(list(values.columns), ["Property", "Field", "Required", "Status", "Chosen", "Value", "Source type", "Source", "Quote", "Confidence", "Reason"])
        self.assertIn("record_count", list(values["Field"]))
        self.assertIn("✓ filled", list(values["Status"]))


class PageFlowTest(unittest.TestCase):
    """The three pages, run for real, each handed what the one before it produced.

    This is the app's own path: nothing is written to a file between pages, so what is
    tested is the handover the app actually makes.
    """

    def tearDown(self):
        clear_registry()

    def _ran(self, page, state=None) -> AppTest:
        at = _session(page, state)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [button for button in at.button if button.label == "Run"][0].click().run()
        _until_finished(at)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_the_path_runs_page_by_page_and_stops_at_the_refusal(self):
        """The app's defaults route without judges, so the last stage refuses — visibly."""
        resolver = self._ran(catalog_resolver.main)
        self.assertEqual(_metric(resolver, "Resolved"), "15/16")
        self.assertTrue(any(c.value.startswith("Took ") for c in resolver.caption))

        router = self._ran(field_router.main, {
            catalog_resolver.OUTPUT_KEY: resolver.session_state[catalog_resolver.OUTPUT_KEY]
        })
        self.assertEqual(_metric(router, "Standard"), STANDARD)

        extract = self._ran(extraction.main, {
            field_router.OUTPUT_KEY: router.session_state[field_router.OUTPUT_KEY]
        })
        self.assertTrue(any("LLM roles" in w.value for w in extract.warning))
        self.assertTrue(any("without judges" in e.value for e in extract.error))

    def test_the_resolver_s_claims_show_where_they_are(self):
        """Each claim's source on the module page is a button: the codebook row, the
        README's sentence."""
        resolver = self._ran(catalog_resolver.main)
        labels = [button.label for button in resolver.button]
        self.assertIn("codebook\\#row 'ctmax'", labels)
        # A sentence is named by the README's section and its line, not its characters.
        sentence = next(b for b in resolver.button
                        if b.label.startswith("README ›") and " · line " in b.label)
        sentence.click().run()
        self.assertFalse(resolver.exception, resolver.exception and str(resolver.exception[0]))
        [dialog] = _dialogs(resolver._tree)
        self.assertEqual(dialog.proto.dialog.title, "Show in source")
        self.assertFalse(dialog.warning)                 # found, unchanged

    def test_a_judged_routing_extracts_into_a_record(self):
        resolved, plan = _upstream(judged=True)
        at = self._ran(extraction.main, {
            field_router.OUTPUT_KEY: {
                "result": _run(resolved, plan), "command": "metasource route"
            }
        })
        self.assertFalse(at.error)
        self.assertTrue(_metric(at, "Filled"))
        record = at.session_state[extraction.OUTPUT_KEY]["result"].record
        self.assertEqual(record.coverage()["total"], len(plan.routings))
        # The gaps are read in the values table, not listed again under it: a required
        # field left empty, or a status that did not settle.
        table = at.dataframe[-1].value
        self.assertIn("required", table)
        self.assertEqual(
            sorted(table["field"][table["required"] == "yes"]),
            sorted(path for path, value in record.values.items() if value.required),
        )


class DownloadNameTest(unittest.TestCase):
    """A file saved from the app is named after the dataset it was made from."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def tearDown(self):
        clear_registry()

    def test_a_label_and_a_name_without_a_folder_to_name(self):
        self.assertEqual(bundle_label("dataset"), "dataset")
        self.assertEqual(dataset_file_name(None, "record.json"), "record.json")
        self.assertEqual(dataset_file_name(BUNDLE, "record.json"), "dataset_record.json")

    def test_the_landing_page_names_its_one_download_after_the_dataset(self):
        resolved, plan = _upstream(judged=True)
        at, names = _offered(lambda: _session(pipeline.main, {
            pipeline.OUTPUT_KEY: {
                "result": _run(resolved, plan, _record(resolved, plan)),
                "error": None, "llm_calls": 0, "standard": STANDARD,
            }
        }))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(names, {"dataset_results.zip"})

    def test_all_results_hold_every_stage_s_file_each_readable_by_the_next(self):
        resolved, plan = _upstream(judged=True)
        run = _run(resolved, plan, _record(resolved, plan))
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(run))) as archive:
            self.assertEqual(sorted(archive.namelist()), [
                "dataset_catalog.json", "dataset_extracted.json", "dataset_metadata.json",
                "dataset_plan.json", "dataset_record.json",
            ])
            archive.extractall(self.folder)
        loaded = ResolvedBundle.load(self.folder / "dataset_catalog.json")
        self.assertEqual(len(loaded.catalog.columns), len(resolved.catalog.columns))
        self.assertEqual(
            FieldPlan.load(self.folder / "dataset_plan.json").to_dict(), plan.to_dict()
        )
        self.assertEqual(
            MetadataRecord.load(self.folder / "dataset_record.json").metadata(),
            run.record.metadata(),
        )

    def test_the_resolver_names_its_catalog_and_its_output_after_the_dataset(self):
        names = self._ran(catalog_resolver.main)
        self.assertLessEqual(
            {"dataset_catalog.json", "dataset_catalog_resolver_output.txt"}, names
        )

    def test_extraction_names_its_record_after_the_dataset(self):
        resolved, plan = _upstream(judged=True)
        names = self._ran(extraction.main, {
            field_router.OUTPUT_KEY: {
                "result": _run(resolved, plan), "command": "metasource route"
            }
        })
        self.assertIn("dataset_extracted.json", names)

    def _ran(self, page, state=None) -> set[str]:
        """Press Run on ``page``, and return the names its downloads are offered under."""
        def run():
            at = _session(page, state)
            [button for button in at.button if button.label == "Run"][0].click().run()
            return _until_finished(at)
        at, names = _offered(run)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return names


class DownloadFormatTest(unittest.TestCase):
    """JSON and YAML hold an artifact whole; a CSV holds its main table."""

    def tearDown(self):
        clear_registry()

    def _artifacts(self):
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        return resolved, plan, record, {
            "catalog": catalog_artifact(resolved), "plan": plan_artifact(plan),
            "record": record_artifact(record), "metadata": metadata_artifact(record),
        }

    def test_json_and_yaml_hold_the_same_and_read_back(self):
        resolved, plan, record, artifacts = self._artifacts()
        for name, artifact in artifacts.items():
            with self.subTest(name):
                self.assertEqual(
                    yaml.safe_load(artifact.text("YAML")), json.loads(artifact.text("JSON"))
                )
        self.assertEqual(
            ResolvedBundle.from_dict(json.loads(artifacts["catalog"].text("JSON"))).to_dict(),
            resolved.to_dict(),
        )
        self.assertEqual(
            FieldPlan.from_dict(yaml.safe_load(artifacts["plan"].text("YAML"))).to_dict(),
            plan.to_dict(),
        )
        self.assertEqual(
            MetadataRecord.from_dict(json.loads(artifacts["record"].text("JSON"))).metadata(),
            record.metadata(),
        )

    def test_a_csv_holds_the_main_table_a_row_each(self):
        resolved, plan, record, artifacts = self._artifacts()
        rows = {
            name: list(csv.DictReader(io.StringIO(artifact.text("CSV"))))
            for name, artifact in artifacts.items()
        }
        self.assertEqual(len(rows["catalog"]), len(resolved.catalog.columns))
        self.assertEqual(len(rows["plan"]), len(plan.routings))
        self.assertEqual(len(rows["record"]), len(record.values))
        self.assertEqual(
            {row["field"] for row in rows["metadata"]}, set(record.metadata())
        )
        # A list in a cell is written as JSON, so it can be read back as one.
        self.assertTrue(all(isinstance(json.loads(row["considered"]), list)
                            for row in rows["record"]))

    def test_a_download_is_a_folder_named_after_the_dataset_and_when_the_run_finished(self):
        """Two runs on one dataset unzip into two folders, in the order they ran, each
        the folder the Result viewer opens."""
        from datetime import datetime

        resolved, plan, record, _ = self._artifacts()
        finished = datetime(2026, 10, 19, 14, 32, 5)
        at, names = _offered(lambda: _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": _run(resolved, plan, record), "error": None, "llm_calls": 0,
            "standard": STANDARD, "finished": finished,
        }}))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertIn("dataset_results_2026-10-19_143205.zip", names)
        folder = pipeline.results_folder(_run(resolved, plan, record), finished)
        zipped = pipeline.all_results(_run(resolved, plan, record), folder=folder)
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            self.assertIn("dataset_results_2026-10-19_143205/dataset_record.json",
                          archive.namelist())
            where = Path(self.enterContext(tempfile.TemporaryDirectory()))
            archive.extractall(where)
        unzipped = where / "dataset_results_2026-10-19_143205"
        self.assertEqual(result_viewer.saved_records(unzipped), [unzipped / "dataset_record.json"])

    def test_the_picked_format_names_every_download_and_carries_over(self):
        resolved, plan, record, _ = self._artifacts()
        at = _session(pipeline.main, {pipeline.OUTPUT_KEY: {
            "result": _run(resolved, plan, record),
            "error": None, "llm_calls": 0, "standard": STANDARD,
        }})
        at, names = _offered(
            lambda: at.segmented_control(key=f"{pipeline.KEY}.format").set_value("CSV").run()
        )
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertIn("dataset_results.zip", names)
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(_run(resolved, plan, record),
                                                             "CSV"))) as archive:
            self.assertIn("dataset_plan.csv", archive.namelist())

        # Another page starts on the format picked here.
        resolver, names = _offered(lambda: _session(catalog_resolver.main, {
            "kept_values": at.session_state["kept_values"],
            catalog_resolver.OUTPUT_KEY: {
                "result": resolved, "html": "", "text": "", "error": None,
                "llm_calls": 0, "dataset": resolved.root,
            },
        }))
        self.assertFalse(resolver.exception, resolver.exception and str(resolver.exception[0]))
        self.assertIn("dataset_catalog.csv", names)


class FolderBrowserTest(unittest.TestCase):
    """**Browse…** shows the folder's path, each part a click away, and its subfolders;
    **Use this folder** picks the one shown — never above the workspace."""

    def test_a_folder_is_chosen_by_walking_the_workspace(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", folder))
        (folder / "runs" / "lake").mkdir(parents=True)
        (folder / "runs" / "lake" / "data.csv").write_text("a,b\n1,2\n")
        (folder / "runs" / "notes").mkdir()

        def page(default):
            from pathlib import Path

            from demo.components.bundle_controls import pick_bundle

            pick_bundle("pick", "Folder", default=Path(default), help="")

        browse = "pick.browse"
        at = AppTest.from_function(page, args=(str(BUNDLE),), default_timeout=60).run()
        at.button(key=browse).click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [dialog] = _dialogs(at._tree)
        self.assertEqual(dialog.proto.dialog.title, "Choose a folder")
        self.assertTrue(at.button(key=f"{browse}.up").disabled)     # the top
        self.assertEqual([b.label for b in at.button if b.key.startswith(f"{browse}.into")],
                         ["runs"])
        at.button(key=f"{browse}.into.0").click().run()             # runs
        self.assertEqual([b.label for b in at.button if b.key.startswith(f"{browse}.into")],
                         ["lake", "notes"])
        # The path, each part a click away.
        self.assertEqual([b.label for b in at.button if b.key.startswith(f"{browse}.path")],
                         [escape_markdown(folder.name), "runs"])
        at.button(key=f"{browse}.path.0").click().run()
        self.assertTrue(at.button(key=f"{browse}.up").disabled)     # back at the top
        at.button(key=f"{browse}.into.0").click().run()
        at.button(key=f"{browse}.into.0").click().run()             # lake
        at.button(key=f"{browse}.use").click().run()
        at.run()                                     # the page st.rerun draws
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertFalse(_dialogs(at._tree))
        self.assertEqual(at.selectbox(key="pick").value, str(folder / "runs" / "lake"))


class ResultViewerTest(unittest.TestCase):
    """A run's results saved earlier are found by their record's folder, and shown a
    file a tab, the record whole but its evidence."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(workspace, "LOCAL", self.folder))

    def tearDown(self):
        clear_registry()

    def _opened(self, folder: Path) -> AppTest:
        """The page on ``folder``, as **Open in Result viewer** on another page leaves it."""
        opened = bundle_controls.in_repo(folder)
        at = _session(result_viewer.main, {"kept_values": {result_viewer.OPENED: opened,
                                                           result_viewer.PICKED: opened}})
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_every_result_under_the_folder_is_offered(self):
        """However deep: a run's downloads are kept a folder per dataset, and folders of
        them in turn. The folder is shown as the computer writes it."""
        record = {"standard": STANDARD, "values": {}}
        for folder in ("a_results", "batch/b_results"):
            (self.folder / folder).mkdir(parents=True)
            (self.folder / folder / "x_record.json").write_text(json.dumps(record))
        (self.folder / "empty").mkdir()
        (self.folder / "plan_only").mkdir()
        (self.folder / "plan_only" / "x_plan.yaml").write_text("schema_name: x\n")
        with mock.patch.object(result_viewer, "RESULTS_ROOT", self.folder):
            at = _session(result_viewer.main)
            results = next(s for s in at.selectbox if s.label == "Result")
            self.assertEqual(results.options, ["a_results", "b_results · batch"])
            self.assertFalse(at.text_input, "no folder to choose: one list")
            self.assertFalse(at.get("button_group"), "no tabs for where results come from")
            results.set_value(bundle_controls.in_repo(self.folder / "batch/b_results")).run()
            self.assertFalse(at.exception, at.exception and str(at.exception[0]))
            self.assertEqual([s.label for s in at.selectbox], ["Result"])
            self.assertTrue(_result_tabs(at))

    def test_the_record_is_a_row_per_source_of_a_value(self):
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        record.save(self.folder / "dataset_record.json")
        # The metadata-only download has no evidence to show, so it is not offered.
        (self.folder / "dataset_metadata.json").write_text(json.dumps({"title": "x"}))
        at = self._opened(self.folder)
        # Not a second record: no note that the folder holds several.
        self.assertFalse(any("records; the newest" in c.value for c in at.caption))

        values = at.dataframe[0].value
        self.assertEqual(list(values.columns), ["Property", "Field", "Required", "Status", "Chosen", "Value", "Source type", "Source", "Quote", "Confidence", "Reason"])
        self.assertTrue(any(f"`{STANDARD}`" in c.value for c in at.caption))
        # Each source as source#location, never the ledger's ids.
        sources = [s for s in values["Source"] if s]
        self.assertTrue(sources)
        self.assertTrue(all("#" in s for s in sources), sources)
        self.assertFalse(values.apply(lambda c: c.astype(str).str.contains("ev_")).any().any())

    def _unzipped(self):
        """What **Download results** saves for a judged run, unzipped into the folder."""
        resolved, plan = _upstream(judged=True)
        run = _run(resolved, plan, _record(resolved, plan))
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(run))) as archive:
            archive.extractall(self.folder)
        return resolved, plan

    def test_the_files_of_a_run_are_its_tabs(self):
        """What **Download results** saves, unzipped: the record and the files beside it,
        each a row per column or per mapped source, under names a reader of the run
        reads."""
        resolved, plan = self._unzipped()
        at = self._opened(self.folder)
        tabs = _result_tabs(at)
        self.assertEqual(list(tabs), ["Record", "Metadata", "Catalog", "Routing", "Extracted", "External lookups"])
        # Only the lookups are missing: the run did not ask the registries.
        self.assertEqual([name for name, tab in tabs.items() if tab.info], ["External lookups"])
        routing = tabs["Routing"].dataframe[0].value
        self.assertEqual(list(routing.columns),
                         ["Field", "Applies", "Source type", "Mapped source",
                          "Match confidence", "Stated value", "Quote", "Rationale"])
        # A field is named on its first row; its further sources follow it unnamed.
        self.assertEqual([f for f in routing["Field"] if f], list(plan.routings))
        mapped = sum(max(1, len(rows_of(p, r, judged=plan.judged)))
                     for p, r in plan.routings.items())
        self.assertEqual(len(routing), mapped)
        catalog = tabs["Catalog"].dataframe[0].value
        self.assertEqual(list(catalog.columns),
                         ["Table", "Column", "Description", "Unit", "Confidence",
                          "Source type", "Source", "Quote"])
        self.assertEqual(len([c for c in catalog["Column"] if c]),
                         len(resolved.catalog.columns))
        self.assertTrue(tabs["Metadata"].table)

    def test_corroboration_coverage_and_inputs_are_collapsed(self):
        resolved, plan = self._unzipped()
        tabs = _result_tabs(self._opened(self.folder))
        spoken = spoken_to(resolved.catalog.columns)
        self.assertTrue(spoken)
        # Routing has no corroboration section: which sources agree is extraction's.
        self.assertEqual(
            [(e.label, e.proto.expanded) for e in tabs["Routing"].expander],
            [("Coverage", False), ("Inputs", False)],
        )
        self.assertEqual(
            [(e.label, e.proto.expanded) for e in tabs["Catalog"].expander],
            [(f"Corroboration, conflicts and alternatives · {len(spoken)} columns", False),
             ("Coverage", False), ("Inputs", False)],
        )
        described = sum(1 for column in resolved.catalog.columns if column.resolved)
        coverage = tabs["Catalog"].expander[1].markdown[0].value
        self.assertIn(f"**Columns described** · {described} of "
                      f"{len(resolved.catalog.columns)}", coverage)
        inputs = tabs["Catalog"].expander[-1].markdown[0].value
        self.assertIn(f"**Folder** · `{BUNDLE.name}`", inputs)
        # Below the table, not above it.
        kinds = list(_element_types(tabs["Routing"]))
        self.assertLess(kinds.index("dataframe"), kinds.index("expander"))

    def test_view_file_opens_the_file_as_saved(self):
        self._unzipped()
        at = self._opened(self.folder)
        self.assertFalse(_dialogs(at._tree))
        tabs = _result_tabs(at)
        # Every file the run saved; it did not ask the registries.
        self.assertTrue(all(any(b.label == "View file" for b in tab.button)
                            for name, tab in tabs.items() if name != "External lookups"))
        next(b for b in tabs["Routing"].button if b.label == "View file").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [dialog] = _dialogs(at._tree)
        self.assertEqual(dialog.proto.dialog.title, "dataset_plan.json")
        [shown] = dialog.json
        self.assertEqual(json.loads(shown.value),
                         json.loads((self.folder / "dataset_plan.json").read_text()))

    def test_a_file_that_cannot_be_read_is_still_offered_as_saved(self):
        """An older or hand-edited file says so, rather than failing the page."""
        self._unzipped()
        (self.folder / "dataset_plan.json").write_text(json.dumps({"routings": "none"}))
        at = self._opened(self.folder)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        routing = _result_tabs(at)["Routing"]
        self.assertIn("cannot be read as a routing", routing.warning[0].value)
        self.assertTrue(any(b.label == "View file" for b in routing.button))

    def test_the_record_is_summed_up_above_its_tabs(self):
        """As the Pipeline page sums up a run: where the fields ended, and how well the
        answered ones are backed."""
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        record.save(self.folder / "dataset_record.json")
        at = self._opened(self.folder)
        coverage = record.coverage()
        self.assertEqual(len(at.get("vega_lite_chart")), 2)
        self.assertTrue(any(f"✓ filled · {coverage['filled']}" in m.value for m in at.markdown))
        high = coverage["by_assurance"].get("high", 0)
        self.assertTrue(any(f"high · {high}" in m.value for m in at.markdown))
        # Saved alone, a record has no run beside it: no time, calls or stages, and no
        # note saying so.
        self.assertEqual(len(at.metric), 0)
        self.assertFalse(at.get("progress"))
        self.assertFalse(any("_run.json" in c.value for c in at.caption))

    def test_how_the_run_went_is_shown_as_the_pipeline_page_showed_it(self):
        resolved, plan = _upstream(judged=True)
        from metasource.pipelines.field_driven import FieldDrivenRun

        run = FieldDrivenRun(
            resolved, plan, STANDARD, _record(resolved, plan),
            {"resolve": 1.0, "route": 2.0, "extract": 3.0},
            {"resolve": 0, "route": 5, "extract": 1},
        )
        metrics = run_metrics(run, 6)
        with zipfile.ZipFile(io.BytesIO(pipeline.all_results(run, "JSON", metrics))) as archive:
            self.assertIn("dataset_run.json", archive.namelist())
            archive.extractall(self.folder)
        self.assertEqual(json.loads((self.folder / "dataset_run.json").read_text()), metrics)

        at = self._opened(self.folder)
        captions = [c.value for c in at.caption]
        self.assertIn("Took 6.0 s", captions)
        self.assertIn("6 model calls", captions)
        self.assertEqual(_stage_cards(at), ["Catalog resolver", "Field router", "Extraction"])
        # The calls bar's legend: the stages that made any, with how many.
        legend = next(m.value for m in at.markdown if "Field router · 5" in m.value)
        self.assertIn("Extraction · 1", legend)
        self.assertNotIn("Catalog resolver", legend)
        self.assertTrue(any("fields filled" in c for c in captions))

    def test_a_file_not_saved_beside_the_record_says_so(self):
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        record.save(self.folder / "dataset_record.json")
        tabs = _result_tabs(self._opened(self.folder))
        self.assertIn("There is no `dataset_plan.json` beside the record.",
                      [i.value for i in tabs["Routing"].info])

        # Saved under a name of its own, a record's run cannot be found beside it.
        (self.folder / "mine").mkdir()
        record.save(self.folder / "mine" / "lake.json")
        tabs = _result_tabs(self._opened(self.folder / "mine"))
        self.assertTrue(any("Only a record saved as" in i.value
                            for i in tabs["Catalog"].info))
        self.assertTrue(tabs["Record"].dataframe)

    def test_a_field_that_settled_on_no_value_lists_every_value_offered(self):
        """``varies`` leaves ``value`` empty and keeps the values in ``considered``: a
        row each, none in the record."""
        (self.folder / "x_record.json").write_text(json.dumps({
            "standard": STANDARD,
            "values": {"temperature": {
                "field": "temperature", "value": None, "status": "varies",
                "match": "medium", "assurance": "none",
                "considered": [{"value": 28.0, "match": "high"}, {"value": 23.0},
                               {"value": 28.0}],
            }},
        }))
        rows = self._opened(self.folder).dataframe[0].value
        self.assertEqual(list(rows["Value"]), ["28", "23", "28"])
        self.assertEqual(list(rows["Status"]), ["≈ varies", "", ""])
        self.assertEqual(list(rows["Chosen"]), ["", "", ""])

    def test_a_folder_holding_several_records_shows_the_newest_and_says_so(self):
        """A folder is a run's; one holding two is read as the newer run's."""
        resolved, plan = _upstream(judged=True)
        record = _record(resolved, plan)
        for name, mtime in (("old_record.json", 1_000_000), ("new_record.json", 2_000_000)):
            os.utime(record.save(self.folder / name), (mtime, mtime))
        at = self._opened(self.folder)
        self.assertEqual([s.label for s in at.selectbox], ["Result"])
        self.assertTrue(any("2 records here; showing the newest, `new_record.json`" in c.value
                            for c in at.caption))

    def test_a_folder_from_your_computer_is_chosen_with_a_folder_dialog(self):
        at = self._opened(self.folder)
        at.button(key=f"{result_viewer.KEY}.send").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        [dialog] = _dialogs(at._tree)
        self.assertEqual(dialog.proto.dialog.title, "Open from your computer")
        [chooser] = at.get("file_uploader")
        self.assertEqual(chooser.proto.label, "Folder")

    def _sent(self, folder: Path, under: str) -> list:
        """The files of ``folder`` as the browser sends them: by their path under the
        folder chosen."""
        return [(f"{under}/{path.name}", path.read_bytes())
                for path in sorted(folder.glob("*.json"))]

    def test_a_folder_from_your_computer_is_shown_as_a_saved_one(self):
        """Read in memory, never written on the server: the same tabs and summary."""
        self._unzipped()
        read = result_viewer.read_files(self._sent(self.folder, "results"))
        self.assertIn("results/dataset_record.json", read)
        at = _uploaded(read, picked="results")
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.selectbox(key=result_viewer.PICKED).value,
                         result_viewer.SENT + "results")
        tabs = _result_tabs(at)
        self.assertEqual(list(tabs), ["Record", "Metadata", "Catalog", "Routing", "Extracted", "External lookups"])
        # Only the lookups are missing: the run did not ask the registries.
        self.assertEqual([name for name, tab in tabs.items() if tab.info], ["External lookups"])
        self.assertTrue(tabs["Routing"].dataframe)
        next(b for b in tabs["Routing"].button if b.label == "View file").click().run()
        [dialog] = _dialogs(at._tree)
        self.assertEqual(dialog.proto.dialog.title, "dataset_plan.json")

    def test_a_folder_of_several_results_offers_each_by_its_folder(self):
        self._unzipped()
        sent = [*self._sent(self.folder, "all/lake_results"),
                *self._sent(self.folder, "all/river_results")]
        sent.append(("all/notes/readme.json", b"{}"))           # not a result
        read = result_viewer.read_files(sent)
        self.assertEqual(list(result_viewer.result_folders(read)),
                         ["all/lake_results", "all/river_results"])
        at = _uploaded(read)
        picker = at.selectbox(key=result_viewer.PICKED)
        self.assertEqual(picker.label, "Result")
        # In the one list, beside the workspace's: each by its own name first.
        self.assertEqual([o for o in picker.options if o.startswith("💻")],
                         ["💻 lake_results · all", "💻 river_results · all"])
        picker.set_value(result_viewer.SENT + "all/river_results").run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(_result_tabs(at)["Routing"].dataframe)

    def test_uploaded_results_outlast_moving_to_another_page(self):
        """The uploader is emptied when its page is not showing; what it sent is not."""
        self._unzipped()
        read = result_viewer.read_files([*self._sent(self.folder, "all/lake_results"),
                                         *self._sent(self.folder, "all/river_results")])
        at = _uploaded(read, picked="all/river_results")
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        # Back on the page: the results sent, and the one picked, are as they were left.
        self.assertEqual(at.selectbox(key=result_viewer.PICKED).value,
                         result_viewer.SENT + "all/river_results")
        self.assertTrue(_result_tabs(at)["Routing"].dataframe)

        at.button(key=f"{result_viewer.KEY}.send").click().run()
        next(b for b in at.button if b.label == "Clear uploaded results").click().run()
        at.run()                                   # the page as the rerun leaves it
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.session_state[result_viewer.UPLOADED], {})
        self.assertFalse([o for o in at.selectbox(key=result_viewer.PICKED).options
                          if o.startswith("💻")])

    def test_a_file_not_json_or_a_folder_without_a_result_says_so(self):
        read = result_viewer.read_files([("x/notes.json", b"not json"), ("x/y.json", b"{}")])
        self.assertEqual(read, {"x/notes.json": None, "x/y.json": {}})
        at = _uploaded(read)
        at.button(key=f"{result_viewer.KEY}.send").click().run()
        self.assertTrue(any("No result in what was sent" in i.value for i in at.info))
        self.assertFalse(at.selectbox)

    def test_a_folder_without_a_record_says_so(self):
        at = self._opened(self.folder)
        self.assertTrue(any("No saved record in" in i.value for i in at.info))
        at = self._opened(self.folder / "missing")
        self.assertTrue(any("No result in" in i.value for i in at.info))


class StandardViewerTest(unittest.TestCase):
    """A standard is shown as the pipeline reads it: a row per field, and its file."""

    def test_every_field_is_a_row_with_whether_it_is_required(self):
        at = _session(standard_viewer.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.selectbox(key=standard_viewer.STANDARD_KEY).value, STANDARD)
        fields = at.dataframe[0].value
        self.assertEqual(list(fields["field"]),
                         [spec.path for spec in standards.read_standard(STANDARD).fields])
        marks = fields.set_index("field")["required"]
        self.assertEqual(marks["title"], "● required")
        self.assertEqual(marks["abstract"], "○ optional")
        self.assertIn("name: quickstart", at.code[0].value)

    def test_the_standard_is_used_in_the_pipeline(self):
        # The repository ships one standard; any other in data/standards is a local
        # copy's, git-ignored. So a second one is made here, not the default.
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in (STANDARD, "other"):
            shutil.copy(standards.standard_path(STANDARD), folder / f"{name}.yaml")
        self.enterContext(mock.patch.object(standards, "STANDARDS_DIR", folder))
        other = "other"
        at = _session(standard_viewer.main)
        at.selectbox(key=standard_viewer.STANDARD_KEY).set_value(other).run()
        next(b for b in at.button if b.label == "Use in Pipeline").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.session_state["kept_values"][f"{pipeline.KEY}.standard"], other)


class StandardResourcesTest(unittest.TestCase):
    """The Standard viewer's External resources tab: each registry a run may ask, and the
    fields of the standard shown that are looked up in one."""

    TIED = (
        "fields:\n"
        "  species:\n"
        "    type: list[str]\n"
        "    description: Every species\n"
        "    link_to: [catalogue_of_life, ncbi_taxonomy]\n"
        "  genera:\n"
        "    type: list[str]\n"
        "    required: true\n"
        "    description: The genus of every species\n"
        "    fill_from: {field: species, take: genus}\n"
    )

    def _shown(self, text: str) -> AppTest:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / f"{STANDARD}.yaml").write_text(text)
        self.enterContext(mock.patch.object(standards, "STANDARDS_DIR", folder))
        at = _session(standard_viewer.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual([tab.label for tab in at.tabs],
                         ["Fields", "External resources", "Source file"])
        return at

    def test_each_registry_and_each_field_of_the_standard_tied_to_it_is_listed(self):
        tab = self._shown(self.TIED).tabs[1]
        texts = [m.value for m in tab.markdown]
        catalogue = next(t for t in texts if t.startswith("**Catalogue of Life**"))
        ncbi = next(t for t in texts if t.startswith("**NCBI Taxonomy**"))
        self.assertIn("**Catalogue of Life** · `catalogue_of_life` · 2 fields  \n"
                      "First choice for · `species`, `genera`", catalogue)
        self.assertIn("**NCBI Taxonomy** · `ncbi_taxonomy` · 2 fields  \n"
                      "Fallback for · `species`, `genera`", ncbi)
        self.assertIn("takes taxon_id, name", catalogue)
        self.assertTrue(any("External lookup: **off**" in t for t in texts))
        both = "Catalogue of Life, else NCBI Taxonomy"
        self.assertEqual(tab.dataframe[0].value.to_dict("records"), [
            {"Field": "species", "Does": "links its value", "In": both,
             "Declared on": "field", "Required": "○ optional"},
            {"Field": "genera", "Does": "fills from species (genus)", "In": both,
             "Declared on": "field", "Required": "● required"},
        ])

    def test_a_standard_that_looks_nothing_up_says_so(self):
        tab = self._shown("fields:\n  title: {type: str, description: The title}\n").tabs[1]
        self.assertFalse(tab.dataframe)
        self.assertEqual([i.value for i in tab.info],
                         ["This standard ties no field to an external resource."])

    def test_a_standard_that_cannot_be_read_says_why(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / f"{STANDARD}.yaml").write_text("fields:\n  taxa: {type: list[str]}\n")
        self.enterContext(mock.patch.object(standards, "STANDARDS_DIR", folder))
        at = _session(standard_viewer.main)
        self.assertIn("not valid YAML", at.error[0].value)
        # Its source is shown under the error, to put it right.
        self.assertIn("taxa: {type: list[str]}", at.code[0].value)

    def test_the_source_file_is_a_tab(self):
        at = _session(standard_viewer.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual([tab.label for tab in at.tabs], ["Fields", "External resources",
                                                          "Source file"])
        self.assertIn("name: quickstart", at.tabs[2].code[0].value)


class ToolExplorerTest(unittest.TestCase):
    """A tool is shown as the model that picks it is shown it, with what it is given,
    its code, and the fields it answered in the last run."""

    def tearDown(self):
        clear_registry()

    def _opened(self, tool: str | None = None, state: dict | None = None) -> AppTest:
        at = _session(tool_explorer.main, state)
        if tool is not None:
            at.selectbox(key=tool_explorer.TOOL_KEY).set_value(tool).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_the_calculations_that_answer_a_field_come_first(self):
        at = self._opened()
        options = at.selectbox(key=tool_explorer.TOOL_KEY).options
        answering = [t.name for t in tool_explorer.tools_in_order() if t.answers_field]
        self.assertTrue(answering)
        self.assertEqual(options[:len(answering)],
                         [f"{name} · answers a field" for name in answering])
        self.assertEqual(len(options), len(all_tools()))

    def test_a_calculation_shows_what_it_computes_and_what_it_is_given(self):
        at = self._opened("get_temporal_extent")
        shown = " ".join(m.value for m in at.markdown)
        self.assertIn("The period a timestamp column covers", shown)
        self.assertIn("`time_column`: a column holding the date or time each record was "
                      "taken — dates or times", shown)
        self.assertIn("**Over several tables** · The period several tables cover together",
                      shown)
        self.assertEqual(json.loads(at.json[0].value)["ref"], "tool::get_temporal_extent")

    def test_its_registration_and_code_are_shown_as_written(self):
        at = self._opened("get_item_count")
        [code] = at.code
        self.assertTrue(code.value.startswith("@context_tool("))
        self.assertIn("def get_item_count(", code.value)
        self.assertTrue(any("metasource/tools/universal.py" in c.value for c in at.caption))

    def test_a_tool_that_answers_no_field_says_so(self):
        at = self._opened("get_unique_values")
        self.assertTrue(any("answers no field" in c.value for c in at.caption))
        self.assertFalse(at.json)              # no model is shown it

    def test_the_fields_it_answered_in_the_last_run_are_listed(self):
        resolved, plan = _upstream(judged=True)
        run = _run(resolved, plan, _record(resolved, plan))
        at = self._opened(state={pipeline.OUTPUT_KEY: {"result": run, "error": None}})
        [answered] = at.dataframe
        row = answered.value.iloc[0]
        self.assertEqual((row["Field"], row["Table"], row["Value"], row["Status"]),
                         ("record_count", "measurements", "180", "✓ filled"))

    def test_another_page_opens_it_on_a_tool(self):
        # Without a navigation, as a page renders alone: a test that built the whole app
        # leaves its pages registered, and switching to one would leave this page.
        self.enterContext(mock.patch.dict(navigation.PAGES, clear=True))
        at = _session(lambda: tool_explorer.open_on("tool::get_field_names"))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        opened = self._opened(state={"kept_values": at.session_state["kept_values"]})
        self.assertEqual(opened.selectbox(key=tool_explorer.TOOL_KEY).value, "get_field_names")


class DataExplorerTest(unittest.TestCase):
    """A bundle's files are listed as the pipeline sorts them, and each is shown as the
    pipeline reads it."""

    def setUp(self):
        # Resolved, as the folder picker writes a folder: the temporary folder can have
        # two names (/var and /private/var on macOS).
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", folder))
        self.bundle = folder / "bundle"
        self.bundle.mkdir()
        for file in BUNDLE.iterdir():
            shutil.copy(file, self.bundle)
        (self.bundle / "notes.txt").write_bytes("Temperature (°C)\r\n".encode("cp1252"))
        write_pdf(self.bundle / "paper.pdf", [
            [Line(72, 76, "Methods", 12, True), Line(72, 100, "Fish were kept in tanks at 20 degrees.")],
            [Line(72, 100, "Mass was weighed to the nearest gram.")],
        ])
        write_pdf(self.bundle / "scan.pdf", [[]])
        (self.bundle / "raw.xlsx").write_bytes(b"PK")
        (self.bundle / "model.RData").write_bytes(b"RDX3")
        (self.bundle / ".DS_Store").write_bytes(b"")
        book = openpyxl.Workbook()
        book.active.title = "trial"
        book.active.append(["Measured in the second trial"])
        book.active.append([])
        for row in (["id", "mass"], [1, 2.5], [2, 3.1]):
            book.active.append(row)
        book.save(self.bundle / "trial.xlsx")

    def tearDown(self):
        clear_registry()

    def _opened(self, name: str | None = None) -> AppTest:
        """The page on the bundle, a folder of the workspace, with ``name`` picked."""
        picker = f"{data_explorer.KEY}.bundle"
        at = _session(data_explorer.main, {"kept_values": {picker: str(self.bundle)}})
        self.assertEqual(at.selectbox(key=picker).value, str(self.bundle))
        if name is not None:
            at.radio(key=f"{data_explorer.KEY}.file@{self.bundle}").set_value(name).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_the_files_are_listed_as_the_pipeline_sorts_them(self):
        files = self._opened().radio(key=f"{data_explorer.KEY}.file@{self.bundle}")
        self.assertEqual(files.options, [
            "📊 measurements.csv", "📗 sites.xlsx", "📗 trial.xlsx", "📖 codebook.csv",
            "📄 README.md", "📄 article.pdf", "📄 notes.txt", "📄 paper.pdf",
            "🚫 raw.xlsx", "🚫 scan.pdf", "▫️ model.RData",
        ])
        self.assertEqual(files.value, "measurements.csv")
        # A workbook's pieces are not files of the folder: it is listed once, with them.
        captions = dict(zip(files.options, files.proto.options))
        self.assertIn("📗 trial.xlsx", captions)

    def test_a_table_shows_its_rows_and_each_column_as_read(self):
        at = self._opened("measurements.csv")
        rows, columns = (frame.value for frame in at.dataframe)
        self.assertEqual(list(columns["column"]), [str(name) for name in rows.columns])
        self.assertIn("read as", columns.columns)
        self.assertTrue(any("comma-separated" in c.value for c in at.caption))

    def test_a_pdf_page_is_shown_beside_its_text(self):
        at = self._opened("paper.pdf")
        self.assertEqual(len(at.get("imgs")), 1)
        self.assertIn("Fish were kept in tanks at 20 degrees.", at.code[0].value)
        self.assertNotIn("Mass was weighed", at.code[0].value)
        at.number_input(key=f"{data_explorer.KEY}.page@{self.bundle / 'paper.pdf'}") \
            .set_value(2).run()
        self.assertEqual(at.code[0].value, "Mass was weighed to the nearest gram.")
        passages = at.dataframe[0].value
        self.assertEqual(list(passages.columns), ["citation", "page", "text"])

    def test_a_pdf_page_opens_in_full_screen_with_its_page_chooser(self):
        """In a dialog widened to the window, the page drawn sharper, the text beside it
        left out; turning full screen off goes back to the page beside its text."""
        at = self._opened("paper.pdf")
        pdf = self.bundle / "paper.pdf"
        page, full = f"{data_explorer.KEY}.page@{pdf}", f"{data_explorer.KEY}.full@{pdf}"
        beside, texts = at.get("imgs")[0].proto.imgs[0].url, len(at.code)
        at.toggle(key=full).set_value(True).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(any("width: 96vw" in h.proto.body for h in at.get("html")))
        self.assertEqual(len(at.code), texts - 1)               # not the page's text
        self.assertGreater(len(at.get("imgs")[0].proto.imgs[0].url), len(beside))
        at.button(key=f"{page}.next").click().run()                    # the page chooser kept
        self.assertEqual(at.get("imgs")[0].proto.imgs[0].caption, "Page 2 of 2")
        at.toggle(key=full).set_value(False).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.number_input(key=page).value, 2)
        self.assertEqual(at.code[0].value, "Mass was weighed to the nearest gram.")

    def test_a_pdf_s_headings_say_how_each_was_found_and_what_it_did(self):
        at = self._opened("paper.pdf")
        headings = at.dataframe[1].value
        self.assertEqual(list(headings.columns), ["page", "heading", "size", "found by", "does"])
        self.assertEqual(headings.iloc[0]["heading"], "Methods")
        self.assertIn("a section's name", headings.iloc[0]["found by"])
        self.assertTrue(any(c.value == "None." for c in at.caption))

    def test_a_scan_is_shown_with_why_it_is_not_read(self):
        at = self._opened("scan.pdf")
        self.assertTrue(any("no text layer" in w.value for w in at.warning))
        self.assertEqual(len(at.get("imgs")), 1)

    def test_a_document_not_in_utf_8_says_what_it_was_read_in(self):
        at = self._opened("notes.txt")
        self.assertTrue(any("not UTF-8" in c.value for c in at.caption))
        self.assertEqual(at.code[0].value.strip(), "Temperature (°C)")

    def test_the_folder_is_used_in_the_pipeline(self):
        at = self._opened()
        next(b for b in at.button if b.label == "Use in Pipeline").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        kept = at.session_state["kept_values"]
        self.assertEqual(kept[f"{pipeline.KEY}.bundle"], str(self.bundle))

    def test_a_file_the_pipeline_does_not_read_says_so(self):
        at = self._opened("model.RData")
        self.assertTrue(any("does not read this kind of file" in i.value for i in at.info))
        at = self._opened("raw.xlsx")
        self.assertTrue(any("could not be opened" in w.value for w in at.warning))

    def test_a_workbook_shows_how_each_sheet_was_split(self):
        """Its table and its title, each read as what it is, and marked over the sheet."""
        at = self._opened("trial.xlsx")
        regions = at.dataframe[0].value
        self.assertEqual(list(regions["cells"]), ["A1:A1", "A3:B5"])
        self.assertEqual(list(regions["read as"]), ["notes", "data table"])
        piece = at.selectbox(key=f"{data_explorer.KEY}.piece@{self.bundle / 'trial.xlsx'}@trial")
        [table] = read_workbook(self.bundle / "trial.xlsx").tables
        piece.set_value(str(table)).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(any(list(d.value.columns) == ["id", "mass"] for d in at.dataframe))

    def _opened_at(self, file: Path, page: int | None = None) -> AppTest:
        """The page as a source's **Open in Data explorer** leaves it."""
        def run(bundle, file, page):
            import streamlit as st
            from demo.pages import data_explorer

            if not st.session_state.get("_opened"):
                st.session_state["_opened"] = True
                data_explorer.open_at(bundle, file, page=page)
            data_explorer.main()

        with mock.patch.dict(navigation.PAGES, clear=True):
            at = AppTest.from_function(run, args=(self.bundle, file, page),
                                       default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_a_source_opens_its_file_a_pdf_on_its_page(self):
        at = self._opened_at(self.bundle / "paper.pdf", page=2)
        self.assertEqual(at.radio(key=f"{data_explorer.KEY}.file@{self.bundle}").value,
                         "paper.pdf")
        self.assertEqual(
            at.number_input(key=f"{data_explorer.KEY}.page@{self.bundle / 'paper.pdf'}").value, 2)

    def test_a_source_in_a_workbook_opens_the_workbook_on_its_sheet_and_piece(self):
        """A piece of a workbook is not a file of the folder."""
        [table] = read_workbook(self.bundle / "trial.xlsx").tables
        at = self._opened_at(Path(table))
        workbook = self.bundle / "trial.xlsx"
        self.assertEqual(at.radio(key=f"{data_explorer.KEY}.file@{self.bundle}").value,
                         "trial.xlsx")
        self.assertEqual(at.selectbox(key=f"{data_explorer.KEY}.sheet@{workbook}").value, "trial")
        self.assertEqual(
            at.selectbox(key=f"{data_explorer.KEY}.piece@{workbook}@trial").value, str(table))


def _offered(run) -> tuple[AppTest, set[str]]:
    """Call ``run``, and return its app with the file names its downloads were given.

    The name is not on the rendered button, only on the file behind it, so it is read
    where Streamlit stores that file.
    """
    add, deferred = MediaFileManager.add, MediaFileManager.add_deferred
    with mock.patch.object(MediaFileManager, "add", autospec=True, side_effect=add) as now, \
            mock.patch.object(MediaFileManager, "add_deferred", autospec=True,
                              side_effect=deferred) as on_click:
        at = run()
    calls = [*now.call_args_list, *on_click.call_args_list]
    return at, {c.kwargs["file_name"] for c in calls if c.kwargs.get("file_name")}


def _until_finished(at: AppTest, timeout: float = 60.0) -> AppTest:
    """Draw the page again until no run is in flight.

    In a browser a run in flight is drawn again on a timer (a fragment's ``run_every``,
    :mod:`demo.components.runner`), which a test does not have: this is that timer.
    """
    deadline = time.monotonic() + timeout
    while any(isinstance(value, runner.Job) for value in at.session_state.filtered_state.values()):
        if time.monotonic() > deadline:
            raise AssertionError("the run did not finish")
        time.sleep(runner.POLL_SECONDS)
        at.run()
    return at


def _result_tabs(at: AppTest) -> dict:
    """A run's results, a tab each, by label: the last tabs on the page — the Pipeline
    page's settings panel has tabs of its own above them."""
    return {tab.label: tab for tab in at.tabs[-len(TABS):]}


def _download(at: AppTest):
    """The Pipeline page's one download button, as Streamlit holds it."""
    [button] = at.get("download_button")
    return button.proto


def _extract_button(at: AppTest):
    return next(b for b in at.button if b.label == "Extract metadata")


def _stage_cards(at: AppTest) -> list[str]:
    """The stages a run's summary draws a card for, in order: a card's heading is the
    stage's swatch and name."""
    names = ("Catalog resolver", "Field router", "Extraction")
    return [name for m in at.markdown for name in names
            if "font-weight:600" in m.value and m.value.endswith(f"{name}</div>")]


def _element_types(node):
    """Every element on a page, by type, in the order it is drawn."""
    for child in getattr(node, "children", {}).values():
        yield child.type
        yield from _element_types(child)


def _uploaded(read: dict, *, picked: str | None = None) -> AppTest:
    """The Result viewer with ``read`` sent from the reader's computer, as it is kept
    in the session, and the folder ``picked`` among them."""
    kept = {result_viewer.PICKED: result_viewer.SENT + picked} if picked else {}
    return _session(result_viewer.main, {result_viewer.UPLOADED: read, "kept_values": kept})


def _dialogs(node) -> list:
    """Every dialog open on a page."""
    found = []
    for child in getattr(node, "children", {}).values():
        if child.type == "dialog":
            found.append(child)
        found += _dialogs(child)
    return found


def _metric(at: AppTest, label: str) -> str | None:
    """One of a page's headline tallies, by its label."""
    return next((m.value for m in at.metric if m.label == label), None)


def _run(resolved, plan, record=None, lookups=None):
    from metasource.pipelines.field_driven import FieldDrivenRun

    return FieldDrivenRun(resolved, plan, STANDARD, record, lookups=lookups)


def _lookups():
    """What the registries said about the sample's record, made up: its taxa added from
    an entry, and its DOI not looked up for want of a value."""
    from metasource.external_lookup import ExternalLookups, LookedUpField
    from metasource.extract import FieldValue
    from metasource.registries import LinkedEntry

    link = "https://www.catalogueoflife.org/data/taxon/6JWXK"
    found = FieldValue(
        "taxa_recorded", value="Gammarus duebeni", status="filled",
        citation="Catalogue of Life COL26.10: Gammarus duebeni (6JWXK)", match="high",
        support="looked_up", assurance="high", evidence=["ev_lookup"],
        considered=[{"value": "Gammarus duebeni", "role": "chosen", "support": "looked_up",
                     "citation": "Catalogue of Life COL26.10: Gammarus duebeni (6JWXK)",
                     "evidence": ["ev_lookup"], "match": "high", "assurance": "high"}],
    )
    return ExternalLookups(STANDARD, {
        "taxa_recorded": LookedUpField(
            "taxa_recorded", "added", source="species", take="name",
            registries="Catalogue of Life", found=found, identifier=[LinkedEntry(
                "Catalogue of Life", "6JWXK", "col:6JWXK", link, "Gammarus duebeni",
                authorship="Lilljeborg, 1852", status="accepted", release="COL26.10",
                release_doi="10.48580/dgzh4",
                frozen="https://www.checklistbank.org/dataset/316595/taxon/6JWXK",
                looked_up="2026-10-28")],
            entries=[{"query": "Gammarus duebeni", "registry": "Catalogue of Life COL26.10",
                      "id": "6JWXK", "identifier": link, "name": "Gammarus duebeni",
                      "status": "accepted", "accepted": ""}]),
        "doi": LookedUpField("doi", "not_made", note="the lookup was not made: no value",
                             source="doi", registries="Catalogue of Life"),
    }, evidence=[{
        "id": "ev_lookup", "context_key": "x", "tool": "look_up",
        "resource": "catalogue_of_life", "args": {"query": "Gammarus duebeni"},
        "result": {"edition": {"label": "COL26.10"}, "query": "Gammarus duebeni",
                   "records": [{"id": "6JWXK", "name": "Gammarus duebeni",
                                "status": "accepted", "parts": {}}]},
        "citation": "", "used_by": [],
    }])


def _record(resolved, plan):
    from metasource.pipelines import extract

    return extract(plan, resolved, STANDARD)


def _outputs(resolved, plan, record):
    """Each module page's last run, as a run handed over from the Pipeline page leaves them."""
    run = _run(resolved, plan, record)
    blank = {"html": "", "text": "", "error": None, "llm_calls": 0}
    return {
        catalog_resolver.OUTPUT_KEY: {
            **blank, "result": resolved, "command": "metasource resolve"
        },
        field_router.OUTPUT_KEY: {**blank, "result": run, "command": "metasource route"},
        extraction.OUTPUT_KEY: {**blank, "result": run, "command": "metasource extract"},
    }


if __name__ == "__main__":
    unittest.main()

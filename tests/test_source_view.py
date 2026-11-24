"""Tests for showing a source where it is (demo/components/source_view.py).

Every source a result names is a button; what is worth testing is what it shows: the
quote marked in its document's text, a column marked in its table, a codebook row
marked in its codebook, a calculation with the columns it was given — and, for a source
that cannot be found, why, not another place. And that the whole file is a button away.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from minimal_pdf import Line as PdfLine, write_pdf
from local_demo import setUpModule  # noqa: F401 — the workspace is data/
from streamlit.testing.v1 import AppTest

from demo import navigation
from demo.components.sources import (
    NO_FILES, SourceFiles, calculation, column_of, lookup_in, quote_at, row_of,
)
from demo.components.source_view import Line
from metasource.context.pdf_text import read_pdf_text

README = "Fish were reared at 20 degrees.\nMass was weighed to the nearest gram.\n"


def _page(render, *args) -> AppTest:
    """``render(*args)`` as a page. ``AppTest`` runs the function's source on its own,
    so what it needs is passed in, not closed over."""
    def run(render, args):
        render(*args)

    return AppTest.from_function(run, args=(render, args), default_timeout=60).run()


def _button(source, files, key):
    from demo.components.source_view import source_button

    source_button(source, files=files, key=key)


def _in_source(source, files, key):
    from demo.components.source_view import render_in_source

    render_in_source(source, files=files, key=key)


def _lines(lines, files, key):
    from demo.components.source_view import render_lines

    render_lines(lines, files=files, key=key)


def _width_sent(url: str) -> int:
    """The width in pixels of the image a data URL holds."""
    import base64
    import io

    from PIL import Image

    prefix = "data:image/png;base64,"
    assert url.startswith(prefix), url[:40]
    return Image.open(io.BytesIO(base64.b64decode(url[len(prefix):]))).width


def _find(node, kind: str) -> list:
    """Every element of ``kind`` under ``node``."""
    found = []
    for child in getattr(node, "children", {}).values():
        if child.type == kind:
            found.append(child)
        found += _find(child, kind)
    return found


class ShowInSourceTestBase(unittest.TestCase):
    def setUp(self):
        # Resolved, as the folder picker writes a folder: the temporary folder can have
        # two names (/var and /private/var on macOS).
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.dir / "readme.md").write_text(README)
        (self.dir / "growth.csv").write_text("temp,mass,date\n20,1.5,2021-06-03\n25,1.7,2021-06-09\n")
        (self.dir / "codebook.csv").write_text(
            "column,description\ntemp,Rearing temperature\nmass,Body mass\n")
        write_pdf(self.dir / "paper.pdf", [
            [PdfLine(72, 100, "Methods", 12, True)],
            [PdfLine(72, 100, "Mass was weighed to the nearest gram.")],
        ])
        self.files = SourceFiles(self.dir, {
            "readme": self.dir / "readme.md", "growth": self.dir / "growth.csv",
            "codebook": self.dir / "codebook.csv", "paper": self.dir / "paper.pdf",
        }, {})

    def _shown(self, source, files=None) -> AppTest:
        at = _page(_in_source, source, files or self.files, "shown")
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at


class ReadableLocationTest(ShowInSourceTestBase):
    """A quote is named by its document's section, and its page or its line: where a
    person finds it. Its characters stay in the files a run writes."""

    def test_a_quote_in_a_pdf_is_named_by_its_section_and_page(self):
        from demo.components.sources import readable_location

        text = read_pdf_text(str(self.dir / "paper.pdf")).text
        start = text.index("Mass")
        self.assertEqual(readable_location(quote_at("paper", start, start + 16), self.files),
                         "paper › Methods · page 2")

    def test_a_quote_in_markdown_is_named_by_its_sections_and_line(self):
        from demo.components.sources import readable_location

        (self.dir / "notes.md").write_text(
            "# Study\n\nIntro.\n\n## Methods\n\nFish were kept at 12 °C.\n")
        files = SourceFiles(self.dir, {"notes": self.dir / "notes.md"}, {})
        text = (self.dir / "notes.md").read_text()
        start = text.index("Fish")
        self.assertEqual(readable_location(quote_at("notes", start, start + 10), files),
                         "notes › Study › Methods · line 7")
        self.assertEqual(readable_location(quote_at("notes", 0, 3), files), "notes › Study · line 1")

    def test_a_quote_whose_document_is_not_here_keeps_its_characters(self):
        from demo.components.sources import readable_location

        self.assertEqual(readable_location(quote_at("readme", 0, 4), NO_FILES), "readme#0-4")
        self.assertEqual(readable_location(quote_at("gone", 0, 4), self.files), "gone#0-4")
        self.assertEqual(readable_location(quote_at("readme", 0, 9_999), self.files),
                         "readme#0-9999")
        self.assertEqual(readable_location(column_of("growth", "temp"), self.files),
                         "growth#temp")


class ButtonTest(ShowInSourceTestBase):
    def test_a_source_is_a_button_that_opens_it_in_a_dialog(self):
        start = README.index("Mass")
        at = _page(_button, quote_at("readme", start, start + 16), self.files, "s")
        [button] = at.button
        self.assertEqual(button.label, "readme · line 2")
        self.assertFalse(_find(at._tree, "dialog"))
        button.click().run()
        [dialog] = _find(at._tree, "dialog")
        self.assertEqual(dialog.proto.dialog.title, "Show in source")
        [text] = _find(dialog, "html")
        self.assertIn(">Mass was weighed</mark>", text.proto.body)

    def test_each_source_of_a_line_is_a_button_after_its_text(self):
        line = Line("= **28**", (quote_at("readme", 0, 4), column_of("growth", "temp")),
                    after=":gray[(not counted)]")
        at = _page(_lines, [line, Line("⚠ in K, not °C")], self.files, "l")
        self.assertEqual([b.label for b in at.button], ["readme · line 1", "growth\\#temp"])
        self.assertEqual([m.value for m in at.markdown],
                         ["= **28**", ":gray[(not counted)]", "⚠ in K, not °C"])


class PlacesTest(ShowInSourceTestBase):
    def test_a_quote_is_marked_in_its_document_s_text(self):
        start = README.index("Mass")
        at = self._shown(quote_at("readme", start, start + 16))
        [text] = _find(at._tree, "html")
        self.assertRegex(text.proto.body,
                         r"20 degrees\.\n<mark [^>]*>Mass was weighed</mark> to the nearest")
        self.assertIn(f"Characters {start:,}–{start + 16:,} of {len(README):,}",
                      at.caption[0].value)

    def test_a_quote_s_text_is_kept_as_written(self):
        (self.dir / "readme.md").write_text("Masses <b>&</b> more.")
        at = self._shown(quote_at("readme", 0, 6))
        [text] = _find(at._tree, "html")
        self.assertIn("&lt;b&gt;&amp;&lt;/b&gt;", text.proto.body)

    def test_a_quote_in_a_pdf_is_shown_on_its_page(self):
        from demo.components.sources import find

        whole = find(quote_at("paper", 0, 1), self.files).text
        start = whole.index("Mass")
        at = self._shown(quote_at("paper", start, start + 16))
        self.assertIn("Page 2 of 2", at.caption[0].value)
        [image] = _find(at._tree, "imgs")
        self.assertEqual(image.proto.imgs[0].caption, "Page 2")

    def _pdf_quote(self) -> tuple:
        from demo.components.sources import find

        start = find(quote_at("paper", 0, 1), self.files).text.index("Mass")
        source = quote_at("paper", start, start + 16)
        return self._shown(source), source

    def test_any_page_of_a_pdf_is_a_step_away_and_the_quote_s_page_one_click(self):
        at, source = self._pdf_quote()
        page = at.number_input(key=f"shown.page@{source}")
        back = at.button(key=f"shown.back@{source}")
        self.assertEqual((page.value, back.disabled), (2, True))
        page.set_value(1).run()
        self.assertIn("Page 1 of 2 · the quote is on page 2.", at.caption[0].value)
        self.assertNotIn("marked on the page", at.caption[0].value)
        self.assertEqual(_find(at._tree, "imgs")[0].proto.imgs[0].caption, "Page 1")
        at.button(key=f"shown.back@{source}").click().run()
        self.assertEqual(at.number_input(key=f"shown.page@{source}").value, 2)

    def test_the_arrow_keys_turn_the_page(self):
        """Previous and Next, on the left and right arrow keys, stop at the ends."""
        at, source = self._pdf_quote()
        page = f"shown.page@{source}"
        previous, after = at.button(key=f"{page}.previous"), at.button(key=f"{page}.next")
        self.assertEqual((previous.proto.shortcut, after.proto.shortcut), ("left", "right"))
        self.assertTrue(after.disabled)                       # page 2 is the last
        previous.click().run()
        self.assertEqual(at.number_input(key=page).value, 1)
        self.assertTrue(at.button(key=f"{page}.previous").disabled)
        at.button(key=f"{page}.next").click().run()
        self.assertEqual(at.number_input(key=page).value, 2)

    def test_the_page_chooser_starts_on_the_quote_s_page_from_session_state(self):
        """Not from a value of its own: the buttons turning the page set Session State,
        and Streamlit warns of a widget given both. Its default is then its minimum."""
        at, source = self._pdf_quote()
        page = at.number_input(key=f"shown.page@{source}")
        self.assertEqual((page.value, page.proto.default), (2, 1))
        at.button(key=f"shown.page@{source}.previous").click().run()
        at.button(key=f"shown.back@{source}").click().run()
        self.assertEqual(at.number_input(key=f"shown.page@{source}").value, 2)

    def test_full_screen_shows_the_page_alone_across_the_window(self):
        at, source = self._pdf_quote()
        self.assertFalse(any("width: 96vw" in h.proto.body for h in _find(at._tree, "html")))
        at.toggle(key=f"shown.full@{source}").set_value(True).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        pieces = [h.proto.body for h in _find(at._tree, "html")]
        self.assertTrue(any("width: 96vw" in body for body in pieces))
        self.assertFalse(any("source-text" in body for body in pieces))     # no text
        self.assertEqual(_find(at._tree, "imgs")[0].proto.imgs[0].caption, "Page 2")

    def test_the_text_beside_the_page_is_the_page_s(self):
        """Read from the page shown, the quote marked when it is on it."""
        at, source = self._pdf_quote()
        [text] = [h.proto.body for h in _find(at._tree, "html") if "source-text" in h.proto.body]
        self.assertIn(">Mass was weighed</mark>", text)
        self.assertNotIn("Methods", text)                    # page 1's
        at.number_input(key=f"shown.page@{source}").set_value(1).run()
        [text] = [h.proto.body for h in _find(at._tree, "html") if "source-text" in h.proto.body]
        self.assertIn("Methods", text)
        self.assertNotIn("<mark", text)

    def test_a_page_drawn_for_full_screen_is_sharper(self):
        import io

        from PIL import Image

        from demo.components import file_view

        normal = Image.open(io.BytesIO(file_view.page_image(self.dir / "paper.pdf", 1)))
        sharp = Image.open(io.BytesIO(file_view.page_image(
            self.dir / "paper.pdf", 1, resolution=file_view.FULL_SCREEN_RESOLUTION)))
        self.assertEqual(sharp.width, normal.width * file_view.FULL_SCREEN_RESOLUTION
                         // file_view.PAGE_RESOLUTION)

    def test_the_page_reaches_the_browser_as_drawn(self):
        """Not shrunk to the 1,460 pixels wide Streamlit cuts an image it serves to: beside
        its text, and in full screen."""
        at, source = self._pdf_quote()
        beside = _width_sent(_find(at._tree, "imgs")[0].proto.imgs[0].url)
        at.toggle(key=f"shown.full@{source}").set_value(True).run()
        alone = _width_sent(_find(at._tree, "imgs")[0].proto.imgs[0].url)
        self.assertGreater(beside, 1460)
        self.assertGreater(alone, beside)

    def test_a_quote_that_is_not_at_its_characters_says_so(self):
        at = self._shown(quote_at("readme", 0, 4, "Snails"))
        self.assertIn("not the quote", at.warning[0].value)

    def test_a_column_is_marked_in_its_table(self):
        at = self._shown(column_of("growth", "mass"))
        self.assertIn("Column `mass` of 3, marked: read as number", at.caption[0].value)
        [table] = at.dataframe
        self.assertEqual(list(table.value.columns), ["temp", "mass", "date"])

    def test_a_codebook_row_is_marked_numbered_from_one(self):
        at = self._shown(row_of("codebook", "mass"))
        self.assertIn("Row 2 of 2, marked.", at.caption[0].value)

    def test_a_calculation_shows_what_it_computes_and_was_given(self):
        at = self._shown(calculation("growth", "get_temporal_extent", {"time_column": "date"}))
        lines = " ".join(m.value for m in at.markdown)
        self.assertIn("**get\\_temporal\\_extent** · The period a timestamp column covers", lines)
        self.assertIn("as `start` and `end`", lines)
        self.assertIn("**given** `time_column` = `date`", lines)
        self.assertEqual(len(at.dataframe), 1)

    def test_a_lookup_shows_the_records_the_registry_gave_and_no_file(self):
        records = (
            (("record", "5VCQ"), ("name", "Morus"), ("family", "Moraceae")),
            (("record", "5VCR"), ("name", "Morus"), ("family", "Sulidae")),
        )
        at = self._shown(lookup_in("catalogue_of_life", "Morus", edition="COL26.10",
                                   records=records), NO_FILES)
        self.assertFalse(at.warning)
        self.assertEqual("Catalogue of Life COL26.10 · “Morus” · 2 records, none chosen",
                         at.caption[0].value)
        [table] = at.dataframe
        self.assertEqual(list(table.value["family"]), ["Moraceae", "Sulidae"])
        self.assertFalse(at.button)

    def test_a_source_that_cannot_be_found_says_why_and_shows_nothing_else(self):
        at = self._shown(column_of("swim", "temp"))
        self.assertEqual([w.value for w in at.warning], ["No file the run read is named `swim`."])
        self.assertFalse(at.dataframe)

    def test_a_quote_whose_file_is_not_here_shows_the_words_the_result_saved(self):
        files = SourceFiles(self.dir / "gone", self.files.files, {})
        at = self._shown(quote_at("readme", 0, 4, "Fish were kept"), files)
        self.assertIn("is not on this computer", at.warning[0].value)
        self.assertIn("**Saved with the result** · “Fish were kept”",
                      [m.value for m in at.markdown])

    def test_a_result_without_a_catalog_says_so(self):
        at = self._shown(quote_at("readme", 0, 4), NO_FILES)
        self.assertIn("The catalog is not in this result", at.warning[0].value)

    def test_a_file_changed_since_the_catalog_is_shown_and_said_to_have(self):
        files = SourceFiles(self.files.root, self.files.files,
                            {str(self.dir / "readme.md"): "1:not-its-fingerprint"})
        at = self._shown(quote_at("readme", 0, 4), files)
        self.assertIn("changed since the catalog was made", at.warning[0].value)
        self.assertTrue(_find(at._tree, "html"))


def _routing_field(routing, files):
    from demo.components.routing_tables import _render_field

    _render_field(routing.field_path, routing, judged=True, files=files, key="field")


def _working(routing, files):
    from demo.components.router_view import _render_working

    _render_working(routing.field_path, routing, files=files, key="working")


def _catalog_column(column, files):
    from demo.components.catalog_tables import _render_column

    _render_column(column, files=files, key="column")


class DetailTest(ShowInSourceTestBase):
    """A selected row's sources, each a button."""

    def test_a_field_s_sources_and_located_quotes_are_buttons(self):
        from metasource.context.base_context import EvidenceRef
        from metasource.router.route import FieldRouting, StatedValue

        def ref(resource, locator, kind):
            return EvidenceRef(resource=resource, locator=locator, kind=kind, snippet="",
                               score=0.0)

        routing = FieldRouting(
            field_path="temperature", query="the temperature", candidates=[ref("growth", "temp", "computed_column"),
                        ref("readme", (0, 31), "quoted_span")],
            judge_values=[StatedValue("20", ("reared at 20 degrees", "reworded"),
                                      ("readme#10-30", None))],
        )
        at = _page(_routing_field, routing, self.files)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual([b.label for b in at.button],
                         ["growth\\#temp", "readme · line 1", "readme · line 1"])
        self.assertTrue(any("Not located" in c.value for c in at.caption))

    def test_the_module_page_s_working_shows_each_candidate_and_quote(self):
        from metasource.context.base_context import EvidenceRef
        from metasource.router.route import FieldRouting, StatedValue

        routing = FieldRouting(
            field_path="period", query="the period", candidates=[EvidenceRef("growth", "get_temporal_extent", "tool", "", 0.0),
                        EvidenceRef("readme", (0, 31), "quoted_span", "", 0.0)],
            tool_arguments=[{"resource": "growth", "time_column": "date"}],
            judge_values=[StatedValue("June", ("in June",), ("readme#3-10",))],
        )
        at = _page(_working, routing, self.files)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual([b.label for b in at.button], [
            "readme · line 1",
            "growth\\#get\\_temporal\\_extent(time\\_column=date)", "readme · line 1",
        ])

    def test_each_claim_on_a_column_is_a_button(self):
        from metasource.router.catalog import ResolvedColumn

        column = ResolvedColumn(
            resource="growth", name="mass", dtype="float64", description="Body mass",
            link_method="structured_dictionary", link_evidence="codebook row 'mass'",
            alternatives=[{"description": "Body mass", "method": "prose_read",
                           "evidence": "readme#38-54", "quote": "Mass was weighed",
                           "agrees": True}],
        )
        at = _page(_catalog_column, column, self.files)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual([b.label for b in at.button],
                         ["codebook\\#row 'mass'", "readme · line 2"])


def _clicked_in_table(render, result, files, table, cell):
    """``render(result)`` with ``cell`` — ``(row, column)`` — of the table under the key
    ``table`` clicked, as the browser reports a click."""
    import streamlit as st

    if not st.session_state.get("_clicked"):
        st.session_state["_clicked"] = True
        st.session_state[table] = {"selection": {"rows": [], "columns": [], "cells": [cell]}}
    render(result, files)


def _routing_tab(plan, files):
    from demo.components.routing_tables import render_routing_tables

    render_routing_tables(plan, key="routing", files=files)


def _catalog_tab(resolved, files):
    from demo.components.catalog_tables import render_catalog_tables

    render_catalog_tables(resolved, key="catalog")


class CellClickTest(ShowInSourceTestBase):
    """A click on a source in the Routing or the Catalog table shows it where it is."""

    def _plan(self):
        from metasource.context.base_context import EvidenceRef
        from metasource.router.route import FieldPlan, FieldRouting, StatedValue

        start = README.index("Mass")
        routing = FieldRouting(
            field_path="mass", query="the mass", match="high",
            candidates=[EvidenceRef("growth", "mass", "computed_column", "", 0.0, "high"),
                        EvidenceRef("readme", (start, start + 16), "quoted_span", "", 0.0,
                                    "medium")],
            judge_values=[StatedValue("weighed", ("Mass was weighed",),
                                      (f"readme#{start}-{start + 16}",), "medium")],
        )
        return FieldPlan("S", {"mass": routing}, judged=True)

    def _clicked(self, cell, render=_routing_tab, result=None, table="routing.fields"):
        at = AppTest.from_function(
            _clicked_in_table, args=(render, result or self._plan(), self.files, table, cell),
            default_timeout=60,
        ).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_a_click_on_a_mapped_source_shows_it(self):
        at = self._clicked((1, "Mapped source"))
        [dialog] = _find(at._tree, "dialog")
        [text] = _find(dialog, "html")
        self.assertIn(">Mass was weighed</mark>", text.proto.body)

    def test_a_click_elsewhere_shows_nothing(self):
        self.assertFalse(_find(self._clicked((1, "Quote"))._tree, "dialog"))

    def test_only_a_cell_a_click_opens_is_marked(self):
        from demo.components.marks import CLICK_MARK
        from demo.components.source_view import marked_sources

        rows = [{"Source": "readme#3-20", "Quote": "q"}, {"Source": "", "Quote": ""}]
        marked = marked_sources(rows, [quote_at("readme", 3, 20, "q"), None],
                                  column="Source")
        self.assertEqual([row["Source"] for row in marked], [f"{CLICK_MARK} readme#3-20", ""])
        self.assertEqual([row["Quote"] for row in marked], ["q", ""])
        table = self._clicked((1, "Quote")).dataframe[0].value
        self.assertTrue(all(cell.startswith(CLICK_MARK)
                            for cell in table["Mapped source"]), list(table["Mapped source"]))

    def test_a_quote_that_is_not_exact_is_marked_and_shown_beside_the_text(self):
        from demo.components.marks import NOT_EXACT_MARK
        from metasource.router.route import FieldPlan, StatedValue

        plan = self._plan()
        routing = plan.routings["mass"]
        [stated] = routing.judge_values
        routing.judge_values = [StatedValue(
            stated.value, ("Mass  was Weighed",), stated.citations, stated.confidence,
            exact=(False,))]
        at = self._clicked((1, "Mapped source"), result=FieldPlan("S", {"mass": routing},
                                                                  judged=True))
        cells = list(at.dataframe[0].value["Mapped source"])
        self.assertTrue(cells[1].endswith(f"· {NOT_EXACT_MARK}"), cells)
        self.assertFalse(cells[0].endswith(NOT_EXACT_MARK), cells)
        [dialog] = _find(at._tree, "dialog")
        self.assertTrue(any("Mass  was Weighed" in m.value for m in dialog.markdown))
        self.assertTrue(any(i.value.startswith("Not exact") for i in dialog.info))
        # Not taken for a file changed since the run: the quote is there, loosely.
        self.assertFalse(dialog.warning)

    def test_a_click_opens_its_source_once_not_on_every_rerun(self):
        at = self._clicked((0, "Mapped source"))
        self.assertTrue(_find(at._tree, "dialog"))
        at.run()
        self.assertFalse(_find(at._tree, "dialog"))

    def test_a_click_on_a_catalog_source_shows_it(self):
        from metasource.router.bundle import ResolvedBundle
        from metasource.router.catalog import Catalog, ResolvedColumn

        column = ResolvedColumn(
            resource="growth", name="mass", dtype="float64", description="Body mass",
            link_method="structured_dictionary", link_confidence="high",
            link_evidence="codebook row 'mass'",
        )
        resolved = ResolvedBundle(
            root=self.dir, tables=[self.dir / "growth.csv"],
            codebooks=[self.dir / "codebook.csv"], documents=[self.dir / "readme.md"],
            reader="off", catalog=Catalog(resource="growth", columns=[column]),
        )
        at = self._clicked((0, "Source"), _catalog_tab, resolved, "catalog.columns")
        [dialog] = _find(at._tree, "dialog")
        self.assertTrue(any("Row 2 of 2, marked" in c.value for c in dialog.caption))


class OpenTest(ShowInSourceTestBase):
    """The whole file, or the calculation's code, a button away."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(navigation.PAGES, clear=True))

    def _kept(self, at: AppTest) -> dict:
        return at.session_state["kept_values"]

    def test_a_file_opens_in_the_data_explorer_on_its_page(self):
        from demo.components.sources import find

        start = find(quote_at("paper", 0, 1), self.files).text.index("Mass")
        at = self._shown(quote_at("paper", start, start + 4))
        next(b for b in at.button if b.label == "Open in Data explorer").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(self._kept(at)[f"data_explorer.file@{self.dir}"], "paper.pdf")
        self.assertEqual(at.session_state[f"data_explorer.page@{self.dir / 'paper.pdf'}"], 2)

    def test_a_calculation_opens_in_the_tool_explorer(self):
        at = self._shown(calculation("growth", "get_temporal_extent", {"time_column": "date"}))
        next(b for b in at.button if b.label == "Open in Tool explorer").click().run()
        self.assertEqual(self._kept(at)["tool_explorer.tool"], "get_temporal_extent")


if __name__ == "__main__":
    unittest.main()

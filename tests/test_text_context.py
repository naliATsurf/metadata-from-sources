"""Tests for the TextContext implementation and its integration.

Covers the free-text context added in the multi-modality refactor: source
normalization, document access (read_text / chunking / search), typed
TextResourceInfo metadata, factory/classifier dispatch, and the tabular tool
gating that text contexts must trigger.
"""
import os
import tempfile
import unittest
import uuid

from metasource.context import (
    ContextType,
    TabularContext,
    TextContext,
    TextResourceInfo,
    create_context,
)
from metasource.context.text_context import (
    TextChunk,
    markdown_chunker,
)
from metasource.tools import universal
from metasource.tools.base import clear_registry, register_context
from metasource.tools.tabular import profiling, spatial, temporal


REPORT = (
    "Butterfly Monitoring Report\n"
    "\n"
    "Survey conducted in the Scottish Highlands in June 2019.\n"
    "\n"
    "We recorded 42 species across 12 transects.\n"
)
METHODS = "# Methods\n\nPollard walk methodology was used.\n"


class TextContextTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.report_path = os.path.join(self.dir, "report.txt")
        self.methods_path = os.path.join(self.dir, "methods.md")
        with open(self.report_path, "w") as f:
            f.write(REPORT)
        with open(self.methods_path, "w") as f:
            f.write(METHODS)

    def tearDown(self):
        self._tmp.cleanup()


class TestConstructionAndAccess(TextContextTestBase):
    def test_source_normalization(self):
        # str -> single resource named by stem
        single = TextContext(self.report_path)
        self.assertEqual(single.resources, ["report"])
        # list -> one resource per file
        listed = TextContext([self.report_path, self.methods_path])
        self.assertEqual(sorted(listed.resources), ["methods", "report"])
        # dict -> explicit resource names
        mapped = TextContext({"r": self.report_path, "m": self.methods_path})
        self.assertEqual(sorted(mapped.resources), ["m", "r"])

    def test_context_type(self):
        self.assertEqual(TextContext(self.report_path).context_type, ContextType.TEXT)

    def test_not_a_tabular_context(self):
        ctx = TextContext(self.report_path)
        self.assertNotIsInstance(ctx, TabularContext)
        self.assertFalse(hasattr(ctx, "read_resource"))

    def test_read_text_full_and_limited(self):
        ctx = TextContext(self.report_path)
        self.assertEqual(ctx.read_text("report"), REPORT)
        self.assertEqual(ctx.read_text("report", limit=10), REPORT[:10])

    def test_unknown_resource_raises(self):
        ctx = TextContext(self.report_path)
        with self.assertRaises(ValueError):
            ctx.read_text("nope")

    def test_a_file_saved_on_windows_is_read(self):
        """Not UTF-8: ``°`` is one byte, and lines end in ``\\r\\n``."""
        path = os.path.join(self.dir, "readme.txt")
        with open(path, "wb") as f:
            f.write("Temperature (°C)\r\nMass (g)\r\n".encode("cp1252"))
        ctx = TextContext(path)
        self.assertEqual(ctx.read_text("readme"), "Temperature (°C)\nMass (g)\n")
        self.assertEqual(ctx.get_resource_info("readme").encoding, "cp1252")
        self.assertEqual(TextContext(self.report_path).get_resource_info("report").encoding, "utf-8")


class TestChunking(TextContextTestBase):
    def test_paragraph_chunks(self):
        ctx = TextContext(self.report_path)
        chunks = ctx.get_chunks("report")
        self.assertEqual(len(chunks), 3)
        self.assertIsInstance(chunks[0], TextChunk)
        self.assertEqual(chunks[0].text, "Butterfly Monitoring Report")
        self.assertTrue(chunks[1].text.startswith("Survey conducted"))
        # indices are sequential, offsets strictly increasing, text stripped
        self.assertEqual([c.index for c in chunks], [0, 1, 2])
        self.assertTrue(chunks[0].start_offset < chunks[1].start_offset < chunks[2].start_offset)
        self.assertTrue(all(c.text == c.text.strip() for c in chunks))
        self.assertEqual(chunks[0].char_count, len("Butterfly Monitoring Report"))

    def test_iter_chunks_matches_get_chunks(self):
        ctx = TextContext(self.report_path)
        self.assertEqual(
            [c.text for c in ctx.iter_chunks("report")],
            [c.text for c in ctx.get_chunks("report")],
        )

    def test_custom_chunker_overrides_default(self):
        # A per-line chunker: offset at every newline boundary.
        def line_chunker(text):
            offsets = [0]
            for i, ch in enumerate(text):
                if ch == "\n" and i + 1 < len(text):
                    offsets.append(i + 1)
            return offsets

        ctx = TextContext(self.report_path, chunker=line_chunker)
        # 3 non-blank lines survive stripping of blank ones
        texts = [c.text for c in ctx.get_chunks("report")]
        self.assertEqual(len(texts), 3)
        self.assertIn("Butterfly Monitoring Report", texts)

    def test_chunk_offset_locates_its_own_text_exactly(self):
        """Span/offset contract: text[start : start+len] == chunk.text (bug (a))."""
        ctx = TextContext(self.report_path)
        full = ctx.read_text("report")
        for c in ctx.get_chunks("report"):
            span = full[c.start_offset : c.start_offset + len(c.text)]
            self.assertEqual(span, c.text)

    def test_markdown_chunker_keeps_heading_with_body(self):
        text = "# Title\n\nintro\n\n## Section A\n\nbody a\n\n## Section B\n\nbody b\n"
        offsets = markdown_chunker(text)
        chunks = [text[s:e].strip() for s, e in zip(offsets, offsets[1:] + [len(text)])]
        # One chunk per heading; each contains its heading and body together.
        self.assertTrue(any(c.startswith("## Section A") and "body a" in c for c in chunks))
        self.assertTrue(any(c.startswith("## Section B") and "body b" in c for c in chunks))

    def test_markdown_is_auto_selected_by_content(self):
        path = os.path.join(self.dir, "doc.md")
        with open(path, "w") as f:
            f.write("# H1\n\nalpha\n\n## H2\n\nbeta\n")
        chunks = TextContext(path).get_chunks("doc")
        # Heading-aware: two sections, each starting with its heading.
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[1].text.startswith("## H2"))


class TestResourceInfo(TextContextTestBase):
    def test_typed_text_resource_info(self):
        ctx = TextContext(self.report_path)
        info = ctx.get_resource_info("report")
        self.assertIsInstance(info, TextResourceInfo)
        self.assertEqual(info.item_count, 3)  # chunk count
        self.assertEqual(info.char_count, len(REPORT))
        self.assertEqual(info.word_count, len(REPORT.split()))
        self.assertEqual(info.encoding, "utf-8")
        self.assertIn("Butterfly", info.description)


class TestFactoryAndClassifier(TextContextTestBase):
    def test_factory_dispatches_text(self):
        self.assertIsInstance(create_context(self.report_path), TextContext)
        self.assertIsInstance(create_context(self.methods_path), TextContext)
        self.assertIsInstance(
            create_context([self.report_path, self.methods_path]), TextContext
        )

    def test_factory_directory_of_text(self):
        ctx = create_context(self.dir)
        self.assertIsInstance(ctx, TextContext)
        self.assertEqual(sorted(ctx.resources), ["methods", "report"])


class TestToolGating(TextContextTestBase):
    def setUp(self):
        super().setUp()
        self.ctx = TextContext(self.report_path)
        self.key = register_context(f"ctx_test_text_{uuid.uuid4().hex[:8]}", self.ctx)

    def tearDown(self):
        clear_registry()
        super().tearDown()

    def test_generic_tools_work_on_text(self):
        self.assertEqual(universal.get_item_count(self.key), 3)

    def test_tabular_tools_refuse_text(self):
        for tool, args in [
            (profiling.get_field_names, {}),
            (profiling.get_unique_values, {"resource": "report", "field": "x"}),
            (temporal.get_temporal_extent, {"resource": "report", "time_column": "x"}),
            (spatial.get_spatial_extent,
             {"resource": "report", "lat_column": "y", "lon_column": "x"}),
        ]:
            with self.assertRaises(TypeError) as cm:
                tool(self.key, **args)
            self.assertIn("TabularContext", str(cm.exception))


class TestRealDocument(unittest.TestCase):
    """Exercises a realistic document: the sample deposit's README, which is in git."""

    def test_real_readme(self):
        path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__), "..", "data", "quickstart", "dataset", "README.md"
            )
        )
        ctx = create_context(path, name="readme")
        self.assertIsInstance(ctx, TextContext)
        info = ctx.get_resource_info(ctx.resources[0])
        self.assertIsInstance(info, TextResourceInfo)
        self.assertGreater(info.word_count, 100)
        self.assertGreater(info.item_count, 0)
        hits = ctx.search("thermal tolerance")
        self.assertTrue(hits)


if __name__ == "__main__":
    unittest.main()

"""Tests for the Searchable capability: every context ranks its own contents."""

import os
import tempfile
import unittest

import pandas as pd

from metasource.context import Searchable, create_context
from metasource.tools.base import (
    clear_registry,
)


class TabularSearchTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        clear_registry()

    def _ctx(self, frame, name):
        path = os.path.join(self.dir, f"{name}.csv")
        frame.to_csv(path, index=False)
        return create_context(path, name=name)

    def test_descriptive_column_is_matched(self):
        ctx = self._ctx(
            pd.DataFrame({"id": [1, 2], "latitude": [10.0, 11.0], "longitude": [0.1, 0.2]}),
            "descriptive",
        )
        refs = ctx.search("latitude")
        self.assertTrue(refs)
        self.assertEqual(refs[0].locator, "latitude")
        self.assertEqual(refs[0].kind, "computed_column")

    def test_opaque_column_is_not_matched(self):
        """The semantic gap: an opaque name scores 0 against a semantic query."""
        ctx = self._ctx(
            pd.DataFrame({"la": [10.0, 11.0], "lo": [0.1, 0.2]}), "opaque"
        )
        self.assertEqual(ctx.search("latitude"), [])

    def test_results_are_ranked_and_capped(self):
        ctx = self._ctx(
            pd.DataFrame({"temperature": [1], "temperature_flag": [0], "site": ["x"]}),
            "ranked",
        )
        refs = ctx.search("temperature", k=1)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].locator, "temperature")

    def test_context_is_searchable(self):
        ctx = self._ctx(pd.DataFrame({"a": [1]}), "cap")
        self.assertIsInstance(ctx, Searchable)


class TextSearchTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        # Plain text so paragraph chunking gives distinct chunks to rank.
        self.path = os.path.join(self.dir, "doc.txt")
        with open(self.path, "w") as f:
            f.write(
                "The survey covered upland habitats.\n\n"
                "The dataset is released under a permissive licence for reuse.\n\n"
                "Contact the data office for enquiries.\n"
            )
        self.ctx = create_context(self.path, name="doc")

    def tearDown(self):
        clear_registry()

    def test_returns_ranked_quoted_spans(self):
        refs = self.ctx.search("licence reuse")
        self.assertTrue(refs)
        top = refs[0]
        self.assertEqual(top.kind, "quoted_span")
        self.assertIsInstance(top.locator, tuple)
        self.assertIn("licence", top.snippet)

    def test_absent_term_returns_nothing(self):
        self.assertEqual(self.ctx.search("photosynthesis"), [])

    def test_empty_query_returns_nothing(self):
        self.assertEqual(self.ctx.search(""), [])

    def test_stopword_only_overlap_does_not_match(self):
        """BM25 gate: a chunk sharing only a stop word ('for') must not surface."""
        # "licence" and "reuse" are content terms; only they should drive a match,
        # never the shared "for" / "the" — the noise the old scorer surfaced.
        refs = self.ctx.search("for the")
        self.assertEqual(refs, [])

    def test_discriminative_term_ranks_its_chunk_first(self):
        refs = self.ctx.search("upland habitats")
        self.assertTrue(refs)
        self.assertIn("upland", refs[0].snippet)


if __name__ == "__main__":
    unittest.main()

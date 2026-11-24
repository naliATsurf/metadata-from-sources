"""The whole path in one call (metasource/pipelines/field_driven.py), and what it reports."""

import unittest

from metasource.pipelines import DEFAULT_BUNDLE, run
from metasource.tools.base import clear_registry


class FieldDrivenRunTest(unittest.TestCase):
    def tearDown(self):
        clear_registry()

    def test_each_stage_it_ran_says_how_long_it_took(self):
        """Without judges the pass stops after routing, so two stages are timed."""
        done = run(DEFAULT_BUNDLE, extracting=False)
        self.assertEqual(set(done.seconds), {"resolve", "route"})
        self.assertTrue(all(seconds >= 0 for seconds in done.seconds.values()))
        self.assertIsNone(done.record)


if __name__ == "__main__":
    unittest.main()

"""Tests for the run-scoped evidence ledger captured at the tool boundary."""

import os
import tempfile
import unittest
import uuid

import pandas as pd

from metasource.context.context_factory import create_context
from metasource.provenance import (
    Caller,
    attributed_to,
    clear_evidence,
    get_evidence,
)
from metasource.tools.base import (
    clear_registry,
    get_context,
    register_context,
    unregister_context,
)
from metasource.tools import universal
from metasource.tools.tabular import profiling


class EvidenceLedgerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.csv = os.path.join(self.dir, "measurements.csv")
        pd.DataFrame({"id": [1, 2, 3], "value": [10, 20, 30]}).to_csv(
            self.csv, index=False
        )
        ctx = create_context(self.csv, name="measurements")
        self.key = register_context(f"k_{uuid.uuid4().hex[:8]}", ctx)
        clear_evidence()

    def tearDown(self):
        clear_registry()

    def _invoke(self, tool, **kwargs):
        return tool(self.key, **kwargs)

    def test_tool_call_is_captured(self):
        self._invoke(universal.get_item_count, resource="measurements")
        entries = get_evidence(self.key)

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].tool, "get_item_count")
        self.assertIsNotNone(entries[0].result)

    def test_resource_and_args_are_separated(self):
        """The resource is captured distinctly from a tool's other arguments.

        Defaults are captured too (``limit`` here): replay-based verification
        needs the full argument set the tool actually ran with.
        """
        self._invoke(profiling.get_unique_values, resource="measurements", field="value")
        entry = get_evidence(self.key)[-1]

        self.assertEqual(entry.tool, "get_unique_values")
        self.assertEqual(entry.resource, "measurements")
        self.assertEqual(entry.args.get("field"), "value")
        self.assertNotIn("resource", entry.args)
        self.assertNotIn("context_key", entry.args)

    def test_evidence_ids_are_unique_and_ordered(self):
        self._invoke(universal.get_item_count, resource="measurements")
        self._invoke(profiling.get_field_names, resource="measurements")
        ids = [e.id for e in get_evidence(self.key)]

        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, sorted(ids))

    def test_describe_renders_a_citation(self):
        self._invoke(profiling.get_field_names, resource="measurements")
        entry = get_evidence(self.key)[-1]
        self.assertEqual(entry.describe(), "get_field_names(measurements)")

    def test_evidence_is_scoped_per_context_key(self):
        """A second run's context does not see the first run's facts."""
        other_ctx = create_context(self.csv, name="other")
        other_key = register_context(f"k_{uuid.uuid4().hex[:8]}", other_ctx)

        self._invoke(universal.get_item_count, resource="measurements")  # under self.key

        self.assertEqual(len(get_evidence(self.key)), 1)
        self.assertEqual(get_evidence(other_key), [])

    def test_failed_tool_records_nothing(self):
        """A tool that raises produced no fact, so nothing is captured."""
        with self.assertRaises(Exception):
            self._invoke(profiling.get_unique_values, resource="nonexistent", field="value")
        self.assertEqual(get_evidence(self.key), [])

    def test_an_entry_is_saved_as_a_plain_dict(self):
        self._invoke(universal.get_item_count, resource="measurements")
        rows = [entry.to_dict() for entry in get_evidence(self.key)]

        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), {
            "id", "context_key", "tool", "resource", "args", "result", "citation",
            "used_by",
        })

    def test_clear_registry_also_clears_evidence(self):
        self._invoke(universal.get_item_count, resource="measurements")
        self.assertTrue(get_evidence(self.key))

        clear_registry()
        self.assertEqual(get_evidence(self.key), [])

    def test_unregister_removes_only_its_own_context_and_evidence(self):
        """Per-run teardown drops one run's context and evidence, not others'."""
        other_ctx = create_context(self.csv, name="other")
        other_key = register_context(f"k_{uuid.uuid4().hex[:8]}", other_ctx)

        self._invoke(profiling.get_field_names)                      # under self.key
        profiling.get_field_names(other_key)  # under other_key

        unregister_context(self.key)

        # self.key is gone — context unresolvable, evidence dropped
        self.assertEqual(get_evidence(self.key), [])
        with self.assertRaises(KeyError):
            get_context(self.key)
        # the other run is untouched
        self.assertTrue(get_evidence(other_key))
        self.assertIsNotNone(get_context(other_key))


class ToolResultCacheTest(unittest.TestCase):
    """Repeated identical tool calls within a run are served from cache."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.csv = os.path.join(self.dir, "obs.csv")
        pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]}).to_csv(self.csv, index=False)
        self.ctx = create_context(self.csv, name="obs")
        self.key = register_context(f"k_{uuid.uuid4().hex[:8]}", self.ctx)
        clear_evidence()

    def tearDown(self):
        clear_registry()

    def test_identical_call_is_served_from_cache(self):
        r1 = universal.get_item_count(self.key, resource="obs")
        r2 = universal.get_item_count(self.key, resource="obs")
        self.assertEqual(r1, r2)
        # Recorded once → the second call was a cache hit (no re-run, no duplicate).
        self.assertEqual(len(get_evidence(self.key)), 1)

    def test_different_args_are_cached_separately(self):
        profiling.get_unique_values(self.key, resource="obs", field="a", limit=2)
        profiling.get_unique_values(self.key, resource="obs", field="a", limit=3)
        self.assertEqual(len(get_evidence(self.key)), 2)

    def test_cache_is_cleared_with_the_context(self):
        profiling.get_field_names(self.key)
        self.assertEqual(len(get_evidence(self.key)), 1)

        unregister_context(self.key)
        register_context(self.key, self.ctx)  # same key, fresh run
        profiling.get_field_names(self.key)
        # A fresh record proves the cache was cleared (a stale hit would record 0).
        self.assertEqual(len(get_evidence(self.key)), 1)


class CallerAttributionTest(unittest.TestCase):
    """Every fact records the stage and field it was used for, even under dedup."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.csv = os.path.join(self.dir, "obs.csv")
        pd.DataFrame({"a": [1, 2, 3]}).to_csv(self.csv, index=False)
        self.ctx = create_context(self.csv, name="obs")
        self.key = register_context(f"k_{uuid.uuid4().hex[:8]}", self.ctx)
        clear_evidence()

    def tearDown(self):
        clear_registry()

    def _invoke(self):
        profiling.get_field_names(self.key)

    def test_producing_call_records_its_caller(self):
        with attributed_to(Caller(stage="extraction", field="columns")):
            self._invoke()
        used_by = get_evidence(self.key)[0].used_by
        self.assertEqual(used_by,
                         [{"stage": "extraction", "field": "columns", "cached": False}])

    def test_cache_hit_appends_reuse_by_a_different_caller(self):
        """The same fact, reused for another field, records the second field too."""
        with attributed_to(Caller(stage="extraction", field="columns")):
            self._invoke()
        with attributed_to(Caller(stage="extraction", field="variables")):
            self._invoke()  # cache hit: no new entry, but a new use

        entries = get_evidence(self.key)
        self.assertEqual(len(entries), 1)                      # still one fact
        uses = entries[0].used_by
        self.assertEqual([u["cached"] for u in uses], [False, True])
        self.assertEqual([u["field"] for u in uses], ["columns", "variables"])

    def test_call_outside_a_scope_is_attributed_to_unknown(self):
        self._invoke()  # no attributed_to scope
        use = get_evidence(self.key)[0].used_by[0]
        self.assertEqual(use["stage"], "unknown")
        self.assertIsNone(use["field"])

    def test_used_by_survives_serialization(self):
        with attributed_to(Caller(stage="external_lookup", field="species")):
            self._invoke()
        row = get_evidence(self.key)[0].to_dict()
        self.assertEqual(row["used_by"][0]["stage"], "external_lookup")
        self.assertEqual(row["used_by"][0]["field"], "species")

if __name__ == "__main__":
    unittest.main()

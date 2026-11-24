"""Tests for the tool registry: capability checks, signature-derived flags, column args."""

import os
import sqlite3
import tempfile
import unittest
import uuid

import pandas as pd

from metasource.context.base_context import ExecutionContext
from metasource.context.context_factory import create_context
from metasource.tools.base import (
    ColumnArg,
    all_tools,
    clear_registry,
    context_tool,
    register_context,
)
from metasource.tools.tabular import profiling, spatial


class ToolRegistryTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

        self.csv_a = os.path.join(self.dir, "a.csv")
        pd.DataFrame(
            {"id": [1, 2], "lat": [54.1, 54.2], "lon": [-7.8, -7.9]}
        ).to_csv(self.csv_a, index=False)

        self.doc = os.path.join(self.dir, "doc.md")
        with open(self.doc, "w") as f:
            f.write("# Title\n\nFirst para.\n\nSecond para.\n")

        self.db = os.path.join(self.dir, "x.sqlite")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE t (a INTEGER, b TEXT)")
        con.execute("INSERT INTO t VALUES (1, 'x')")
        con.commit()
        con.close()

    def tearDown(self):
        clear_registry()


class TestCapability(ToolRegistryTestBase):
    def test_a_tabular_tool_runs_on_every_tabular_format(self):
        """CSV and SQLite are different formats but the same capability."""
        for source in (self.csv_a, self.db):
            ctx = create_context(source, name="t")
            key = register_context(f"k_{uuid.uuid4().hex[:8]}", ctx)
            self.assertTrue(profiling.get_field_names(key))

    def test_every_tool_declares_a_context_capability(self):
        for t in all_tools():
            self.assertTrue(issubclass(t.requires, ExecutionContext))

    def test_tabular_tool_raises_on_text_context(self):
        ctx = create_context(self.doc, name="t")
        key = register_context(f"k_{uuid.uuid4().hex[:8]}", ctx)

        with self.assertRaises(TypeError) as cm:
            profiling.get_field_names(key)
        self.assertIn("TabularContext", str(cm.exception))


class TestSignatureFlags(ToolRegistryTestBase):
    def test_resource_scoped_derived_from_signature(self):
        self.assertTrue(profiling.get_field_names.resource_scoped)
        self.assertTrue(spatial.get_spatial_extent.resource_scoped)

    def test_the_context_is_not_an_argument_a_caller_gives(self):
        self.assertEqual(list(profiling.get_field_names.parameters), ["resource"])

    def test_a_tool_reads_as_the_function_it_wraps(self):
        tool = profiling.get_field_names
        self.assertEqual((tool.name, tool.__name__), ("get_field_names", "get_field_names"))
        self.assertTrue(tool.description.startswith("Get the field (column) names"))


class TestColumnArgs(unittest.TestCase):
    """A field-answering tool declares every argument a model would otherwise pick."""

    def test_extent_tools_declare_their_columns(self):
        self.assertEqual(list(spatial.get_spatial_extent.column_args),
                         ["lat_column", "lon_column"])
        self.assertEqual(profiling.get_field_names.column_args, {})

    def test_an_undeclared_argument_fails_at_registration(self):
        def span(ctx, resource: str, start_column: str, end_column: str) -> int:
            """The span between two columns."""
            return 0

        before = len(all_tools())
        with self.assertRaises(TypeError):
            context_tool(
                answers_field=True,
                column_args={"start_column": ColumnArg("a start date", "temporal")},
            )(span)
        self.assertEqual(len(all_tools()), before)   # nothing registered


if __name__ == "__main__":
    unittest.main()

"""The catalog is resolved once and routed separately — in memory or from a file."""

import argparse
import io
import tempfile
import unittest
from pathlib import Path

from rich.console import Console

from metasource.cli import resolve as resolve_catalog
from metasource.cli import route as field_router_plan
from metasource.router import Catalog, ResolvedBundle
from metasource.tools.base import clear_registry
from metasource.router.route import source_type


def _led_by(routing) -> str:
    """The type of a routing's leading source."""
    return source_type(routing.lead) if routing.lead else "none"

BUNDLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"


def _quiet() -> Console:
    return Console(file=io.StringIO())


def _resolve() -> ResolvedBundle:
    args = resolve_catalog.build_parser().parse_args(["--bundle", str(BUNDLE)])
    return resolve_catalog.run(args, _quiet())


def _router_args(catalog: Path) -> argparse.Namespace:
    return field_router_plan.build_parser().parse_args(
        ["--catalog", str(catalog), "--standard", "quickstart"]
    )


class ResolutionRoundTripTest(unittest.TestCase):
    def tearDown(self):
        clear_registry()

    def test_catalog_round_trips_through_its_dict(self):
        catalog = _resolve().catalog
        self.assertEqual(Catalog.from_dict(catalog.to_dict()), catalog)

    def test_resolution_saves_and_loads_whole(self):
        resolved = _resolve()
        path = Path(tempfile.mkdtemp()) / "catalog.json"
        self.assertEqual(ResolvedBundle.load(resolved.save(path)), resolved)

    def test_resolution_records_what_it_used(self):
        args = resolve_catalog.build_parser().parse_args(
            ["--bundle", str(BUNDLE), "--doc", "none"]
        )
        resolved = resolve_catalog.run(args, _quiet())
        self.assertEqual(resolved.root, BUNDLE)
        self.assertEqual(resolved.documents, [])            # the subset, not the bundle
        self.assertEqual([p.name for p in resolved.codebooks],
                         ["codebook.csv", "sites [legend] codebook.csv"])
        self.assertEqual(resolved.reader, "off")


class RouterConsumesResolutionTest(unittest.TestCase):
    def tearDown(self):
        clear_registry()

    def test_routing_from_a_file_matches_routing_in_memory(self):
        resolved = _resolve()
        path = resolved.save(Path(tempfile.mkdtemp()) / "catalog.json")
        from_file = field_router_plan.run(_router_args(path), _quiet())
        in_memory = field_router_plan.run(
            _router_args(Path("unused.json")), _quiet(), resolved=resolved
        )
        self.assertEqual(from_file.field_plan.to_dict(), in_memory.field_plan.to_dict())
        self.assertIs(in_memory.resolved, resolved)          # handed on, not re-resolved

    def test_router_has_no_resolution_arguments(self):
        dests = {a.dest for a in field_router_plan.build_parser()._actions}
        self.assertTrue({"bundle", "dictionary", "doc", "prose_reader_model"}.isdisjoint(dests))

    def test_search_doc_narrows_what_is_routed_without_re_resolving(self):
        """``--search-doc`` is a routing choice, not a resolution one.

        Deliberately not spelled ``--doc``: the resolver's ``--doc`` chooses what
        *describes the columns*, and reusing the name for what is *searched* would
        make two different decisions look like one.
        """
        resolved = _resolve()
        self.assertTrue(resolved.documents, "fixture should carry a document to exclude")

        args = field_router_plan.build_parser().parse_args(
            ["--catalog", "unused.json", "--standard", "quickstart",
             "--search-doc", "none"]
        )
        without = field_router_plan.run(args, _quiet(), resolved=resolved)

        self.assertIs(without.resolved, resolved)        # narrowed, not resolved again
        self.assertEqual(resolved.documents, without.resolved.documents)
        routed = without.field_plan.routings.values()
        self.assertFalse(
            [r for r in routed if _led_by(r) == "document"],
            "with no document searched, no field may be led by a document",
        )

    def test_a_missing_resolution_says_how_to_make_one(self):
        with self.assertRaises(SystemExit) as caught:
            field_router_plan.run(_router_args(Path("/nonexistent/catalog.json")), _quiet())
        self.assertIn("metasource resolve --out", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

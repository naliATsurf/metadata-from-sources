"""``route`` — route a resolved catalog into a field-driven plan.

It starts from a *resolution* — what ``metasource resolve --out`` saved, the catalog
together with the bundle files it came from — rather than resolving again, so the two
stages are run, inspected and varied separately. A real repository is **many tables**:
the fields of one schema are answered by columns in different CSVs, so each field is
routed to whichever table's column (or document span) answers it.

Usage::

    metasource resolve --out data/output/catalog.json
    metasource route --catalog data/output/catalog.json
    metasource route --catalog data/output/catalog.json --llm --debug
    metasource route --catalog data/output/catalog.json --search-doc README.md
    metasource route --catalog data/output/catalog.json --llm --out data/output/plan.yaml
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from metasource.cli.display import print_routing, print_working, save_plan
from metasource.cli.options import (
    add_call_options,
    add_model_options,
    add_run_setting,
    add_settings_option,
    judges_from_args,
    parse_args,
)
from metasource.pipelines.field_driven import FieldDrivenRun
from metasource.pipelines.routing import DEFAULT_STANDARD, route
from metasource.router import NONE, ResolvedBundle, select
from metasource.standards import standard_names


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource route",
        description="Route a resolved catalog into a field-driven plan.",
    )
    source = ap.add_argument_group(
        "Input", "The resolution to route: a catalog and the files it came from."
    )
    target = ap.add_argument_group(
        "Metadata standard", "The schema whose fields are routed."
    )
    routing = ap.add_argument_group(
        "Routing", "Whether a model matches each field to its source, or BM25 ranks them."
    )
    calls = ap.add_argument_group(
        "Model calls", "How the LLM roles' calls are issued, and what they reuse."
    )

    source.add_argument("--catalog", type=Path, required=True,
                        help="a resolution saved by `metasource resolve --out`")
    source.add_argument("--search-doc", action="append", default=None,
                        help="search only these of the resolution's documents by "
                             f"filename (repeatable); '{NONE}' for none. Deliberately "
                             "not the resolver's --doc: that chose what *described the "
                             "columns*, this chooses what is *searched to answer* the "
                             "fields no column answers. Narrowing here re-routes; it "
                             "does not resolve again")
    source.add_argument("--out", type=Path, default=None,
                        help="write the field plan here, for `metasource extract --plan`: "
                             "YAML, or JSON for a .json path. Without it, the plan is "
                             "written to data/sample_output, where extract looks by default")
    target.add_argument("--standard", default=DEFAULT_STANDARD,
                        help="metadata standard whose fields are routed: one in "
                             f"data/standards ({', '.join(standard_names())}) or the "
                             "path to a .yaml standard file")
    add_run_setting(routing, "route", "candidates",
                    help="how many ranked candidates BM25 keeps per field. Without "
                         "--llm rank 1 is the answer and the rest show "
                         "under --debug. With it, this only limits the passages each "
                         "field is offered in a bundle too large to read whole "
                         "(thresholds.router_read_all_max_passages)")
    routing.add_argument("--debug", action="store_true",
                         help="show each field's working: what does not fit on type or "
                              "units, every candidate, and the verdict, quotes and "
                              "citations that came back. With --llm it "
                              "also logs each prompt and raw response, and surfaces an "
                              "error the judges would otherwise turn into a silent "
                              "abstention")
    add_run_setting(routing, "route", "llm",
                    help="run the LLM roles, each on its own model, to decide what "
                         "answers each field or that nothing does: the tool matcher over "
                         "the tools (answers cached in .cache/tool_matcher), the column "
                         "matcher over the whole catalog, which also picks each tool's "
                         "table and columns, then the passage reader over each passage. "
                         "Without it rank 1 wins on BM25 score, which over-answers when "
                         "schema and data were authored apart")
    add_call_options(calls)
    add_model_options(ap, "route")
    add_settings_option(ap)
    return ap


def run(
    args: argparse.Namespace,
    console: Console,
    resolved: ResolvedBundle | None = None,
) -> FieldDrivenRun:
    """Route, reporting through ``console``.

    The resolution is read from ``args.catalog``, unless a caller that already holds one
    in memory passes it as ``resolved`` — the app hands on the catalog its resolver page
    produced, without a file in between. What it built is returned as well, so a caller
    can render the routing itself rather than read the printed tables.
    """
    if resolved is None:
        if not args.catalog.is_file():
            raise SystemExit(
                f"No resolution at {args.catalog}. Save one with "
                f"`metasource resolve --out {args.catalog}`, then rerun."
            )
        resolved = ResolvedBundle.load(args.catalog)
    judges = judges_from_args(args, console)

    console.print(f"[bold]bundle:[/] {resolved.root}")
    console.print(f"standard: {args.standard}")
    console.print(escape(
        f"catalog:  {len(resolved.catalog.columns)} columns from "
        f"{[p.name for p in resolved.tables]}  (prose reader: {resolved.reader})"
    ))
    searched = select(resolved.documents, args.search_doc)
    held_back = [p.name for p in resolved.documents if p not in searched]
    console.print(escape(
        f"docs:     {[p.name for p in searched] or 'none'}  "
        f"candidates={args.candidates}  llm={judges.label}"
        + (f"  (not routed: {held_back})" if held_back else "")
    ))

    field_plan = route(
        resolved, args.standard, candidates=args.candidates, judges=judges,
        documents=searched,
    )
    print_routing(field_plan, console)
    if args.debug:
        print_working(field_plan, console)
    return FieldDrivenRun(resolved, field_plan, args.standard)


def main(argv: list[str] | None = None) -> None:
    args, console = parse_args(build_parser, argv), Console()
    routed = run(args, console)
    save_plan(routed.field_plan, routed.standard, console, args.out)

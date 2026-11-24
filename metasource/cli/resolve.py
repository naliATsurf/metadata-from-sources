"""``resolve`` — describe a bundle's columns, and show the evidence.

Catalog resolution turns opaque column names into *described* columns by harvesting
meanings from the other files in the bundle — a codebook, a README — and cross-checking
each borrowed claim against the column's actual values. It is standard-agnostic: it
describes the data, independent of any metadata schema.

Usage::

    metasource resolve                                      # the test bundle
    metasource resolve --bundle mydir --dictionary variables.csv
    metasource resolve --doc README.md --llm
    metasource resolve --llm --debug                        # log prompts and replies
    metasource resolve --out data/output/catalog.json                   # save, to route later
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from metasource.cli.options import (
    add_model_options,
    add_run_setting,
    add_settings_option,
    parse_args,
    readers_from_args,
)
from metasource.pipelines.catalog import DEFAULT_BUNDLE, resolve
from metasource.router import NONE, ResolvedBundle, discover_bundle, render_catalog, select


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it.

    Keeping the parser out of :func:`main` lets a front end enumerate the flags and
    their help text to build a form, instead of duplicating them.
    """
    ap = argparse.ArgumentParser(
        prog="metasource resolve",
        description="Resolve a bundle's columns and show the evidence.",
    )
    source = ap.add_argument_group(
        "Input", "The bundle, and which of its discovered sources to resolve from."
    )
    tier = ap.add_argument_group(
        "LLM roles",
        "Whether a model reads the narrative no codebook covers, and compares a "
        "column's differently worded descriptions.",
    )

    source.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE,
                        help="bundle directory")
    source.add_argument("--dictionary", action="append", default=None,
                        help="codebooks to use, by filename (repeatable). Omit to use "
                             f"every codebook found in the bundle; pass '{NONE}' to use none")
    add_run_setting(tier, "resolve", "llm",
                    help="run the LLM roles: the prose reader reads the narrative for "
                         "columns no codebook covers, the claim comparer decides "
                         "which of a column's differently worded descriptions agree, "
                         "and the claim arbiter takes one of a column's disagreeing "
                         "descriptions when nothing else settles it. Each runs on its "
                         "own model")
    source.add_argument("--doc", action="append", default=None,
                        help="documents to use, by filename (repeatable). Omit to use "
                             f"every document found in the bundle; pass '{NONE}' to use none")
    tier.add_argument("--debug", action="store_true",
                      help="with --llm, log each prompt and raw model response (and "
                           "surface an error a role would otherwise swallow)")
    source.add_argument("--out", type=Path, default=None,
                        help="write the resolution as JSON, for `metasource route "
                             "--catalog`")
    add_model_options(ap, "resolve")
    add_settings_option(ap)
    return ap


def run(args: argparse.Namespace, console: Console) -> ResolvedBundle:
    """Resolve the bundle described by ``args`` and print the evidence to ``console``.

    The resolution is returned as well — the catalog and the files it came from — for
    callers that render it themselves or hand it on to the router.
    """
    if not args.bundle.exists() or not any(args.bundle.iterdir()):
        raise SystemExit(f"Bundle {args.bundle} is missing or empty.")
    try:
        # Absolute, so a saved resolution can be routed from any directory.
        bundle = discover_bundle(args.bundle.resolve())
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    dicts = select(bundle.codebooks, args.dictionary)
    docs = select(bundle.documents, args.doc)
    readers = readers_from_args(args, console)
    console.print(f"[bold]bundle:[/] {args.bundle}")
    # Escaped: a workbook's pieces are named by their sheet in brackets, which Rich
    # would read as markup and drop.
    console.print(escape(f"tables: {[p.name for p in bundle.tables]}   "
                         f"dictionaries: {[p.name for p in dicts] or 'none'}   "
                         f"docs: {[p.name for p in docs] or 'none'}   "
                         f"reader: {readers.label}"))
    excluded = [
        p.name for p in (*bundle.codebooks, *bundle.documents) if p not in (*dicts, *docs)
    ]
    if excluded:
        console.print(f"[dim]discovered but not used: {escape(str(excluded))}[/]")
    for name, why in bundle.unread.items():
        console.print(f"[yellow]not read:[/] {escape(f'{name}: {why}')}")
    console.print("")

    resolved = resolve(bundle, dicts, docs, readers)
    render_catalog(resolved.catalog, console)
    return resolved


def main(argv: list[str] | None = None) -> None:
    args, console = parse_args(build_parser, argv), Console()
    resolved = run(args, console)
    # Written here, not in run(): producing a file is a command-line act, and a UI
    # driving run() hands the resolution on in memory.
    if args.out:
        console.print(f"\nWrote {resolved.save(args.out)}.")

"""``schema`` — show the fields a schema asks for, or list the schemas.

What ``route`` goes looking for is a schema's fields, and the description of each is
the query it routes on — so this is the page to read before routing, and the quickest
check that a schema file of your own reads at all.

Usage::

    metasource schema                                  # the schemas in data/schemas
    metasource schema quickstart
    metasource schema path/to/my_schema.yaml
"""

from __future__ import annotations

import argparse

from rich.console import Console

from metasource.cli.display import print_schema, print_schemas


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource schema",
        description="Show the fields a schema asks for, or list the schemas.",
    )
    ap.add_argument("name", nargs="?", default=None,
                    help="a schema in data/schemas, by name, or the path to a .yaml "
                         "schema file. Without it, the schemas in data/schemas are "
                         "listed")
    return ap


def run(args: argparse.Namespace, console: Console) -> None:
    """Print the named schema's fields, or the list of schemas when none is named."""
    if args.name is None:
        print_schemas(console)
    else:
        print_schema(args.name, console)


def main(argv: list[str] | None = None) -> None:
    args, console = build_parser().parse_args(argv), Console()
    try:
        run(args, console)
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        raise SystemExit(1)

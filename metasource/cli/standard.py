"""``standard`` — show the fields a standard asks for, or list the standards.

What ``route`` goes looking for is a standard's fields, and the description of each is
the query it routes on — so this is the page to read before routing, and the quickest
check that a standard file of your own reads at all.

Usage::

    metasource standard                                  # the standards in data/standards
    metasource standard quickstart
    metasource standard path/to/my_standard.yaml
"""

from __future__ import annotations

import argparse

from rich.console import Console

from metasource.cli.display import print_standard, print_standards


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource standard",
        description="Show the fields a standard asks for, or list the standards.",
    )
    ap.add_argument("name", nargs="?", default=None,
                    help="a standard in data/standards, by name, or the path to a .yaml "
                         "standard file. Without it, the standards in data/standards are "
                         "listed")
    return ap


def run(args: argparse.Namespace, console: Console) -> None:
    """Print the named standard's fields, or the list of standards when none is named."""
    if args.name is None:
        print_standards(console)
    else:
        print_standard(args.name, console)


def main(argv: list[str] | None = None) -> None:
    args, console = build_parser().parse_args(argv), Console()
    try:
        run(args, console)
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        raise SystemExit(1)

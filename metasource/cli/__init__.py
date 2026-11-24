"""The command line that ships with the library: ``metasource <command>``.

One command per stage of a pipeline, because the stages are run and inspected
separately — resolve a bundle once, then route it as many times as you like — one to
read the standard the stages fill, and one to run them all on many deposits:

===================  =========================================================
``resolve``          a bundle's columns → a described catalog
``route``            a catalog → a field plan
``extract``          a field plan → a metadata record
``external-lookup``  a metadata record → what public registries say about it
``standard``         the fields a standard asks for, which ``route`` goes looking for
``batch``            every deposit in a folder → each one's results, and a summary
===================  =========================================================

Each command is a module with its own ``build_parser`` and ``run``, so a front end can
enumerate a command's flags to build a form and call the same code the terminal does
(``demo/``), and a harness can drive it without argparse at all (``eval/``). The
pipelines themselves are in :mod:`metasource.pipelines`; nothing here decides anything, it
parses, prints and saves.

Run it as ``metasource resolve …`` once installed, or ``python -m metasource.cli resolve …``
from a checkout.
"""

from __future__ import annotations

import sys
from typing import Optional, Sequence

from metasource.cli import batch as batch_command
from metasource.cli import external_lookup as external_lookup_command
from metasource.cli import extract as extract_command
from metasource.cli import resolve as resolve_command
from metasource.cli import route as route_command
from metasource.cli import standard as standard_command
from metasource.pipelines.models import ModelCallFailed

COMMANDS = {
    "resolve": resolve_command,
    "route": route_command,
    "extract": extract_command,
    "external-lookup": external_lookup_command,
    "standard": standard_command,
    "batch": batch_command,
}


def usage() -> str:
    lines = ["usage: metasource <command> [options]", "", "commands:"]
    lines += [
        f"  {name:<15} {module.__doc__.splitlines()[0].split('—', 1)[-1].strip()}"
        for name, module in COMMANDS.items()
    ]
    lines += ["", "`metasource <command> --help` for a command's options."]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Dispatch to a command, or print the usage and exit 2.

    A model call that fails stops the command with what failed, and exits 1: the run
    has nothing a model decided in it, so it saves nothing.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] not in COMMANDS:
        print(usage())
        raise SystemExit(0 if arguments[:1] in (["-h"], ["--help"]) else 2)
    try:
        COMMANDS[arguments[0]].main(arguments[1:])
    except ModelCallFailed as failure:
        print(f"metasource {arguments[0]}: stopped, {failure}", file=sys.stderr)
        raise SystemExit(1) from failure

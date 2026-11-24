"""``batch`` — run the whole path on every deposit in a folder, and keep every result.

Each folder in ``--deposits`` is a deposit, run through resolve, route, extract and —
when the settings profile turns it on — external lookup, one deposit after another.
Each stage's file is written as soon as the stage is done, the same file the app's
download holds, in a folder per deposit inside the batch's own folder,
``<out>/<deposits>_results_<started>``. Beside them, ``summary.csv`` holds a row per
deposit, rewritten after each one, and ``batch.json`` what the batch ran with.

Run the same command again and it resumes the last batch where it stopped: a deposit
whose final record is saved is not run again, and a stage whose file is saved is read
back. A deposit that failed is tried again. It starts a new batch instead when the last
one finished, or ran with another standard or other settings, or with ``--new``.

What each stage runs with — its model roles, how many model calls at once, whether the
registries are asked — comes from the settings profile alone (``settings/batch.yaml``
turns everything on), so a batch reruns as it ran. With ``--zip``, the batch's folder is
zipped beside it once the command has run, to deliver.

What the command prints, it writes to a log too, beside the batch's folder and named as
it is, for the deposits and the time the run started: ``<out>/<deposits>_batch_<started>.log``.
Each run has a log of its own, a resumed batch's too.

Usage::

    metasource batch --deposits data/my_deposits --standard my_standard --settings batch
    metasource batch --deposits data/my_deposits --standard my_standard --settings batch --new
    metasource batch --deposits data/my_deposits --standard my_standard --settings batch --zip
"""

from __future__ import annotations

import argparse
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console

from metasource import settings
from metasource.cli.options import add_settings_option, parse_args
from metasource.pipelines.batch import (
    DEFAULT_OUT,
    DONE,
    EMPTY,
    FAILED,
    NO_TABLE,
    SUMMARY_FILE,
    Batch,
    run_batch,
)
from metasource.pipelines.routing import DEFAULT_STANDARD
from metasource.result_files import TIME_FORMAT
from metasource.run_settings import configured_runs
from metasource.standards import read_standard, standard_names


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource batch",
        description="Run the whole path on every deposit in a folder, and keep every "
                    "result.",
    )
    source = ap.add_argument_group("Input", "The deposits, and the standard to fill.")
    output = ap.add_argument_group("Output", "Where the batch's folder is made.")
    source.add_argument("--deposits", type=Path, required=True,
                        help="a folder holding one folder per deposit")
    source.add_argument("--standard", default=DEFAULT_STANDARD,
                        help="metadata standard to fill: one in data/standards "
                             f"({', '.join(standard_names())}) or the path to a .yaml "
                             "standard file")
    output.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="where the batch's folder, <deposits>_results_<started>, is "
                             "made (default: data/batch_results)")
    output.add_argument("--new", action="store_true",
                        help="start a new batch, even when the last one on these deposits "
                             "did not finish")
    output.add_argument("--zip", action="store_true",
                        help="zip the batch's folder beside it once the command has run, "
                             "to deliver")
    add_settings_option(ap)
    return ap


def profile_name() -> str:
    """The settings profile in force, as ``batch.json`` records it: its name when it is
    in settings/, else its path."""
    path = settings.profile_path()
    if path is None:
        return "none"
    return path.stem if path.parent == settings.SETTINGS_DIR else str(path)


class Both:
    """The terminal and the log, printed to alike."""

    def __init__(self, *consoles: Console) -> None:
        self.consoles = consoles

    def print(self, *objects: Any, **kwargs: Any) -> None:
        for console in self.consoles:
            console.print(*objects, **kwargs)


def log_path(args: argparse.Namespace) -> Path:
    """Where a run's log is written: beside the batch's folder, named as it is, for the
    deposits and the time the run started — ``<out>/<deposits>_batch_<started>.log``."""
    return args.out / f"{args.deposits.name}_batch_{datetime.now():{TIME_FORMAT}}.log"


def open_batch(args: argparse.Namespace, console: Console | Both) -> Batch:
    """The last batch on these deposits, to resume, when it did not finish and runs with
    this standard and these settings; else a new one."""
    profile = profile_name()
    last = None if args.new else Batch.latest(args.deposits, args.out)
    if last is not None and not last.done:
        same = (last.standard == args.standard and last.settings == profile
                and last.described.get("runs") == configured_runs())
        if same:
            last.resumed()
            console.print(f"Resuming [bold]{last.folder}[/]", highlight=False)
            return last
        console.print(
            f"The last batch, {last.folder.name}, ran with standard {last.standard} and "
            f"settings {last.settings}; starting a new one.", highlight=False,
        )
    batch = Batch.start(args.deposits, args.out, args.standard, profile)
    console.print(f"Starting [bold]{batch.folder}[/]", highlight=False)
    return batch


def run(args: argparse.Namespace, console: Console) -> Batch:
    """Run the batch, telling its progress through ``console`` and into the run's log
    (:func:`log_path`); then zip it, with ``--zip``."""
    if not args.deposits.is_dir():
        raise SystemExit(f"No folder of deposits at {args.deposits}.")
    try:
        read_standard(args.standard)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    args.out.mkdir(parents=True, exist_ok=True)
    path = log_path(args)
    # A line at a time, so the log can be followed while the batch runs.
    with path.open("w", encoding="utf-8", buffering=1) as file:
        log = Console(file=file, soft_wrap=True)
        both = Both(console, log)
        both.print(f"log:     {path}", highlight=False)
        try:
            return _run(args, both)
        except KeyboardInterrupt:
            both.print("\nStopped. What was saved stays; run the same command again to "
                       "resume.")
            raise
        except Exception:
            # The terminal shows the traceback as the error leaves; the log keeps it.
            log.print(traceback.format_exc().rstrip(), highlight=False, markup=False)
            raise


def _run(args: argparse.Namespace, console: Both) -> Batch:
    batch = open_batch(args, console)
    runs = configured_runs()
    with_models = [command for command in ("resolve", "route", "extract", "external_lookup")
                   if runs[command]["llm"]]
    console.print(
        f"standard: {batch.standard} · settings: {batch.settings} · "
        f"models at: {', '.join(c.replace('_', ' ') for c in with_models) or 'none'} · "
        f"external lookup: {'on' if runs['external_lookup']['run'] else 'off'} · "
        f"model calls at once: {runs['route']['llm_workers']}",
        highlight=False,
    )

    def tell(line: str) -> None:
        # A deposit's first line says when it started.
        if line.startswith("["):
            line = f"{line}   {datetime.now():%H:%M}"
        console.print(line, highlight=False, markup=False, soft_wrap=True)

    rows = run_batch(batch, tell)
    count = {status: sum(1 for row in rows.values() if row["status"] == status)
             for status in (DONE, FAILED, EMPTY, NO_TABLE)}
    console.print(
        f"\n{count[DONE]} done, {count[FAILED]} failed, {count[EMPTY]} empty, "
        f"{count[NO_TABLE]} with no table.",
        highlight=False,
    )
    if count[FAILED]:
        console.print("Run the same command again to try the failed deposits again.")
    console.print(f"summary: {batch.folder / SUMMARY_FILE}", highlight=False)
    if args.zip:
        console.print(f"zip:     {batch.zip()}", highlight=False)
    return batch


def main(argv: list[str] | None = None) -> None:
    args, console = parse_args(build_parser, argv), Console()
    try:
        run(args, console)
    except KeyboardInterrupt:
        raise SystemExit(130)

"""``extract`` — read a routed field plan into a metadata record.

It starts from the two halves of what routing produced: the *resolution* (the catalog
and the bundle files it came from) and the *field plan* routed over it. It does not
route again — a field is read only from the sources its routing names — so the two
stages are run, inspected and varied separately.

**A plan routed without judges is refused.** Without them the router's pick is BM25's
rank 1, a ranking with no reject rule; extracting from it would produce a record whose
every wrong claim carried a citation. So is a plan routed before the passage reader
read each document field's value.

A value stated in prose was read by the router's passage reader, so what is left is
reading tables, typing and settling. Code settles what it can; ``--llm`` asks a model,
the arbiter, about the values still in conflict, all of them in one call. Nothing
outside the deposit is asked: ``metasource external-lookup`` asks the public registries
a standard names, about the record this writes.

It writes two files: what the files say, with every value considered and the evidence
(``--out``, ``<standard>_extracted.json``), and the final record, each field's outcome
(``--record``, ``<standard>_record.json``) — which ``external-lookup`` writes again with
what the registries added.

Usage::

    metasource resolve --out data/output/catalog.json
    metasource route --catalog data/output/catalog.json --llm --out data/output/plan.yaml
    metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml --out data/output/extracted.json --record data/output/record.json
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console

from metasource.cli.display import (
    extracted_path_for,
    print_record,
    print_values,
    record_path_for,
    save_artifact,
)
from metasource.cli.options import (
    add_model_options,
    add_run_setting,
    add_settings_option,
    arbiter_from_args,
    parse_args,
)
from metasource.extract import FilesChanged, PlanWithoutValues, UnjudgedRouting
from metasource.pipelines.extraction import extract
from metasource.pipelines.field_driven import FieldDrivenRun
from metasource.pipelines.routing import DEFAULT_STANDARD
from metasource.router import FieldPlan, ResolvedBundle
from metasource.standards import standard_names


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource extract",
        description="Read a routed field plan into a metadata record.",
    )
    source = ap.add_argument_group(
        "Input", "The routing to extract, and the resolution it was routed over."
    )
    target = ap.add_argument_group(
        "Metadata standard", "The schema the plan was routed for."
    )
    reading = ap.add_argument_group(
        "Settling", "How values that disagree are settled, and what is shown."
    )

    source.add_argument("--catalog", type=Path, required=True,
                        help="a resolution saved by `metasource resolve --out`")
    source.add_argument("--plan", type=Path, default=None,
                        help="a field plan saved by `metasource route` (YAML or JSON). "
                             "Without it, the plan saved for this standard in "
                             "data/sample_output is read")
    target.add_argument("--standard", default=DEFAULT_STANDARD,
                        help="the standard the plan was routed for: one in "
                             f"data/standards ({', '.join(standard_names())}) or the path "
                             "to a .yaml standard file. A plan routed for a different "
                             "one is refused rather than half-filled")
    add_run_setting(reading, "extract", "llm",
                    help="run the arbiter: a model shown the values still in conflict "
                         "once code has settled what it can — the same value written "
                         "differently, one source better backed — decides each: which "
                         "value answers the field, that they are the same, or that the "
                         "field holds several. One call for all of them. Without it they "
                         "stay in conflict")
    reading.add_argument("--debug", action="store_true",
                         help="show each field's working: every value its sources "
                              "offered, what each was backed by, and why the one in "
                              "the record was chosen. With --llm it also logs the "
                              "arbiter's prompt and raw response")
    reading.add_argument("--out", type=Path, default=None,
                         help="write what was read — every value considered, and the "
                              "evidence — as JSON here, instead of to data/sample_output")
    reading.add_argument("--record", type=Path, default=None,
                         help="write the final record — each field's outcome — as JSON "
                              "here, instead of to data/sample_output")
    add_model_options(ap, "extract")
    add_settings_option(ap)
    return ap


def run(
    args: argparse.Namespace,
    console: Console,
    resolved: ResolvedBundle | None = None,
    field_plan: FieldPlan | None = None,
) -> FieldDrivenRun:
    """Extract, reporting through ``console``.

    The resolution and the plan are read from ``args``, unless a caller that already
    holds them in memory passes them — the app hands on what its router page produced,
    without files in between.
    """
    from metasource.cli.display import plan_path

    if resolved is None:
        if not args.catalog.is_file():
            raise SystemExit(
                f"No resolution at {args.catalog}. Save one with "
                f"`metasource resolve --out {args.catalog}`, then rerun."
            )
        resolved = ResolvedBundle.load(args.catalog)
    if field_plan is None:
        path = args.plan or plan_path(args.standard)
        if not path.is_file():
            raise SystemExit(
                f"No field plan at {path}. Route one with `metasource route "
                f"--catalog {args.catalog} --standard {args.standard} "
                "--llm`, then rerun."
            )
        field_plan = FieldPlan.load(path)

    arbitration = arbiter_from_args(args, console)
    console.print(f"[bold]bundle:[/] {resolved.root}")
    console.print(f"standard: {args.standard}")
    console.print(
        f"routing:  {field_plan.coverage()['routed']}/{len(field_plan.routings)} fields "
        f"routed, judged={field_plan.judged}"
    )
    console.print(f"arbiter:  {arbitration.label}")

    try:
        record = extract(field_plan, resolved, args.standard, arbiter=arbitration.arbiter)
    except (FilesChanged, UnjudgedRouting, PlanWithoutValues) as refusal:
        raise SystemExit(str(refusal)) from refusal

    print_record(record, console)
    if args.debug:
        print_values(record, console)
    return FieldDrivenRun(resolved, field_plan, args.standard, record)


def main(argv: list[str] | None = None) -> None:
    console = Console()
    args = parse_args(build_parser, argv)
    extracted = run(args, console)
    console.print()
    save_artifact(extracted.extracted, console,
                  args.out or extracted_path_for(extracted.standard))
    save_artifact(extracted.record, console,
                  args.record or record_path_for(extracted.standard))

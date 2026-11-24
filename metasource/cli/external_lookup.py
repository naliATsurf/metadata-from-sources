"""``external-lookup`` — ask public registries about an extracted record.

It starts from what ``extract`` wrote: the record of what the deposit's files say. For
each field the record's standard looks up, it asks the registries the standard names —
Catalogue of Life, NCBI Taxonomy — linking a value to the entry it names, filling a
field taking a part of that entry where the record is empty, and checking it where the
record states it. A field linked to a vocabulary is searched for in OLS: a term whose
label or synonym is written as the value is linked, and ``--llm`` asks a model, the term
chooser, which of the other candidates a value means, or none. This contacts the
registries and OLS; nothing else is read again.

It writes two files: what the registries said, field by field, with the evidence
(``--out``, ``<standard>_external_lookups.json``), and the final record, the extracted
record with what they added (``--record``, ``<standard>_record.json``).

Usage::

    metasource extract --catalog data/output/catalog.json --out data/output/extracted.json
    metasource external-lookup --extracted data/output/extracted.json --out data/output/external_lookups.json --record data/output/record.json
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console

from metasource.cli.display import (
    extracted_path_for,
    lookups_path_for,
    print_lookups,
    print_record,
    record_path_for,
    save_artifact,
)
from metasource.cli.options import (
    add_model_options,
    add_run_setting,
    add_settings_option,
    parse_args,
    term_chooser_from_args,
)
from metasource.extract import MetadataRecord
from metasource.external_lookup import ExternalLookups, final_record
from metasource.pipelines.external_lookup import look_up
from metasource.pipelines.routing import DEFAULT_STANDARD


def build_parser() -> argparse.ArgumentParser:
    """The command's argument surface, built separately so a UI can render it."""
    ap = argparse.ArgumentParser(
        prog="metasource external-lookup",
        description="Ask public registries about an extracted record.",
    )
    source = ap.add_argument_group("Input", "The record to look up, as extract wrote it.")
    output = ap.add_argument_group("Output", "Where the two files are written.")
    choosing = ap.add_argument_group(
        "Linking to vocabularies", "Which ontology term a value means, when none is "
        "written as it is.")
    source.add_argument("--extracted", type=Path, default=None,
                        help="a record saved by `metasource extract --out`. Without it, the "
                             "one saved for --standard in data/sample_output is read")
    source.add_argument("--standard", default=None,
                        help="the standard the record was extracted for, by name or path; "
                             f"the record's own unless given (else {DEFAULT_STANDARD})")
    output.add_argument("--out", type=Path, default=None,
                        help="write what the registries said as JSON here, instead of to "
                             "data/sample_output")
    output.add_argument("--record", type=Path, default=None,
                        help="write the final record as JSON here, instead of to "
                             "data/sample_output")
    add_run_setting(choosing, "external_lookup", "llm",
                    help="run the term chooser: a model shown the ontology terms a search "
                         "found for a value, which names the one it means, or none. All "
                         "values in one call. Without it only a term whose label or "
                         "synonym is written as the value is linked")
    choosing.add_argument("--debug", action="store_true",
                          help="log the term chooser's prompt and raw response")
    add_model_options(ap, "external-lookup")
    add_settings_option(ap)
    return ap


@dataclass(frozen=True)
class LookupRun:
    """What one run of the command made: from the extracted record, what the registries
    said, and the final record."""

    extracted: MetadataRecord
    lookups: ExternalLookups
    record: MetadataRecord


def run(
    args: argparse.Namespace, console: Console, extracted: MetadataRecord | None = None,
) -> LookupRun:
    """Look the record up, reporting through ``console``: what the registries said, and
    the final record. A caller already holding the record passes it."""
    if extracted is None:
        path = args.extracted or extracted_path_for(args.standard or DEFAULT_STANDARD)
        if not path.is_file():
            raise SystemExit(
                f"No extracted record at {path}. Save one with `metasource extract "
                f"--out {path}`, then rerun."
            )
        extracted = MetadataRecord.load(path)
    standard = args.standard or extracted.standard
    choosing = term_chooser_from_args(args, console)
    console.print(f"[bold]record:[/] {extracted.standard}, {len(extracted.values)} fields")
    console.print(f"term chooser: {choosing.label}")
    try:
        lookups = look_up(extracted, standard, chooser=choosing.chooser)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print_lookups(lookups, console)
    final = final_record(extracted, lookups)
    print_record(final, console)
    return LookupRun(extracted, lookups, final)


def main(argv: list[str] | None = None) -> None:
    console = Console()
    args = parse_args(build_parser, argv)
    done = run(args, console)
    console.print()
    save_artifact(done.lookups, console, args.out or lookups_path_for(done.record.standard))
    save_artifact(done.record, console, args.record or record_path_for(done.record.standard))

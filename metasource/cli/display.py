"""Rendering a schema and a run to a terminal — the command line's half of the path.

The pipeline returns artifacts; this prints them. Everything goes through a ``Console``,
so a caller can pass ``Console(record=True)`` and capture a whole run rather than print
it, which is how the app shows a command's output.

Nothing here decides anything: every line is read off the routing artifact, which
records each step already. An intermediate you can only see with a debug flag on is an
intermediate the artifact should have been carrying.
"""

from __future__ import annotations

from pathlib import Path
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from metasource.extract import MetadataRecord
from metasource.external_lookup import ExternalLookups
from metasource.registries import described
from metasource.router import FieldPlan
from metasource.router.route import NO_REASON
from metasource.schemas import (
    base_type_name,
    group_label,
    read_schema,
    rule_text,
    schema_names,
    vocabulary_named,
)

#: Where the command writes the artifacts it is asked to save.
OUT = Path(__file__).resolve().parents[2] / "data" / "sample_output"


def plan_path(schema: str) -> Path:
    """Where ``route`` saved this schema's field plan — what ``extract`` reads by default."""
    return OUT / f"{read_schema(schema).name}_field_plan.yaml"


def extracted_path_for(schema: str) -> Path:
    """Where ``extract`` saves what it read for this schema — what ``external-lookup``
    reads by default."""
    return OUT / f"{read_schema(schema).name}_extracted.json"


def lookups_path_for(schema: str) -> Path:
    """Where ``external-lookup`` saves what the registries said for this schema."""
    return OUT / f"{read_schema(schema).name}_external_lookups.json"


def record_path_for(schema: str) -> Path:
    """Where the final record for this schema is saved: by ``extract``, and again by
    ``external-lookup`` with what the registries added."""
    return OUT / f"{read_schema(schema).name}_record.json"


def print_schema(schema: str, console: Console) -> None:
    """A schema's fields: name, type, whether it is required, and the description the
    router matches on."""
    read = read_schema(schema)
    grouped = any(spec.group for spec in read.fields)
    required = sum(spec.required for spec in read.fields)
    table = Table(
        title=f"[bold]{read.name}[/]  —  {len(read.fields)} fields, {required} required",
        box=box.SIMPLE_HEAVY, header_style="bold", title_justify="left", expand=True,
    )
    table.add_column("#", justify="right", style="dim", no_wrap=True)
    if grouped:
        table.add_column("property", style="green", no_wrap=True)
    table.add_column("field", style="cyan bold", no_wrap=True)
    table.add_column("type", style="magenta", no_wrap=True)
    table.add_column("required", justify="center", no_wrap=True)
    table.add_column("description", ratio=1)
    for rank, spec in enumerate(read.fields, 1):
        row = [
            str(rank), *([group_label(spec.group)] if grouped else []),
            spec.path, base_type_name(spec.annotation),
            "[green]●[/]" if spec.required else "[dim]○[/]",
            spec.description
            + (f" [dim]Allowed: {', '.join(spec.terms)}[/]" if spec.values else "")
            + (f" [dim]Note: {spec.note}[/]" if spec.note else "")
            + (f" [dim]Generated note: {spec.generated_note}[/]" if spec.generated_note else "")
            + (f" [dim]Applies when {rule_text(spec.applies_when)}.[/]"
               if spec.applies_when else "")
            + (f" [dim](linked to {vocabulary_named(spec.vocabulary)})[/]"
               if spec.vocabulary else "")
            + (f" [dim]({described(spec.lookup)})[/]" if spec.lookup else ""),
        ]
        table.add_row(*row)
    console.print(table)
    console.print("[dim]● required   ○ optional[/]")
    for group in read.repeating.values():
        console.print(f"↻ {group.described()}.")


def print_schemas(console: Console) -> None:
    """Every schema in ``data/schemas``, by the name it is passed as."""
    console.print("[bold]Schemas in data/schemas[/]")
    for name in schema_names():
        fields = read_schema(name).fields
        required = sum(spec.required for spec in fields)
        console.print(f"  [cyan]{name}[/]  [dim]({len(fields)} fields, {required} required)[/]")


def print_routing(field_plan: FieldPlan, console: Console) -> None:
    """Which table, column, or document span answers each schema field.

    Each column is headed by the field plan's own name for it, as the app's router view
    is: ``candidates`` is the leading source, with how many more there are, and
    ``source types`` their types, the leading one's first — without judges, its only:
    the rest are guesses ranked below it.
    """
    console.print("\n[bold]Field routing (which table/column answers each field)[/]")
    console.print(f"{'field_path':<28}{'source types':<20}{'match':<11}candidates", style="dim")
    for path, r in field_plan.routings.items():
        more = len(r.candidates) - 1
        types = ", ".join(
            r.source_types() if field_plan.judged else r.source_types()[:1]
        ) or "none"
        console.print(
            f"{path:<28}{types:<20}{r.match:<11}{escape(_source_of(r))}"
            + (f" [dim](+{more} more)[/]" if more > 0 else "")
        )
    cov = field_plan.coverage()
    console.print(
        f"\n[bold]coverage:[/] {cov['routed']}/{cov['total']} routed, "
        f"unanswered={cov['unanswered']}, by_source_type={cov['by_source_type']}"
    )


def _source_of(routing) -> str:
    """The routing's top candidate, rendered as ``resource:locator``."""
    if not routing.candidates:
        return "—"
    c = routing.candidates[0]
    return f"{c.resource}:{c.locator}" if c.resource else str(c.locator)


def print_working(field_plan: FieldPlan, console: Console) -> None:
    """Each field's working: what was offered, what was refused, and on what evidence.

    The routing artifact records every step already — the candidates whose type or
    units do not fit, and why, the candidates, the judge's verdict, quotes and
    citations — so this reads the plan rather than instrumenting the router. Which is
    the point: an intermediate you can only see with a debug flag on is an intermediate
    the artifact should have been carrying.

    The distinction to look for is *why* a field is unanswered: nothing retrieved (no
    judges ran) and everything refused (the matchers' notes) both end at
    ``unanswered``, and they call for opposite fixes. Each candidate is printed with its
    reason (:meth:`~metasource.router.route.FieldRouting.reason_for`), each passage's
    value with its own.
    """
    console.print("\n[bold]Working (per field)[/]")
    for path, routing in field_plan.routings.items():
        console.print(f"\n[bold]{path}[/] [dim]— {routing.query}[/]")
        console.print(f"  match={routing.match} status={routing.status}")
        if routing.column_choice or routing.column_note:
            console.print(f"  [cyan]column_choice[/] {escape(routing.column_choice or 'none')}")
        if routing.column_note:
            console.print(f"  [cyan]column_note[/] {escape(routing.column_note)}")
        if routing.tool_choice:
            console.print(f"  [magenta]tool_choice[/] {routing.tool_choice}")
        if routing.tool_note:
            console.print(f"  [magenta]tool_note[/] {routing.tool_note}")
        for arguments in routing.tool_arguments:
            bound = ", ".join(f"{name}={value}" for name, value in arguments.items())
            console.print(f"  [magenta]tool_arguments[/] {escape(bound or 'the whole context')}")
        for name, note in routing.tool_argument_notes.items():
            console.print(f"  [magenta]tool_argument_notes[/] {escape(name)}: {escape(note)}")
        for reason in routing.mismatches:
            console.print(f"  [yellow]mismatches[/] {escape(reason)}")
        for note in routing.varies:
            console.print(f"  [dim]varies[/] {escape(note)}")
        if routing.unanswered_note:
            console.print(f"  [cyan]unanswered_note[/] {escape(routing.unanswered_note)}")
        if not routing.candidates and not routing.why_unanswered():
            console.print("  [dim]no candidates retrieved[/]")
        runs = iter(routing.tool_arguments)
        for rank, c in enumerate(routing.candidates, 1):
            mark = "[green]→[/]" if rank == 1 and routing.status == "routed" else " "
            where = escape(f"{c.resource or '—'}:{c.locator}")
            console.print(
                f"  {mark} {rank}. {where} "
                f"[dim]{c.kind} match={c.match or 'none'} score={c.score:.2f}[/]"
            )
            reason = routing.reason_for(c, next(runs, None) if c.kind == "tool" else None)
            if reason or c.kind != "quoted_span":    # a passage's reason is on its value
                console.print(f"       [dim]reason[/] {escape(reason or NO_REASON)}")
        for stated in routing.description_values:
            console.print(f"  [cyan]description_values[/] value={stated.value!r} "
                          f"confidence={stated.confidence}")
            for quote, citation in zip(stated.quotes, stated.citations):
                where = escape(citation) if citation else "[red]no source cited[/]"
                console.print(f"    [cyan]quotes[/] {quote!r}\n    [cyan]citations[/] {where}")
        for stated in routing.passage_values:
            console.print(f"  [cyan]passage_values[/] value={stated.value!r} "
                          f"confidence={stated.confidence}")
            console.print(f"    [cyan]because[/] {escape(stated.because or NO_REASON)}")
            if not stated.quotes:
                console.print("    [cyan]quotes[/] [red]no quote given[/]")
            for quote, citation in zip(stated.quotes, stated.citations):
                where = escape(citation) if citation else "[red]quote not found[/]"
                console.print(f"    [cyan]quotes[/] {quote!r}\n    [cyan]citations[/] {where}")


def print_record(record: MetadataRecord, console: Console) -> None:
    """The record itself: what each field came to, how well backed, and from where."""
    console.print("\n[bold]Record (what each field came to)[/]")
    console.print(f"{'field':<24}{'status':<12}{'assurance':<11}{'value':<34}citation",
                  style="dim")
    shared = {path: value for group in record.records.values()
              for path, value in group.shared.items()}
    for path, value in {**record.values, **shared}.items():
        console.print(
            f"{path:<24}{value.status:<12}{value.assurance:<11}"
            f"{escape(_short(value.value, 33)):<34}{escape(value.citation or '—')}",
            style=_STATUS_STYLE.get(value.status),
        )
    for group in record.records.values():
        _print_records(group, console)
    cov = record.coverage()
    console.print(
        f"\n[bold]filled:[/] {cov['filled']}/{cov['total']}, varies: {cov['varies']}, "
        f"by_assurance={cov['by_assurance']}, by_status={cov['by_status']}"
    )
    if record.gaps:
        console.print("\n[bold]gaps[/] [dim]— what the record cannot say, and why[/]")
        for gap in record.gaps:
            console.print(f"  [yellow]{gap.field}[/] — {gap.why}")


def _print_records(group, console: Console) -> None:
    """A repeating property's records, a line each: its fields' values side by side."""
    found = f", found in {group.found_in}" if group.found_in else ""
    console.print(f"\n[bold]{group.name}[/] — {len(group.records)} "
                  f"record{'' if len(group.records) == 1 else 's'}{found}")
    if group.note:
        console.print(f"  [dim]{group.note}[/]")
    for number, record in enumerate(group.records, 1):
        cells = []
        for path, value in record.items():
            if value.answered:
                assumed = " (assumed)" if value.support == "assumed" else ""
                cells.append(f"{path}={_short(value.value, 24)}{assumed}")
            elif value.status == "conflict":
                cells.append(f"{path}=[red]conflict[/]")
        where = (f" [dim]{escape(', '.join(group.sources[number - 1]))}[/]"
                 if number <= len(group.sources) else "")
        console.print(f"  #{number}{where}  " + ("  ".join(cells) or "[dim]no value[/]"))


def print_values(record: MetadataRecord, console: Console) -> None:
    """Each field's working: every value its sources offered, and why one was taken.

    Like the router's, this reads the artifact rather than instrumenting the run: a
    record keeps every value it considered, so nothing here is visible only in debug.
    """
    console.print("\n[bold]Working (per field)[/]")
    for path, value in record.values.items():
        console.print(f"\n[bold]{path}[/] [dim]— {value.status}[/]")
        if value.reason:
            console.print(f"  [cyan]reason[/] {value.reason}")
        if value.settled_by:
            console.print(f"  [cyan]settled_by[/] {value.settled_by}")
        if value.filled:
            console.print(
                f"  [green]→[/] {value.value!r} [dim]support={value.support} · "
                f"match={value.match} · assurance={value.assurance}[/]"
            )
            console.print(f"    [dim]citation={escape(value.citation)} · "
                          f"evidence={', '.join(value.evidence) or 'none'}[/]")
        others = [
            other for other in value.considered
            if not (value.filled and other.get("citation") == value.citation
                    and other.get("value") == value.value)
        ]
        if others:
            console.print("  [cyan]considered[/]")
        for other in others:
            note = other.get("why") or (
                f"support={other.get('support', '—')} · assurance={other.get('assurance', '—')}"
            )
            console.print(
                f"    {_short(other.get('value'), 40)} "
                f"[dim]citation={escape(str(other.get('citation', '—')))} · {escape(note)}[/]"
            )


#: The colour a row is printed in. The status word carries the meaning; the colour
#: only sorts a long table into filled, empty, and needing a look.
_STATUS_STYLE = {
    "filled": "green",
    "not_stated": "dim",
    "not_applicable": "dim",
    "varies": "yellow",
    "conflict": "red",
    "invalid": "red",
}


def _short(value, width: int) -> str:
    """A value on one line, cut to ``width`` — the table shows what it is, not all of it."""
    if value is None:
        return "—"
    flat = " ".join(str(value).split())
    return flat if len(flat) <= width else flat[: width - 1] + "…"


def save_plan(
    field_plan: FieldPlan, schema: str, console: Console, path: Path | None = None
) -> Path:
    """Write ``route``'s field plan, by default where ``extract`` looks for it.

    YAML, or JSON when ``path`` ends in ``.json``; ``extract --plan`` reads either. Kept
    out of ``run``: producing artifacts is a command-line act. An app driving the
    pipeline is trying inputs, not building outputs, and should not overwrite the saved
    plans on every click.
    """
    path = field_plan.save(Path(path) if path else plan_path(schema))
    console.print(f"\nWrote {path}.")
    return path


def save_artifact(artifact, console: Console, path: Path) -> Path:
    """Write a stage's artifact — a record, the lookups — where ``path`` says."""
    path = artifact.save(path)
    console.print(f"Wrote {path}.")
    return path


def print_lookups(lookups: ExternalLookups, console: Console) -> None:
    """What the registries said, field by field: what the field looks up, what the record
    states, what the registries give, and what the two came to."""
    console.print("\n[bold]External lookup (what the registries said)[/]")
    console.print(f"{'field':<24}{'outcome':<11}{'stated':<26}{'registries give':<26}identifier",
                  style="dim")
    for path, looked in lookups.fields.items():
        console.print(
            f"{path:<24}{looked.outcome:<11}{_short(looked.stated, 25):<26}"
            f"{_short(looked.found.value, 25):<26}"
            f"{', '.join(map(str, looked.identifier)) or '—'}",
            style=_OUTCOME_STYLE.get(looked.outcome),
        )
        if looked.note:
            console.print(f"  [dim]{looked.note}[/]")
    counts = lookups.coverage()["by_outcome"]
    console.print("\n[bold]outcomes:[/] " + (", ".join(
        f"{outcome} {count}" for outcome, count in counts.items()) or "no field looked up"))


#: The colour a lookup's row is printed in, as a record's is by its status.
_OUTCOME_STYLE = {
    "linked": "green", "added": "green", "confirmed": "green", "differs": "red",
    "several": "yellow", "not_found": "yellow", "not_made": "dim",
}

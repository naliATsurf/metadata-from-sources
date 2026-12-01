"""The whole path on every deposit in a folder, each result saved the moment it is made.

    <deposits>/<deposit>/…  →  <out>/<deposits>_results_<started>/<deposit>/<deposit>_<file>

A batch has a folder of its own, named after the deposits' folder and the time it
started. Each deposit's stages run in order — resolve, route, extract, external lookup
— and each stage's file is written as soon as the stage is done, the same file the app's
download holds (:mod:`metasource.result_files`), with ``<deposit>_run.json`` saying how
the stages so far went. The final record and its metadata are written last, so a
deposit whose ``<deposit>_record.json`` is there is done.

A batch stopped at any point — by hand, a crash, a lost connection — has lost at most
the stage it was in. Run again, it resumes: a deposit that is done is not run again, and
in one that is not, a stage whose file is there is read back rather than run. A deposit
that failed is recorded with its error, the batch goes on to the next, and a rerun tries
it again from its last saved stage. A deposit with no files is skipped, and so is one
with no table, which resolution could not take: neither is tried again, and neither
keeps the batch from finishing. Both are checked anew each run, so files added to one
are run.

Beside the deposits' folders, ``summary.csv`` holds a row per deposit, rewritten after
each one, and ``batch.json`` what the batch ran with: the deposits, the schema, the
settings profile and the run settings in force, the code's commit, and when it started
and finished. The run settings come from the profile alone, so a batch reruns as it ran.
"""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import time
import traceback
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from metasource.extract import (
    FilesChanged,
    MetadataRecord,
    PlanWithoutValues,
    UnjudgedRouting,
)
from metasource.extract.record import CONFLICT, NOT_APPLICABLE
from metasource.external_lookup import ExternalLookups, final_record
from metasource.external_lookup.result import LINKED
from metasource.llm_calls import count_llm_calls
from metasource.pipelines.catalog import resolve_directory
from metasource.pipelines.external_lookup import look_up
from metasource.pipelines.extraction import extract
from metasource.pipelines.models import (
    ModelCallFailed,
    build_arbiter,
    build_judges,
    build_readers,
    build_term_chooser,
)
from metasource.pipelines.routing import route
from metasource.old_saved_files import upgrade_batch
from metasource.result_files import (
    TIME_FORMAT,
    Artifact,
    catalog_artifact,
    dataset_file_name,
    described,
    extracted_artifact,
    filled,
    looked_up,
    lookups_artifact,
    metadata_artifact,
    plan_artifact,
    record_artifact,
    routed,
    run_artifact,
)
from metasource.router import FieldPlan, ResolvedBundle
from metasource.router.bundle import has_table
from metasource.run_settings import configured_runs

REPO = Path(__file__).resolve().parents[2]

#: Where a batch's folder is made when no ``out`` is given.
DEFAULT_OUT = REPO / "data" / "batch_results"

#: The batch's own files, beside its deposits' folders.
SUMMARY_FILE = "summary.csv"
BATCH_FILE = "batch.json"

#: What became of a deposit, in ``summary.csv``.
DONE = "done"
FAILED = "failed"
EMPTY = "empty"
NO_TABLE = "no table"
TO_DO = "to do"

#: What a deposit skipped is, rather than run: a batch with only these left has finished.
SKIPPED = (EMPTY, NO_TABLE)

SUMMARY_COLUMNS = (
    "deposit", "status", "fields", "filled", "not_applicable", "conflict", "gaps",
    "linked", "seconds", "llm_calls", "error",
)

#: Told each line of progress.
Tell = Callable[[str], None]

#: Why a deposit stops that its message says in full: a model call that failed, or a
#: stage refusing what it was handed. Anything else is shown with its traceback.
REFUSALS = (ModelCallFailed, FilesChanged, UnjudgedRouting, PlanWithoutValues)


# ---------------------------------------------------------------------------
# The batch and its folder
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Batch:
    """One batch: its folder, and what it runs with, as its ``batch.json`` says."""

    folder: Path
    deposits: Path
    schema: str
    settings: str

    @property
    def described(self) -> Dict[str, Any]:
        """What ``batch.json`` holds."""
        return _read_json(self.folder / BATCH_FILE)

    @property
    def done(self) -> bool:
        """Has every deposit been run to its final record, or skipped (:data:`SKIPPED`)?"""
        return bool(self.described.get("finished"))

    @classmethod
    def start(cls, deposits: Path, out: Path, schema: str, settings: str) -> "Batch":
        """A new batch, in a folder of its own under ``out``, named for when it started.

        ``batch.json`` says what it runs with: the deposits, the schema, the settings
        profile and the run settings it gives, the commit the code is at, and when the
        batch started.
        """
        started = datetime.now()
        folder = out / f"{deposits.name}_results_{started:{TIME_FORMAT}}"
        folder.mkdir(parents=True)
        _write(folder / BATCH_FILE, json.dumps({
            "deposits": str(deposits.resolve()),
            "schema": schema,
            "settings": settings,
            "runs": configured_runs(),
            "commits": [_commit()],
            "started": started.isoformat(timespec="seconds"),
            "finished": None,
        }, indent=1))
        return cls(folder, deposits.resolve(), schema, settings)

    @classmethod
    def latest(cls, deposits: Path, out: Path) -> Optional["Batch"]:
        """The last batch started under ``out`` on ``deposits``, or ``None``."""
        folders = sorted(out.glob(f"{deposits.name}_results_*")) if out.is_dir() else []
        for folder in reversed(folders):
            data = _read_json(folder / BATCH_FILE)
            data = upgrade_batch(data) if data else data
            if data and Path(data["deposits"]) == deposits.resolve():
                return cls(folder, deposits.resolve(), data["schema"], data["settings"])
        return None

    def resumed(self) -> None:
        """Note in ``batch.json`` the commit a resumed batch runs at, when the code has
        moved on since its last run."""
        data = self.described
        commit = _commit()
        if commit not in data["commits"]:
            data["commits"].append(commit)
            _write(self.folder / BATCH_FILE, json.dumps(data, indent=1))

    def deposit_folder(self, deposit: Path) -> Path:
        return self.folder / deposit.name

    def finish(self) -> None:
        """Note in ``batch.json`` when the batch finished."""
        data = self.described
        data["finished"] = datetime.now().isoformat(timespec="seconds")
        _write(self.folder / BATCH_FILE, json.dumps(data, indent=1))

    def zip(self) -> Path:
        """The batch folder zipped beside it, to deliver: ``<folder>.zip``, unzipping into
        a folder of the same name."""
        path = self.folder.with_name(f"{self.folder.name}.zip")
        part = path.with_name(f"{path.name}.part")
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(self.folder.rglob("*")):
                if file.is_file() and not file.name.endswith(".part"):
                    archive.write(file, file.relative_to(self.folder.parent))
        os.replace(part, path)
        return path


def deposits_in(folder: Path) -> List[Path]:
    """The deposits in ``folder``: its folders, by name, leaving out hidden ones."""
    return sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))


def is_empty(deposit: Path) -> bool:
    """Has the deposit no files, hidden ones aside?"""
    return not any(
        p.is_file() and not any(part.startswith(".") for part in p.relative_to(deposit).parts)
        for p in deposit.rglob("*")
    )


# ---------------------------------------------------------------------------
# One deposit
# ---------------------------------------------------------------------------


@dataclass
class DepositRun:
    """What a deposit's run has so far, and how each stage went (its ``run.json``)."""

    deposit: Path
    folder: Path
    stages: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def saved(cls, deposit: Path, batch: "Batch") -> "DepositRun":
        """``deposit``'s run in ``batch`` as its saved ``run.json`` has it, if any."""
        done = cls(deposit, batch.deposit_folder(deposit))
        done.stages = list(_read_json(done.path("run")).get("stages", []))
        return done

    def path(self, name: str) -> Path:
        return self.folder / dataset_file_name(self.deposit, f"{name}.json")

    def save(self, artifact: Artifact) -> None:
        _write(self.path(artifact.name), artifact.text("JSON"))

    def note_stage(self, stage: str, seconds: Optional[float], calls: Optional[int],
                   came_to: str) -> None:
        """Record how ``stage`` went, and save ``run.json`` with it."""
        self.stages = [s for s in self.stages if s["stage"] != stage]
        self.stages.append({"stage": stage, "seconds": seconds, "llm_calls": calls,
                            "came_to": came_to})
        self.save(run_artifact(self.metrics()))

    def metrics(self) -> Dict[str, Any]:
        """``run.json``: the model calls in all, and each stage's time, calls and outcome."""
        return {"llm_calls": sum(s["llm_calls"] or 0 for s in self.stages),
                "stages": self.stages}

    def stage_noted(self, stage: str) -> Optional[Dict[str, Any]]:
        return next((s for s in self.stages if s["stage"] == stage), None)

    @property
    def seconds(self) -> float:
        return sum(s["seconds"] or 0 for s in self.stages)


def run_deposit(deposit: Path, batch: Batch, tell: Tell) -> DepositRun:
    """Run ``deposit`` through the stages its saved files do not already hold, saving
    each stage's file as soon as the stage is done; the final record last.

    Each stage runs with the roles the settings profile in force turns on, on its
    models. An exception stops the deposit; what was saved before it stays.
    """
    runs = configured_runs()
    done = DepositRun.saved(deposit, batch)
    done.folder.mkdir(parents=True, exist_ok=True)

    def stage(name: str, artifact_name: str, load: Callable[[Path], Any],
              make: Callable[[], Any], artifact: Callable[[Any], Artifact],
              came_to: Callable[[Any], str]) -> Any:
        path = done.path(artifact_name)
        if path.is_file():
            result = load(path)
            if done.stage_noted(name) is None:
                done.note_stage(name, None, None, came_to(result))
            tell(f"{name}: read back from {path.name}")
            return result
        tell(f"{name} …")
        started = time.monotonic()
        with count_llm_calls() as counter:
            result = make()
        seconds = time.monotonic() - started
        done.save(artifact(result))
        done.note_stage(name, seconds, counter.calls, came_to(result))
        calls = f"{counter.calls} model call{'' if counter.calls == 1 else 's'}"
        tell(f"{name}: {came_to(result)} ({seconds:.0f} s, {calls})")
        return result

    resolved = stage(
        "resolve", "catalog", ResolvedBundle.load,
        lambda: resolve_directory(deposit, readers=build_readers(
            enabled=runs["resolve"]["llm"])),
        catalog_artifact, described,
    )
    field_plan = stage(
        "route", "plan", FieldPlan.load,
        lambda: route(resolved, batch.schema, judges=build_judges(
            enabled=runs["route"]["llm"], batch=runs["route"]["llm_batch"],
            workers=runs["route"]["llm_workers"])),
        plan_artifact, routed,
    )
    extracted = stage(
        "extract", "extracted", MetadataRecord.load,
        lambda: extract(field_plan, resolved, batch.schema, arbiter=build_arbiter(
            enabled=runs["extract"]["llm"]).arbiter),
        extracted_artifact, filled,
    )
    lookups = None
    if runs["external_lookup"]["run"]:
        lookups = stage(
            "external-lookup", "external_lookups", ExternalLookups.load,
            lambda: look_up(extracted, batch.schema, chooser=build_term_chooser(
                enabled=runs["external_lookup"]["llm"]).chooser),
            lookups_artifact, looked_up,
        )
    record = final_record(extracted, lookups)
    done.save(metadata_artifact(record))
    done.save(record_artifact(record))
    return done


# ---------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------


def summary_row(deposit: Path, status: str, done: Optional[DepositRun] = None,
                error: str = "") -> Dict[str, Any]:
    """A deposit's row in ``summary.csv``: what its final record holds, how many values
    the registries linked, and its time and model calls, from its saved files."""
    row: Dict[str, Any] = {"deposit": deposit.name, "status": status, "error": error}
    if done is None:
        return row
    row.update(seconds=round(done.seconds), llm_calls=done.metrics()["llm_calls"])
    record = _read_json(done.path("record")).get("coverage")
    if status == DONE and record:
        by_status = record.get("by_status", {})
        row.update(fields=record["total"], filled=record["filled"],
                   not_applicable=by_status.get(NOT_APPLICABLE, 0),
                   conflict=by_status.get(CONFLICT, 0), gaps=record["gaps"])
        lookups = _read_json(done.path("external_lookups")).get("coverage")
        if lookups:
            row["linked"] = lookups["by_outcome"].get(LINKED, 0)
    return row


def write_summary(batch: Batch, rows: Dict[str, Dict[str, Any]]) -> None:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=SUMMARY_COLUMNS)
    writer.writeheader()
    for row in rows.values():
        writer.writerow(row)
    _write(batch.folder / SUMMARY_FILE, out.getvalue())


# ---------------------------------------------------------------------------
# The batch, run
# ---------------------------------------------------------------------------


def run_batch(batch: Batch, tell: Tell) -> Dict[str, Dict[str, Any]]:
    """Run every deposit of ``batch`` not yet done, one after another, telling the
    progress; ``summary.csv`` is rewritten after each deposit.

    Returns the summary's rows, by deposit. The batch is marked finished in
    ``batch.json`` once every deposit is done or skipped (:data:`SKIPPED`).
    """
    deposits = deposits_in(batch.deposits)
    rows: Dict[str, Dict[str, Any]] = {}
    to_run: List[Path] = []
    for deposit in deposits:
        saved = DepositRun.saved(deposit, batch)
        if is_empty(deposit):
            rows[deposit.name] = summary_row(deposit, EMPTY)
        elif saved.path("record").is_file():
            rows[deposit.name] = summary_row(deposit, DONE, saved)
        elif not has_table(deposit):
            rows[deposit.name] = summary_row(deposit, NO_TABLE)
        else:
            rows[deposit.name] = summary_row(deposit, TO_DO)
            to_run.append(deposit)
    write_summary(batch, rows)
    count = {status: sum(1 for r in rows.values() if r["status"] == status)
             for status in (DONE, EMPTY, NO_TABLE)}
    tell(f"{len(deposits)} deposits: {count[DONE]} done, {count[EMPTY]} empty, "
         f"{count[NO_TABLE]} with no table, {len(to_run)} to run.")
    if count[NO_TABLE]:
        tell("No table, so not run: " + ", ".join(
            name for name, row in rows.items() if row["status"] == NO_TABLE))

    started = time.monotonic()
    for number, deposit in enumerate(to_run, 1):
        tell(f"[{number}/{len(to_run)}] {deposit.name}")
        try:
            done = run_deposit(deposit, batch, lambda line: tell(f"  {line}"))
            rows[deposit.name] = summary_row(deposit, DONE, done)
            tell(f"  done in {_duration(done.seconds)}")
        except Exception as error:     # one deposit's failure is not the batch's
            message = f"{type(error).__name__}: {error}"
            rows[deposit.name] = summary_row(deposit, FAILED, DepositRun.saved(deposit, batch),
                                             message.splitlines()[0])
            tell(f"  failed: {message}")
            if not isinstance(error, REFUSALS):
                tell("  " + traceback.format_exc().rstrip().replace("\n", "\n  "))
        write_summary(batch, rows)
        elapsed = time.monotonic() - started
        left = elapsed / number * (len(to_run) - number)
        tell(f"  {number} of {len(to_run)} deposits run, {_duration(elapsed)} so far"
             + (f", about {_duration(left)} left" if number < len(to_run) else ""))

    if all(row["status"] in (DONE, *SKIPPED) for row in rows.values()):
        batch.finish()
    return rows


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> None:
    """Write ``path`` whole or not at all: a batch stopped mid-write leaves the file as it
    was, never half of it."""
    part = path.with_name(f"{path.name}.part")
    part.write_text(text)
    os.replace(part, path)


def _read_json(path: Path) -> Dict[str, Any]:
    """A JSON file's content, or ``{}`` when there is none."""
    return json.loads(path.read_text()) if path.is_file() else {}


def _commit() -> Optional[str]:
    """The commit the code was run at, or ``None`` outside a git checkout."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True,
            check=True,
        ).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def _duration(seconds: float) -> str:
    """``1 h 4 min``, ``12 min``, ``40 s``."""
    minutes, seconds = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes else f"{seconds} s"

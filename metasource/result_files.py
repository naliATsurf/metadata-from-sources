"""The files a run's results are saved as: one per stage, named after the dataset.

The app's downloads and ``metasource batch`` both write through here, so a result saved
either way is the same file, and the Result viewer and the next command read it alike.

JSON and YAML hold an artifact whole. A CSV holds one table, so it holds the artifact's
main one — a row per column of the catalog, per field of the plan or a record, per
field looked up, per filled field of the metadata — with a cell that is itself a list or
an object written as JSON. JSON is what the commands and the Result viewer read back;
``extract --plan`` reads a YAML plan as well.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import yaml

FORMATS = ("JSON", "YAML", "CSV")
EXTENSIONS = {"JSON": "json", "YAML": "yaml", "CSV": "csv"}

#: How a time is written into a results folder's name: sortable, and a valid file name
#: everywhere.
TIME_FORMAT = "%Y-%m-%d_%H%M%S"


def dataset_file_name(dataset: Optional[Path], artifact: str) -> str:
    """A result file's name: the dataset it was made from, then what it holds.

    ``<dataset>_record.json`` rather than ``record.json``, so files saved from several
    datasets can be told apart and do not overwrite one another. Without a dataset — a
    run that failed before it had one — the artifact's own name.
    """
    return f"{dataset.name}_{artifact}" if dataset is not None and dataset.name else artifact


@dataclass(frozen=True)
class Artifact:
    """What a result file holds: a name, the whole of it, and its main table.

    Args:
        name: The file's name without its extension, before the dataset's.
        data: Builds the artifact as JSON-ready data; called only when it is wanted.
        table: The rows of the artifact's main table, taken from that data.
    """

    name: str
    data: Callable[[], Any]
    table: Callable[[Any], List[Dict[str, Any]]]

    def file_name(self, fmt: str) -> str:
        return f"{self.name}.{EXTENSIONS[fmt]}"

    def text(self, fmt: str) -> str:
        """The artifact written out in ``fmt``."""
        # Through JSON first, so a path or a tuple is written as a string or a list.
        data = json.loads(json.dumps(self.data(), default=str))
        if fmt == "JSON":
            return json.dumps(data, indent=1)
        if fmt == "YAML":
            return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
        return _csv(self.table(data))


def catalog_artifact(resolved: Any) -> Artifact:
    """A resolution: the catalog and the files it came from; as a table, its columns."""
    return Artifact("catalog", resolved.to_dict, lambda data: data["catalog"]["columns"])


def plan_artifact(field_plan: Any) -> Artifact:
    """A field plan; as a table, a row per field's routing."""
    return Artifact("plan", field_plan.to_dict, lambda data: list(data["routings"].values()))


def record_artifact(record: Any) -> Artifact:
    """The final record, each field's outcome; as a table, a row per field."""
    return Artifact("record", record.to_dict, lambda data: list(data["values"].values()))


def extracted_artifact(record: Any) -> Artifact:
    """What the files say: every value considered, and the evidence; as a table, a row
    per field."""
    return Artifact("extracted", record.to_dict, lambda data: list(data["values"].values()))


def lookups_artifact(lookups: Any) -> Artifact:
    """What the registries said; as a table, a row per field looked up."""
    return Artifact("external_lookups", lookups.to_dict,
                    lambda data: list(data["fields"].values()))


def metadata_artifact(record: Any) -> Artifact:
    """The filled fields and their values; as a table, a row per field."""
    return Artifact(
        "metadata", record.metadata,
        lambda data: [{"field": name, "value": value} for name, value in data.items()],
    )


def run_artifact(metrics: Dict[str, Any]) -> Artifact:
    """How a run went — its time and model calls, in all and by stage; as a table, a
    row per stage."""
    return Artifact("run", lambda: metrics, lambda data: data["stages"])


def run_artifacts(run: Any, metrics: Optional[Dict[str, Any]] = None) -> List[Artifact]:
    """Every file a run of the whole path saves.

    The catalog and the plan always — a run that stopped before reading values still
    resolved and routed — what the files say, the final record and its metadata when
    values were read, what the registries said when they were asked, and how the run
    went (:func:`run_metrics`) when ``metrics`` timed a stage.
    """
    artifacts = [catalog_artifact(run.resolved), plan_artifact(run.field_plan)]
    if run.extracted is not None:
        artifacts += [extracted_artifact(run.extracted), record_artifact(run.record),
                      metadata_artifact(run.record)]
    if run.lookups is not None:
        artifacts.append(lookups_artifact(run.lookups))
    if metrics and metrics.get("stages"):
        artifacts.append(run_artifact(metrics))
    return artifacts


# ---------------------------------------------------------------------------
# What each stage came to, in a line
# ---------------------------------------------------------------------------


def described(resolved: Any) -> str:
    """What resolution came to: ``10 of 16 columns described``."""
    columns = resolved.catalog.columns
    count = sum(1 for column in columns if column.resolved)
    return f"{count} of {len(columns)} columns described"


def routed(field_plan: Any) -> str:
    """What routing came to: ``21 of 61 fields have a source; 40 nothing can answer``."""
    coverage = field_plan.coverage()
    return (
        f"{coverage['routed']} of {coverage['total']} fields have a source; "
        f"{len(coverage['unanswered'])} nothing can answer"
    )


def filled(record: Any) -> str:
    """What extraction came to: ``16 of 61 fields filled``, with the fields varying over
    several values and those the arbiter settled."""
    coverage = record.coverage()
    settled = sum(1 for value in record.values.values() if value.settled_by == "arbiter")
    varies = coverage.get("varies", 0)
    return f"{coverage['filled']} of {coverage['total']} fields filled" + (
        f", {varies} varying over several values" if varies else ""
    ) + (
        f"; the arbiter settled {settled} that sources disagreed on" if settled else ""
    )


def looked_up(lookups: Any) -> str:
    """What the external lookup came to: ``4 fields looked up: linked 1, added 3``."""
    counts = lookups.coverage()["by_outcome"]
    return f"{len(lookups.fields)} fields looked up" + (
        ": " + ", ".join(f"{outcome.replace('_', ' ')} {count}"
                         for outcome, count in counts.items()) if counts else "")


#: What each stage of a run came to, in the words its progress line uses.
STAGE_OUTCOMES: Dict[str, Callable[[Any], str]] = {
    "resolve": lambda run: described(run.resolved),
    "route": lambda run: routed(run.field_plan),
    "extract": lambda run: filled(run.extracted) if run.extracted is not None else "not read",
    "external-lookup": lambda run: looked_up(run.lookups) if run.lookups else "not made",
}


def run_metrics(run: Any, llm_calls: int) -> Dict[str, Any]:
    """How ``run`` went — ``llm_calls`` in all, and each stage's time, model calls and
    what it came to — as the app shows it and a run's results save it
    (``<dataset>_run.json``)."""
    return {
        "llm_calls": llm_calls,
        "stages": [
            {
                "stage": stage,
                "seconds": seconds,
                "llm_calls": run.llm_calls.get(stage),
                "came_to": STAGE_OUTCOMES[stage](run) if stage in STAGE_OUTCOMES else "",
            }
            for stage, seconds in run.seconds.items()
        ],
    }


def _csv(rows: List[Dict[str, Any]]) -> str:
    """``rows`` as CSV: a column for every key any row has, in the order first met."""
    columns = list(dict.fromkeys(name for row in rows for name in row))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({name: _cell(row.get(name)) for name in columns})
    return out.getvalue()


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)

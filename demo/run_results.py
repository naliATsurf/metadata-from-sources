"""A run's results: saved as the run finishes, into the workspace's Results folder; and
found again, with the dataset they were made from.

The files follow one layout (:mod:`demo.workspace_folders`)::

    Results/  <dataset>/<dataset>_<time>/    <dataset>_record.json, _catalog.json, …

so two runs on one dataset are two folders beside each other, in the order they ran,
and no run's files are ever written over another's.

**A run names its dataset and standard by their place** (:func:`inputs_of`), in
``<dataset>_run.json``: the remote storage and the path in it, or the workspace's — not
the server's path, which is another from one session and one computer to the next. A
saved catalog names its files by the server's path all the same, as the library writes
it; :func:`dataset_of` finds where the dataset is now, and :func:`rebased` reads the
catalog's files from there.

**A dataset is known by its files' fingerprints, not by its path.** The catalog records
each file the run read, its size and the SHA-256 of its bytes. A place is only where to
look: the one the run names, then by the layout — ``Results/<dataset>/…`` is
``Datasets/<dataset>/`` — then any folder in the Datasets folder holding files of the
same names and sizes. A folder is the dataset when its files have the fingerprints; one
on a remote storage is checked against the storage first, so its copy in the workspace
is what the storage holds now. A reader is told when the dataset moved, changed, could
not be checked, or was found nowhere (:class:`DatasetFound`).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from demo import workspace, workspace_folders
from demo.components.folder_browser import Unreachable
from demo.components.sources import fingerprint_once
from demo.saved_storage import DATASETS, RESULTS, Place, StorageSetup
from demo.storage import MAX_FILES, StorageError, hidden
from metasource.result_files import TIME_FORMAT, dataset_file_name, run_artifacts

#: Where ``<dataset>_run.json`` keeps what the run was made from.
INPUTS = "inputs"


@dataclass(frozen=True)
class Saved:
    """Where a run's results were saved, as a reader is shown it; or why they were
    not. ``lasting`` is false for a session's own workspace, deleted at log-out."""

    where: str = ""
    problem: str = ""
    lasting: bool = True


def inputs_of(dataset: Path, standard: str) -> Dict[str, Any]:
    """The run's dataset and standard, by their place: a remote storage and the path in
    it, or the workspace and the path in it; a shipped standard by its name."""
    found: Dict[str, Any] = {}
    place = workspace_folders.place_of(dataset)
    if place is not None:
        found["dataset"] = {"name": Path(dataset).name, "storage": place.storage,
                            "path": place.path}
    if Path(standard).suffix.lower() in (".yaml", ".yml"):
        where = workspace_folders.place_of(workspace.REPO / standard)
        if where is not None:
            found["standard"] = {"name": Path(standard).stem, "storage": where.storage,
                                 "path": where.path}
    else:
        found["standard"] = {"name": standard}
    return found


def run_folder(dataset: Path, finished: datetime) -> str:
    """The folder a run's results go in, in the Results folder:
    ``<dataset>/<dataset>_<time>``."""
    name = Path(dataset).name or "results"
    return f"{name}/{name}_{finished:{TIME_FORMAT}}"


def save(run: Any, metrics: Dict[str, Any], finished: datetime) -> Saved:
    """Write the run's results into the workspace's Results folder, under the layout:
    on its remote storage, or in the workspace."""
    current = workspace_folders.setup()
    place = current.folders.get(RESULTS)
    if place is None:
        return Saved(problem="no Results folder is set")
    root = run.resolved.root
    files = {dataset_file_name(root, artifact.file_name("JSON")): artifact.text("JSON")
             for artifact in run_artifacts(run, metrics)}
    folder = "/".join(filter(None, [place.path.strip("/"), run_folder(root, finished)]))
    where = Place(place.storage, folder)
    if place.storage:
        storage = current.storage(place.storage)
        if storage is None:
            return Saved(problem=f"the storage {place.storage!r} is no longer connected")
        try:
            with workspace_folders.client_for(storage) as client:
                for name, text in files.items():
                    client.upload(text.encode(), f"{folder}/{name}")
        except StorageError as problem:
            return Saved(problem=str(problem))
        return Saved(workspace_folders.said(where))
    local = workspace_folders.local_path(where)
    try:
        local.mkdir(parents=True, exist_ok=False)
        for name, text in files.items():
            (local / name).write_text(text)
    except OSError as problem:
        return Saved(problem=f"they could not be written: {problem}")
    return Saved(workspace_folders.said(where), lasting=not workspace.per_session())


@dataclass(frozen=True)
class DatasetFound:
    """Where the dataset a result was made from is now, ``None`` when it is nowhere;
    and what a reader is told: ``note`` when it moved, changed since, or could not be
    checked against its storage, a ``warning`` unless it only moved."""

    path: Optional[Path] = None
    note: str = ""
    warning: bool = False


def dataset_of(results: Optional[Path], run: Optional[Dict[str, Any]],
               catalog: Optional[Dict[str, Any]]) -> DatasetFound:
    """Where the dataset the results in ``results`` were made from is now: the folder
    whose files have the fingerprints the catalog recorded, looked for where
    ``<dataset>_run.json`` names it, by the layout, then anywhere in the Datasets folder;
    else where the catalog says, when it is there. Results sent from the reader's
    computer have no ``results`` folder here. A result saved before fingerprints were
    recorded takes the first of those places that is there."""
    current = workspace_folders.setup()
    prints = _relative_prints(catalog)
    named = _named_place(run, current)
    places = list(dict.fromkeys(p for p in (named, _by_layout(results, current)) if p))
    fallback: Optional[Tuple[Path, Place, int]] = None
    for place in places:
        path, unchecked = _checked(place)
        if path is None:
            continue
        same = _matching(path, prints)
        if same == len(prints):
            moved = named is not None and place != named
            return DatasetFound(path, unchecked or (
                f"The dataset this run read is now at {workspace_folders.said(place)}."
                if moved else ""), warning=bool(unchecked))
        fallback = fallback or (path, place, same)
    for place in _searched(current, prints, tried=places):
        path, unchecked = _checked(place)
        if path is not None and _matching(path, prints) == len(prints):
            return DatasetFound(path, unchecked or (
                f"The dataset this run read is now at {workspace_folders.said(place)}."),
                warning=bool(unchecked))
    root = Path(str((catalog or {}).get("root") or ""))
    if str(root) not in ("", ".") and root.is_dir() \
            and (fallback is None or _matching(root, prints) == len(prints)):
        return DatasetFound(root)
    if fallback is not None:
        path, place, same = fallback
        changed = ("The file this run read changed since, or is gone" if len(prints) == 1
                   else f"{len(prints) - same} of the {len(prints)} files this run read "
                        "changed since, or are gone")
        return DatasetFound(path, f"{changed} from {workspace_folders.said(place)}.",
                            warning=True)
    where = f", at {workspace_folders.said(named)} nor" if named else ","
    return DatasetFound(None, (
        f"The dataset this run read was not found{where} anywhere in the Datasets "
        "folder."), warning=True)


def _relative_prints(catalog: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """The fingerprint of each file the catalog's run read, by its path in the dataset;
    none for a catalog saved before fingerprints were recorded."""
    if not catalog or not catalog.get("root"):
        return {}
    root = Path(str(catalog["root"]))
    found = {}
    for path, print_ in (catalog.get("fingerprints") or {}).items():
        try:
            found[Path(path).relative_to(root).as_posix()] = str(print_)
        except ValueError:
            continue
    return found


def _named_place(run: Optional[Dict[str, Any]], current: StorageSetup) -> Optional[Place]:
    """The place ``<dataset>_run.json`` names the dataset by, when its storage is still
    connected."""
    named = ((run or {}).get(INPUTS) or {}).get("dataset") or {}
    if named.get("storage") is None or "path" not in named:
        return None
    place = Place(str(named.get("storage") or ""), str(named.get("path") or ""))
    return place if not place.storage or current.storage(place.storage) else None


def _by_layout(results: Optional[Path], current: StorageSetup) -> Optional[Place]:
    """The Datasets folder's folder of the name the results are under:
    ``Results/<dataset>/…`` is ``Datasets/<dataset>/``."""
    datasets, results_place = current.folders.get(DATASETS), current.folders.get(RESULTS)
    found_in = workspace_folders.place_of(results) if results is not None else None
    if datasets is None or found_in is None or results_place is None \
            or found_in.storage != results_place.storage:
        return None
    top = PurePosixPath(results_place.path.strip("/")).parts if results_place.path.strip("/") else ()
    parts = PurePosixPath(found_in.path).parts
    if parts[:len(top)] != top or len(parts) <= len(top):
        return None
    return Place(datasets.storage,
                 "/".join(filter(None, [datasets.path.strip("/"), parts[len(top)]])))


def _checked(place: Place) -> Tuple[Optional[Path], str]:
    """``place`` in the workspace, when it is there: on a remote storage, checked
    against the storage first, its copy fetched again, only what changed, or deleted
    when it is no longer there. When the storage cannot be reached, the copy fetched
    before, with a note saying so."""
    path = workspace_folders.local_path(place)
    if not place.storage:
        return (path if path.is_dir() else None), ""
    try:
        workspace_folders.browsed().bring(path)
    except workspace_folders.Gone:
        return None, ""
    except Unreachable as problem:
        if not workspace_folders.has_copy(path):
            return None, ""
        return path, (f"{place.storage} could not be reached, so the dataset is the copy "
                      f"fetched before. {problem}")
    return path, ""


def _matching(folder: Path, prints: Dict[str, str]) -> int:
    """How many of the files ``prints`` names are in ``folder`` with their fingerprint:
    their size first, which costs nothing, then their bytes."""
    same = 0
    for name, print_ in prints.items():
        path = folder / name
        try:
            stat = path.stat()
        except OSError:
            continue
        if print_.split(":", 1)[0] == str(stat.st_size) \
                and fingerprint_once(str(path), stat.st_size, stat.st_mtime_ns) == print_:
            same += 1
    return same


def _searched(current: StorageSetup, prints: Dict[str, str], *,
              tried: List[Place]) -> List[Place]:
    """The folders in the Datasets folder holding every file ``prints`` names, with its
    size, under the same path in the folder: where a dataset moved or renamed in the
    Datasets folder is now. Found by a listing, nothing fetched."""
    datasets = current.folders.get(DATASETS)
    if not prints or datasets is None:
        return []
    counts: Counter = Counter()
    for path, size in _files_in(current, datasets):
        parts = PurePosixPath(path).parts
        for name, print_ in prints.items():
            inside = PurePosixPath(name).parts
            if parts[-len(inside):] == inside and print_.split(":", 1)[0] == str(size):
                counts["/".join(parts[:-len(inside)])] += 1
    found = [Place(datasets.storage, folder) for folder, count in counts.most_common()
             if count == len(prints)]
    return [place for place in found if place not in tried][:3]


def _files_in(current: StorageSetup, place: Place) -> List[Tuple[str, int]]:
    """Each file under ``place``, by its path from the storage's top, or the
    workspace's, with its size; none when it cannot be listed."""
    if place.storage:
        storage = current.storage(place.storage)
        if storage is None:
            return []
        try:
            with st.spinner(f"Listing files in {storage.name}…"), \
                    workspace_folders.client_for(storage) as client:
                return [(f.path, f.size) for f in client.files(place.path)]
        except StorageError:
            return []
    root, files = workspace.root().resolve(), []
    for path in workspace_folders.local_path(place).rglob("*"):
        inside = path.relative_to(root).parts
        # What is fetched from a remote storage is the storage's, not the workspace's.
        if inside[0] == workspace.REMOTE or hidden("/".join(inside)) or not path.is_file():
            continue
        files.append(("/".join(inside), path.stat().st_size))
        if len(files) >= MAX_FILES:
            break
    return files


def rebased(catalog: Optional[Dict[str, Any]], dataset: Optional[Path]) -> Optional[Dict[str, Any]]:
    """``catalog`` with its files read from ``dataset``, where the dataset is now: each
    path under the catalog's own root moved under ``dataset``, its fingerprints with
    them. As it was without one."""
    if not catalog or dataset is None or not catalog.get("root"):
        return catalog
    old = Path(str(catalog["root"]))

    def moved(path: Any) -> str:
        try:
            return str(dataset / Path(str(path)).relative_to(old))
        except ValueError:
            return str(path)

    prints = catalog.get("fingerprints")
    return {**catalog, "root": str(dataset),
            **{kind: [moved(path) for path in catalog.get(kind) or []]
               for kind in ("tables", "codebooks", "documents") if kind in catalog},
            **({"fingerprints": {moved(path): print_ for path, print_ in prints.items()}}
               if isinstance(prints, dict) else {})}

"""Open the results of a run saved earlier and read them, rather than their JSON.

A run's results are saved two ways: **Download results** on the Pipeline page, a zip of
the final record and its metadata, and each stage's file — the catalog, the plan, what
the files say, what the registries said — each named after the dataset
(``<dataset>_record.json`` and so on); and ``metasource extract`` and ``metasource
external-lookup``, which write theirs to ``data/sample_output`` unless told otherwise. Either way it is JSON, which keeps
everything and is hard for a person to read.

So the page shows them as the Pipeline page shows a run's
(:mod:`demo.components.result_tabs`): a tab per file, each as a reader of the run needs
it, and the file as saved a button away — below the summary the Pipeline page gives a run: where the record's fields
ended and how well backed, and how the run went, its time, model calls and stages
(``<dataset>_run.json``) (:func:`~demo.components.run_metrics.render_run_metrics`).

A run is picked rather than a file: a run's results are kept together, a folder per
run, so a folder holds one record, and the other files are those saved beside it under
the same dataset's name; a tab whose file is not there says so. A folder holding more
than one record shows the newest, and says so.

One list offers every run (**Result**): those in the workspace's Results folder
(:mod:`demo.workspace_folders`) — on a remote storage listed by its record's name and
fetched once it is picked — or, with none set, under ``data/sample_output`` run
locally and in the workspace on a server; a run another page opened here; and each
folder sent from the reader's computer with **Open from your computer**, in the
browser's folder dialog. A folder from the reader's computer is read in memory, for
the session only: nothing of it is written on the server, so it is the same whether
the app runs on that computer or elsewhere. It may hold one run's results or folders
of several, each offered by its name.

The dataset a run was made from is found where it is now (:mod:`demo.run_results`), so
the sources its tabs show are read from there.
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import streamlit as st

from demo import navigation, run_results, workspace, workspace_folders
from demo.components import bundle_controls
from demo.components.bundle_controls import REPO, bundle_label
from demo.saved_storage import RESULTS
from demo.components.kept_values import choose, keep, starting, starting_index
from demo.components.result_tabs import TABS, render_result_tabs
from demo.components.run_metrics import render_run_metrics
from metasource.cli.display import OUT
from metasource.extract import MetadataRecord
from metasource.old_saved_files import with_schema_key

KEY = "result_viewer"
TITLE = "Result viewer"

#: The folder results are looked for under at first, run locally: where ``metasource
#: extract`` saves a record unless told otherwise, and a run's downloads are kept, a
#: folder per dataset. In a session's own workspace, the workspace itself.
RESULTS_ROOT = OUT

#: How a record's file name ends when the files of its run are saved beside it.
_RECORD_SUFFIX = "record.json"

#: How the extraction's own record is named beside the final one: a stage's file,
#: shown in its tab, never picked as the run's record.
_EXTRACTED_SUFFIX = "extracted.json"

#: The file saved beside them that says how the run went, by its name.
RUN = "run"

#: The result picked; a run another page opened here, offered beside the Results
#: folder's; and one picked in a dialog, handed to the list before it is drawn, as a
#: list on the page cannot be set from a dialog over it.
PICKED, OPENED, _PICK_NEXT = f"{KEY}.result", f"{KEY}.opened", f"{KEY}.pick_next"

#: How a folder sent from the reader's computer is told apart in the list.
SENT = "sent:"

#: Whether the dialog to open results from the reader's computer is open.
_SENDING = f"{KEY}.sending"

#: The folder sent from the reader's computer is shown by its results, in the Result
#: list, not file by file: a folder of several runs would list every file of each. The
#: uploader has no option for it, so its files are hidden by the class Streamlit gives
#: the keyed widget; the button that adds another folder stays.
_UPLOAD_KEY = f"{KEY}.upload"
_HIDE_UPLOADED_FILES = (
    '<style>[class*="st-key-' + re.sub(r"[^a-zA-Z0-9_-]", "-", _UPLOAD_KEY) + '"]'
    + ' [data-testid="stFileChips"] div:has(> [data-testid="stFileChip"])'
    " { display: none; }</style>"
)

#: The files sent from the reader's computer, read, by their path; and the uploads
#: already read, by their id. Kept in the session apart from the uploader, which
#: Streamlit empties whenever its page is not showing, so they outlast moving between
#: pages — until the session ends, or the reader clears them.
UPLOADED = f"{KEY}.uploaded"
_UPLOADED_IDS = f"{KEY}.uploaded_ids"

#: The result last opened, and where the dataset it was made from was found then.
_DATASET = f"{KEY}.dataset"

#: Bumped to give the uploader a new key, which is the only way to empty it.
_UPLOADER_ROUND = f"{KEY}.upload_round"


def open_on(folder: Path) -> None:
    """Show the run saved in ``folder``, switching to this page — another page's way in."""
    opened = bundle_controls.in_repo(folder)
    choose(OPENED, opened)
    choose(PICKED, opened)
    navigation.go_to("results")


@dataclass(frozen=True)
class _Result:
    """A run's results the list offers: a folder in the workspace, or fetched to it from
    a remote storage; or a folder sent from the reader's computer, by its path among
    the files sent."""

    label: str
    folder: Optional[Path] = None
    sent: str = ""


def main() -> None:
    """Render the page: the run picked, among those in the Results folder and those sent
    from the reader's computer, and its results, a tab each."""
    # Wide: a run's folder is named with the path it is in, which a narrow list cuts off.
    where, _ = st.columns([2, 1])
    with where:
        found, nowhere = _results()
        picked = _pick(found)
        _from_your_computer()
        if picked is None:
            st.info(f"No result in {nowhere}.")
            return
    result = found[picked]
    if result.sent:
        read = st.session_state.get(UPLOADED, {})
        records = result_folders(read)[result.sent]
        if len(records) > 1:
            st.caption(f"{len(records)} records here; showing `{PurePosixPath(records[0]).name}`.")
        show_result(read, records[0])
        return
    problem = workspace_folders.ready(result.folder, picked_by=PICKED)
    if problem:
        st.error(problem)
        return
    folder = result.folder
    path = _record_in(folder)
    if path is None:
        return
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError) as problem:
        # Listed a moment ago, so it was a record then: changed or removed since.
        st.error(f"`{path.name}` could not be read. {problem}")
        return
    beside = files_beside(path)
    saved, dataset = _with_dataset({name: _read(file) for name, file in beside.items()},
                                   folder, opened=str(folder))
    _render_summary(record, saved.get(RUN))
    _render_dataset(dataset)
    render_result_tabs(
        {"record": record, **saved}, key=KEY,
        missing=lambda name: _missing(
            name, beside[name].name if name in beside else None,
            found=name in beside and beside[name].exists(),
        ),
        file_names={"record": path.name, **{name: file.name for name, file in beside.items()}},
    )


def _results() -> tuple[dict[str, _Result], str]:
    """The runs the list offers, by option: those in the Results folder — on a remote
    storage as it lists them, in the workspace every folder under it holding a record;
    without one set, under the folder the app saves into, or the workspace — a run
    another page opened here, and every folder sent from the reader's computer. With
    them, where the list looked, as the page says it when it finds none."""
    place = workspace_folders.setup().folders.get(RESULTS)
    listed = workspace_folders.in_folder(RESULTS)
    if listed is not None and listed.problem:
        st.warning(listed.problem)
    if place is not None:
        top, nowhere = workspace_folders.local_path(place), workspace_folders.said(place)
    else:
        top = RESULTS_ROOT if workspace.offered(RESULTS_ROOT) else workspace.root()
        nowhere = f"`{workspace.shown(top)}`"
    folders = list(listed.items) if listed is not None else record_folders(top)
    found = {bundle_controls.in_repo(folder): _Result(_named(folder, top), folder=folder)
             for folder in folders}
    opened = starting(OPENED, None)
    if (opened and opened not in found and workspace.offered(REPO / opened)
            and (REPO / opened).is_dir()):
        found[opened] = _Result(bundle_label(opened), folder=REPO / opened)
    for sent in result_folders(st.session_state.get(UPLOADED, {})):
        found[SENT + sent] = _Result(f"💻 {bundle_label(sent)}", sent=sent)
    return found, nowhere


def _named(folder: Path, top: Path) -> str:
    """A run's folder as the list names it: its own name, then where it is under the
    folder the list looks in; ☁ when it is on a remote storage."""
    try:
        inside = Path(folder).resolve().relative_to(Path(top).resolve())
    except ValueError:
        return bundle_label(bundle_controls.in_repo(folder))
    named = (Path(top).name if inside == Path(".") else
             inside.name if inside.parent == Path(".") else f"{inside.name} · {inside.parent}")
    return f"☁ {named}" if workspace_folders.from_remote(str(folder)) else named


def _pick(found: dict[str, _Result]) -> Optional[str]:
    """The run picked, among ``found``; ``None`` when there is none. One picked in the
    dialog is set through the list's own state, so the browser shows it too."""
    options = list(found)
    pending = st.session_state.pop(_PICK_NEXT, None)
    told = pending in options
    if told:
        keep(PICKED, pending)
        st.session_state[PICKED] = pending
    if not options:
        return None
    return keep(PICKED, st.selectbox(
        "Result", options, index=0 if told else starting_index(PICKED, options, options[0]) or 0,
        key=PICKED, format_func=lambda option: found[option].label,
        help=f"Each run's results in the Results folder, and those opened from your "
             f"computer: {len(options)}.",
    ))


def _from_your_computer() -> None:
    """**Open from your computer**, and its dialog: a folder of a run's results on the
    reader's computer, picked in the list once it is sent."""
    if st.button("Open from your computer", key=f"{KEY}.send", icon=":material/upload_file:",
                 help="A run's results on your computer, as Download results saves them, "
                      "unzipped: one run's folder, or a folder of several. Read for this "
                      "session only, never saved on the server."):
        st.session_state[_SENDING] = True
    if st.session_state.get(_SENDING):
        _send()


def _close_sending() -> None:
    st.session_state[_SENDING] = False


@st.dialog("Open from your computer", width="large", on_dismiss=_close_sending)
def _send() -> None:
    before = set(result_folders(st.session_state.get(UPLOADED, {})))
    read = _uploaded_results()
    new = [sent for sent in result_folders(read) if sent not in before]
    if new:
        st.session_state[_PICK_NEXT] = SENT + new[0]
        _close_sending()
        st.rerun()
    if read and not result_folders(read):
        st.info("No result in what was sent.")


def _uploaded_results() -> dict[str, Any]:
    """The uploader, and every file sent through it this session, read: what it holds
    now added to what it held before the reader last left the page."""
    st.html(_HIDE_UPLOADED_FILES)
    round_ = st.session_state.get(_UPLOADER_ROUND, 0)
    chosen = st.file_uploader(
        "Folder", accept_multiple_files="directory", type=["json"],
        key=f"{_UPLOAD_KEY}.{round_}",
        help="Choose the folder in your computer's dialog: one run's results, or a "
             "folder of several. Its files are read for this session only, kept while "
             "you move between pages, and never saved on the server. **+** adds "
             "another folder.",
    )
    read = st.session_state.setdefault(UPLOADED, {})
    seen = st.session_state.setdefault(_UPLOADED_IDS, set())
    new = [file for file in chosen or [] if file.file_id not in seen]
    read.update(read_files((file.name, file.getvalue()) for file in new))
    seen.update(file.file_id for file in new)
    if read and st.button("Clear uploaded results", type="tertiary", key=f"{KEY}.clear",
                          icon=":material/delete:",
                          help="Forget every folder sent from your computer."):
        for key in (UPLOADED, _UPLOADED_IDS):
            st.session_state.pop(key, None)
        st.session_state[_UPLOADER_ROUND] = round_ + 1
        st.rerun()
    return read


def read_files(files: Iterable[tuple[str, bytes]]) -> dict[str, Any]:
    """Files sent from the reader's computer, each read as JSON, by its path in the
    folder chosen — the browser sends ``chosen/run/x_record.json``; ``None`` for one
    that is not JSON."""
    read: dict[str, Any] = {}
    for name, content in files:
        try:
            read[name] = json.loads(content)
        except ValueError:
            read[name] = None
    return read


def result_folders(read: dict[str, Any]) -> dict[str, list[str]]:
    """The folders among files sent from the reader's computer that hold a run's results,
    each with the records in it, sorted: the folder chosen itself, and every folder in
    it, so a folder of several runs offers each."""
    folders: dict[str, list[str]] = {}
    for path in sorted(read):
        if is_record(read[path]) and not path.endswith(_EXTRACTED_SUFFIX):
            folders.setdefault(str(PurePosixPath(path).parent), []).append(path)
    return folders


def show_result(read: dict[str, Any], record: str) -> None:
    """The run of ``record``, among files sent from the reader's computer, as a saved
    folder is shown: the summary, and the files of its run beside it under the same
    dataset's name."""
    path = PurePosixPath(record)
    dataset = path.name.removesuffix(_RECORD_SUFFIX) if path.name.endswith(_RECORD_SUFFIX) else None
    beside = ({kind: str(path.with_name(f"{dataset}{kind}.json"))
               for kind in [*TABS, RUN] if kind != "record"}
              if dataset is not None else {})
    saved, dataset = _with_dataset({kind: read.get(file) for kind, file in beside.items()},
                                   None, opened=f"{SENT}{record}")
    _render_summary(read[record], saved.get(RUN))
    _render_dataset(dataset)
    render_result_tabs(
        {"record": read[record], **saved}, key=KEY,
        missing=lambda kind: _missing(
            kind, PurePosixPath(beside[kind]).name if kind in beside else None,
            found=beside.get(kind) in read,
        ),
        file_names={"record": path.name,
                    **{kind: PurePosixPath(file).name for kind, file in beside.items()}},
    )


def _with_dataset(saved: dict[str, Any], folder: Optional[Path], *,
                  opened: str) -> tuple[dict[str, Any], Optional[run_results.DatasetFound]]:
    """A run's files, its catalog reading the dataset from where it is now
    (:func:`demo.run_results.dataset_of`), so its sources are found there; and what was
    found. Looked for once each time a result is ``opened``, not on every click in it:
    looking checks a remote storage."""
    catalog = saved.get("catalog")
    if not isinstance(catalog, dict):
        return saved, None
    kept = st.session_state.get(_DATASET)
    if kept is None or kept[0] != opened:
        run = saved.get(RUN) if isinstance(saved.get(RUN), dict) else None
        kept = (opened, run_results.dataset_of(folder, run, catalog))
        st.session_state[_DATASET] = kept
    found = kept[1]
    return {**saved, "catalog": run_results.rebased(catalog, found.path)}, found


def _render_dataset(found: Optional[run_results.DatasetFound]) -> None:
    """Where the dataset the run read is, when it is not simply where the run read it."""
    if found is None or not found.note:
        return
    if found.warning:
        st.warning(found.note, icon=":material/search_off:" if found.path is None
                   else ":material/history:")
    else:
        st.info(found.note, icon=":material/drive_file_move:")


def _render_summary(record: dict[str, Any], run: Optional[Any]) -> None:
    """Where the record's fields ended and how well backed, and how the run went when
    its ``<dataset>_run.json`` is beside it — the summary the Pipeline page gave the run
    (:mod:`demo.components.run_metrics`)."""
    try:
        read = MetadataRecord.from_dict(record)
    except (KeyError, TypeError, ValueError, AttributeError):
        # A record whose fields cannot be read back still has its tabs to show.
        read = None
    render_run_metrics(run if isinstance(run, dict) else None, read)


def files_beside(record: Path) -> dict[str, Path]:
    """Where the other files of ``record``'s run are saved, by name: beside it, under
    its dataset's name — ``x_plan.json`` and ``x_run.json`` beside ``x_record.json``.
    None for a record saved under another name."""
    if not record.name.endswith(_RECORD_SUFFIX):
        return {}
    dataset = record.name.removesuffix(_RECORD_SUFFIX)
    return {
        name: record.with_name(f"{dataset}{name}.json")
        for name in [*TABS, RUN] if name != "record"
    }


def _read(path: Path) -> Optional[Any]:
    """``path`` read as JSON; ``None`` when it is not there or is not JSON."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _missing(name: str, file_name: Optional[str], *, found: bool) -> str:
    """Why the run's ``name`` file is not shown: it has no name to be found under, it is
    not there (``found``), or it is not JSON."""
    if file_name is None:
        return (
            f"Only a record saved as `<dataset>_record.json`, as **Download results** "
            f"saves it, has its {TABS[name].lower()} found beside it."
        )
    if not found:
        return f"There is no `{file_name}` beside the record."
    return f"`{file_name}` could not be read as JSON."


def record_folders(root: Path) -> list[Path]:
    """``root`` and every folder under it holding a record, sorted; hidden folders are
    left out."""
    if not root.is_dir():
        return []
    folders = [root, *sorted(
        path for path in root.rglob("*")
        if path.is_dir() and not any(part.startswith(".") for part in path.relative_to(root).parts)
    )]
    return [folder for folder in folders if saved_records(folder)]


def _record_in(folder: Path) -> Path | None:
    """The record in ``folder`` — the newest, should it hold more than one — or
    ``None`` when there is none."""
    if not folder.is_dir():
        st.warning(f"There is no folder `{workspace.shown(folder)}`.")
        return None
    records = saved_records(folder)
    if not records:
        st.info(f"No saved record in `{workspace.shown(folder)}`.")
        return None
    if len(records) > 1:
        st.caption(f"{len(records)} records here; showing the newest, `{records[0].name}`.")
    return records[0]


def saved_records(folder: Path) -> list[Path]:
    """The records directly in ``folder``, newest first.

    A file is a record when it is JSON naming a schema and holding its values, which
    is what both ways of saving one write; any other file in the folder is passed over,
    and so is the extraction's own record beside a final one.
    """
    found = [
        path for path in folder.glob("*.json")
        if path.is_file() and not path.name.endswith(_EXTRACTED_SUFFIX)
        and _is_record(str(path), path.stat().st_mtime_ns)
    ]
    return sorted(found, key=lambda path: path.stat().st_mtime_ns, reverse=True)


@st.cache_data(show_spinner=False)
def _is_record(path: str, mtime: int) -> bool:
    """Whether ``path`` holds a record; ``mtime`` only keys the cache."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return False
    return is_record(data)


def is_record(data: Any) -> bool:
    """Whether ``data``, a file read as JSON, is a record: it names a schema and holds
    its values."""
    return (
        isinstance(data, dict) and "schema" in with_schema_key(data)
        and isinstance(data.get("values"), dict)
    )


if __name__ == "__main__":
    main()

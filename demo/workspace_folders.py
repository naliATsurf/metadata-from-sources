"""The workspace's three folders — Datasets, Standards, Results — as every page reads
them, and the remote storage they are on; and the workspace's folders as **Browse…**
walks them, each remote storage's among them.

A researcher sets, on Data storage, where the workspace's datasets, standards and
results are (:mod:`demo.saved_storage`): each a folder on one of their remote storages,
or in the workspace itself. What a remote one holds is listed by name only
(:func:`in_folder`), and offered where it is picked, beside what is already in the
workspace: a dataset in the dataset pickers, a standard in the standard pickers, a
result in the Result viewer. Nothing is copied until one is picked: then that one, and
only it, is fetched (:func:`ready`) into the workspace, under ``remote/<storage>/`` at
the same path, again only what changed since it was last fetched.

**The copy is a cache, and the storage what is true.** Each time one is picked, and
before a run reads it, the copy is checked against the storage: what changed there is
fetched, what is gone there is gone from the copy. One no longer in the storage, moved
or deleted, is not used (:class:`Gone`). When the storage cannot be reached, the copy
fetched before is used, and the page says it could not be checked.

The folders follow one layout, so a result always finds what it was made from::

    Datasets/   [<group>/]<dataset>/                        one folder per dataset
    Standards/  <standard>.yaml
    Results/    <dataset>/<dataset>_<YYYY-MM-DD_HHMM>/      one folder per run

Every folder in Datasets is a dataset, but a group: a folder with no table directly in
it and folders in it, each a dataset (``Datasets/<group>/<dataset>/``). The Datasets
folder itself is a dataset when a table is directly in it. A dataset's own files are
read, not those in folders in it. A YAML file in Standards, or in a folder in it, is a
standard; a folder in Results holding a ``<dataset>_record.json`` is a run's results.
"""

from __future__ import annotations

import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import (
    Callable,
    Dict,
    List,
    MutableMapping,
    MutableSet,
    Optional,
    Tuple,
)

import streamlit as st

from demo import workspace
from demo.components.folder_browser import LocalFolders, Unreachable
from demo.components.login_status import logged_in_user
from demo.nextcloud import ShareClient, share_of
from demo.s3 import S3Bucket
from demo.saved_storage import (
    DATASETS,
    RESULTS,
    S3,
    STANDARDS,
    Place,
    RemoteStorage,
    SetupUnreadable,
    StorageSetup,
    setup_store_for,
)
from demo.storage import (
    NotThere,
    RemoteFile,
    StorageClient,
    StorageError,
    fetch,
    fetch_file,
)
from demo.uploads import folder_name, limit_bytes
from metasource.context.registry import is_table
from metasource.context.workbook import WORKBOOK_SUFFIXES

#: Where a session keeps what it last listed of a storage's folders, by storage and
#: folder, so a dialog's reruns do not ask again; and for how many seconds.
_LISTED = "workspace_folders.listed"
_FRESH_FOR = 60.0

#: Where a session keeps what each workspace folder holds, and for how many seconds:
#: every page that offers a dataset, a standard or a result asks.
_CONTENTS = "workspace_folders.contents"
_CONTENTS_FRESH_FOR = 300.0

#: The paths this session fetched, so a page's reruns do not fetch them again; and
#: those whose storage could not be reached when they were checked, with what to say.
_FETCHED = "workspace_folders.fetched"
_UNCHECKED = "workspace_folders.unchecked"

#: Where a picker notes the path it last had checked against its storage.
_CHECKED = "{}.checked_against_storage"


class Gone(Unreachable):
    """A folder or file no longer in its storage: moved, renamed or deleted. Its copy
    is deleted with it, so it is not read as though it were still there."""

#: A table, a standard and a run's record, told apart by a file's name: a listing does
#: not read them. A ``.txt`` file can be a table too, but only reading it tells.
TABLE_SUFFIXES = (".csv", ".tsv", *WORKBOOK_SUFFIXES)
STANDARD_SUFFIXES = (".yaml", ".yml")
RECORD_SUFFIX, EXTRACTED_SUFFIX = "record.json", "extracted.json"


# ---------------------------------------------------------------------------
# The researcher's setup
# ---------------------------------------------------------------------------


def setup_store():
    """Where this session's setup is kept (:func:`setup_store_for`).

    :raises ValueError: for a server key that is not one.
    """
    user = logged_in_user(st.context.headers)
    return setup_store_for(user.username if user else None, st.session_state,
                           own_computer=not workspace.per_session())


def setup() -> StorageSetup:
    """This session's setup; an empty one when it cannot be read, as Data storage then
    says."""
    try:
        return setup_store().load()
    except (ValueError, SetupUnreadable):
        return StorageSetup()


def client_for(storage: RemoteStorage) -> StorageClient:
    """What reaches ``storage``, on its platform.

    :raises StorageError: for an address the deployment does not allow.
    """
    if storage.platform == S3:
        return S3Bucket(storage.address, storage.bucket, key_id=storage.key_id,
                        secret=storage.secret, region=storage.region)
    return ShareClient(share_of(storage.address, storage.secret))


def copy_of(name: str) -> Path:
    """Where in the workspace what is fetched from the storage ``name`` goes."""
    return workspace.root().resolve() / workspace.REMOTE / folder_name(name)


def local_path(place: Place) -> Path:
    """Where ``place`` is, or is fetched to, in the workspace."""
    top = copy_of(place.storage) if place.storage else workspace.root().resolve()
    return top.joinpath(*PurePosixPath(place.path).parts) if place.path else top


def place_of(path: Path, storages: Optional[List[RemoteStorage]] = None) -> Optional[Place]:
    """Where ``path``, in the workspace, is: in a remote storage's copy, at the path it
    has there; else in the workspace; ``None`` outside it."""
    path = Path(path).resolve()
    root = workspace.root().resolve()
    for storage in storages if storages is not None else setup().storages:
        copy = copy_of(storage.name)
        if path == copy or path.is_relative_to(copy):
            return Place(storage.name, "/".join(path.relative_to(copy).parts))
    if path == root or path.is_relative_to(root):
        return Place("", "/".join(path.relative_to(root).parts))
    return None


def from_remote(option: str) -> bool:
    """Whether a picker's option, a path, is in a remote storage."""
    return workspace.REMOTE in Path(option).parts


def said(place: Optional[Place]) -> str:
    """A place as a reader is shown it: ``☁ <storage> · <path>``, or the workspace's."""
    if place is None:
        return ""
    if not place.storage:
        return workspace.shown(local_path(place))
    return f"☁ {place.storage}" + (f" · {place.path}" if place.path else "")


# ---------------------------------------------------------------------------
# What each workspace folder holds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InFolder:
    """What a workspace folder on a remote storage holds, as the storage lists it, each
    where it would be fetched to in the workspace: datasets, standards or results by
    the folder's role. ``files`` are the standards' files, to fetch one alone.
    ``complete`` is false when the folder went deeper, or held more, than was looked
    in; ``problem`` says why it could not be listed."""

    role: str
    place: Place
    items: Tuple[Path, ...] = ()
    files: Dict[Path, RemoteFile] = field(default_factory=dict)
    complete: bool = True
    problem: str = ""


#: How deep the Standards and Results folders are listed: as far as the layout goes, and
#: no further — a standard in Standards or a folder in it; a run's results in
#: ``<dataset>/<run>/``. A storage is asked once per folder, so every level skipped is
#: many requests fewer. The Datasets folder is listed, and each folder in it, to tell a
#: dataset from a group (:func:`dataset_folders`), no deeper.
DEPTHS = {STANDARDS: 1, RESULTS: 2}

#: How many folders of the Datasets folder are asked about at once.
_AT_ONCE = 8


def in_folder(role: str) -> Optional[InFolder]:
    """What the workspace folder ``role`` holds, when it is on a remote storage; listed
    at most every five minutes, together with the other workspace folders due to be
    listed again. ``None`` when it is not set, or is in the workspace."""
    remote = _remote_folders(setup())
    if role not in remote:
        return None
    listed = st.session_state.setdefault(_CONTENTS, {})
    due = {r: found for r, found in remote.items() if _due(listed.get(_key(r, *found)))}
    if due:
        list_together(due, listed)
    return listed[_key(role, *remote[role])][1]


def local_datasets() -> Optional[Tuple[Path, List[Path]]]:
    """The Datasets folder, when it is in the workspace, and the datasets in it, as
    :func:`dataset_folders` tells them: every folder in it, or in a group in it; and the
    folder itself when a table is directly in it. Not the
    workspace's own folders, when the Datasets folder is the workspace itself: what is
    fetched from a storage, the uploads, the Standards and Results folders. ``None``
    when it is not set, or is on a remote storage."""
    current = setup()
    place = current.folders.get(DATASETS)
    if place is None or place.storage:
        return None
    top = local_path(place)
    if not top.is_dir():
        return top, []
    root = workspace.root().resolve()
    others = {root / workspace.REMOTE, root / workspace.UPLOADS,
              *(local_path(p) for role, p in current.folders.items()
                if role != DATASETS and not p.storage)}
    found = []
    for path in _folders_in(top):
        if path in others:
            continue
        groups = _folders_in(path)
        found += groups if groups and not holds_table(path) else [path]
    if holds_table(top):
        found.append(top)
    return top, sorted(found)


def _folders_in(folder: Path) -> List[Path]:
    """The folders directly in ``folder``, but hidden ones."""
    try:
        return sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []


def holds_table(folder: Path) -> bool:
    """Whether a table is directly in ``folder``: told by a file's name, but for a
    ``.txt`` file, which only reading tells."""
    try:
        files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")]
    except OSError:
        return False
    if any(p.suffix.lower() in TABLE_SUFFIXES for p in files):
        return True
    return any(p.suffix.lower() == ".txt" and is_table(str(p)) for p in files)


def refresh() -> None:
    """Forget what was listed, so every folder is listed again."""
    st.session_state.pop(_CONTENTS, None)
    st.session_state.pop(_LISTED, None)


def _remote_folders(current: StorageSetup) -> Dict[str, Tuple[RemoteStorage, Place]]:
    """The workspace folders on a remote storage, with the storage, by their role."""
    found = {}
    for role, place in current.folders.items():
        storage = current.storage(place.storage) if place.storage else None
        if storage is not None:
            found[role] = (storage, place)
    return found


def _key(role: str, storage: RemoteStorage, place: Place) -> tuple:
    return (role, storage.name, storage.address, storage.bucket, place.path)


def _due(hit: Optional[tuple]) -> bool:
    return hit is None or time.monotonic() - hit[0] > _CONTENTS_FRESH_FOR


def list_together(due: Dict[str, Tuple[RemoteStorage, Place]], listed: MutableMapping) -> None:
    """List the folders ``due``, each in a thread of its own, at the same time; and keep
    what each holds in ``listed``."""
    names = ", ".join(dict.fromkeys(storage.name for storage, _ in due.values()))
    with st.spinner(f"Listing files in {names}…"), \
            ThreadPoolExecutor(max_workers=len(due)) as pool:
        asked = {role: pool.submit(_names, storage, place, role)
                 for role, (storage, place) in due.items()}
        answers = {role: question.result() for role, question in asked.items()}
    now = time.monotonic()
    for role, (storage, place) in due.items():
        files, folders, complete, problem = answers[role]
        listed[_key(role, storage, place)] = (now, (
            InFolder(role, place, problem=f"{storage.name}: {problem}") if problem
            else holds(role, place, files, complete=complete, folders=folders)))


def _names(storage: RemoteStorage, place: Place,
           role: str) -> Tuple[List[RemoteFile], List[str], bool, str]:
    """The files under ``place``, as deep as ``role`` is looked into, the folders
    directly in it for the Datasets folder, and whether all were listed; or why they
    could not be. In a thread of its own, so nothing of Streamlit here."""
    try:
        if role == DATASETS:
            folders, files = dataset_folders(storage, place.path)
            return files, folders, True, ""
        with client_for(storage) as client:
            files, complete = client.listing(place.path, depth=DEPTHS[role])
    except StorageError as problem:
        return [], [], True, str(problem)
    return files, [], complete, ""


def dataset_folders(storage: RemoteStorage, path: str) -> Tuple[List[str], List[RemoteFile]]:
    """The datasets in the Datasets folder at ``path``, by their path in it — ``lake``,
    or ``raw/lake`` in the group ``raw`` — and the files directly in it. Each folder in
    it is asked what it holds, :data:`_AT_ONCE` at a time: one with a table directly in
    it, or no folder in it, is a dataset; one with folders and no table, a group, each
    of its folders a dataset. A folder that cannot be asked is taken for a dataset.

    :raises StorageError: when the Datasets folder cannot be listed.
    """
    with client_for(storage) as client:
        folders, files = client.contents(path)

    def asked(name: str) -> Tuple[List[str], List[RemoteFile]]:
        try:
            with client_for(storage) as client:
                return client.contents("/".join(filter(None, [path.strip("/"), name])))
        except StorageError:
            return [], []

    with ThreadPoolExecutor(max_workers=max(1, min(_AT_ONCE, len(folders)))) as pool:
        inside = dict(zip(folders, pool.map(asked, folders)))
    found = []
    for name in folders:
        groups, held = inside[name]
        if groups and not any(_table_named(f.path) for f in held):
            found += [f"{name}/{group}" for group in groups]
        else:
            found.append(name)
    return found, files


def _table_named(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in TABLE_SUFFIXES


def holds(role: str, place: Place, files: List[RemoteFile], *,
          complete: bool = True, folders: Tuple[str, ...] | List[str] = ()) -> InFolder:
    """What ``files`` and ``folders``, listed under ``place``, hold for the folder's
    ``role``: by their names, as the layout says."""
    top = local_path(place)
    prefix = f"{place.path.strip('/')}/" if place.path.strip("/") else ""

    def parts(item: RemoteFile) -> Tuple[str, ...]:
        return PurePosixPath(item.path[len(prefix):]).parts

    def named(item: RemoteFile, suffixes) -> bool:
        return PurePosixPath(item.path).suffix.lower() in suffixes

    if role == DATASETS:
        items = {top.joinpath(*PurePosixPath(name).parts) for name in folders}
        if any(len(parts(f)) == 1 and named(f, TABLE_SUFFIXES) for f in files):
            items.add(top)
        return InFolder(role, place, tuple(sorted(items)), complete=complete)
    if role == STANDARDS:
        found = {top.joinpath(*parts(f)): f for f in files
                 if named(f, STANDARD_SUFFIXES) and len(parts(f)) <= 2}
        return InFolder(role, place, tuple(sorted(found)), found, complete=complete)
    items = {top.joinpath(*parts(f)[:-1]) for f in files
             if f.path.endswith(RECORD_SUFFIX) and not f.path.endswith(EXTRACTED_SUFFIX)}
    return InFolder(role, place, tuple(sorted(items)), complete=complete)


def ready(path: Path, *, picked_by: str = "", check: bool = False) -> Optional[str]:
    """Fetch ``path``, when it is a dataset, a standard or a result on a remote storage:
    the first time this session, then, only what changed, each time ``picked_by``, a
    picker's key, picks it anew, and whenever ``check``. What went wrong, or ``None``.

    When the storage cannot be reached and a copy was fetched before, the copy is used,
    and a warning says so, on every run of the page until a check gets through.
    """
    path = Path(path).resolve()
    fetched = st.session_state.setdefault(_FETCHED, set())
    unchecked = st.session_state.setdefault(_UNCHECKED, {})
    if picked_by:
        mark = _CHECKED.format(picked_by)
        check = check or st.session_state.get(mark) != str(path)
        st.session_state[mark] = str(path)
    if not check and str(path) in fetched and path.exists():
        if str(path) in unchecked:
            st.warning(unchecked[str(path)], icon=":material/cloud_off:")
        return None
    walked = browsed()
    found = walked.in_storage(path)
    if found is None:
        return None
    storage = found[0]
    standard = _listed_standard(path)
    if standard is None and path.suffix.lower() in STANDARD_SUFFIXES:
        return None                 # a file, and not one the Standards folder lists
    try:
        if standard is not None:
            _fetch_standard(storage, standard, path)
        else:
            walked.bring(path)
    except (Gone, NotThere) as problem:
        _forget(path)
        return str(problem)
    except (StorageError, Unreachable) as problem:
        if not has_copy(path):
            return str(problem)
        unchecked[str(path)] = (f"{storage.name} could not be reached, so `{path.name}` "
                                f"is the copy fetched before. {problem}")
        fetched.add(str(path))
        st.warning(unchecked[str(path)], icon=":material/cloud_off:")
        return None
    unchecked.pop(str(path), None)
    fetched.add(str(path))
    return None


def _listed_standard(path: Path) -> Optional[RemoteFile]:
    """``path``'s file in the Standards folder, when it is a standard listed there."""
    if path.suffix.lower() not in STANDARD_SUFFIXES:
        return None
    listed = in_folder(STANDARDS)
    return listed.files.get(path) if listed is not None else None


def _fetch_standard(storage: RemoteStorage, standard: RemoteFile, path: Path) -> None:
    """Fetch a standard, unless the copy is what its storage holds now: asked of the
    folder it is in, not of a listing kept for minutes.

    :raises NotThere: when it is no longer there.
    """
    parent = str(PurePosixPath(standard.path).parent)
    with st.spinner(f"Fetching {path.name}…"), client_for(storage) as client:
        _, files = client.contents("" if parent == "." else parent)
        now = next((f for f in files if f.path == standard.path), None)
        if now is None:
            raise NotThere(f"{standard.path} is no longer in {storage.name}.")
        fetch_file(client, copy_of(storage.name), now, limit=limit_bytes())


def has_copy(path: Path) -> bool:
    """Whether ``path`` was fetched before: a file, or a folder with a file in it."""
    return path.is_file() or (path.is_dir() and any(p.is_file() for p in path.rglob("*")))


def _forget(path: Path) -> None:
    """Delete the copy of what is no longer in its storage, and that it was fetched."""
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)
    st.session_state.setdefault(_FETCHED, set()).discard(str(path))
    st.session_state.setdefault(_UNCHECKED, {}).pop(str(path), None)


# ---------------------------------------------------------------------------
# The folders Browse walks
# ---------------------------------------------------------------------------


def browsed(*, fetch: bool = True) -> "WorkspaceFolders":
    """The workspace's folders, with this session's remote storages, for Browse to
    walk: the one chosen in a storage fetched, when ``fetch``."""
    return WorkspaceFolders(workspace.root(), list(setup().storages), fetch=fetch,
                            listed=st.session_state.setdefault(_LISTED, {}),
                            fetched=st.session_state.setdefault(_FETCHED, set()))


class WorkspaceFolders(LocalFolders):
    """The folders under ``root``; under ``root/remote/<name>/``, those of the remote
    storage of that name, as it lists them.

    ``open_storage`` reaches a storage, in tests a fake; ``listed`` keeps what was
    listed, by storage and folder; ``fetched`` the paths fetched.
    """

    def __init__(self, root: Path, storages: List[RemoteStorage], *,
                 fetch: bool = True,
                 open_storage: Optional[Callable[[RemoteStorage], StorageClient]] = None,
                 listed: Optional[MutableMapping] = None,
                 fetched: Optional[MutableSet] = None) -> None:
        self.root = Path(root).resolve()
        self.top = self.root / workspace.REMOTE
        self.storages: Dict[str, RemoteStorage] = {
            folder_name(s.name): s for s in storages if folder_name(s.name)}
        self._fetch = fetch
        self._open = open_storage or client_for
        self._listed = listed if listed is not None else {}
        self._fetched = fetched if fetched is not None else set()

    def in_storage(self, path: Path) -> Optional[Tuple[RemoteStorage, str]]:
        """The storage ``path`` is in, and its folder there; or None."""
        try:
            parts = Path(path).relative_to(self.top).parts
        except ValueError:
            return None
        if not parts or parts[0] not in self.storages:
            return None
        return self.storages[parts[0]], "/".join(parts[1:])

    def is_folder(self, path: Path) -> bool:
        if path == self.top and self.storages:
            return True
        found = self.in_storage(path)
        if found is None:
            return path.is_dir()
        storage, inside = found
        if not inside:
            return True
        parent = PurePosixPath(inside).parent
        try:
            listed = self._remote(storage, "" if parent == PurePosixPath(".") else str(parent))
        except Unreachable:
            return path.is_dir()
        return PurePosixPath(inside).name in listed

    def folders(self, path: Path) -> List[Path]:
        found = self.in_storage(path)
        if found is not None:
            storage, inside = found
            return [path / name for name in self._remote(storage, inside)]
        here = set(super().folders(path))
        if path == self.top:
            here |= {self.top / name for name in self.storages}
        elif path == self.root and self.storages:
            here.add(self.top)
        return sorted(here, key=lambda p: p.name.lower())

    def icon(self, path: Path) -> str:
        return ":material/cloud:" if self.in_storage(path) else ":material/folder:"

    def bring(self, path: Path) -> Path:
        """Fetch ``path`` from its storage, only what changed, when this walk fetches;
        a folder not in a storage is already here.

        :raises Gone: when it is no longer in its storage, or holds no files there: an S3
            store has no folders, only keys, and a folder moved away is not an error
            there, only empty. Its copy is deleted.
        :raises Unreachable: when the storage cannot be asked.
        """
        found = self.in_storage(path)
        if found is None or not self._fetch:
            return path
        storage, inside = found
        name = PurePosixPath(inside).name or storage.name
        copy = self.top / folder_name(storage.name)
        try:
            with st.spinner(f"Fetching {name}…"), self._open(storage) as client:
                done = fetch(client, copy, limit=limit_bytes(), under=inside)
        except NotThere as problem:
            self._gone(path)
            raise Gone(f"{storage.name}: {problem}") from problem
        except StorageError as problem:
            raise Unreachable(str(problem)) from problem
        if not done.copied + done.unchanged:
            self._gone(path)
            raise Gone(f"{name} is no longer in {storage.name}, or holds no files.")
        path.mkdir(parents=True, exist_ok=True)
        self._fetched.add(str(path.resolve()))
        return path

    def _gone(self, path: Path) -> None:
        """Delete the copy of a folder no longer in its storage."""
        shutil.rmtree(path, ignore_errors=True)
        self._fetched.discard(str(path.resolve()))

    def _remote(self, storage: RemoteStorage, inside: str) -> List[str]:
        """The folders in ``inside`` of ``storage``, listed at most once a minute."""
        key = (storage.name, storage.address, storage.bucket, inside)
        listed = self._listed.get(key)
        if listed and time.monotonic() - listed[0] < _FRESH_FOR:
            return listed[1]
        try:
            with self._open(storage) as client:
                names = client.folders(inside)
        except StorageError as problem:
            raise Unreachable(f"{storage.name}: {problem}") from problem
        self._listed[key] = (time.monotonic(), names)
        return names

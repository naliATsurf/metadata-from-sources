"""The workspace: the folder a researcher's datasets, standards and results are in.

Run on your own computer, as ``make demo`` runs it, the workspace is ``data/``, read in
place. Deployed with :data:`PER_SESSION` set to ``true``, each researcher has a folder
of their own, ``<tmp>/metasource-sessions/<id>/``, made the first time it is needed.
What they upload, and what is fetched from their Nextcloud, goes there, and nobody else
sees it.

Behind the login, the id is a hash of the username, so every tab and every reload of
one researcher finds the same folder until they log out: the log-out link deletes it
(:func:`delete_on_log_out`). That trusts the login's header, which holds because the
app's own port is not published (:mod:`demo.saved_connections` says more). Without the
login, the id is random and kept in the session's state.

A folder that has not been used for :data:`IDLE_HOURS` hours is deleted, when a page
loads. Streamlit does not reliably say when a tab closes, and the login does not say
when a log-in ends, so this is what deletes the files of a researcher who left without
logging out.

The shipped example, ``data/quickstart``, is offered in every workspace, and nothing
else under ``data/`` is offered in a session's.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import List, Optional

import streamlit as st

from demo.components.login_status import logged_in_user
from metasource.pipelines.catalog import REPO

#: The variable that gives each session a folder of its own; unset, the workspace is
#: ``data/``.
PER_SESSION = "METASOURCE_WORKSPACE_PER_SESSION"

#: The variable for how many hours a session folder is kept unused.
IDLE_HOURS = "METASOURCE_SESSION_IDLE_HOURS"
DEFAULT_IDLE_HOURS = 2.0

#: Where the session folders are; resolved, since the temporary folder can have two
#: names (``/var`` and ``/private/var`` on macOS) and a folder must be written one way.
SESSIONS = Path(tempfile.gettempdir()).resolve() / "metasource-sessions"

#: The workspace run locally.
LOCAL = REPO / "data"

#: The shipped example, offered in every workspace.
EXAMPLE = REPO / "data" / "quickstart"

#: The folders in a workspace that uploads, and what is fetched from a remote storage
#: (under ``remote/<storage>/``), go in.
UPLOADS, REMOTE = "uploads", "remote"

#: Touched whenever the session uses its folder; its age is how long it has been idle.
_LAST_USED = ".last-used"

#: Where a session keeps its folder's id.
_ID_KEY = "workspace.session_id"

#: Idle folders are looked for at most this often, in seconds, across all sessions.
_SWEEP_EVERY = 60.0
_last_sweep = 0.0


def per_session() -> bool:
    """Whether each session has a folder of its own."""
    return (os.getenv(PER_SESSION) or "").strip().lower() in ("1", "true", "yes", "on")


def idle_hours() -> float:
    """How many hours a session folder is kept unused: :data:`IDLE_HOURS`, or 2."""
    try:
        hours = float(os.getenv(IDLE_HOURS) or DEFAULT_IDLE_HOURS)
    except ValueError:
        return DEFAULT_IDLE_HOURS
    return hours if hours > 0 else DEFAULT_IDLE_HOURS


def root() -> Path:
    """The workspace of this session: its own folder, or ``data/`` run locally."""
    return session_folder() if per_session() else LOCAL


def session_folder() -> Path:
    """This session's folder, made the first time it is asked for, and marked as used."""
    folder = SESSIONS / _folder_id(make=True)
    SESSIONS.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.mkdir(exist_ok=True, mode=0o700)
    mark_used(folder)
    return folder


def _folder_id(*, make: bool) -> Optional[str]:
    """The id of this session's folder: behind the login, from the username; otherwise
    random, kept in the session's state, and made when ``make`` is set."""
    user = logged_in_user(st.context.headers)
    if user is not None:
        return "user-" + hashlib.sha256(user.username.encode()).hexdigest()[:32]
    folder_id = st.session_state.get(_ID_KEY)
    if not folder_id and make:
        folder_id = st.session_state[_ID_KEY] = secrets.token_hex(16)
    return folder_id


def mark_used(folder: Path) -> None:
    """Note that ``folder`` was just used, so it is not deleted as idle."""
    (folder / _LAST_USED).touch()


def still_here() -> None:
    """Mark this session's folder as used, when it has one: a page that reruns only a
    part of itself, such as a run's progress, keeps it from being deleted as idle."""
    folder_id = _folder_id(make=False) if per_session() else None
    if folder_id and (SESSIONS / folder_id).is_dir():
        mark_used(SESSIONS / folder_id)


def delete_on_log_out() -> Optional[Path]:
    """Delete this session's folder, as its researcher logs out; the folder deleted.
    Run locally, nothing is: the workspace is ``data/``."""
    if not per_session():
        return None
    folder_id = _folder_id(make=False)
    st.session_state.pop(_ID_KEY, None)
    if not folder_id:
        return None
    folder = SESSIONS / folder_id
    shutil.rmtree(folder, ignore_errors=True)
    return folder


def delete_idle(sessions: Path = SESSIONS, *, hours: Optional[float] = None,
                now: Optional[float] = None) -> List[Path]:
    """Delete every session folder not used for ``hours``; the folders deleted."""
    if not sessions.is_dir():
        return []
    limit = (now if now is not None else time.time()) - 3600 * (hours or idle_hours())
    deleted = []
    for folder in sessions.iterdir():
        if not folder.is_dir() or folder.is_symlink():
            continue
        marker = folder / _LAST_USED
        try:
            used = (marker if marker.exists() else folder).stat().st_mtime
        except OSError:              # deleted meanwhile, by another session's sweep
            continue
        if used < limit:
            shutil.rmtree(folder, ignore_errors=True)
            deleted.append(folder)
    return deleted


def on_page_load() -> None:
    """Run on every page load: delete idle session folders, at most once a minute, and
    mark this session's folder as used."""
    global _last_sweep
    if not per_session():
        return
    if time.monotonic() - _last_sweep > _SWEEP_EVERY:
        _last_sweep = time.monotonic()
        delete_idle()
    still_here()


def offered(path: Path) -> bool:
    """Whether ``path`` may be read from this session: in its workspace, or in the
    shipped example. A path that leads out through ``..`` or a link is not."""
    resolved = Path(path).resolve()
    return any(resolved.is_relative_to(place.resolve()) for place in (root(), EXAMPLE))


def outside(paths) -> List[Path]:
    """Those of ``paths`` a session may not read: outside its own workspace and the
    shipped example. Run locally, none: there the files are the reader's own.

    A saved catalog or result names the files it was made from by their paths, so one
    sent from the reader's computer could name any file on the server.
    """
    if not per_session():
        return []
    return [Path(path) for path in paths if not offered(Path(path))]


#: What a session's own folder is called where it is shown: its name on the server is
#: a hash, which says nothing to the reader.
YOURS = "your workspace"


def root_name() -> Optional[str]:
    """What the workspace is called where a reader walks it: :data:`YOURS` for a
    session's own folder; ``None`` run locally, where its path is shown as the computer
    writes it."""
    return YOURS if per_session() else None


def shown(path: Path) -> str:
    """``path`` as a reader is shown it: within a session's folder, from there, and the
    folder itself as :data:`YOURS`; in the repository, from there; otherwise whole."""
    path = Path(path)
    if per_session():
        try:
            inside = path.resolve().relative_to(session_folder().resolve())
            return YOURS if inside == Path(".") else str(inside)
        except ValueError:
            pass
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path)


def standard_choices() -> List[str]:
    """The standards this session may pick: by name, those in ``data/standards`` — in
    a session's own workspace only the shipped example's — and by path, every file
    uploaded, fetched, or in the workspace's Standards folder that reads as a standard,
    and every YAML file in a Standards folder on a remote storage, fetched once it is
    picked (:func:`standard_ready`)."""
    # Imported here: it reads the workspace, through this module.
    from demo import workspace_folders
    from demo.saved_storage import STANDARDS
    from metasource.pipelines import DEFAULT_STANDARD
    from metasource.standards import read_standard, standard_names

    names = standard_names()
    if per_session():
        names = [name for name in names if name == DEFAULT_STANDARD]
    places = [root() / UPLOADS, root() / REMOTE]
    chosen = workspace_folders.setup().folders.get(STANDARDS)
    if chosen is not None and not chosen.storage:
        places.append(workspace_folders.local_path(chosen))
    found = []
    for place in places:
        if not place.is_dir():
            continue
        for path in sorted(place.rglob("*")):
            inside = path.relative_to(place).parts
            if (path.suffix.lower() not in (".yaml", ".yml") or not path.is_file()
                    or any(part.startswith(".") for part in inside)):
                continue
            try:
                read_standard(str(path))
            except Exception:  # noqa: BLE001 — a YAML file that is not a standard
                continue
            found.append(_in_repo(path))
    listed = workspace_folders.in_folder(STANDARDS)
    remote = [_in_repo(path) for path in listed.items] if listed else []
    return [*names, *dict.fromkeys([*found, *remote])]


def standard_ready(choice: str, *, picked_by: str = "", check: bool = False) -> bool:
    """Fetch the standard picked, when it is in a Standards folder on a remote storage,
    and check it against the storage as :func:`demo.workspace_folders.ready` does; say
    what went wrong, and when it is fetched but is not a standard. Whether it is ready
    to read."""
    from demo import workspace_folders
    from metasource.standards import read_standard

    if Path(choice).suffix.lower() not in (".yaml", ".yml"):
        return True
    problem = workspace_folders.ready(REPO / choice, picked_by=picked_by, check=check)
    if problem:
        st.error(problem)
        return False
    if workspace_folders.from_remote(choice):
        try:
            read_standard(str(REPO / choice))
        except Exception as problem:  # noqa: BLE001 — any YAML file is offered
            st.error(f"`{Path(choice).name}` is not a standard this app reads: {problem}")
            return False
    return True


def standard_label(option: str) -> str:
    """A standard as a picker shows it: a shipped one by its name, a file by its name
    and then its folder in the workspace."""
    if Path(option).suffix.lower() not in (".yaml", ".yml"):
        return option
    named = Path(shown(REPO / option))
    cloud = "☁ " if REMOTE in Path(option).parts else ""
    return f"{cloud}{named.stem} · {named.parent}"


def _in_repo(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path.resolve())

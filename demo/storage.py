"""Remote storage, as every platform the app reaches it on offers it.

A **remote storage** is somewhere a researcher keeps files the app can reach: a folder
shared from Nextcloud (:mod:`demo.nextcloud`), a bucket of an object store reached over
the S3 protocol (:mod:`demo.s3`). Each platform's client offers the same few things
(:class:`StorageClient`): list a folder's folders, list every file under one by name,
size and ETag, download a file, write one, delete one. Everything else is here, once,
for all of them: what a deployment allows to be reached (:func:`checked_address`),
fetching a folder or a file into the workspace again only what changed
(:func:`fetch`, :func:`fetch_file`), writing a folder back (:func:`upload_folder`), and
checking a folder can be written to (:func:`can_write`).

The server reaches what a researcher types, so it reaches only the hosts the deployment
lists in :data:`HOSTS`; any other address is refused, as is one that is not ``https``,
names a port or carries a user name. A path a storage lists is refused when it would
lead out of the folder it is copied into.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Protocol, Tuple
from urllib.parse import urlsplit

#: The variable listing the hosts a remote storage may be on, separated by commas; and
#: the one it was called before there was more than Nextcloud, still read.
HOSTS = "METASOURCE_STORAGE_HOSTS"
OLD_HOSTS = "METASOURCE_NEXTCLOUD_HOSTS"

#: How many files a folder fetched may hold, and how deep its folders may go.
MAX_FILES = 5000
MAX_DEPTH = 20

#: What a fetch records in the copy: each file's ETag, by its path in the storage.
FETCHED = ".fetched.json"

#: The file written, and deleted again, to see that a folder can be written to.
WRITE_CHECK = ".metasource-write-check"


class StorageError(Exception):
    """What went wrong reaching a remote storage, in words a researcher can act on."""


class NotThere(StorageError):
    """The storage was reached, and what was asked for is not in it: moved, renamed or
    deleted. Any other :class:`StorageError` says the storage could not be asked."""


@dataclass(frozen=True)
class RemoteFile:
    """A file in a remote storage: its path there, its size and its ETag."""

    path: str
    size: int
    etag: str


class StorageClient(Protocol):
    """What the app asks of a remote storage, whichever platform it is on. Paths are
    the storage's own, ``/``-separated, from the place the researcher connected."""

    def check(self) -> None:
        """Reach it; :raises StorageError: saying why it cannot be reached."""

    def folders(self, path: str = "") -> List[str]:
        """The names of the folders in ``path``, but hidden ones."""

    def contents(self, path: str = "") -> Tuple[List[str], List[RemoteFile]]:
        """The names of the folders directly in ``path``, and the files, but hidden ones:
        one request, however much is under them."""

    def files(self, under: str = "") -> List[RemoteFile]:
        """Every file in ``under`` and the folders in it, but hidden ones."""

    def listing(self, under: str = "", *, depth: int = 4,
                most: int = 300) -> Tuple[List[RemoteFile], bool]:
        """Every file under ``under``, ``depth`` folders down at most and ``most``
        folders looked in, by name only; and whether every folder was looked in."""

    def download(self, remote: RemoteFile, to: Path, *, limit: int) -> int:
        """Write ``remote`` to ``to``; the bytes written. Stops past ``limit``."""

    def upload(self, data: bytes, path: str) -> None:
        """Write ``data`` to ``path``, making the folders it is in."""

    def delete(self, path: str) -> None:
        """Delete the file at ``path``."""

    def close(self) -> None: ...

    def __enter__(self) -> "StorageClient": ...

    def __exit__(self, *exc) -> None: ...


# ---------------------------------------------------------------------------
# What may be reached
# ---------------------------------------------------------------------------


def allowed_hosts() -> Tuple[str, ...]:
    """The hosts a remote storage may be on: :data:`HOSTS` and :data:`OLD_HOSTS`, or
    none."""
    listed = re.split(r"[,\s]+", f"{os.getenv(HOSTS) or ''} {os.getenv(OLD_HOSTS) or ''}")
    return tuple(dict.fromkeys(host.strip().lower() for host in listed if host.strip()))


def checked_address(address: str, *, allowed: Optional[Tuple[str, ...]] = None,
                    what: str = "An address") -> Tuple[str, str]:
    """``address``'s host and path, once it is a plain ``https`` address on a host in
    ``allowed`` (by default :func:`allowed_hosts`).

    :raises StorageError: for one that is not, saying which hosts are allowed.
    """
    allowed = allowed_hosts() if allowed is None else allowed
    parts = urlsplit(address.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise StorageError(f"{what} starts with https://.")
    if parts.username or parts.password or parts.port not in (None, 443):
        raise StorageError(f"{what} names no user and no port.")
    if host not in allowed:
        hosts = ", ".join(allowed) if allowed else "none"
        raise StorageError(f"{host} is not a storage this app may reach. Allowed: {hosts}.")
    return host, parts.path


# ---------------------------------------------------------------------------
# Paths in a storage
# ---------------------------------------------------------------------------


def folder_path(path: str) -> str:
    """A folder of a storage as its client addresses it: ``""`` for the place connected
    itself, else its path ending in ``/``. Refused when it would leave it."""
    path = path.strip("/")
    if not path:
        return ""
    check_path(path)
    return path + "/"


def check_path(path: str) -> None:
    """Refuse a path that would lead out of the storage, or out of its copy."""
    if ".." in PurePosixPath(path).parts or "\\" in path:
        raise StorageError(f"The storage holds a path the app does not copy: {path!r}.")


def hidden(path: str) -> bool:
    return any(part.startswith(".") for part in PurePosixPath(path).parts)


def megabytes(size: int) -> str:
    return f"{size / 1e6:,.0f} MB" if size >= 1e6 else f"{size / 1e6:.1f} MB"


# ---------------------------------------------------------------------------
# Fetching into the workspace
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Fetched:
    """What a fetch did: the files copied, those already there, and those deleted."""

    copied: int
    unchanged: int
    deleted: int
    size: int


def fetch(client: StorageClient, into: Path, *, limit: int, under: str = "") -> Fetched:
    """Copy ``under``, a folder of the storage, into the same folder of ``into``, only
    what changed since it was last fetched; by default all of it.

    What was fetched from other folders of the storage is left as it is.

    :raises StorageError: when the storage cannot be read, holds a path that leaves
        ``into``, or ``under`` holds more than ``limit`` bytes.
    """
    under = folder_path(under)
    remote = client.files(under)
    total = sum(f.size for f in remote)
    if total > limit:
        raise StorageError(f"The folder holds {megabytes(total)}, more than the "
                           f"{megabytes(limit)} a folder may hold here.")
    into.mkdir(parents=True, exist_ok=True)
    record = into / FETCHED
    before: Dict[str, str] = _read_record(record)
    elsewhere = {path: etag for path, etag in before.items() if not path.startswith(under)}
    here = {path: etag for path, etag in before.items() if path.startswith(under)}
    after: Dict[str, str] = {}
    copied = unchanged = 0
    room = limit
    for item in remote:
        target = inside(into, item.path)
        if here.get(item.path) == item.etag and item.etag and target.is_file():
            unchanged += 1
            room -= target.stat().st_size
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            room -= client.download(item, target, limit=room)
            copied += 1
        after[item.path] = item.etag
        # Recorded as it goes, so a fetch stopped halfway does not fetch it all again.
        record.write_text(json.dumps({**before, **after}, indent=1))
    deleted = 0
    for path in set(here) - set(after):
        gone = inside(into, path)
        if gone.is_file():
            gone.unlink()
            deleted += 1
    _remove_empty_folders(into)
    record.write_text(json.dumps({**elsewhere, **after}, indent=1))
    return Fetched(copied, unchanged, deleted, total)


def fetch_file(client: StorageClient, into: Path, remote: RemoteFile, *, limit: int) -> bool:
    """Copy one file of the storage into the same place in ``into``, unless the copy
    there has its ETag; whether it was copied.

    :raises StorageError: when it cannot be read, or holds more than ``limit`` bytes.
    """
    if remote.size > limit:
        raise StorageError(f"{remote.path} holds {megabytes(remote.size)}, more than "
                           f"the {megabytes(limit)} a file may hold here.")
    into.mkdir(parents=True, exist_ok=True)
    target = inside(into, remote.path)
    record = into / FETCHED
    fetched = _read_record(record)
    if fetched.get(remote.path) == remote.etag and remote.etag and target.is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    client.download(remote, target, limit=limit)
    fetched[remote.path] = remote.etag
    record.write_text(json.dumps(fetched, indent=1))
    return True


def inside(folder: Path, path: str) -> Path:
    """``path`` of a storage as a file in ``folder``; refused when it would leave it."""
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or any(p in ("..", "") for p in parts) or "\\" in path:
        raise StorageError(f"The storage holds a path the app does not copy: {path!r}.")
    target = folder.joinpath(*parts)
    if not target.resolve().is_relative_to(folder.resolve()):
        raise StorageError(f"The storage holds a path the app does not copy: {path!r}.")
    return target


def remove_copy(folder: Path) -> None:
    """Delete a storage's copy in the workspace."""
    shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------
# Writing back
# ---------------------------------------------------------------------------


def upload_folder(client: StorageClient, folder: Path, to: str) -> List[str]:
    """Write every file in ``folder``, and in the folders in it, to ``to`` in the
    storage, under the same names; the paths written.

    :raises StorageError: when one cannot be written.
    """
    to = folder_path(to)
    written = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        remote = to + "/".join(path.relative_to(folder).parts)
        client.upload(path.read_bytes(), remote)
        written.append(remote)
    return written


def can_write(client: StorageClient, folder: str) -> None:
    """Write a file in ``folder`` and delete it again.

    :raises StorageError: saying why the folder cannot be written to.
    """
    path = folder_path(folder) + WRITE_CHECK
    client.upload(b"", path)
    client.delete(path)


def _read_record(record: Path) -> Dict[str, str]:
    try:
        read = json.loads(record.read_text())
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in read.items()} if isinstance(read, dict) else {}


def _remove_empty_folders(folder: Path) -> None:
    for path in sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
            path.rmdir()

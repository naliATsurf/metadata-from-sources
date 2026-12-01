"""A researcher's data storage, saved with their account: the remote storage they
connected, and the workspace's three folders.

A **remote storage** (:class:`RemoteStorage`) is a place the researcher keeps files, on
one platform: a folder shared from Nextcloud by link, with its password; a bucket of an
object store reached over the S3 protocol, with an access key. The **workspace
folders** (:class:`Place`) are where the workspace's datasets, schemas and results
are: each a folder on one of those storages, or in the workspace itself. Both are kept
together, as the researcher's :class:`StorageSetup`.

Behind the login, a user's setup is saved in one file in :data:`FOLDER`, encrypted, and
is there again at the next log-in. The file is named after a hash of the username, so
the folder does not list who has one. Run on your own computer, as ``make demo`` runs
it, there is no login and one person using it: their setup is saved the same way, and
is there when the app starts again.

The key is :data:`KEY`, when ``.env`` sets it. Otherwise the app makes one the first
time a setup is saved, and keeps it in :data:`KEY_FILE`, readable by the app's user
alone: nothing to make or set when the app is deployed or run. Deployed, the key file
is in a volume of its own, apart from the setups, so a copy of either alone does not
open them.

Only a server that gives each session its own workspace, but has no login, keeps the
setup in the session: there nothing says who is who.

A file saved before there were workspace folders holds a list of Nextcloud connections
only, under the names they had then (``link``, ``password``); it is read as a setup of
those storages and no folders.

The username comes from the login's headers (:mod:`demo.components.login_status`).
Saving under it is safe only because the app is reachable through the login alone: the
proxy sets the header on every request, and the app's own port is not published.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, MutableMapping, Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken

#: The variable holding a key of the deployment's own to encrypt setups with: a Fernet
#: key. Unset, the app makes one, in :data:`KEY_FILE`.
KEY = "METASOURCE_CONNECTIONS_KEY"

#: The variable naming the folder saved setups are kept in.
FOLDER = "METASOURCE_CONNECTIONS_DIR"
DEFAULT_FOLDER = Path.home() / ".metasource" / "connections"

#: The variable naming the file the app keeps the key it makes in: beside the folder of
#: saved setups, not in it.
KEY_FILE = "METASOURCE_CONNECTIONS_KEY_FILE"
DEFAULT_KEY_FILE = Path.home() / ".metasource" / "connections.key"

#: The platforms a remote storage can be on.
NEXTCLOUD, S3 = "nextcloud", "s3"
PLATFORMS = {NEXTCLOUD: "Nextcloud", S3: "S3 object store"}

#: The workspace's folders: what goes in, and what comes out.
DATASETS, SCHEMAS, RESULTS = "datasets", "schemas", "results"
ROLES = (DATASETS, SCHEMAS, RESULTS)
#: Each role under the name a setup saved before schemas were called that gives it.
OLD_ROLES = {"standards": SCHEMAS}


@dataclass(frozen=True)
class RemoteStorage:
    """A place the researcher keeps files, under a name of their own.

    On Nextcloud, ``address`` is the share link and ``secret`` its password. On an S3
    object store, ``address`` is the store's endpoint, ``bucket`` the bucket, ``key_id``
    and ``secret`` the access key, and ``region`` the region it signs for.
    """

    name: str
    platform: str = NEXTCLOUD
    address: str = ""
    secret: str = field(default="", repr=False)
    key_id: str = ""
    bucket: str = ""
    region: str = ""
    added: str = ""

    @staticmethod
    def new(name: str, platform: str, address: str, secret: str, **more: str) -> "RemoteStorage":
        return RemoteStorage(name, platform, address.strip(), secret, **more,
                             added=datetime.now().strftime("%Y-%m-%d %H:%M"))


@dataclass(frozen=True)
class Place:
    """A folder: ``path`` in the remote storage named ``storage``, or, with no
    ``storage``, in the workspace itself. ``""`` is the top."""

    storage: str = ""
    path: str = ""


@dataclass(frozen=True)
class StorageSetup:
    """A researcher's remote storages, and the workspace folders, by their role."""

    storages: Tuple[RemoteStorage, ...] = ()
    folders: Dict[str, Place] = field(default_factory=dict)

    def storage(self, name: str) -> Optional[RemoteStorage]:
        return next((s for s in self.storages if s.name == name), None)

    def with_storage(self, added: RemoteStorage) -> "StorageSetup":
        return replace(self, storages=(*self.storages, added))

    def without_storage(self, name: str) -> "StorageSetup":
        """Without the storage ``name``, nor the folders that were on it."""
        return StorageSetup(tuple(s for s in self.storages if s.name != name),
                            {role: place for role, place in self.folders.items()
                             if place.storage != name})

    def with_folder(self, role: str, place: Optional[Place]) -> "StorageSetup":
        folders = {**self.folders, role: place} if place else {
            r: p for r, p in self.folders.items() if r != role}
        return replace(self, folders=folders)


def as_saved(setup: StorageSetup) -> Dict[str, Any]:
    return {"storages": [asdict(s) for s in setup.storages],
            "folders": {role: asdict(place) for role, place in setup.folders.items()}}


def setup_of(saved: Any) -> StorageSetup:
    """A setup as saved; a list is an older file's Nextcloud connections."""
    if isinstance(saved, list):
        return StorageSetup(tuple(_older(item) for item in saved if isinstance(item, dict)))
    if not isinstance(saved, dict):
        return StorageSetup()
    storages = tuple(
        RemoteStorage(**{k: str(v) for k, v in item.items()
                         if k in RemoteStorage.__dataclass_fields__})
        for item in saved.get("storages") or [] if isinstance(item, dict))
    folders = {OLD_ROLES.get(role, role): Place(str(place.get("storage") or ""),
                                                str(place.get("path") or ""))
               for role, place in (saved.get("folders") or {}).items()
               if OLD_ROLES.get(role, role) in ROLES and isinstance(place, dict)}
    return StorageSetup(storages, folders)


def _older(item: Dict[str, Any]) -> RemoteStorage:
    """A Nextcloud connection as a file saved before there were workspace folders
    holds it."""
    return RemoteStorage(str(item.get("name") or ""), NEXTCLOUD, str(item.get("link") or ""),
                         str(item.get("password") or ""), added=str(item.get("added") or ""))


class SetupUnreadable(Exception):
    """A saved setup that cannot be read with the key at hand."""


class SetupInSession:
    """A setup kept under ``key`` in ``place``, a session's state."""

    saved = False
    kept = "kept for this session"

    def __init__(self, place: MutableMapping, key: str = "storage_setup") -> None:
        self._place, self._key = place, key

    def load(self) -> StorageSetup:
        return self._place.get(self._key) or StorageSetup()

    def store(self, setup: StorageSetup) -> None:
        self._place[self._key] = setup


class SavedSetup:
    """A user's setup, saved encrypted in a file of their own: with ``key``, or with the
    key in ``key_file``, which is made the first time a setup is saved. Nothing is
    written before that.

    :raises ValueError: for a ``key`` that is not a Fernet key.
    """

    saved = True

    def __init__(self, username: str, *, folder: Path, key: str = "",
                 key_file: Optional[Path] = None,
                 kept: str = "saved with your account") -> None:
        #: How long it is kept, as the Data storage page says it.
        self.kept = kept
        self.path = Path(folder) / f"{_hashed(username)}.json"
        self._fernet = Fernet(key.encode()) if key else None
        self.key_file = None if key else Path(key_file or DEFAULT_KEY_FILE)

    def _cipher(self, *, make: bool) -> Optional[Fernet]:
        """What encrypts the file; ``make`` the key when there is none yet."""
        if self._fernet is not None or self.key_file is None:
            return self._fernet
        if not self.key_file.is_file():
            if not make:
                return None
            self.key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                # Linked, not written in place: a key made meanwhile, by another
                # session, is kept, and a half-written one is never read.
                _write_alone(self.key_file, Fernet.generate_key() + b"\n", overwrite=False)
            except FileExistsError:
                pass
        try:
            return Fernet(self.key_file.read_bytes().strip())
        except ValueError as problem:
            if make and not any(self.path.parent.glob("*.json")):
                # Nothing anyone saved is sealed with it, so a new key loses nothing.
                self.key_file.unlink(missing_ok=True)
                return self._cipher(make=True)
            raise SetupUnreadable(
                f"Your saved data storage cannot be read: {self.key_file} is not a valid "
                "key.") from problem

    def load(self) -> StorageSetup:
        """:raises SetupUnreadable: when the file was saved with another key."""
        if not self.path.is_file():
            return StorageSetup()
        cipher = self._cipher(make=False)
        try:
            if cipher is None:
                raise InvalidToken
            data = json.loads(cipher.decrypt(self.path.read_bytes()))
        except (InvalidToken, ValueError) as problem:
            raise SetupUnreadable(
                "Your saved data storage cannot be read with this server's key.") from problem
        return setup_of(data)

    def store(self, setup: StorageSetup) -> None:
        """Write the setup, or delete the file when it is empty."""
        if not setup.storages and not setup.folders:
            self.path.unlink(missing_ok=True)
            return
        cipher = self._cipher(make=True)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _write_alone(self.path, cipher.encrypt(json.dumps(as_saved(setup)).encode()))


#: Whose setup is saved for the one person running the app on their own computer.
_OWN_COMPUTER = "own computer"


def setup_store_for(username: Optional[str], state: MutableMapping, *,
                    own_computer: bool = False):
    """Where this session's setup is kept: saved with the account behind the login, or
    on ``own_computer``; otherwise in the session's ``state``.

    :raises ValueError: for a key in ``.env`` that is not a Fernet key.
    """
    if username:
        return _saved(username)
    if own_computer:
        return _saved(_OWN_COMPUTER, kept="saved on this computer")
    return SetupInSession(state)


def _saved(whose: str, **kept) -> SavedSetup:
    key = (os.getenv(KEY) or "").strip()
    folder = Path(os.getenv(FOLDER) or DEFAULT_FOLDER).expanduser()
    key_file = Path(os.getenv(KEY_FILE) or DEFAULT_KEY_FILE).expanduser()
    try:
        return SavedSetup(whose, folder=folder, key=key, key_file=key_file, **kept)
    except ValueError as problem:
        raise ValueError(
            f"{KEY} in .env is not a valid key. Leave it out, and the app makes one of "
            "its own; or give one line of 44 characters, ending in =, made with: python "
            "-c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\"") from problem


def _hashed(username: str) -> str:
    return hashlib.sha256(username.encode()).hexdigest()


def _write_alone(path: Path, data: bytes, *, overwrite: bool = True) -> None:
    """Write ``data`` to ``path``, readable by its owner alone, all at once; when not
    ``overwrite``, :raises FileExistsError: if ``path`` is there already."""
    handle, partial = tempfile.mkstemp(dir=path.parent, suffix=".part")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(partial, 0o600)
        if overwrite:
            os.replace(partial, path)
        else:
            os.link(partial, path)
    finally:
        Path(partial).unlink(missing_ok=True)

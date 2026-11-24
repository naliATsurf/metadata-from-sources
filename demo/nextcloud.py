"""A folder a researcher shared from Nextcloud by link, reached over WebDAV: one
platform of remote storage (:mod:`demo.storage`).

The researcher shares one folder by link, with a password, and gives the app the link
and the password. The app reaches that folder, and nothing else, through Nextcloud's
public WebDAV address for the share. That address differs between Nextcloud versions:
``public.php/dav/files/<token>/`` since version 29, ``public.php/webdav/`` before, so
the first is tried and then the second. No account password is ever asked for.

Only the hosts the deployment allows are reached (:func:`demo.storage.checked_address`),
and redirects are not followed, so a host that is allowed cannot send the app on to one
that is not. Writing — a run's results sent back — needs the folder shared with *Allow
upload and editing*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import List, Optional, Tuple
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import httpx

from demo.storage import (
    MAX_DEPTH,
    MAX_FILES,
    NotThere,
    RemoteFile,
    StorageError,
    check_path,
    checked_address,
    folder_path,
    hidden,
)

_TOKEN_PATH = re.compile(r"^(?P<prefix>(?:/[^/]+)*?)(?:/index\.php)?/s/(?P<token>[A-Za-z0-9_-]+)/?$")
_DAV = "{DAV:}"
_PROPFIND = (
    '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
    "<d:resourcetype/><d:getetag/><d:getcontentlength/>"
    "</d:prop></d:propfind>"
)


class NextcloudError(StorageError):
    """What went wrong reaching a share, in words a researcher can act on."""


class NotInShare(NextcloudError, NotThere):
    """A folder or file that is not in the share: moved, renamed or deleted."""


@dataclass(frozen=True)
class Share:
    """A shared folder: where it is, and the password that opens it."""

    #: The server's address, ``https://host`` and any path Nextcloud is under.
    base: str
    token: str
    password: str = field(default="", repr=False)

    @property
    def host(self) -> str:
        return urlsplit(self.base).hostname or ""


def share_of(link: str, password: str = "", *,
             allowed: Optional[Tuple[str, ...]] = None) -> Share:
    """The share a link names, such as ``https://cloud.example.org/s/AbC123``.

    :raises StorageError: for a link that is not a Nextcloud share link, or names a host
        not in ``allowed`` (by default :func:`demo.storage.allowed_hosts`).
    """
    host, path = checked_address(link, allowed=allowed, what="A share link")
    parts = urlsplit(link.strip())
    matched = _TOKEN_PATH.match(path)
    if matched is None or parts.query or parts.fragment:
        raise NextcloudError(
            "This is not a Nextcloud share link. A share link ends in /s/ and a code, "
            "such as https://cloud.example.org/s/AbC123.")
    return Share(f"https://{host}{matched['prefix']}", matched["token"], password)


class ShareClient:
    """Reads one share. ``transport`` replaces the network, in tests."""

    def __init__(self, share: Share, *, transport: Optional[httpx.BaseTransport] = None,
                 timeout: float = 30.0) -> None:
        self.share = share
        self._client = httpx.Client(
            transport=transport, timeout=timeout, follow_redirects=False,
            headers={"User-Agent": "metasource", "X-Requested-With": "XMLHttpRequest"},
        )
        self._root: Optional[Tuple[str, Tuple[str, str]]] = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ShareClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- where the share is ------------------------------------------------

    def _addresses(self) -> List[Tuple[str, Tuple[str, str]]]:
        """The share's WebDAV address and its login, newest Nextcloud first."""
        share = self.share
        return [
            (f"{share.base}/public.php/dav/files/{share.token}/",
             ("anonymous", share.password)),
            (f"{share.base}/public.php/webdav/", (share.token, share.password)),
        ]

    def check(self) -> None:
        """Reach the share; :raises NextcloudError: saying why it cannot be reached."""
        self._dav_root()

    def _dav_root(self) -> Tuple[str, Tuple[str, str]]:
        if self._root is not None:
            return self._root
        last = None
        for address, login in self._addresses():
            response = self._request("PROPFIND", address, login, depth="0")
            if response.status_code in (404, 405):
                last = response
                continue
            self._raise_for(response)
            self._root = (address, login)
            return self._root
        raise NextcloudError(
            f"No share at this link on {self.share.host}: it may have been deleted, or "
            f"its expiry date passed. ({last.status_code if last else 'no answer'})")

    def _request(self, method: str, url: str, login: Tuple[str, str], *,
                 depth: Optional[str] = None) -> httpx.Response:
        headers = {"Depth": depth} if depth is not None else {}
        body = _PROPFIND if method == "PROPFIND" else None
        try:
            return self._client.request(method, url, auth=login, headers=headers,
                                        content=body)
        except httpx.HTTPError as problem:
            raise NextcloudError(f"{self.share.host} could not be reached: {problem}.") from problem

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise NextcloudError("The password is wrong, or the share asks for one.")
        if status == 403:
            raise NextcloudError("The share does not allow this. Share the folder with "
                                 "Allow upload and editing.")
        if 300 <= status < 400:
            raise NextcloudError(f"The share sent the app elsewhere ({status}), which it "
                                 "does not follow.")
        if status >= 400:
            raise NextcloudError(f"The share answered {status} {response.reason_phrase}.")

    # -- what it holds -----------------------------------------------------

    def folders(self, path: str = "") -> List[str]:
        """The names of the folders in ``path``, a folder of the share, but hidden ones.

        :raises NextcloudError: when ``path`` is not in the share.
        """
        return self.contents(path)[0]

    def contents(self, path: str = "") -> Tuple[List[str], List[RemoteFile]]:
        """The names of the folders directly in ``path``, a folder of the share, and its
        files, but hidden ones: one request.

        :raises NextcloudError: when ``path`` is not in the share.
        """
        address, login = self._dav_root()
        root_path = unquote(urlsplit(address).path)
        here = folder_path(path)
        response = self._listing(address + _quoted(here), login, here)
        names, files = [], []
        for entry, is_folder, size, etag in _entries(response.content, root_path):
            if entry.rstrip("/") == here.rstrip("/") or hidden(entry):
                continue
            check_path(entry.rstrip("/"))
            if is_folder:
                names.append(PurePosixPath(entry.rstrip("/")).name)
            else:
                files.append(RemoteFile(entry, size, etag))
        return sorted(names, key=str.lower), sorted(files, key=lambda f: f.path)

    def files(self, under: str = "") -> List[RemoteFile]:
        """Every file in ``under``, a folder of the share, and in the folders in it, but
        hidden ones; by default the whole share.

        :raises NextcloudError: when ``under`` is not in the share, or past
            :data:`MAX_FILES` files or :data:`MAX_DEPTH` folders deep.
        """
        address, login = self._dav_root()
        root_path = unquote(urlsplit(address).path)
        found: List[RemoteFile] = []
        folders = [(folder_path(under), 0)]
        while folders:
            folder, depth = folders.pop()
            if depth > MAX_DEPTH:
                raise NextcloudError(f"The folder goes deeper than {MAX_DEPTH} folders.")
            response = self._listing(address + _quoted(folder), login, folder)
            for path, is_folder, size, etag in _entries(response.content, root_path):
                check_path(path)
                if path.rstrip("/") == folder.rstrip("/") or hidden(path):
                    continue
                if is_folder:
                    folders.append((path.rstrip("/") + "/", depth + 1))
                else:
                    found.append(RemoteFile(path, size, etag))
                    if len(found) > MAX_FILES:
                        raise NextcloudError(f"The folder holds more than {MAX_FILES} files.")
        return sorted(found, key=lambda f: f.path)

    def listing(self, under: str = "", *, depth: int = 4,
                most: int = 300) -> Tuple[List[RemoteFile], bool]:
        """Every file in ``under`` and in the folders in it, ``depth`` folders down, but
        hidden ones, by name, size and ETag: nothing is downloaded. With it, whether
        every folder was looked in: past ``most`` folders, or ``depth``, the rest are
        not.

        :raises NextcloudError: when ``under`` is not in the share.
        """
        address, login = self._dav_root()
        root_path = unquote(urlsplit(address).path)
        found: List[RemoteFile] = []
        folders, looked, complete = [(folder_path(under), 0)], 0, True
        while folders:
            folder, level = folders.pop(0)
            if looked >= most:
                complete = False
                break
            looked += 1
            response = self._listing(address + _quoted(folder), login, folder)
            for path, is_folder, size, etag in _entries(response.content, root_path):
                check_path(path)
                if path.rstrip("/") == folder.rstrip("/") or hidden(path):
                    continue
                if not is_folder:
                    found.append(RemoteFile(path, size, etag))
                elif level < depth:
                    folders.append((path.rstrip("/") + "/", level + 1))
                else:
                    complete = False
        return sorted(found, key=lambda f: f.path), complete

    def _listing(self, url: str, login: Tuple[str, str], folder: str) -> httpx.Response:
        response = self._request("PROPFIND", url, login, depth="1")
        if response.status_code == 404:
            raise NotInShare(f"{folder.rstrip('/') or 'The shared folder'} is no longer "
                             "in the share.")
        self._raise_for(response)
        return response

    def download(self, remote: RemoteFile, to: Path, *, limit: int) -> int:
        """Write ``remote`` to ``to``; the bytes written. Stops past ``limit`` bytes."""
        address, login = self._dav_root()
        written = 0
        partial = to.with_name(to.name + ".part")
        try:
            with self._client.stream("GET", address + _quoted(remote.path),
                                     auth=login) as response:
                if response.status_code == 404:
                    raise NotInShare(f"{remote.path} is no longer in the share.")
                self._raise_for(response)
                with partial.open("wb") as out:
                    for chunk in response.iter_bytes():
                        written += len(chunk)
                        if written > limit:
                            raise NextcloudError("The share holds more than the limit.")
                        out.write(chunk)
        except httpx.HTTPError as problem:
            partial.unlink(missing_ok=True)
            raise NextcloudError(f"{self.share.host} could not be reached: {problem}.") from problem
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        partial.replace(to)
        return written

    # -- writing -----------------------------------------------------------

    def upload(self, data: bytes, path: str) -> None:
        """Write ``data`` to ``path`` in the share, making the folders it is in.

        :raises NextcloudError: when the share does not allow writing, or cannot be
            reached.
        """
        check_path(path)
        address, login = self._dav_root()
        parts = PurePosixPath(path).parts
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth]) + "/"
            made = self._request("MKCOL", address + _quoted(folder), login)
            if made.status_code not in (201, 405):     # 405: it is there already
                self._raise_for(made)
        try:
            response = self._client.request("PUT", address + _quoted(path), auth=login,
                                            content=data)
        except httpx.HTTPError as problem:
            raise NextcloudError(f"{self.share.host} could not be reached: {problem}.") from problem
        self._raise_for(response)

    def delete(self, path: str) -> None:
        """Delete the file at ``path`` in the share; one not there is no error."""
        check_path(path)
        address, login = self._dav_root()
        response = self._request("DELETE", address + _quoted(path), login)
        if response.status_code != 404:
            self._raise_for(response)


def _entries(xml: bytes, root_path: str):
    """Each response of a PROPFIND: its path under ``root_path``, whether it is a
    folder, its size and its ETag."""
    try:
        tree = ElementTree.fromstring(xml)
    except ElementTree.ParseError as problem:
        raise NextcloudError(f"The share's answer could not be read: {problem}.") from problem
    for response in tree.iter(f"{_DAV}response"):
        href = unquote(urlsplit(response.findtext(f"{_DAV}href") or "").path)
        if not href.startswith(root_path):
            continue
        path = href[len(root_path):]
        prop = response.find(f"{_DAV}propstat/{_DAV}prop")
        if prop is None:
            continue
        kind = prop.find(f"{_DAV}resourcetype")
        is_folder = kind is not None and kind.find(f"{_DAV}collection") is not None
        size = int(prop.findtext(f"{_DAV}getcontentlength") or 0)
        etag = (prop.findtext(f"{_DAV}getetag") or "").strip('"')
        yield path, is_folder, size, etag


def _quoted(path: str) -> str:
    return quote(path, safe="/")

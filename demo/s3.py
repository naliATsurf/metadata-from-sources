"""A bucket of an object store, reached over the S3 protocol: one platform of remote
storage (:mod:`demo.storage`).

The researcher gives the store's endpoint (``https://`` and its host), the bucket, and
an access key: its id and its secret. A key that reaches this bucket alone, to read and
to write, is all the app needs; one that reaches more is never used for more, but is
better not given. Only the hosts the deployment allows are reached
(:func:`demo.storage.checked_address`), and redirects are not followed.

Each request is signed with AWS Signature Version 4 (:func:`signed`), as every S3
store checks, here rather than through an SDK: the app asks for five things — list,
list by folder, read, write, delete — over ``httpx``, which it already has. Addresses
are path-style, ``https://<endpoint>/<bucket>/<key>``, which S3-compatible stores take.

A bucket has keys, not folders: a "folder" is what keys share up to a ``/``, so a
folder is listed by asking for the keys under a prefix, split at ``/``.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, quote, urlsplit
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

#: What an unsigned body's hash is, and the namespace of S3's answers.
_EMPTY = hashlib.sha256(b"").hexdigest()
_S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"
DEFAULT_REGION = "us-east-1"


class S3Error(StorageError):
    """What went wrong reaching a bucket, in words a researcher can act on."""


class NotInBucket(S3Error, NotThere):
    """A key that is not in the bucket: moved, renamed or deleted."""


def signed(method: str, url: str, headers: Dict[str, str], *, key_id: str, secret: str,
           region: str, payload: str = _EMPTY, when: Optional[datetime] = None,
           service: str = "s3") -> Dict[str, str]:
    """``headers``, with what AWS Signature Version 4 adds to sign the request: the
    time, the body's hash, and the ``Authorization`` that carries the signature.

    Every header given is signed, with the host.
    """
    when = when or datetime.now(timezone.utc)
    stamp, day = when.strftime("%Y%m%dT%H%M%SZ"), when.strftime("%Y%m%d")
    parts = urlsplit(url)
    headers = {**headers, "host": parts.netloc, "x-amz-date": stamp,
               "x-amz-content-sha256": payload}
    named = {name.lower(): " ".join(str(value).split()) for name, value in headers.items()}
    names = sorted(named)
    query = sorted((quote(k, safe="-_.~"), quote(v, safe="-_.~"))
                   for k, v in _pairs(parts.query))
    canonical = "\n".join([
        method,
        parts.path or "/",                      # as sent: S3 encodes a key once
        "&".join(f"{k}={v}" for k, v in query),
        "".join(f"{name}:{named[name]}\n" for name in names),
        ";".join(names),
        payload,
    ])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope,
                         hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for part in (day, region, service, "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return {**headers, "Authorization": (
        f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, "
        f"SignedHeaders={';'.join(names)}, Signature={signature}")}


def _pairs(query: str) -> List[Tuple[str, str]]:
    """A query's names and values, decoded, blanks kept."""
    return parse_qsl(query, keep_blank_values=True)


def _query(pairs: Dict[str, str]) -> str:
    """A query as it is signed: each name and value encoded but the unreserved
    characters, sorted by name."""
    return "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
                    for k, v in sorted(pairs.items()))


class S3Bucket:
    """Reads and writes one bucket. ``transport`` replaces the network, in tests.

    :raises StorageError: for an endpoint not allowed, or a bucket name that is not one.
    """

    def __init__(self, endpoint: str, bucket: str, *, key_id: str, secret: str,
                 region: str = "", transport: Optional[httpx.BaseTransport] = None,
                 timeout: float = 30.0) -> None:
        host, path = checked_address(endpoint, what="An endpoint")
        bucket = bucket.strip()
        if not bucket or "/" in bucket or bucket.startswith("."):
            raise S3Error("Give the bucket's name, without a /.")
        self.host, self.bucket = host, bucket
        self._base = f"https://{host}{path.rstrip('/')}/{quote(bucket)}"
        self._key_id, self._secret = key_id.strip(), secret
        self._region = region.strip() or DEFAULT_REGION
        self._client = httpx.Client(transport=transport, timeout=timeout,
                                    follow_redirects=False,
                                    headers={"User-Agent": "metasource"})

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "S3Bucket":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- requests ----------------------------------------------------------

    def _url(self, key: str = "", **query: str) -> str:
        url = f"{self._base}/{quote(key, safe='/-_.~')}" if key else f"{self._base}/"
        return f"{url}?{_query(query)}" if query else url

    def _send(self, method: str, url: str, *, body: bytes = b"",
              stream: bool = False) -> httpx.Response:
        headers = signed(method, url, {}, key_id=self._key_id, secret=self._secret,
                         region=self._region, payload=hashlib.sha256(body).hexdigest())
        try:
            request = self._client.build_request(method, url, headers=headers,
                                                 content=body or None)
            return self._client.send(request, stream=stream)
        except httpx.HTTPError as problem:
            raise S3Error(f"{self.host} could not be reached: {problem}.") from problem

    def _raise_for(self, response: httpx.Response) -> None:
        status = response.status_code
        if status < 300:
            return
        code = _error_code(response)
        if status == 403 or code in ("AccessDenied", "SignatureDoesNotMatch",
                                     "InvalidAccessKeyId"):
            raise S3Error("The access key may not do this here, or it is wrong "
                          f"({code or status}).")
        if code == "NoSuchBucket":
            raise S3Error(f"There is no bucket {self.bucket!r} on {self.host}.")
        if 300 <= status < 400:
            raise S3Error(f"The store sent the app elsewhere ({status}), which it does "
                          "not follow. Check the region and the endpoint.")
        raise S3Error(f"The store answered {status} {code or response.reason_phrase}.")

    # -- what it holds -----------------------------------------------------

    def check(self) -> None:
        """Reach the bucket; :raises S3Error: saying why it cannot be reached."""
        self._raise_for(self._send("GET", self._url(**{"list-type": "2", "max-keys": "1"})))

    def _keys(self, prefix: str, *, delimiter: str = "",
              most: int = MAX_FILES) -> Tuple[List[RemoteFile], List[str], bool]:
        """The keys under ``prefix``, and the folders when split at ``delimiter``; and
        whether all were listed, not past ``most`` keys."""
        files: List[RemoteFile] = []
        folders: List[str] = []
        token = ""
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if delimiter:
                query["delimiter"] = delimiter
            if token:
                query["continuation-token"] = token
            response = self._send("GET", self._url(**query))
            self._raise_for(response)
            try:
                tree = ElementTree.fromstring(response.content)
            except ElementTree.ParseError as problem:
                raise S3Error(f"The store's answer could not be read: {problem}.") from problem
            for item in tree.iter(f"{_S3}Contents"):
                key = item.findtext(f"{_S3}Key") or ""
                if key.endswith("/"):
                    continue
                files.append(RemoteFile(key, int(item.findtext(f"{_S3}Size") or 0),
                                        (item.findtext(f"{_S3}ETag") or "").strip('"')))
            for common in tree.iter(f"{_S3}CommonPrefixes"):
                folders.append(common.findtext(f"{_S3}Prefix") or "")
            if len(files) > most:
                return files[:most], folders, False
            token = tree.findtext(f"{_S3}NextContinuationToken") or ""
            if (tree.findtext(f"{_S3}IsTruncated") or "").lower() != "true" or not token:
                return files, folders, True

    def folders(self, path: str = "") -> List[str]:
        """The names of the folders in ``path``, but hidden ones."""
        return self.contents(path)[0]

    def contents(self, path: str = "") -> Tuple[List[str], List[RemoteFile]]:
        """The names of the folders directly in ``path``, and the keys, but hidden ones:
        listed split at ``/``, so what is under its folders is not listed."""
        prefix = folder_path(path)
        keys, folders, _ = self._keys(prefix, delimiter="/")
        names = []
        for folder in folders:
            check_path(folder)
            name = folder[len(prefix):].strip("/")
            if name and not name.startswith("."):
                names.append(name)
        files = []
        for item in keys:
            check_path(item.path)
            if not hidden(item.path[len(prefix):]):
                files.append(item)
        return sorted(names, key=str.lower), sorted(files, key=lambda f: f.path)

    def files(self, under: str = "") -> List[RemoteFile]:
        """Every key under ``under``, but hidden ones.

        :raises S3Error: past :data:`MAX_FILES` keys or :data:`MAX_DEPTH` folders deep.
        """
        files, _, complete = self._keys(folder_path(under))
        if not complete:
            raise S3Error(f"The folder holds more than {MAX_FILES} files.")
        found = []
        for item in files:
            check_path(item.path)
            if hidden(item.path):
                continue
            if len(PurePosixPath(item.path).parts) > MAX_DEPTH + 1:
                raise S3Error(f"The folder goes deeper than {MAX_DEPTH} folders.")
            found.append(item)
        return sorted(found, key=lambda f: f.path)

    def listing(self, under: str = "", *, depth: int = 4,
                most: int = 300) -> Tuple[List[RemoteFile], bool]:
        """Every key under ``under``, ``depth`` folders down at most, but hidden ones;
        and whether all were listed. ``most`` is in keys a hundredfold, a bucket being
        listed by keys rather than by folders."""
        prefix = folder_path(under)
        files, _, complete = self._keys(prefix, most=most * 100)
        found = []
        for item in files:
            check_path(item.path)
            if hidden(item.path):
                continue
            if len(PurePosixPath(item.path[len(prefix):]).parts) > depth + 1:
                complete = False
                continue
            found.append(item)
        return sorted(found, key=lambda f: f.path), complete

    def download(self, remote: RemoteFile, to: Path, *, limit: int) -> int:
        """Write ``remote`` to ``to``; the bytes written. Stops past ``limit`` bytes."""
        written = 0
        partial = to.with_name(to.name + ".part")
        response = self._send("GET", self._url(remote.path), stream=True)
        try:
            if response.status_code == 404 and _error_code(response) == "NoSuchKey":
                raise NotInBucket(f"{remote.path} is no longer in the bucket.")
            self._raise_for(response)
            with partial.open("wb") as out:
                for chunk in response.iter_bytes():
                    written += len(chunk)
                    if written > limit:
                        raise S3Error("The folder holds more than the limit.")
                    out.write(chunk)
        except httpx.HTTPError as problem:
            partial.unlink(missing_ok=True)
            raise S3Error(f"{self.host} could not be reached: {problem}.") from problem
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        finally:
            response.close()
        partial.replace(to)
        return written

    # -- writing -----------------------------------------------------------

    def upload(self, data: bytes, path: str) -> None:
        """Write ``data`` to the key ``path``."""
        check_path(path)
        self._raise_for(self._send("PUT", self._url(path), body=data))

    def delete(self, path: str) -> None:
        """Delete the key ``path``; one not there is no error."""
        check_path(path)
        response = self._send("DELETE", self._url(path))
        if response.status_code != 404:
            self._raise_for(response)


def _error_code(response: httpx.Response) -> str:
    """The ``Code`` of an S3 error answer, or ``""``."""
    try:
        response.read()
        tree = ElementTree.fromstring(response.content)
    except (ElementTree.ParseError, httpx.HTTPError):
        return ""
    return tree.findtext("Code") or tree.findtext(f"{_S3}Code") or ""

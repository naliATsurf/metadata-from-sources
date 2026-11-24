"""Files a researcher uploads, into a folder in the workspace.

An upload is files, a zip, or both, put in a folder of the name the researcher gives,
under ``uploads/`` in the workspace. A zip is unpacked, and refused whole when a path in
it leaves the folder, when it holds a link, or when it unpacks to more than the limit.
A zip whose files all sit in one folder is unpacked from inside that folder, so
``dataset.zip`` holding ``dataset/…`` gives the folder its files, not a folder in it.

The limit, for one upload once unpacked, is :data:`LIMIT_MB` megabytes. One file sent
is limited by Streamlit's ``server.maxUploadSize`` (200 MB unless set) and by the proxy
in front of the app.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Iterable, List, Tuple

#: The variable for how many megabytes one upload may hold once unpacked.
LIMIT_MB = "METASOURCE_UPLOAD_LIMIT_MB"
DEFAULT_LIMIT_MB = 500

#: How many files one upload may hold.
MAX_FILES = 5000

#: What a zip made on a Mac or Windows carries that is not the researcher's.
_LEFT_OUT = ("__MACOSX", ".DS_Store", "Thumbs.db")

_NAME = re.compile(r"[^\w .()+-]+")


class UploadRefused(Exception):
    """Why an upload was not taken, in words a researcher can act on."""


def limit_bytes() -> int:
    """How many bytes one upload may hold once unpacked."""
    try:
        megabytes = float(os.getenv(LIMIT_MB) or DEFAULT_LIMIT_MB)
    except ValueError:
        megabytes = DEFAULT_LIMIT_MB
    return int((megabytes if megabytes > 0 else DEFAULT_LIMIT_MB) * 1_000_000)


def folder_name(name: str) -> str:
    """``name`` made safe for a folder: letters, digits, spaces and ``. ( ) + - _``,
    no leading dot; empty when nothing is left."""
    cleaned = _NAME.sub("_", name).strip().lstrip(".").strip()
    return cleaned[:80]


@dataclass(frozen=True)
class Sent:
    """A file as the browser sent it: its name, and a way to read it."""

    name: str
    data: BinaryIO


def save_upload(sent: Iterable[Sent], into: Path, *, limit: int) -> List[Path]:
    """Put ``sent`` in the new folder ``into``: each zip unpacked, each other file as it
    is. The files written.

    :raises UploadRefused: when ``into`` is already there, or an upload breaks a rule;
        nothing is left behind then.
    """
    if into.exists():
        raise UploadRefused(f"There is already a folder named {into.name!r}. Remove it "
                            "first, or give the upload another name.")
    partial = into.with_name(into.name + ".part")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        room = limit
        for item in sent:
            if item.name.lower().endswith(".zip"):
                room -= _unpack(item.data, partial, room)
            else:
                name = Path(item.name).name
                if _left_out(name):
                    continue
                room -= _copy(item.data, _inside(partial, name), room)
        written = [p for p in partial.rglob("*") if p.is_file()]
        if not written:
            raise UploadRefused("The upload holds no files.")
        if len(written) > MAX_FILES:
            raise UploadRefused(f"An upload holds at most {MAX_FILES} files.")
        partial.rename(into)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return sorted(into / p.relative_to(partial) for p in written)


def _unpack(data: BinaryIO, into: Path, room: int) -> int:
    """Unpack the zip in ``data`` into ``into``; the bytes written."""
    try:
        archive = zipfile.ZipFile(data)
    except zipfile.BadZipFile as problem:
        raise UploadRefused(f"A zip could not be read: {problem}.") from problem
    with archive:
        members = [m for m in archive.infolist() if not _left_out(m.filename)]
        for member in members:
            if stat.S_ISLNK(member.external_attr >> 16):
                raise UploadRefused(f"The zip holds a link, {member.filename!r}, which "
                                    "is not unpacked.")
            _parts(member.filename)                   # refuses a path that leaves
        if len(members) > MAX_FILES:
            raise UploadRefused(f"An upload holds at most {MAX_FILES} files.")
        if sum(m.file_size for m in members) > room:
            raise UploadRefused(f"The zip unpacks to more than {room / 1e6:,.0f} MB.")
        files = [m for m in members if not m.is_dir()]
        strip = _one_folder(m.filename for m in files)
        written = 0
        for member in files:
            parts = _parts(member.filename)[strip:]
            target = _inside(into, *parts)
            with archive.open(member) as source:
                written += _copy(source, target, room - written)
    return written


def _one_folder(names: Iterable[str]) -> int:
    """1 when every file is in one folder at the zip's top, else 0."""
    tops = {_parts(name)[0] if len(_parts(name)) > 1 else None for name in names}
    return 1 if len(tops) == 1 and None not in tops else 0


def _parts(name: str) -> Tuple[str, ...]:
    """A path in a zip, by its parts; refused when it would leave the folder."""
    path = name.replace("\\", "/")
    parts = tuple(p for p in PurePosixPath(path).parts if p not in ("", "."))
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path) or ".." in parts or not parts:
        raise UploadRefused(f"The zip holds a path outside its folder, {name!r}; "
                            "nothing was unpacked.")
    return parts


def _inside(folder: Path, *parts: str) -> Path:
    target = folder.joinpath(*parts)
    if not target.resolve().is_relative_to(folder.resolve()):
        raise UploadRefused(f"{'/'.join(parts)!r} would be outside the upload's folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _copy(source: BinaryIO, target: Path, room: int) -> int:
    """Copy ``source`` to ``target``, stopping past ``room`` bytes; the bytes copied."""
    written = 0
    with target.open("wb") as out:
        while chunk := source.read(1 << 20):
            written += len(chunk)
            if written > room:
                raise UploadRefused(
                    f"The upload holds more than the {limit_bytes() / 1e6:,.0f} MB "
                    "allowed.")
            out.write(chunk)
    return written


def _left_out(name: str) -> bool:
    return any(part in _LEFT_OUT for part in name.replace("\\", "/").split("/"))

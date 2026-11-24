"""Where a module page's input comes from: the module before it, or a saved file.

A stage reads what the stage before it produced: the router a catalog, extraction a
catalog and a plan, the external lookup an extracted record. On the Modules page that is
the previous module's last run in this session — or a file saved earlier, by **Download
results** on the Pipeline page or by the command line, so one stage can be run, and run
again, without running the ones before it. A saved file is one in the workspace
(:mod:`demo.workspace`), or one sent from the reader's computer and read for the session
only.

A catalog and a plan name the dataset's files by their paths on the computer that made
them, so they are run here only when those files are here too; the page says when they
are not.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence

import streamlit as st
import yaml

from demo import workspace
from demo.components.kept_values import keep, starting, starting_index

#: How many saved files a picker lists, newest first.
LISTED = 200

THIS_SESSION, IN_WORKSPACE, YOUR_COMPUTER = (
    "This session", "Saved in the workspace", "From your computer"
)


@dataclass(frozen=True)
class Picked:
    """A module's input, and where it came from."""

    value: Any
    #: The saved file it was read from, for the command line; ``None`` for this
    #: session's run, or a file sent from the reader's computer.
    path: Optional[Path]
    #: Where it came from, in words.
    named: str


def pick_input(
    key: str,
    *,
    what: str,
    upstream: Optional[Any],
    upstream_name: str,
    patterns: Sequence[str],
    read: Callable[[str], Any],
    beside: Optional[Path] = None,
) -> Optional[Picked]:
    """A choice of where ``what`` comes from, and what it reads as; ``None`` until there
    is one that reads.

    Args:
        key: Prefix for the picker's widget keys.
        what: What the input is, in words: ``catalog``.
        upstream: The previous module's last run's ``what``, or ``None``.
        upstream_name: That module, by name: ``Catalog resolver``.
        patterns: The file names a saved ``what`` has, as globs.
        read: Turns a file's text into the input, or raises.
        beside: A file the saved one is likely beside — a catalog beside its plan —
            listed first.
    """
    options = ([THIS_SESSION] if upstream is not None else []) + [IN_WORKSPACE, YOUR_COMPUTER]
    source_key = f"{key}.source"
    source = keep(source_key, st.segmented_control(
        f"{what.capitalize()} from", options, required=True, key=source_key,
        default=starting(source_key, options[0]) if starting(source_key, options[0]) in options
        else options[0],
        help=f"This session: the {upstream_name}'s last run. Saved: a {what} file written "
             "earlier — by Download results on the Pipeline page, or the command line — "
             "so this stage runs without the ones before it.",
    ))
    if source == THIS_SESSION and upstream is not None:
        return Picked(upstream, None, f"the {upstream_name}'s last run")
    if source == YOUR_COMPUTER:
        sent = st.file_uploader(f"A {what} file", type=["json", "yaml", "yml"],
                                key=f"{key}.upload")
        if sent is None:
            return None
        return _read(read, sent.getvalue().decode("utf-8"), None,
                     f"{sent.name}, from your computer", what)
    files = saved_files(patterns, beside)
    if not files:
        st.info(f"No saved {what} in the workspace.")
        return None
    picker = f"{key}.file"
    names = [_shown(path) for path in files]
    chosen = keep(picker, st.selectbox(
        f"Saved {what}", names, index=starting_index(picker, names, names[0]) or 0,
        key=picker, help=f"Every {what} file in the workspace, newest first.",
    ))
    path = files[names.index(chosen)]
    try:
        text = path.read_text()
    except OSError as problem:
        st.error(f"`{chosen}` could not be read. {problem}")
        return None
    return _read(read, text, path, chosen, what)


def saved_files(patterns: Sequence[str], beside: Optional[Path] = None) -> List[Path]:
    """Every file under the workspace whose name matches one of ``patterns``, those
    beside ``beside`` first, then the newest."""
    found = []
    for folder, subfolders, files in os.walk(workspace.root()):
        subfolders[:] = [name for name in subfolders if not name.startswith(".")]
        found += [Path(folder) / name for name in files
                  if any(fnmatch(name, pattern) for pattern in patterns)]
    found.sort(key=lambda path: (beside is None or path.parent != beside.parent,
                                 -path.stat().st_mtime))
    return found[:LISTED]


def read_json_or_yaml(text: str) -> Any:
    """A saved file's data, JSON or YAML."""
    try:
        return json.loads(text)
    except ValueError:
        return yaml.safe_load(text)


def _read(read: Callable[[str], Any], text: str, path: Optional[Path], named: str,
          what: str) -> Optional[Picked]:
    try:
        value = read(text)
    except (KeyError, TypeError, ValueError, AttributeError, yaml.YAMLError) as problem:
        st.error(f"`{named}` cannot be read as a {what}: {problem!r}")
        return None
    return Picked(value, path, named)


def _shown(path: Path) -> str:
    """A path as the workspace names it."""
    return workspace.shown(path)

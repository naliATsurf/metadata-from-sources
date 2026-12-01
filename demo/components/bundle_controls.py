"""Controls for choosing a bundle and the sources within it.

A page that reads a bundle picks it and its sources here, and finds how its files are
classified, so these live here rather than in one page that another has to import
from. Production classifies a bundle and uses all of it; these controls exist
so a page can narrow that down and compare inputs. A file a page offers for download is
named after its bundle here too.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Callable, Optional

import streamlit as st

from demo import workspace, workspace_folders
from demo.saved_storage import DATASETS
from demo.components.folder_browser import browse_button, chosen_folder
from demo.components.kept_values import choose, current, keep, starting, starting_index
from metasource.context.registry import is_table
from metasource.context.workbook import WORKBOOK_SUFFIXES, is_workbook
from metasource.pipelines.catalog import DEFAULT_BUNDLE
from metasource.router import NONE, discover_bundle
from metasource.router.bundle import Bundle


REPO = Path(__file__).resolve().parents[2]


def in_repo(path: Path) -> str:
    """``path`` as the repository holds it, or whole when it is outside the repository:
    resolved, so one folder is written one way, whichever of its names it came by."""
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(REPO))
    except ValueError:
        return str(resolved)

# The folders at the top of the workspace that hold output rather than bundles.
NOT_BUNDLES = ("sample_output", "output", "schemas")

#: The two source kinds a bundle carries besides its data tables.
CODEBOOKS, DOCUMENTS = 0, 1
_LABELS = {CODEBOOKS: "Codebooks", DOCUMENTS: "Documents"}


def discover_bundles() -> list[str]:
    """Folders in the workspace (:mod:`demo.workspace`) that hold at least one table: a
    ``.csv`` or ``.tsv`` file, a ``.txt`` file of delimited columns, or a workbook. In a
    session's own workspace, the shipped example's too.

    Not cached: it is a directory listing, and a cached one would hide a bundle
    created while the app is running. A ``.txt`` file is only opened when its folder has
    no other table, so the listing reads little. A hidden folder is not looked in.

    Returns:
        Paths as :func:`in_repo` writes them, sorted, for the bundle picker.
    """
    places = [workspace.root(), *([workspace.EXAMPLE] if workspace.per_session() else [])]
    found: set[Path] = set()
    for place in places:
        for path in sorted(place.rglob("*")):
            inside = path.relative_to(place).parts
            if (
                path.parent in found
                or path.suffix.lower() not in (".csv", ".tsv", ".txt", *WORKBOOK_SUFFIXES)
                or inside[0] in NOT_BUNDLES
                or any(part.startswith(".") or part.endswith(".part") for part in inside)
                or not path.is_file()
            ):
                continue
            if is_workbook(path) or is_table(str(path)):
                found.add(path.parent)
    return sorted(in_repo(path) for path in found)


def bundle_label(option: str) -> str:
    """A bundle as a picker shows it: its folder's name, then where that folder is in
    the workspace.

    A selectbox cuts a long label off at its end, and bundles under one parent differ
    only in their last part — led by the path, every bundle under one long parent
    looked alike once cut. Led by the name, what is cut is what they share.
    """
    if Path(option).parent == Path("."):
        return option
    shown = Path(workspace.shown(REPO / option))
    named = f"{shown.name} · {shown.parent}" if shown.parent != Path(".") else shown.name
    # From a remote storage: fetched only once it is picked.
    return f"☁ {named}" if workspace_folders.from_remote(option) else named


def bundle_picker(action: argparse.Action, key: str) -> Path:
    """The ``--bundle`` argument as a picker, with its help text and default."""
    return pick_bundle(key, "Bundle", default=Path(action.default), help=action.help or "")


def pick_bundle(key: str, label: str, *, default: Path, help: str,
                buttons: Optional[Callable[[Path], None]] = None) -> Path:
    """One of the bundles in the workspace, or in the workspace's Datasets folder on a
    remote storage, or a folder chosen with **Browse…**, which walks the remote storages
    too (:mod:`demo.workspace_folders`). One from a remote storage is fetched once it is
    picked, and checked against the storage each time it is picked anew.

    The picker takes the whole width it is given, since a folder is named with the path
    it is in, which a narrow one cuts off. **Browse…** is under it, with the page's own
    buttons for the folder chosen (``buttons``), in a row.

    Every folder in the Datasets folder is offered, as the layout says, and none in
    them: a dataset's own files are read, not its folders'. One with no table directly
    in it says so once it is picked.

    A folder outside the workspace is not offered, even when another page hands it
    over: the default is chosen instead.

    Args:
        key: Where the choice is kept.
        label: The picker's label.
        default: The bundle chosen at first, the shipped example.
        help: The picker's help text.
        buttons: Draws the page's own buttons for the folder chosen, beside
            **Browse…**.

    Returns:
        The chosen bundle directory.
    """
    browsed = chosen_folder(f"{key}.browse")
    if browsed is not None:
        keep(key, in_repo(browsed))
    listed = workspace_folders.in_folder(DATASETS)
    local = workspace_folders.local_datasets()
    datasets = [*(listed.items if listed else ()), *(local[1] if local else ())]
    tops = [*([workspace_folders.local_path(listed.place)] if listed else []),
            *([local[0]] if local else [])]
    options = sorted({*(b for b in discover_bundles() if not _in_datasets_folder(REPO / b, tops)),
                      *(in_repo(path) for path in datasets)})
    first = in_repo(default)
    if first not in options:
        options.insert(0, first)
    kept = starting(key, first)
    if kept not in options and workspace.offered(REPO / kept) and (REPO / kept).is_dir():
        options.append(kept)
    # The picker is on the page while Browse is open, and the browser keeps showing what
    # it showed: a choice handed over through its starting index would reach the page's
    # code and not the browser, which sends its own back on the next click. Set through
    # the picker's own state, the browser is told too.
    told = browsed is not None and kept in options
    if told:
        st.session_state[key] = kept
    choice = keep(key, st.selectbox(
        label, options, index=0 if told else starting_index(key, options, first),
        format_func=bundle_label, help=help, key=key,
    ))
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        browse_button(
            f"{key}.browse", root=workspace.root(), start=REPO / choice,
            folders=workspace_folders.browsed, root_name=workspace.root_name(),
            help="Choose a folder in the workspace, or in a remote storage, under "
                 "remote: the folder you choose there is fetched, and only it.",
        )
        if buttons is not None:
            buttons(REPO / choice)
    problem = workspace_folders.ready(REPO / choice, picked_by=key)
    if problem:
        st.error(problem)
    elif not workspace_folders.holds_table(REPO / choice) and (REPO / choice).is_dir():
        st.warning(_no_table_directly_in(REPO / choice), icon=":material/folder_off:")
    if listed is not None and listed.problem:
        st.warning(listed.problem)
    return REPO / choice


def _in_datasets_folder(folder: Path, tops: list[Path]) -> bool:
    """Whether ``folder`` is in the Datasets folder, at one of ``tops``: what it offers
    is what the layout says (:func:`demo.workspace_folders.local_datasets`), not every
    folder in it holding a table. What is fetched from a storage and the uploads are
    not in it, even when it is the workspace itself."""
    folder, own = folder.resolve(), workspace.root().resolve()
    apart = (own / workspace.REMOTE, own / workspace.UPLOADS)
    for top in tops:
        if folder == top or not folder.is_relative_to(top):
            continue
        if top == own and any(folder.is_relative_to(other) for other in apart):
            continue
        return True
    return False


def _no_table_directly_in(bundle: Path) -> str:
    """Why ``bundle`` has nothing to read: no table directly in it; and where its tables
    are, when they are in a folder in it."""
    deeper = next((path.parent for path in sorted(bundle.rglob("*"))
                   if path.is_file()
                   and path.suffix.lower() in (".csv", ".tsv", *WORKBOOK_SUFFIXES)
                   and not any(part.startswith(".")
                               for part in path.relative_to(bundle).parts)), None)
    where = f" Its tables are in `{deeper.relative_to(bundle).as_posix()}`." if deeper else ""
    return (f"No table directly in `{bundle.name}`: only the files directly in a "
            f"dataset's folder are read.{where}")


def choose_bundle(key: str, bundle: Path) -> None:
    """Set the bundle picker of the page under ``key`` to ``bundle``; one outside the
    workspace is not offered, and the picker shows its default instead."""
    choose(f"{key}.bundle", in_repo(bundle))


def bundle_sources(bundle: str) -> tuple[list[str], list[str]]:
    """The codebooks and documents auto-discovery finds in ``bundle``."""
    try:
        found = classified(Path(bundle))
    except ValueError:
        return [], []
    return [p.name for p in found.codebooks], [p.name for p in found.documents]


def classified(bundle: Path) -> Bundle:
    """``bundle``'s files sorted into their roles, as :func:`discover_bundle` sorts them.

    Classification reads each CSV and PDF, so it is cached — but on what the directory
    holds, not just its path. Keyed on the path alone, a file added to or edited in the
    bundle while the app runs would never be offered.

    :raises ValueError: as :func:`discover_bundle` does, for a folder with no data table.
    """
    return _classified(str(bundle), _listing(str(bundle)))


def _listing(bundle: str) -> tuple[tuple[str, int], ...]:
    """Each file in ``bundle`` with its modification time: what the cache keys on."""
    root = Path(bundle)
    if not root.is_dir():
        return ()
    return tuple(sorted((p.name, p.stat().st_mtime_ns) for p in root.iterdir() if p.is_file()))


@st.cache_data(show_spinner=False)
def _classified(bundle: str, listing: tuple[tuple[str, int], ...]) -> Bundle:
    """Classify ``bundle``; ``listing`` only keys the cache."""
    return discover_bundle(Path(bundle))


def selected_bundle(key: str) -> str:
    """The bundle the form currently has, so the source pickers can look inside it."""
    chosen = current(f"{key}.bundle")
    path = REPO / chosen if chosen else DEFAULT_BUNDLE
    return str(path if workspace.offered(path) else DEFAULT_BUNDLE)


def source_picker(kind: int):
    """Build an override that ticks off the discovered sources of one kind.

    Production resolves whatever the bundle contains; this page exists to try
    subsets, so it shows what was found and lets each be turned off. Everything is
    selected by default, which is the production behaviour.
    """
    def picker(action: argparse.Action, key: str) -> list[str] | None:
        bundle = selected_bundle(key.rsplit(".", 1)[0])
        options = bundle_sources(bundle)[kind]
        if not options:
            st.caption(f"No {_LABELS[kind].lower()} found in this bundle.")
            return [NONE]
        # A selection belongs to its bundle. Under one key for every bundle, the
        # widget kept a selection whose files the next bundle does not have, and
        # came back empty — silently resolving with none of them.
        widget = f"{key}@{bundle}"
        chosen = keep(widget, st.multiselect(
            _LABELS[kind], options,
            default=[o for o in starting(widget, options) if o in options],
            help=action.help, key=widget,
        ))
        # An empty pick means "use none", which the CLI spells as the NONE token —
        # so the command line shown beside the form reproduces this run exactly.
        return chosen or [NONE]
    return picker

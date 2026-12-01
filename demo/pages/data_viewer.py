"""See a bundle's files as the pipeline reads them, to check each is read as it should be.

A file read wrongly fails quietly: a table read with the wrong delimiter is one column,
a README in another encoding has odd characters, a PDF read out of order runs its
columns together, and every stage after works on what was read. So this page lists a
bundle's files as the resolver sorts them (:func:`metasource.router.discover_bundle`)
and shows the one picked as the pipeline reads it (:mod:`demo.components.file_view`).
A file the pipeline does not read is listed too, with why.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import streamlit as st

from demo import navigation, workspace
from demo.components import file_view
from demo.components.bundle_controls import choose_bundle, classified, pick_bundle
from demo.components.kept_values import choose, keep, starting_index
from metasource.pipelines import DEFAULT_BUNDLE
from metasource.context.workbook import WorkbookLayout
from metasource.router.bundle import Bundle

KEY = "data_viewer"
TITLE = "Data viewer"

#: The roles a file is listed under, in the order they are listed: each one's mark and
#: what it is called.
TABLE, WORKBOOK, CODEBOOK, DOCUMENT, UNREAD, UNUSED = (
    "table", "workbook", "codebook", "document", "unread", "unused"
)
ROLES = {
    TABLE: ("📊", "data table"),
    WORKBOOK: ("📗", "workbook"),
    CODEBOOK: ("📖", "codebook"),
    DOCUMENT: ("📄", "document"),
    UNREAD: ("🚫", "not read"),
    UNUSED: ("▫️", "not used"),
}


def open_on(bundle: Path) -> None:
    """Show ``bundle``'s files, switching to this page — another page's way in."""
    choose_bundle(KEY, bundle)
    navigation.go_to("data")


def open_at(bundle: Path, file: Path, *, page: Optional[int] = None) -> None:
    """Show ``file`` of ``bundle`` — a PDF on ``page`` — switching to this page.

    A piece of a workbook is not a file of the folder: the workbook is shown, on the
    sheet and the piece.

    Both are resolved, as the folder picker writes its folder: what is kept for the
    file is keyed by the folder's path, and must be found under the one it picks.
    """
    bundle, file = Path(bundle).resolve(), Path(file).resolve()
    choose_bundle(KEY, bundle)
    name = file.name
    try:
        found = classified(bundle)
    except ValueError:
        found = None
    for workbook, layout in (found.workbooks.items() if found else ()):
        sheet = next((s for s in layout.sheets
                      if any(Path(r.path).resolve() == file for r in s.regions)), None)
        if sheet is not None:
            name, shown = workbook, bundle / workbook
            # Not kept values: the pickers are keyed by the file and start from these.
            st.session_state[f"{KEY}.sheet@{shown}"] = sheet.name
            st.session_state[f"{KEY}.piece@{shown}@{sheet.name}"] = str(file)
            break
    choose(f"{KEY}.file@{bundle}", name)
    if page is not None:
        st.session_state[f"{KEY}.page@{bundle / name}"] = page
    navigation.go_to("data")


def main() -> None:
    """Render the page: a folder, its files, and the file picked as the pipeline reads it."""
    def use(bundle: Path) -> None:
        if st.button("Use in Pipeline", key=f"{KEY}.use",
                     help="Run the pipeline on this folder: the Pipeline page, set to it."):
            # Imported here: the Pipeline page imports this one, for its own way in.
            from demo.pages import pipeline

            pipeline.open_on(bundle=bundle)

    # Wide: a folder is named with the path it is in, which a narrow picker cuts off.
    picker, _ = st.columns([2, 1])
    with picker:
        bundle = pick_bundle(
            f"{KEY}.bundle", "Folder", default=DEFAULT_BUNDLE, buttons=use,
            help="A dataset's folder. Its files are listed as the pipeline sorts them, by "
                 "their contents.",
        )
    if not bundle.is_dir():
        st.warning(f"There is no folder `{workspace.shown(bundle)}`.")
        return
    try:
        found: Optional[Bundle] = classified(bundle)
    except ValueError as problem:
        st.warning(f"{problem} The pipeline reads a folder with a data table in CSV.")
        found = None
    files = roles_of(bundle, found)
    if not files:
        st.info("The folder holds no files.")
        return

    listing, view = st.columns([1, 3], gap="large")
    with listing:
        name = _file_picker(bundle, files)
    role, note = files[name]
    # Keyed by file: Streamlit matches elements by position, so without a subtree of
    # its own the next file's tabs and tables inherit the last one's state.
    with view, st.container(key=f"{KEY}_file_{re.sub(r'[^A-Za-z0-9]+', '_', name)}"):
        st.markdown(f"#### {name}")
        _render(bundle / name, role, note, found)


def roles_of(bundle: Path, found: Optional[Bundle]) -> dict[str, tuple[str, str]]:
    """Each file in ``bundle``, by name, with its role and a note, in the order they are
    listed: data tables, workbooks, codebooks, documents, then the rest.

    A workbook is listed once, with what it holds: its pieces are not files of the
    folder. Hidden files (a ``.DS_Store``) are left out; folders inside it are not read.
    """
    roles: dict[str, tuple[str, str]] = {}
    if found is not None:
        here = bundle.resolve()
        for role, paths in ((TABLE, found.tables), (CODEBOOK, found.codebooks),
                            (DOCUMENT, found.documents)):
            roles.update({p.name: (role, "") for p in paths if p.resolve().parent == here})
            if role == TABLE:
                roles.update({
                    name: (WORKBOOK, _holds(layout, set(found.codebooks)))
                    for name, layout in found.workbooks.items()
                })
        roles.update({name: (UNREAD, why) for name, why in sorted(found.unread.items())})
    for path in sorted(bundle.iterdir()):
        if path.is_file() and not path.name.startswith(".") and path.name not in roles:
            roles[path.name] = (UNUSED, "")
    return roles


def _file_picker(bundle: Path, files: dict[str, tuple[str, str]]) -> str:
    """The file to show, under its role. The pick belongs to its folder."""
    names = list(files)
    key = f"{KEY}.file@{bundle}"
    return keep(key, st.radio(
        "Files", names, index=starting_index(key, names, names[0]) or 0, key=key,
        format_func=lambda name: f"{ROLES[files[name][0]][0]} {name}",
        captions=[_caption(*files[name]) for name in names],
    ))


def _holds(layout: WorkbookLayout, codebooks: set[Path]) -> str:
    """What a workbook holds, as its caption says it: ``3 tables, a codebook, notes``."""
    tables = [p for p in layout.tables if p not in codebooks]
    books = [p for p in layout.tables if p in codebooks]
    held = [_count(len(tables), "table"), _count(len(books), "codebook")]
    return ", ".join([h for h in held if h] + (["notes"] if layout.notes else []))


def _count(n: int, thing: str) -> str:
    return "" if n == 0 else f"a {thing}" if n == 1 else f"{n} {thing}s"


def _caption(role: str, note: str) -> str:
    called = ROLES[role][1]
    return f"{called}: {note}" if note else called


def _render(path: Path, role: str, note: str, found: Optional[Bundle]) -> None:
    called = ROLES[role][1].capitalize()
    if role == WORKBOOK and found is not None:
        file_view.render_workbook(
            path, found.workbooks[path.name], codebooks=set(found.codebooks), key=KEY,
        )
    elif role in (TABLE, CODEBOOK):
        file_view.render_table(path, called)
    elif role == DOCUMENT:
        file_view.render_document(path, called, key=KEY)
    elif role == UNREAD:
        st.warning(f"The pipeline does not read this file: {note}.")
        if path.suffix.lower() == ".pdf":
            file_view.render_document(path, called, key=KEY)
    else:
        file_view.render_unused(path)


if __name__ == "__main__":
    main()

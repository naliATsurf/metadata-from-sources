"""Choosing a folder on the server by walking the workspace, rather than typing its path.

A page that reads a folder on the server shows its path as the computer writes it, and
**Browse…** to choose another (:func:`browse_button`): a dialog that shows the folder's
path, each part of it a click away, its subfolders, each a click away too, and **Use
this folder** choosing the one shown. It never goes above its ``root``, the workspace,
so a server several readers share shows each only what is under it.

What it walks is a :class:`LocalFolders`: by default the folders on the server as they
are. A page may hand it one that also lists folders not on the server yet, such as a
Nextcloud share's (:mod:`demo.workspace_folders`), and brings the one chosen onto the
server before it is handed over.

The dialog stays open across the page's reruns until it is closed or a folder is
chosen: whether it is open is kept in the session, not left to the click that opened it.
A folder chosen is handed over on the page's next run, through :func:`chosen_folder`,
before the page draws the control it sets: the dialog runs on its own, and a control
outside it cannot be set from inside it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional

import streamlit as st

from demo.components.marks import escape_markdown


class Unreachable(Exception):
    """Folders that cannot be listed or brought here now, saying why."""


class LocalFolders:
    """The folders on the server, as they are; what :func:`browse_button` walks."""

    def is_folder(self, path: Path) -> bool:
        return path.is_dir()

    def folders(self, path: Path) -> List[Path]:
        """The folders in ``path``, but hidden ones and those still being written.

        :raises Unreachable: when they cannot be listed now.
        """
        if not path.is_dir():
            return []
        return sorted((p for p in path.iterdir() if p.is_dir() and not p.name.startswith(".")
                       and not p.name.endswith(".part")), key=lambda p: p.name.lower())

    def icon(self, path: Path) -> str:
        return ":material/folder:"

    def bring(self, path: Path) -> Path:
        """``path`` on the server, once it is chosen.

        :raises Unreachable: when it cannot be brought here now.
        """
        return path


def chosen_folder(key: str) -> Optional[Path]:
    """The folder chosen in the browser under ``key`` since the last run, once; to be
    read before the control it sets is drawn."""
    chosen = st.session_state.pop(f"{key}.chosen", None)
    return Path(chosen) if chosen else None


def browse_button(
    key: str, *, root: Path, start: Path, help: str = "",
    folders: Callable[[], LocalFolders] = LocalFolders, label: str = "Browse…",
    root_name: Optional[str] = None,
    on_choose: Optional[Callable[[Path], Optional[str]]] = None,
) -> None:
    """**Browse…**, or ``label``, opening the folders under ``root`` at ``start``, or at
    ``root`` when ``start`` is not in it; the folder chosen is :func:`chosen_folder`'s on
    the next run. ``folders`` makes what is walked, only once the dialog is open.

    A page opens it without a click by setting ``<key>.open``, and ``<key>.at`` to the
    folder it opens at. With ``root_name``, the path starts at ``root`` under that name,
    and what is above it is not shown: a session's own folder, whose name on the server
    says nothing to the reader.

    ``on_choose`` takes the folder chosen while the dialog is still open, and says why
    it will not do, or ``None``. The dialog closes only once the next full run of the
    page ends, so what choosing a folder sets off is done here, under the dialog's own
    spinner, and the run that closes it is a quick one; a folder refused keeps the
    dialog open, saying why."""
    opened = f"{key}.open"
    if st.button(label, key=key, icon=":material/folder_open:", help=help):
        st.session_state[opened] = True
        st.session_state[f"{key}.at"] = str(_within(root, start, folders()))
    if st.session_state.get(opened):
        _browse(key, root=root, walked=folders(), root_name=root_name,
                on_choose=on_choose)


def _within(root: Path, folder: Path, walked: LocalFolders) -> Path:
    """``folder``, when it is a folder under ``root``; else ``root``."""
    root, folder = root.resolve(), folder.resolve()
    return folder if folder.is_relative_to(root) and walked.is_folder(folder) else root


def _browse(key: str, *, root: Path, walked: LocalFolders,
            root_name: Optional[str] = None,
            on_choose: Optional[Callable[[Path], Optional[str]]] = None) -> None:
    opened, at_key = f"{key}.open", f"{key}.at"

    def close() -> None:
        st.session_state[opened] = False

    def go(folder: Path) -> None:
        st.session_state[at_key] = str(folder)

    @st.dialog("Choose a folder", width="large", on_dismiss=close)
    def browse() -> None:
        here = _within(root, Path(st.session_state.get(at_key, root)), walked)
        top = root.resolve()
        _render_path(key, top, here, go, root_name)
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.button("Up", key=f"{key}.up", icon=":material/arrow_upward:",
                      disabled=here == top, on_click=go, args=(here.parent,))
            use = st.button("Use this folder", key=f"{key}.use", type="primary")
        if use:
            try:
                chosen = walked.bring(here)
                refused = on_choose(chosen) if on_choose is not None else None
            except Unreachable as problem:
                refused = str(problem)
            if refused:
                st.error(refused)
            else:
                close()
                st.session_state[f"{key}.chosen"] = str(chosen)
                st.rerun()
        try:
            inside = walked.folders(here)
        except Unreachable as problem:
            st.warning(str(problem))
            return
        if not inside:
            st.caption("No folders in it.")
            return
        with st.container(height=360 if len(inside) > 8 else "content", gap="xxsmall"):
            for index, folder in enumerate(inside):
                st.button(
                    escape_markdown(folder.name),
                    key=f"{key}.into.{index}", type="tertiary", icon=walked.icon(folder),
                    on_click=go, args=(folder,),
                )

    browse()


def _render_path(key: str, top: Path, here: Path, go: Callable[[Path], None],
                 root_name: Optional[str] = None) -> None:
    """``here``'s path, each part from the workspace down a button that goes to it: as
    the computer writes it, the parts above the workspace as text; or, with
    ``root_name``, from the workspace under that name, and nothing above it."""
    with st.container(horizontal=True, vertical_alignment="center", gap=None):
        if root_name is None:
            st.markdown(f"`{escape_markdown(str(top.parent).rstrip('/') + '/')}`",
                        width="content")
        parts = [top, *(top / Path(*here.relative_to(top).parts[:n])
                        for n in range(1, len(here.relative_to(top).parts) + 1))]
        for index, folder in enumerate(parts):
            if index:
                st.markdown("`/`", width="content")
            name = root_name if index == 0 and root_name is not None else folder.name
            st.button(escape_markdown(name), key=f"{key}.path.{index}",
                      type="tertiary", on_click=go, args=(folder,),
                      disabled=folder == here,
                      help=None if root_name is not None else str(folder))

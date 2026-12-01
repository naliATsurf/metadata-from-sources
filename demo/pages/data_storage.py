"""Data storage: where a researcher connects their remote storage, and sets the
workspace's three folders — Datasets, Schemas, Results.

A page of its own, apart from the app's: while it is open (:func:`is_open`), the app
hides its bar and shows this page in place of the one the address names. It opens by
itself on a researcher's first page after logging in, and from **Data storage** top
right; **Continue** closes it, and the page under it is back as it was.

**Workspace folders** says where each folder is — ☁ a remote storage and the path in
it, or the workspace — with **Change…**, which walks the workspace and every remote
storage without fetching anything, and a button to unset it. A Results folder on a
remote storage is set only once a file can be written there and deleted again.

**Remote storage** lists the researcher's storages, with **+ Add storage** and a search
above them. **Use** points the workspace's three folders at a storage: its folders
named ``datasets``, ``schemas`` and ``results``, else its top folder, and a
``results`` folder made there once it can be written to. The first storage added is
used at once. **Uploads** are this session's.

No instructions on the page: labels and layout carry it, and tooltips the rest.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit

import streamlit as st

from demo import workspace, workspace_folders
from demo.components.folder_browser import browse_button, chosen_folder
from demo.components.marks import escape_markdown
from demo.saved_storage import (
    DATASETS,
    NEXTCLOUD,
    OLD_ROLES,
    PLATFORMS,
    RESULTS,
    ROLES,
    S3,
    SCHEMAS,
    Place,
    RemoteStorage,
    SetupUnreadable,
    StorageSetup,
)
from demo.storage import StorageError, allowed_hosts, can_write, remove_copy
from demo.uploads import Sent, UploadRefused, folder_name, limit_bytes, save_upload

KEY = "storage"
TITLE = "Data storage"

#: Whether the page is open, in place of the app's pages.
_OPEN = f"{KEY}.open"

#: Whether the dialog to add a storage is open.
_ADDING = f"{KEY}.adding"

_LABELS = {DATASETS: "Datasets", SCHEMAS: "Schemas", RESULTS: "Results"}
_KINDS = {DATASETS: "dataset", SCHEMAS: "schema", RESULTS: "result"}
_TOLD = ("With Use LLM on, the files a run reads are sent to the model provider this "
         "server uses.")


def open_page() -> None:
    """Open this page, in place of the app's, on the next run."""
    st.session_state[_OPEN] = True


def is_open() -> bool:
    return bool(st.session_state.get(_OPEN))


def close_page() -> None:
    st.session_state[_OPEN] = False


def main(back_to: str = "the app") -> None:
    """Render the page: Continue, to ``back_to``, the title of the page under it; the
    workspace folders; and the storage, one at a time."""
    with st.container(horizontal=True, vertical_alignment="center"):
        st.title(TITLE, anchor=False)
        if st.button(f"Continue to {back_to}", key=f"{KEY}.continue", type="primary",
                     icon=":material/arrow_forward:", width="content"):
            close_page()
            st.rerun()
    try:
        store = workspace_folders.setup_store()
    except ValueError as problem:
        st.error(str(problem))
        return
    try:
        current = store.load()
    except SetupUnreadable as problem:
        st.error(str(problem))
        if st.button("Forget saved data storage", key=f"{KEY}.forget"):
            store.store(StorageSetup())
            st.rerun()
        return
    _workspace_folders(current, store)
    _storage(current, store)


# ---------------------------------------------------------------------------
# Workspace folders
# ---------------------------------------------------------------------------


def _workspace_folders(current: StorageSetup, store) -> None:
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Workspace folders", anchor=False)
        if current.storages and st.button(
                "Refresh", key=f"{KEY}.refresh", icon=":material/refresh:", width="content",
                help="Show what you added to your storage since its files were last "
                     "listed, every five minutes."):
            workspace_folders.refresh()
            st.rerun()
    for role in ROLES:
        _folder_row(role, current, store)


def _folder_row(role: str, current: StorageSetup, store) -> None:
    changing = f"{KEY}.folder.{role}"
    chosen_folder(changing)                # set already, as it was chosen: _set_folder
    place = current.folders.get(role)
    listed = workspace_folders.in_folder(role)
    name, where, change = st.columns([1, 4, 2], vertical_alignment="center")
    name.markdown(f"**{_LABELS[role]}**")
    with where:
        if place is None:
            st.markdown("—")
        else:
            counted = (f" · {_count(len(listed.items), _KINDS[role])}"
                       if listed is not None and not listed.problem else "")
            st.markdown(f"{escape_markdown(workspace_folders.said(place))}{counted}")
    with change, st.container(horizontal=True, gap="small"):
        browse_button(
            changing, root=workspace.root(),
            start=workspace_folders.local_path(place) if place else workspace.root(),
            folders=lambda: workspace_folders.browsed(fetch=False), label="Change…",
            root_name=workspace.root_name(),
            on_choose=lambda chosen: _set_folder(role, chosen, store),
            help=f"The folder the workspace's {_LABELS[role].lower()} are in: in a "
                 "remote storage, under remote, or in the workspace.")
        if place is not None and st.button(
                "", key=f"{KEY}.unset.{role}", icon=":material/close:", type="tertiary",
                help=f"Unset the {_LABELS[role]} folder."):
            store.store(current.with_folder(role, None))
            st.rerun()
    if listed is not None and listed.problem:
        st.warning(listed.problem)


def _set_folder(role: str, chosen: Path, store) -> Optional[str]:
    """Set the folder ``role`` to ``chosen``, while the dialog it was chosen in is still
    open: a Results folder on a remote storage only once it can be written to, and what
    the folder holds listed now, so the run that closes the dialog has it at hand. Why
    it will not do, or ``None``."""
    current = store.load()
    place = workspace_folders.place_of(chosen, list(current.storages))
    if place is None:
        return "That folder is outside the workspace."
    if role == RESULTS and place.storage:
        try:
            with st.spinner("Checking it can be written to…"), \
                    workspace_folders.client_for(current.storage(place.storage)) as client:
                can_write(client, place.path)
        except StorageError as problem:
            return f"Results cannot be saved there: {problem}"
    store.store(current.with_folder(role, place))
    workspace_folders.in_folder(role)
    return None


# ---------------------------------------------------------------------------
# Storage: the remote storages, and this session's uploads
# ---------------------------------------------------------------------------


def _storage(current: StorageSetup, store) -> None:
    remote, uploads = st.tabs(["Remote storage", "Uploads"])
    with remote:
        _remote_storage(current, store)
    with uploads:
        _uploads()


def _remote_storage(current: StorageSetup, store) -> None:
    """**+ Add storage** and the search over the list, then the list: each storage with
    whether the workspace points to it, **Use** and **Remove**."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        if st.button("Add storage", key=f"{KEY}.add", icon=":material/add:",
                     type="primary" if not current.storages else "secondary"):
            st.session_state[_ADDING] = True
        sought = st.text_input(
            "Search", key=f"{KEY}.search", placeholder="Search", icon=":material/search:",
            label_visibility="collapsed") if current.storages else ""
    if st.session_state.get(_ADDING):
        _add(current, store)
    shown = [storage for storage in current.storages if _matches(storage, sought)]
    for storage in shown:
        _remote(storage, current, store)
    if current.storages and not shown:
        st.caption(f"No storage matches “{sought}”.")


def _matches(storage: RemoteStorage, sought: str) -> bool:
    sought = (sought or "").strip().lower()
    return not sought or any(sought in part.lower() for part in (
        storage.name, PLATFORMS.get(storage.platform, ""), _host(storage), storage.bucket))


def _remote(storage: RemoteStorage, current: StorageSetup, store) -> None:
    used = [_LABELS[role] for role, place in current.folders.items()
            if place.storage == storage.name]
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        with st.container(gap=None):
            st.markdown(f"**{escape_markdown(storage.name)}**"
                        + (" :green-badge[In use]" if used else ""))
            st.caption(" · ".join(filter(None, [
                PLATFORMS.get(storage.platform, ""), _host(storage), storage.bucket,
                ", ".join(used)])))
        if st.button("Use", key=f"{KEY}.use_storage.{storage.name}",
                     icon=":material/check_circle:", width="content",
                     disabled=len(used) == len(ROLES),
                     help="Point the workspace's Datasets, Schemas and Results folders "
                          "at this storage: its folders of those names, or its top folder, "
                          "and a results folder there."):
            problem = _use(storage, current, store)
            if problem:
                st.warning(problem)
            else:
                st.rerun()
        if st.button("Remove", key=f"{KEY}.remove.{storage.name}",
                     icon=":material/delete:", width="content",
                     help="Forget this storage, and delete what was fetched from it. "
                          "Nothing in the storage is touched."):
            store.store(current.without_storage(storage.name))
            remove_copy(workspace_folders.copy_of(storage.name))
            st.rerun()


def _host(storage: RemoteStorage) -> str:
    return urlsplit(storage.address).hostname or ""


def _use(storage: RemoteStorage, current: StorageSetup, store) -> Optional[str]:
    """Point the workspace's three folders at ``storage``, and list what they hold now,
    so the page has it at hand. What could not be set, or ``None``."""
    try:
        with st.spinner(f"Listing files in {storage.name}…"), \
                workspace_folders.client_for(storage) as client:
            used, problem = _its_folders(current, storage, client)
    except StorageError as problem:
        return str(problem)
    store.store(used)
    workspace_folders.in_folder(DATASETS)
    return problem


def _its_folders(current: StorageSetup, storage: RemoteStorage, client) -> tuple:
    """``current`` with every workspace folder on ``storage``: its folder of that name;
    else, for datasets and schemas, its top folder, and for results a ``results``
    folder, made by the check that it can be written to. With it, why Results could
    not be set there, or ``None``."""
    named = {folder.lower(): folder for folder in client.folders("")}
    # A storage set up before schemas were called that keeps them in its standards folder.
    old_names = {new: old for old, new in OLD_ROLES.items()}
    problem = None
    for role in ROLES:
        path = named.get(role, named.get(old_names.get(role, ""),
                                         RESULTS if role == RESULTS else ""))
        if role == RESULTS:
            try:
                can_write(client, path)
            except StorageError as refused:
                current = current.with_folder(role, None)
                problem = f"Results cannot be saved on {storage.name}: {refused}"
                continue
        current = current.with_folder(role, Place(storage.name, path))
    return current, problem


def _close_adding() -> None:
    st.session_state[_ADDING] = False


@st.dialog("Add storage", width="large", on_dismiss=_close_adding)
def _add(current: StorageSetup, store) -> None:
    hosts = allowed_hosts()
    if not hosts:
        st.warning("This server may reach no remote storage.")
        return
    platform = st.segmented_control(
        "Platform", [NEXTCLOUD, S3], key=f"{KEY}.platform", required=True,
        default=NEXTCLOUD, format_func=lambda kind: PLATFORMS[kind])
    allowed = f"Allowed here: {', '.join(hosts)}."
    with st.form(f"{KEY}.add.{platform}", clear_on_submit=True, border=False):
        name = st.text_input("Name", key=f"{KEY}.name", max_chars=80,
                             help="Your own name for this storage.")
        more = {}
        if platform == NEXTCLOUD:
            address = st.text_input(
                "Share link", key=f"{KEY}.link", placeholder=f"https://{hosts[0]}/s/…",
                help="A folder shared by link, with a password and an expiry date; with "
                     "Allow upload and editing, for results to be saved there. Only that "
                     f"folder is reached. {allowed}")
            secret = st.text_input("Share password", type="password", key=f"{KEY}.password")
        else:
            address = st.text_input("Endpoint", key=f"{KEY}.endpoint",
                                    placeholder=f"https://{hosts[0]}", help=allowed)
            more["bucket"] = st.text_input("Bucket", key=f"{KEY}.bucket")
            more["key_id"] = st.text_input(
                "Access key ID", key=f"{KEY}.key_id",
                help="A key that reaches this bucket alone, to read and to write.")
            secret = st.text_input("Secret access key", type="password", key=f"{KEY}.secret")
            more["region"] = st.text_input("Region", key=f"{KEY}.region",
                                           placeholder="us-east-1")
        if not st.form_submit_button("Connect", type="primary", help=_TOLD):
            return
    name = name.strip()
    if not folder_name(name):
        st.error("Give the storage a name.")
        return
    if folder_name(name) in {folder_name(s.name) for s in current.storages}:
        st.error(f"There is already a storage named {name!r}.")
        return
    added = RemoteStorage.new(name, platform, address, secret,
                              **{k: v.strip() for k, v in more.items()})
    try:
        with st.spinner(f"Reaching {name}…"), workspace_folders.client_for(added) as client:
            client.check()
            current = current.with_storage(added)
            if not current.folders:          # the first: the workspace points to it
                current, _ = _its_folders(current, added, client)
    except StorageError as problem:
        st.error(str(problem))
        return
    store.store(current)
    # The dialog closes once the next run ends: what the folders hold is listed here,
    # so that run is a quick one.
    workspace_folders.in_folder(DATASETS)
    _close_adding()
    st.rerun()


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


def _uploads() -> None:
    uploads = workspace.root() / workspace.UPLOADS
    for folder in _folders(uploads):
        _uploaded(folder)
    with st.form(f"{KEY}.upload", clear_on_submit=True, border=True):
        name = st.text_input(
            "Folder name", key=f"{KEY}.upload_name", max_chars=80,
            help="The folder the files go in. Left empty, a zip's name.")
        sent = st.file_uploader(
            "Files or a zip", accept_multiple_files=True, key=f"{KEY}.files",
            help="A dataset's tables and documents, a schema as a YAML file, or a zip "
                 f"of them. At most {limit_bytes() / 1e6:,.0f} MB once unpacked. Kept for "
                 "this session.")
        if not st.form_submit_button("Upload", type="primary", help=_TOLD):
            return
    if not sent:
        st.error("Choose the files to upload.")
        return
    zips = [Path(f.name).stem for f in sent if f.name.lower().endswith(".zip")]
    named = folder_name(name or (zips[0] if zips else ""))
    if not named:
        st.error("Give the upload a folder name.")
        return
    try:
        with st.spinner("Unpacking…"):
            save_upload([Sent(f.name, f) for f in sent], uploads / named, limit=limit_bytes())
    except UploadRefused as problem:
        st.error(str(problem))
        return
    st.rerun()


def _folders(place: Path) -> List[Path]:
    if not place.is_dir():
        return []
    return sorted((p for p in place.iterdir() if p.is_dir() and not p.name.startswith(".")
                   and not p.name.endswith(".part")), key=lambda p: p.name.lower())


def _uploaded(folder: Path) -> None:
    files = [p for p in folder.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    with st.container(border=True):
        st.markdown(f"**{escape_markdown(folder.name)}**")
        st.caption(f"{_count(len(files), 'file')} · {size / 1e6:,.1f} MB")
        with st.container(horizontal=True, gap="small"):
            use = st.button("Use in Pipeline", key=f"{KEY}.use.{folder.name}",
                            icon=":material/play_circle:",
                            help="Run the pipeline on this folder.")
            remove = st.button("Remove", key=f"{KEY}.delete.{folder.name}",
                               icon=":material/delete:",
                               help="Delete this folder from the workspace.")
        if use:
            # Imported here: the Pipeline page imports the pages that link back to it.
            from demo.pages import pipeline

            close_page()
            pipeline.open_on(bundle=folder)
        if remove and workspace.offered(folder):
            shutil.rmtree(folder, ignore_errors=True)
            st.rerun()


def _count(count: int, what: str) -> str:
    return f"{count:,} {what}" + ("" if count == 1 else "s")

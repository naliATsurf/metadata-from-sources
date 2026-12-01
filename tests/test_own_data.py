"""A researcher's own data: the session's workspace, uploads, the saved data storage,
the Data storage page, the workspace's three folders, and a run's results saved and
found again."""

import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from streamlit.testing.v1 import AppTest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httpx

from demo import navigation, workspace, workspace_folders
from demo.components import bundle_controls
from demo.components.folder_browser import Unreachable
from demo.components.login_status import LoggedInUser
from demo.nextcloud import ShareClient, share_of
from demo.s3 import S3Bucket
from demo.saved_storage import (
    DATASETS,
    NEXTCLOUD,
    RESULTS,
    S3,
    SCHEMAS,
    Place,
    RemoteStorage,
    SavedSetup,
    SetupUnreadable,
    StorageSetup,
    setup_store_for,
)
from demo.uploads import Sent, UploadRefused, folder_name, save_upload
from demo.workspace_folders import WorkspaceFolders
from test_nextcloud import HOST, PASSWORD, TOKEN, FakeShare
from test_s3 import BUCKET, KEY_ID, SECRET, FakeBucket
from test_s3 import HOST as S3_HOST
from local_demo import setUpModule  # noqa: E402,F401 — data/, data storage kept aside

LINK = f"https://{HOST}/s/{TOKEN}"
QUICKSTART = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"
SCHEMA = (Path(__file__).resolve().parents[1] / "data/schemas/quickstart.yaml").read_bytes()


def _through_the_fake(test: unittest.TestCase, share: FakeShare | None = None,
                      bucket: FakeBucket | None = None) -> None:
    """Every storage the app reaches is a fake: no request leaves the process."""
    if share is not None:
        test.enterContext(mock.patch(
            "demo.workspace_folders.ShareClient",
            lambda found, **_: ShareClient(found, transport=httpx.MockTransport(share))))
    if bucket is not None:
        test.enterContext(mock.patch(
            "demo.workspace_folders.S3Bucket",
            lambda *args, **kwargs: S3Bucket(*args, **kwargs,
                                             transport=httpx.MockTransport(bucket))))


def _out_of_reach(test: unittest.TestCase) -> None:
    """Every share the app reaches from now on cannot be reached."""
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    test.enterContext(mock.patch(
        "demo.workspace_folders.ShareClient",
        lambda found, **_: ShareClient(found, transport=httpx.MockTransport(down))))


def _keep_saved_storage_in(test: unittest.TestCase) -> Path:
    """The saved data storage, and the key made for it on your own computer, in a
    folder of the test's: never in the ``~/.metasource`` of whoever runs the tests."""
    folder = Path(test.enterContext(tempfile.TemporaryDirectory()))
    test.enterContext(mock.patch.dict(os.environ, {
        "METASOURCE_CONNECTIONS_DIR": str(folder / "connections"),
        "METASOURCE_CONNECTIONS_KEY_FILE": str(folder / "connections.key"),
        "METASOURCE_CONNECTIONS_KEY": ""}))
    return folder


def _lake(name: str = "Lake") -> RemoteStorage:
    return RemoteStorage(name, NEXTCLOUD, LINK, PASSWORD)


def _own() -> SavedSetup:
    """The setup of the one person running the app on their own computer."""
    return setup_store_for(None, {}, own_computer=True)


def _page(render, state=None) -> AppTest:
    """Run ``render`` as a page, with ``state`` in the session first."""
    def run(render, values):
        import streamlit as st

        if not st.session_state.get("_seeded"):
            st.session_state.update(values)
            st.session_state["_seeded"] = True
        render()

    return AppTest.from_function(run, args=(render, state or {}), default_timeout=60).run()


def _zip(files, *, links=()) -> io.BytesIO:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
        for name in links:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    data.seek(0)
    return data


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.uploads = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_files_and_a_zip_go_in_one_folder(self):
        written = save_upload([
            Sent("growth.csv", io.BytesIO(b"a,b\n1,2\n")),
            Sent("docs.zip", _zip({"README.md": b"# Fish", "__MACOSX/._README.md": b"x"})),
        ], self.uploads / "fish", limit=10_000)
        self.assertEqual([p.name for p in written], ["README.md", "growth.csv"])
        self.assertFalse((self.uploads / "fish" / "__MACOSX").exists())

    def test_a_zip_of_one_folder_is_unpacked_from_inside_it(self):
        save_upload([Sent("dataset.zip", _zip({"dataset/a.csv": b"a\n1\n",
                                               "dataset/sub/b.md": b"b"}))],
                    self.uploads / "fish", limit=10_000)
        self.assertTrue((self.uploads / "fish" / "a.csv").is_file())
        self.assertTrue((self.uploads / "fish" / "sub" / "b.md").is_file())

    def test_a_zip_that_leaves_its_folder_is_refused_whole(self):
        for name in ("../outside.csv", "/etc/cron.d/x", "a/../../outside.csv", "C:/x.csv",
                     "..\\outside.csv"):
            with self.subTest(name=name), self.assertRaisesRegex(UploadRefused, "outside"):
                save_upload([Sent("x.zip", _zip({"ok.csv": b"a", name: b"b"}))],
                            self.uploads / "fish", limit=10_000)
            self.assertEqual(list(self.uploads.iterdir()), [])
        self.assertFalse((self.uploads.parent / "outside.csv").exists())

    def test_a_zip_holding_a_link_is_refused(self):
        with self.assertRaisesRegex(UploadRefused, "link"):
            save_upload([Sent("x.zip", _zip({"ok.csv": b"a"}, links=["passwd"]))],
                        self.uploads / "fish", limit=10_000)
        self.assertEqual(list(self.uploads.iterdir()), [])

    def test_an_upload_past_the_limit_is_refused(self):
        with self.assertRaisesRegex(UploadRefused, "more than"):
            save_upload([Sent("x.zip", _zip({"big.csv": b"x" * 5000}))],
                        self.uploads / "fish", limit=1000)
        with self.assertRaisesRegex(UploadRefused, "more than"):
            save_upload([Sent("big.csv", io.BytesIO(b"x" * 5000))],
                        self.uploads / "fish", limit=1000)
        self.assertEqual(list(self.uploads.iterdir()), [])

    def test_a_folder_already_there_is_not_overwritten(self):
        (self.uploads / "fish").mkdir()
        with self.assertRaisesRegex(UploadRefused, "already a folder"):
            save_upload([Sent("a.csv", io.BytesIO(b"a"))], self.uploads / "fish", limit=100)

    def test_a_folder_name_is_made_safe(self):
        self.assertEqual(folder_name("../../etc"), "_.._etc")
        self.assertEqual(folder_name("..hidden"), "hidden")
        self.assertEqual(folder_name("Fish growth (2024)"), "Fish growth (2024)")
        self.assertEqual(folder_name("a/b"), "a_b")


class SavedSetupTest(unittest.TestCase):
    """A researcher's remote storages and workspace folders, saved with their account."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Fernet.generate_key().decode()
        self.setup = StorageSetup((_lake(),), {DATASETS: Place("Lake", "datasets")})

    def saved(self, user="alice"):
        return SavedSetup(user, folder=self.folder, key=self.key)

    def test_a_setup_is_saved_encrypted_under_a_hash_of_the_username(self):
        self.saved().store(self.setup)
        [file] = list(self.folder.iterdir())
        self.assertNotIn("alice", file.name)
        self.assertNotIn(PASSWORD.encode(), file.read_bytes())
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.assertEqual(self.saved().load(), self.setup)

    def test_one_user_does_not_see_another_s(self):
        self.saved().store(self.setup)
        self.assertEqual(self.saved("bob").load(), StorageSetup())

    def test_a_setup_saved_with_another_key_says_so(self):
        self.saved().store(self.setup)
        other = SavedSetup("alice", folder=self.folder, key=Fernet.generate_key().decode())
        with self.assertRaisesRegex(SetupUnreadable, "cannot be read"):
            other.load()

    def test_an_empty_setup_removes_the_file(self):
        self.saved().store(self.setup)
        self.saved().store(StorageSetup())
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_file_saved_before_there_were_workspace_folders_still_reads(self):
        older = [{"name": "Lake", "link": LINK, "password": PASSWORD, "added": "then",
                  "folder": "lake"}]
        saved = self.saved()
        saved.path.write_bytes(Fernet(self.key.encode()).encrypt(json.dumps(older).encode()))
        self.assertEqual(saved.load(), StorageSetup(
            (RemoteStorage("Lake", NEXTCLOUD, LINK, PASSWORD, added="then"),)))

    def test_a_file_saved_when_schemas_were_called_standards_still_reads(self):
        older = {"storages": [], "folders": {
            "standards": {"storage": "Lake", "path": "Standards"},
            "results": {"storage": "Lake", "path": "results"}}}
        saved = self.saved()
        saved.path.write_bytes(Fernet(self.key.encode()).encrypt(json.dumps(older).encode()))
        self.assertEqual(saved.load().folders, {SCHEMAS: Place("Lake", "Standards"),
                                                RESULTS: Place("Lake", "results")})

    def test_a_storage_s_standards_folder_is_its_schemas_folder(self):
        """A storage set up before schemas were called that keeps them in Standards."""
        from demo.pages.data_storage import _its_folders

        class Client:
            def folders(self, path):
                return ["Datasets", "Standards", "results"]

            def upload(self, data, path):
                pass

            def delete(self, path):
                pass

        storage = RemoteStorage("Lake", NEXTCLOUD, LINK, PASSWORD)
        setup, problem = _its_folders(StorageSetup(), storage, Client())
        self.assertIsNone(problem)
        self.assertEqual(setup.folders, {DATASETS: Place("Lake", "Datasets"),
                                         SCHEMAS: Place("Lake", "Standards"),
                                         RESULTS: Place("Lake", "results")})

    def test_removing_a_storage_unsets_the_folders_on_it(self):
        both = StorageSetup((_lake(), _lake("River")),
                            {DATASETS: Place("Lake", "datasets"), RESULTS: Place("River", "")})
        self.assertEqual(both.without_storage("Lake"),
                         StorageSetup((_lake("River"),), {RESULTS: Place("River", "")}))

    def test_without_a_key_in_env_the_app_makes_one_when_first_saved(self):
        folder = _keep_saved_storage_in(self)
        key_file = folder / "connections.key"
        alice = setup_store_for("alice", {})
        self.assertEqual(alice.kept, "saved with your account")
        self.assertEqual(alice.load(), StorageSetup())
        self.assertFalse(key_file.exists(), "nothing is written before a setup is saved")
        alice.store(self.setup)
        self.assertEqual(stat.S_IMODE(key_file.stat().st_mode), 0o600)
        made = key_file.read_bytes()
        # Another tab, a reload, or the app started again: the same key read.
        self.assertEqual(setup_store_for("alice", {}).load(), self.setup)
        self.assertEqual(setup_store_for("bob", {}).load(), StorageSetup())
        setup_store_for("bob", {}).store(self.setup)
        self.assertEqual(key_file.read_bytes(), made)

    def test_on_your_own_computer_it_is_saved_the_same_way(self):
        _keep_saved_storage_in(self)
        own = _own()
        self.assertEqual(own.kept, "saved on this computer")
        own.store(self.setup)
        self.assertEqual(_own().load(), self.setup)
        self.assertEqual(setup_store_for("alice", {}).load(), StorageSetup())

    def test_a_broken_key_says_so_and_is_made_again_once_nothing_needs_it(self):
        folder = _keep_saved_storage_in(self)
        alice, bob = setup_store_for("alice", {}), setup_store_for("bob", {})
        alice.store(self.setup)
        bob.store(self.setup)
        (folder / "connections.key").write_text("not a key")
        with self.assertRaisesRegex(SetupUnreadable, "is not a valid key"):
            alice.load()
        alice.store(StorageSetup())             # Forget saved data storage, on the page
        with self.assertRaisesRegex(SetupUnreadable, "is not a valid key"):
            alice.store(self.setup)             # bob's is sealed with it: not replaced
        bob.store(StorageSetup())
        alice.store(self.setup)                 # nobody's is: a new key is made
        self.assertEqual(setup_store_for("alice", {}).load(), self.setup)

    def test_a_key_in_env_is_used_instead(self):
        folder = _keep_saved_storage_in(self)
        with mock.patch.dict(os.environ, {"METASOURCE_CONNECTIONS_KEY": self.key}):
            kept = setup_store_for("alice", {})
            kept.store(self.setup)
        self.assertFalse((folder / "connections.key").exists())
        self.assertEqual(SavedSetup("alice", key=self.key, folder=kept.path.parent).load(),
                         self.setup)

    def test_a_server_without_the_login_keeps_it_for_the_session(self):
        state = {}
        kept = setup_store_for(None, state)
        kept.store(self.setup)
        self.assertEqual(kept.kept, "kept for this session")
        self.assertEqual(setup_store_for(None, state).load(), self.setup)
        self.assertEqual(setup_store_for(None, {}).load(), StorageSetup())

    def test_a_key_that_is_not_one_says_so(self):
        with mock.patch.dict(os.environ, {"METASOURCE_CONNECTIONS_KEY": "not-a-key"}), \
                self.assertRaisesRegex(ValueError, "not a valid key"):
            setup_store_for("alice", {})


def _in_session(check, sessions: Path, state: dict | None = None) -> AppTest:
    """Run ``check`` as a page of a session whose workspace is its own folder."""
    def run(body, values):
        import streamlit as st

        if not st.session_state.get("_seeded"):
            st.session_state.update(values)
            st.session_state["_seeded"] = True
        body()

    with mock.patch.dict(os.environ, {workspace.PER_SESSION: "true"}), \
            mock.patch.object(workspace, "SESSIONS", sessions):
        return AppTest.from_function(run, args=(check, state or {}), default_timeout=60).run()


class SessionWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.sessions = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_each_session_has_a_folder_of_its_own(self):
        def show():
            import streamlit as st
            from demo import workspace

            st.session_state["root"] = str(workspace.root())

        first = _in_session(show, self.sessions)
        second = _in_session(show, self.sessions)
        one, two = Path(first.session_state["root"]), Path(second.session_state["root"])
        self.assertNotEqual(one, two)
        self.assertEqual({one.parent, two.parent}, {self.sessions})
        self.assertEqual(stat.S_IMODE(one.stat().st_mode), 0o700)

    def test_a_session_is_offered_its_own_datasets_and_the_example_only(self):
        def offered():
            import streamlit as st
            from demo import workspace
            from demo.components import bundle_controls

            mine = workspace.root() / workspace.UPLOADS / "mine"
            mine.mkdir(parents=True, exist_ok=True)
            (mine / "data.csv").write_text("a,b\n1,2\n")
            st.session_state["bundles"] = bundle_controls.discover_bundles()
            st.session_state["root"] = str(workspace.root())

        first = _in_session(offered, self.sessions)
        second = _in_session(offered, self.sessions)
        for at in (first, second):
            bundles = at.session_state["bundles"]
            mine = bundle_controls.in_repo(Path(at.session_state["root"]) / "uploads" / "mine")
            self.assertIn(mine, bundles)
            self.assertIn("data/quickstart/dataset", bundles)
            self.assertFalse(any(b.startswith("data/") and "quickstart" not in b for b in bundles))
        self.assertNotIn(
            bundle_controls.in_repo(Path(first.session_state["root"]) / "uploads" / "mine"),
            second.session_state["bundles"])

    def test_a_folder_outside_the_workspace_is_not_offered(self):
        def check():
            import streamlit as st
            from demo import workspace

            inside = workspace.root() / "uploads"
            inside.mkdir(exist_ok=True)
            (workspace.root() / "link").symlink_to(workspace.LOCAL)
            st.session_state["offered"] = [
                workspace.offered(path) for path in (
                    inside, workspace.EXAMPLE / "dataset", workspace.root() / ".." ,
                    workspace.root() / "link", workspace.LOCAL / "sample")]

        at = _in_session(check, self.sessions)
        self.assertEqual(at.session_state["offered"], [True, True, False, False, False])

    def test_a_picker_handed_a_folder_outside_the_workspace_shows_the_default(self):
        def pick():
            import streamlit as st
            from demo.components import bundle_controls

            st.session_state["picked"] = str(bundle_controls.pick_bundle(
                "picker", "Folder", default=bundle_controls.DEFAULT_BUNDLE, help=""))

        at = _in_session(pick, self.sessions,
                         {"kept_values": {"picker": str(workspace.LOCAL / "sample")}})
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(Path(at.session_state["picked"]), QUICKSTART)

    def test_a_saved_catalog_naming_files_outside_the_workspace_is_not_read(self):
        """A catalog names its dataset's files by their paths, so one sent from the
        reader's computer could name any file on the server."""
        elsewhere = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(QUICKSTART, elsewhere / "dataset")

        def page(outside):
            from demo import workspace
            from demo.pages import field_router
            from metasource.pipelines import resolve_directory

            resolved = resolve_directory(outside)
            resolved.save(workspace.root() / "uploads" / "run" / "x_catalog.json")
            field_router.main()

        at = _in_session(lambda: page(elsewhere / "dataset"), self.sessions)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertTrue(any("outside the workspace" in e.value for e in at.error))
        self.assertNotIn("Run", [b.label for b in at.button])

    def test_a_source_outside_the_workspace_is_not_shown(self):
        elsewhere = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (elsewhere / "data.csv").write_text("a,b\n1,2\n")

        def check(folder):
            import streamlit as st
            from demo.components import sources

            files = sources.SourceFiles(folder, {"data": folder / "data.csv"}, {})
            st.session_state["problem"] = sources.find(
                sources.column_of("data", "a"), files).problem

        at = _in_session(lambda: check(elsewhere), self.sessions)
        self.assertEqual(at.session_state["problem"], "`data.csv` is not in the workspace.")

    def test_idle_folders_are_deleted_and_used_ones_kept(self):
        idle, used = self.sessions / "idle", self.sessions / "used"
        for folder in (idle, used):
            folder.mkdir()
            workspace.mark_used(folder)
        hours_ago = time.time() - 3 * 3600
        os.utime(idle / ".last-used", (hours_ago, hours_ago))
        deleted = workspace.delete_idle(self.sessions, hours=2)
        self.assertEqual(deleted, [idle])
        self.assertFalse(idle.exists())
        self.assertTrue(used.exists())

    def test_run_locally_the_workspace_is_data(self):
        with mock.patch.dict(os.environ, {workspace.PER_SESSION: ""}):
            self.assertEqual(workspace.root(), workspace.LOCAL)

    def test_behind_the_login_a_user_finds_their_folder_in_every_session(self):
        def show():
            import streamlit as st
            from demo import workspace

            st.session_state["root"] = str(workspace.root())

        def as_user(name):
            user = LoggedInUser(name, name, "")
            with mock.patch.object(workspace, "logged_in_user", return_value=user):
                return Path(_in_session(show, self.sessions).session_state["root"])

        first, again, other = as_user("alice"), as_user("alice"), as_user("bob")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertNotIn("alice", first.name)

    def test_logging_out_deletes_the_user_s_folder_only(self):
        def use():
            import streamlit as st
            from demo import workspace

            (workspace.root() / "data.csv").write_text("a\n1\n")
            st.session_state["root"] = str(workspace.root())

        def log_out():
            import streamlit as st
            from demo import workspace

            st.session_state["deleted"] = str(workspace.delete_on_log_out())

        def as_user(name, page):
            user = LoggedInUser(name, name, "")
            with mock.patch.object(workspace, "logged_in_user", return_value=user):
                return _in_session(page, self.sessions).session_state

        alice, bob = Path(as_user("alice", use)["root"]), Path(as_user("bob", use)["root"])
        self.assertEqual(Path(as_user("alice", log_out)["deleted"]), alice)
        self.assertFalse(alice.exists())
        self.assertTrue((bob / "data.csv").is_file())


class DataStoragePageTest(unittest.TestCase):
    """Data storage: the workspace's three folders, and one storage at a time."""

    def setUp(self):
        self.local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", self.local))
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": "",
                                                       "METASOURCE_NEXTCLOUD_HOSTS": "",
                                                       workspace.PER_SESSION: ""}))
        _keep_saved_storage_in(self)
        # Without a navigation: a test that built the whole app leaves its pages
        # registered, and switching to one would leave this page.
        self.enterContext(mock.patch.dict(navigation.PAGES, clear=True))
        self.share = FakeShare({
            "datasets/lake/data.csv": b"a,b\n1,2\n", "datasets/river/data.csv": b"a\n3\n",
            "schemas/fish.yaml": SCHEMA, "results/lake/lake_2026/lake_record.json": b"{}"})

    def page(self) -> AppTest:
        from demo.pages import data_storage

        at = _page(data_storage.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def allow(self, *hosts):
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": ",".join(hosts)}))

    def connect_share(self, at: AppTest, link: str = LINK, *, reload: bool = False) -> AppTest:
        """Open **Add storage**, fill in the form and connect; with ``reload``, the page
        opened again after, for what follows: the test runner keeps the form's widgets
        from the run that connected, and sends their values with the next click, as a
        browser does not."""
        at.button(key="storage.add").click().run()
        at.text_input(key="storage.name").input("Lake")
        at.text_input(key="storage.link").input(link)
        at.text_input(key="storage.password").input(PASSWORD)
        next(b for b in at.button if b.label == "Connect").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return self.page() if reload else at

    def test_two_tabs_and_add_storage_on_top_and_nothing_explains(self):
        self.allow(HOST)
        at = self.page()
        self.assertEqual([t.label for t in at.tabs], ["Remote storage", "Uploads"])
        add = at.button(key="storage.add")
        self.assertEqual((add.label, add.proto.type), ("Add storage", "primary"))
        self.assertEqual([t.label for t in at.text_input], ["Folder name"],
                         "only the Uploads tab's: the form is in the dialog Add storage opens")
        self.assertEqual(len(at.info), 0)
        self.assertEqual([m.value for m in at.markdown if m.value not in ("—",)],
                         ["**Datasets**", "**Schemas**", "**Results**"])
        add.click().run()
        self.assertEqual([t.label for t in at.text_input if t.key != "storage.upload_name"],
                         ["Name", "Share link", "Share password"])

    def test_without_an_allowed_host_no_storage_can_be_added(self):
        at = self.page()
        at.button(key="storage.add").click().run()
        self.assertTrue(any("may reach no remote storage" in w.value for w in at.warning))
        self.assertFalse([t for t in at.text_input if t.label == "Share link"])

    def test_a_host_not_allowed_is_refused_before_any_request(self):
        self.allow(HOST)
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page(), "https://intranet.local/s/AbC")
        self.assertTrue(any("not a storage this app may reach" in e.value for e in at.error))
        self.assertEqual(self.share.listed, [])
        self.assertEqual(_own().load(), StorageSetup())

    def test_a_share_is_added_and_its_folders_become_the_workspace_s(self):
        self.allow(HOST)
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page())
        setup = _own().load()
        self.assertEqual([s.name for s in setup.storages], ["Lake"])
        self.assertEqual(setup.folders, {DATASETS: Place("Lake", "datasets"),
                                         SCHEMAS: Place("Lake", "schemas"),
                                         RESULTS: Place("Lake", "results")})
        shown = [m.value for m in at.markdown]
        self.assertIn("**Lake** :green-badge[In use]", shown)
        self.assertIn("☁ Lake · datasets · 2 datasets", shown)
        self.assertIn("☁ Lake · schemas · 1 schema", shown)
        self.assertIn("☁ Lake · results · 1 result", shown)
        self.assertEqual(self.share.gets, [], "nothing is fetched")

    def test_an_s3_store_is_added_with_its_endpoint_bucket_and_key(self):
        self.allow(S3_HOST)
        bucket = FakeBucket({"datasets/lake/data.csv": b"a\n1\n", "results/": b""})
        _through_the_fake(self, bucket=bucket)
        at = self.page()
        at.button(key="storage.add").click().run()
        at.button_group(key="storage.platform").set_value(S3).run()
        self.assertEqual([t.label for t in at.text_input if t.key != "storage.upload_name"],
                         ["Name", "Endpoint", "Bucket", "Access key ID", "Secret access key",
                          "Region"])
        at.text_input(key="storage.name").input("Store")
        at.text_input(key="storage.endpoint").input(f"https://{S3_HOST}")
        at.text_input(key="storage.bucket").input(BUCKET)
        at.text_input(key="storage.key_id").input(KEY_ID)
        at.text_input(key="storage.secret").input(SECRET)
        next(b for b in at.button if b.label == "Connect").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertFalse(at.error, at.error and at.error[0].value)
        setup = _own().load()
        [store] = setup.storages
        self.assertEqual((store.platform, store.bucket, store.key_id), (S3, BUCKET, KEY_ID))
        # The first storage is used at once: its folders of those names, else its top.
        self.assertEqual(setup.folders, {DATASETS: Place("Store", "datasets"),
                                         SCHEMAS: Place("Store", ""),
                                         RESULTS: Place("Store", "results")})

    def test_a_share_that_cannot_be_written_to_is_not_made_the_results_folder(self):
        self.allow(HOST)
        self.share.writable = False
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page(), reload=True)
        self.assertNotIn(RESULTS, _own().load().folders)
        changing = "storage.folder.results"
        at.button(key=changing).click().run()
        for name in ("remote", "Lake", "results"):
            into = {b.label: b for b in at.button if b.key.startswith(f"{changing}.into")}
            into[name].click().run()
        at.button(key=f"{changing}.use").click().run()
        self.assertTrue(any("Results cannot be saved there" in e.value for e in at.error))
        self.assertNotIn(RESULTS, _own().load().folders)
        self.assertTrue(at.session_state[f"{changing}.open"], "refused: the dialog stays open")

    def test_a_folder_is_changed_by_walking_the_storage_and_unset(self):
        self.allow(HOST)
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page(), reload=True)
        changing = "storage.folder.datasets"
        at.button(key=changing).click().run()           # opens where it is: datasets
        for name in ("lake",):
            into = {b.label: b for b in at.button if b.key.startswith(f"{changing}.into")}
            into[name].click().run()
        # The dialog closes once the run after it ends, so the storage is asked while
        # the dialog is still open, and not by the run that closes it.
        asked = []
        real = workspace_folders.list_together

        def listing(due, listed):
            import streamlit as st

            asked.extend((place.path, bool(st.session_state.get(f"{changing}.open")))
                         for _, place in due.values())
            return real(due, listed)

        with mock.patch.object(workspace_folders, "list_together", listing):
            at.button(key=f"{changing}.use").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(_own().load().folders[DATASETS], Place("Lake", "datasets/lake"))
        self.assertEqual(self.share.gets, [], "nothing is fetched while choosing")
        self.assertFalse(at.session_state[f"{changing}.open"])
        self.assertEqual(asked, [("datasets/lake", True)])
        listed = len(self.share.listed)
        at.run()
        self.assertEqual(len(self.share.listed), listed)
        self.assertIn("☁ Lake · datasets/lake · 1 dataset", [m.value for m in at.markdown])
        at.button(key="storage.unset.datasets").click().run()
        self.assertNotIn(DATASETS, _own().load().folders)

    def test_the_three_folders_are_listed_together_and_no_deeper_than_the_layout(self):
        self.allow(HOST)
        self.share.change("datasets/lake/docs/old/notes.md", b"x")
        self.share.change("schemas/drafts/old/fish.yaml", b"x")
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page(), reload=True)
        rounds = []
        real = workspace_folders.list_together

        def listing(due, listed):
            rounds.append(sorted(due))
            return real(due, listed)

        with mock.patch.object(workspace_folders, "list_together", listing):
            at.button(key="storage.refresh").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(rounds, [[DATASETS, RESULTS, SCHEMAS]], "in one round, not three")
        asked = set(self.share.listed)
        self.assertIn("datasets/lake/", asked)                 # a dataset, or a group?
        self.assertNotIn("datasets/lake/docs/", asked)         # not what is in a dataset
        self.assertIn("schemas/drafts/", asked)
        self.assertNotIn("schemas/drafts/old/", asked)
        self.assertIn("☁ Lake · datasets · 2 datasets", [m.value for m in at.markdown])

    def test_use_points_the_workspace_at_another_storage(self):
        self.allow(HOST)
        _through_the_fake(self, share=self.share)
        _own().store(StorageSetup((_lake(), _lake("River")),
                                  {DATASETS: Place("Lake", "datasets")}))
        at = self.page()
        self.assertIn("**Lake** :green-badge[In use]", [m.value for m in at.markdown])
        at.button(key="storage.use_storage.River").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(_own().load().folders, {DATASETS: Place("River", "datasets"),
                                                 SCHEMAS: Place("River", "schemas"),
                                                 RESULTS: Place("River", "results")})
        shown = [m.value for m in at.markdown]
        self.assertIn("**River** :green-badge[In use]", shown)
        self.assertIn("**Lake**", shown)
        self.assertTrue(at.button(key="storage.use_storage.River").disabled)

    def test_the_list_is_searched(self):
        _own().store(StorageSetup((_lake(), _lake("River"))))
        at = self.page()
        at.text_input(key="storage.search").input("riv").run()
        shown = [m.value for m in at.markdown]
        self.assertIn("**River**", shown)
        self.assertNotIn("**Lake**", shown)
        at.text_input(key="storage.search").input("nothing").run()
        self.assertTrue(any("No storage matches" in c.value for c in at.caption))

    def test_removing_a_storage_unsets_its_folders_and_deletes_its_copy(self):
        self.allow(HOST)
        _through_the_fake(self, share=self.share)
        at = self.connect_share(self.page(), reload=True)
        copy = self.local / "remote" / "Lake" / "datasets"
        copy.mkdir(parents=True)
        at.button(key="storage.remove.Lake").click().run()
        self.assertEqual(_own().load(), StorageSetup())
        self.assertFalse(copy.parent.exists(), "what was fetched is deleted with it")

    def test_an_upload_is_listed_used_in_the_pipeline_and_removed(self):
        upload = self.local / "uploads" / "fish"
        upload.mkdir(parents=True)
        (upload / "data.csv").write_text("a,b\n1,2\n")
        at = self.page()
        self.assertTrue(any(m.value == "**fish**" for m in at.markdown))
        self.assertTrue(any(c.value.startswith("1 file ·") for c in at.caption))
        at.button(key="storage.use.fish").click().run()
        self.assertFalse(at.session_state["storage.open"], "Data storage is closed")
        from demo.pages import pipeline
        self.assertEqual(at.session_state["kept_values"][f"{pipeline.KEY}.bundle"],
                         bundle_controls.in_repo(upload))
        at.button(key="storage.delete.fish").click().run()
        self.assertFalse(upload.exists())


def _storage_folders(root: Path, share: FakeShare, **kwargs) -> WorkspaceFolders:
    def open_storage(storage):
        found = share_of(storage.address, storage.secret, allowed=(HOST,))
        return ShareClient(found, transport=httpx.MockTransport(share))
    return WorkspaceFolders(root, [_lake()], open_storage=open_storage, **kwargs)


class WorkspaceFoldersTest(unittest.TestCase):
    """Browse walks a remote storage's folders, and fetches only the one chosen."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.root / "uploads" / "fish").mkdir(parents=True)
        self.share = FakeShare({"lake/2024/data.csv": b"a\n1\n", "lake/2025/data.csv": b"a\n2\n",
                                "river/data.csv": b"a\n3\n"})
        self.folders = _storage_folders(self.root, self.share)
        self.lake = self.root / "remote" / "Lake"

    def test_a_storage_is_under_remote_beside_the_workspace_s_own_folders(self):
        self.assertEqual(self.folders.folders(self.root),
                         [self.root / "remote", self.root / "uploads"])
        self.assertEqual(self.folders.folders(self.root / "remote"), [self.lake])
        self.assertEqual(self.folders.folders(self.lake), [self.lake / "lake", self.lake / "river"])
        self.assertEqual(self.folders.icon(self.lake / "lake"), ":material/cloud:")
        self.assertEqual(self.folders.icon(self.root / "uploads"), ":material/folder:")
        self.assertEqual(self.share.gets, [], "nothing is fetched while browsing")

    def test_a_folder_of_a_storage_is_a_folder_before_it_is_fetched(self):
        self.assertTrue(self.folders.is_folder(self.lake / "lake" / "2024"))
        self.assertFalse(self.folders.is_folder(self.lake / "lake" / "2030"))
        self.assertFalse(self.folders.is_folder(self.root / "remote" / "Other"))

    def test_choosing_a_folder_fetches_it_and_nothing_else(self):
        chosen = self.folders.bring(self.lake / "lake" / "2024")
        self.assertTrue((chosen / "data.csv").is_file())
        self.assertEqual(self.share.gets, ["lake/2024/data.csv"])
        self.assertFalse((self.lake / "river").exists())
        self.assertEqual(self.folders.bring(self.root / "uploads"), self.root / "uploads")

    def test_a_walk_that_only_chooses_fetches_nothing(self):
        only = _storage_folders(self.root, self.share, fetch=False)
        self.assertEqual(only.bring(self.lake / "lake"), self.lake / "lake")
        self.assertEqual(self.share.gets, [])

    def test_a_storage_that_cannot_be_reached_says_so(self):
        folders = _storage_folders(self.root, FakeShare({"a.csv": b"a"}, password="other"))
        with self.assertRaisesRegex(Unreachable, "Lake: The password is wrong"):
            folders.folders(self.lake)


class WorkspaceFolderContentsTest(unittest.TestCase):
    """What the workspace's folders hold is offered by the pages, each fetched alone
    when it is picked: a dataset, a schema, a result."""

    def setUp(self):
        self.local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", self.local))
        _keep_saved_storage_in(self)
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": HOST,
                                                       workspace.PER_SESSION: ""}))
        self.share = FakeShare({
            "datasets/lake/data.csv": b"a,b\n1,2\n", "datasets/river/data.csv": b"a,b\n3,4\n",
            "schemas/fish.yaml": SCHEMA, "schemas/notes.yaml": b"just: notes\n",
            "results/lake/lake_2026/lake_record.json": b"{}", "elsewhere/data.csv": b"a\n5\n"})
        _through_the_fake(self, share=self.share)
        _own().store(StorageSetup((_lake(),), {DATASETS: Place("Lake", "datasets"),
                                               SCHEMAS: Place("Lake", "schemas"),
                                               RESULTS: Place("Lake", "results")}))
        self.copy = self.local / "remote" / "Lake"

    def test_the_datasets_are_offered_and_only_the_one_picked_is_fetched(self):
        def page(default):
            from pathlib import Path

            from demo.components.bundle_controls import pick_bundle

            pick_bundle("pick", "Folder", default=Path(default), help="")

        at = AppTest.from_function(page, args=(str(QUICKSTART),), default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        offered = at.selectbox(key="pick").options
        self.assertEqual(sorted(o.split(" · ")[0] for o in offered if o.startswith("☁")),
                         ["☁ lake", "☁ river"])
        self.assertFalse([o for o in offered if "elsewhere" in o], "outside the folder")
        self.assertEqual(self.share.gets, [], "nothing is fetched until one is picked")

        chosen = self.copy / "datasets" / "lake"
        at.selectbox(key="pick").set_value(bundle_controls.in_repo(chosen)).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(self.share.gets, ["datasets/lake/data.csv"])
        listed = len(self.share.listed)
        at.run()                                   # a rerun: neither listed nor fetched
        self.assertEqual((self.share.gets, len(self.share.listed)),
                         (["datasets/lake/data.csv"], listed))

    def test_a_dataset_picked_anew_is_checked_against_the_storage(self):
        def page(default):
            from pathlib import Path

            from demo.components.bundle_controls import pick_bundle

            pick_bundle("pick", "Folder", default=Path(default), help="")

        at = AppTest.from_function(page, args=(str(QUICKSTART),), default_timeout=60).run()
        lake, river = (bundle_controls.in_repo(self.copy / "datasets" / name)
                       for name in ("lake", "river"))
        copied = self.copy / "datasets" / "lake" / "data.csv"

        def pick(*names):
            for name in names:
                at.selectbox(key="pick").set_value(name).run()
                self.assertFalse(at.exception, at.exception and str(at.exception[0]))

        pick(lake)
        self.share.change("datasets/lake/data.csv", b"a,b\n7,7\n")
        at.run()                                   # the same pick: not asked again
        self.assertEqual(copied.read_bytes(), b"a,b\n1,2\n")
        pick(river, lake)
        self.assertEqual(copied.read_bytes(), b"a,b\n7,7\n")

        _out_of_reach(self)
        pick(river, lake)
        self.assertFalse(at.error, at.error and at.error[0].value)
        self.assertTrue([w for w in at.warning if "could not be reached" in w.value])
        self.assertTrue(copied.is_file(), "the copy is used")

    def test_a_dataset_no_longer_in_its_storage_is_not_used_by_a_run(self):
        def page(bundle):
            from pathlib import Path

            import streamlit as st
            from demo.pages import pipeline

            st.session_state["ready"] = pipeline._inputs_ready(Path(bundle), "quickstart")

        lake = self.copy / "datasets" / "lake"
        at = AppTest.from_function(page, args=(str(lake),), default_timeout=60).run()
        self.assertTrue(at.session_state["ready"])
        self.assertTrue((lake / "data.csv").is_file())
        del self.share.files["datasets/lake/data.csv"]
        at.run()
        self.assertFalse(at.session_state["ready"])
        self.assertIn("datasets/lake is no longer in the share", at.error[0].value)
        self.assertFalse(lake.exists(), "its copy is deleted")

    def test_the_schemas_are_offered_and_the_one_picked_is_fetched_and_read(self):
        def page():
            import streamlit as st
            from demo import workspace

            options = workspace.schema_choices()
            choice = st.selectbox("Schema", options, key="std",
                                  format_func=workspace.schema_label)
            workspace.schema_ready(choice)

        at = AppTest.from_function(page, default_timeout=60).run()
        fish, notes = (bundle_controls.in_repo(self.copy / "schemas" / name)
                       for name in ("fish.yaml", "notes.yaml"))
        self.assertIn("☁ fish · " + str(self.copy / "schemas"),
                      at.selectbox(key="std").options)
        at.selectbox(key="std").set_value(fish).run()
        self.assertFalse(at.error, at.error and at.error[0].value)
        self.assertEqual(self.share.gets, ["schemas/fish.yaml"])
        at.selectbox(key="std").set_value(notes).run()
        self.assertTrue(any("is not a schema this app reads" in e.value for e in at.error))

    def test_the_results_are_offered_by_the_result_viewer(self):
        from demo.pages import result_viewer

        at = _page(result_viewer.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        picked = at.selectbox(key=result_viewer.PICKED)
        self.assertEqual(picked.value,
                         bundle_controls.in_repo(self.copy / "results/lake/lake_2026"))
        self.assertEqual(self.share.gets, ["results/lake/lake_2026/lake_record.json"])

    def test_the_result_viewer_says_where_the_dataset_moved_and_looks_once(self):
        from demo.pages import result_viewer

        data = b"a,b\n1,2\n"
        run = "results/lake/lake_2026/lake"
        self.share.change(f"{run}_record.json",
                          json.dumps({"schema": "fish", "values": {}}).encode())
        self.share.change(f"{run}_catalog.json", json.dumps({
            "root": "/elsewhere/lake", "tables": ["/elsewhere/lake/data.csv"],
            "codebooks": [], "documents": [], "reader": "none", "catalog": {"columns": []},
            "fingerprints": {"/elsewhere/lake/data.csv":
                             f"{len(data)}:{hashlib.sha256(data).hexdigest()}"}}).encode())
        self.share.change(f"{run}_run.json", json.dumps({"inputs": {"dataset": {
            "name": "lake", "storage": "Lake", "path": "datasets/lake"}}}).encode())
        del self.share.files["datasets/lake/data.csv"]
        self.share.change("datasets/2025/lake/data.csv", data)
        at = _page(result_viewer.main)
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        moved = "The dataset this run read is now at ☁ Lake · datasets/2025/lake."
        self.assertIn(moved, [i.value for i in at.info])
        asked = len(self.share.listed)
        at.run()
        self.assertEqual(len(self.share.listed), asked, "not looked for again on a rerun")
        self.assertIn(moved, [i.value for i in at.info])


class DatasetGroupsTest(unittest.TestCase):
    """Every folder in the Datasets folder is a dataset, but a group of them: a folder
    with no table directly in it and folders in it. Nothing in a dataset is offered."""

    FILES = {
        "datasets/lake/data.csv": b"a,b\n1,2\n",
        "datasets/lake/old/data.csv": b"a,b\n0,0\n",          # in a dataset
        "datasets/notes_only/README.md": b"# notes",
        "datasets/raw/a/data.csv": b"a,b\n1,2\n",
        "datasets/raw/b/sub/data.csv": b"a,b\n1,2\n",         # its tables a folder down
        "datasets/no_manuscript/c/data.csv": b"a,b\n1,2\n",
    }
    OFFERED = ["lake", "notes_only", "raw/a", "raw/b", "no_manuscript/c"]

    def setUp(self):
        self.local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", self.local))
        _keep_saved_storage_in(self)
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": HOST,
                                                       workspace.PER_SESSION: ""}))

    @staticmethod
    def page():
        from demo.components.bundle_controls import pick_bundle
        from metasource.pipelines.catalog import DEFAULT_BUNDLE

        pick_bundle("pick", "Folder", default=DEFAULT_BUNDLE, help="")

    @staticmethod
    def offered(at: AppTest, top: Path) -> list:
        """The datasets offered from ``top``, by their path in it, read from the labels
        the picker shows: ``<name> · <the folder it is in>``."""
        found = []
        for label in at.selectbox(key="pick").options:
            name, _, where = label.removeprefix("☁ ").partition(" · ")
            path = Path(where) / name
            if path.is_relative_to(top):
                found.append(path.relative_to(top).as_posix())
        return sorted(found)

    def test_a_remote_datasets_folder_offers_its_datasets_and_those_of_its_groups(self):
        share = FakeShare(self.FILES)
        _through_the_fake(self, share=share)
        _own().store(StorageSetup((_lake(),), {DATASETS: Place("Lake", "datasets")}))
        at = AppTest.from_function(self.page, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        top = self.local / "remote" / "Lake" / "datasets"
        self.assertEqual(self.offered(at, top), sorted(self.OFFERED))
        self.assertNotIn("datasets/lake/old/", share.listed, "not looked in a dataset")
        self.assertEqual(share.gets, [])

        at.selectbox(key="pick").set_value(bundle_controls.in_repo(top / "raw" / "b")).run()
        self.assertEqual([w.value for w in at.warning], [
            "No table directly in `b`: only the files directly in a dataset's folder are "
            "read. Its tables are in `sub`."])

    def test_a_datasets_folder_in_the_workspace_offers_the_same(self):
        top = self.local / "datasets"
        for name, content in self.FILES.items():
            (self.local / name).parent.mkdir(parents=True, exist_ok=True)
            (self.local / name).write_bytes(content)
        (self.local / "uploads" / "sent").mkdir(parents=True)
        (self.local / "uploads" / "sent" / "data.csv").write_bytes(b"a,b\n1,2\n")
        _own().store(StorageSetup((), {DATASETS: Place("", "datasets")}))
        at = AppTest.from_function(self.page, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(self.offered(at, top), sorted(self.OFFERED))
        self.assertIn(f"sent · {self.local / 'uploads'}", at.selectbox(key="pick").options,
                      "an upload is offered still")


class BrowseShareTest(unittest.TestCase):
    """The dataset picker's Browse walks into a storage and picks a fetched folder."""

    def test_a_dataset_in_a_storage_is_chosen_with_browse(self):
        local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        share = FakeShare({"lake/2024/data.csv": b"a,b\n1,2\n", "river/data.csv": b"a\n3\n"})
        self.enterContext(mock.patch.object(workspace, "LOCAL", local))
        _keep_saved_storage_in(self)
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": HOST,
                                                       workspace.PER_SESSION: ""}))
        _through_the_fake(self, share=share)
        _own().store(StorageSetup((_lake(),)))

        def page(default):
            from pathlib import Path

            from demo.components.bundle_controls import pick_bundle

            pick_bundle("pick", "Folder", default=Path(default), help="")

        at = AppTest.from_function(page, args=(str(QUICKSTART),), default_timeout=60).run()
        at.button(key="pick.browse").click().run()
        for name in ("remote", "Lake", "lake", "2024"):
            into = {b.label: b for b in at.button if b.key.startswith("pick.browse.into")}
            into[name].click().run()
        at.button(key="pick.browse.use").click().run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        chosen = local / "remote" / "Lake" / "lake" / "2024"
        self.assertEqual(at.selectbox(key="pick").value, str(chosen))
        # The picker was on the page all along: the browser is told its new value, or
        # it goes on showing the old one, and sends that back at the next click.
        self.assertTrue(at.selectbox(key="pick").proto.set_value)
        self.assertTrue((chosen / "data.csv").is_file())
        self.assertEqual(share.gets, ["lake/2024/data.csv"])


class BrowseInSessionTest(unittest.TestCase):
    """In a session's own workspace, a folder chosen with Browse is the one listed."""

    def test_a_folder_chosen_with_browse_is_picked_and_listed_once(self):
        sessions = Path(self.enterContext(tempfile.TemporaryDirectory()))

        def page(default):
            from pathlib import Path

            import streamlit as st
            from demo import workspace
            from demo.components.bundle_controls import pick_bundle

            fish = workspace.root() / "uploads" / "fish"
            fish.mkdir(parents=True, exist_ok=True)
            (fish / "data.csv").write_text("a,b\n1,2\n")
            st.session_state["fish"] = str(fish)
            pick_bundle("pick", "Folder", default=Path(default), help="")

        with mock.patch.dict(os.environ, {workspace.PER_SESSION: "true",
                                          "METASOURCE_NEXTCLOUD_HOSTS": ""}), \
                mock.patch.object(workspace, "SESSIONS", sessions):
            at = AppTest.from_function(page, args=(str(QUICKSTART),), default_timeout=60).run()
            at.button(key="pick.browse").click().run()
            for name in ("uploads", "fish"):
                into = {b.label: b for b in at.button if b.key.startswith("pick.browse.into")}
                into[name].click().run()
            at.button(key="pick.browse.use").click().run()
            self.assertFalse(at.exception, at.exception and str(at.exception[0]))
            picked = at.selectbox(key="pick")
            fish = str(Path(at.session_state["fish"]).resolve())
            self.assertEqual(picked.value, fish)
            self.assertTrue(picked.proto.set_value)
            self.assertEqual(len([o for o in picked.proto.options if "fish" in o]), 1)

    def test_the_server_s_name_for_the_workspace_is_never_shown(self):
        sessions = Path(self.enterContext(tempfile.TemporaryDirectory()))

        def page(default):
            from pathlib import Path

            from demo.components.bundle_controls import pick_bundle

            pick_bundle("pick", "Folder", default=Path(default), help="")

        user = LoggedInUser("alice", "alice", "")
        with mock.patch.dict(os.environ, {workspace.PER_SESSION: "true",
                                          "METASOURCE_NEXTCLOUD_HOSTS": ""}), \
                mock.patch.object(workspace, "SESSIONS", sessions), \
                mock.patch.object(workspace, "logged_in_user", return_value=user):
            at = AppTest.from_function(page, args=(str(QUICKSTART),), default_timeout=60).run()
            at.button(key="pick.browse").click().run()
            self.assertFalse(at.exception, at.exception and str(at.exception[0]))
            shown = [*(m.value for m in at.markdown), *(b.label for b in at.button),
                     *(b.help or "" for b in at.button)]
            self.assertIn("your workspace", [b.label for b in at.button])
            self.assertFalse([t for t in shown if "metasource-sessions" in t or "user-" in t])
            self.assertEqual(workspace.YOURS, "your workspace")


def _saving(root, finished):
    """A page that saves a run on ``root``, finished at ``finished``, as the Pipeline
    page does when it finishes; what it came to, in the session."""
    from datetime import datetime
    from pathlib import Path
    from types import SimpleNamespace

    import streamlit as st
    from demo import run_results

    run = SimpleNamespace(resolved=SimpleNamespace(root=Path(root)))
    saved = run_results.save(run, {"inputs": {"dataset": {"name": "lake"}}},
                             datetime.fromisoformat(finished))
    st.session_state["saved"] = (saved.where, saved.problem, saved.lasting)


def _finding(results, run, catalog):
    """A page that finds the dataset a result was made from, and reads its catalog
    from there, as the Result viewer does; what it came to, in the session."""
    from pathlib import Path

    import streamlit as st
    from demo import run_results

    found = run_results.dataset_of(Path(results) if results else None, run, catalog)
    st.session_state["found"] = str(found.path) if found.path else None
    st.session_state["note"] = (found.note, found.warning)
    st.session_state["catalog"] = run_results.rebased(catalog, found.path)


class RunResultsTest(unittest.TestCase):
    """A run's results are saved under the layout as it finishes, and find the dataset
    they were made from again: by the place the run names, or by the layout."""

    FINISHED = "2026-11-19T10:15:00"

    def setUp(self):
        self.local = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(workspace, "LOCAL", self.local))
        _keep_saved_storage_in(self)
        self.enterContext(mock.patch.dict(os.environ, {"METASOURCE_STORAGE_HOSTS": HOST,
                                                       workspace.PER_SESSION: ""}))
        self.share = FakeShare({"datasets/lake/data.csv": b"a,b\n1,2\n"})
        _through_the_fake(self, share=self.share)
        from metasource.result_files import Artifact

        self.enterContext(mock.patch("demo.run_results.run_artifacts", lambda run, metrics: [
            Artifact("record", lambda: {"fields": {}}, lambda data: []),
            Artifact("run", lambda: metrics, lambda data: [])]))

    def save(self, results: Place | None):
        _own().store(StorageSetup((_lake(),), {RESULTS: results} if results else {}))
        at = _page(lambda: _saving("/anywhere/lake", self.FINISHED))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at.session_state["saved"]

    def test_without_a_results_folder_they_are_not_saved(self):
        self.assertEqual(self.save(None), ("", "no Results folder is set", True))

    def test_they_are_saved_in_a_remote_results_folder_under_the_layout(self):
        where, problem, lasting = self.save(Place("Lake", "results"))
        run = "results/lake/lake_2026-11-19_101500"
        self.assertEqual((where, problem, lasting), (f"☁ Lake · {run}", "", True))
        self.assertEqual(json.loads(self.share.files[f"{run}/lake_record.json"]), {"fields": {}})
        self.assertEqual(json.loads(self.share.files[f"{run}/lake_run.json"])["inputs"],
                         {"dataset": {"name": "lake"}})

    def test_they_are_saved_in_a_results_folder_in_the_workspace(self):
        where, problem, lasting = self.save(Place("", "results"))
        saved = self.local / "results" / "lake" / "lake_2026-11-19_101500" / "lake_record.json"
        self.assertTrue(saved.is_file())
        self.assertEqual((problem, lasting), ("", True))

    def test_a_share_without_editing_says_they_are_not_saved(self):
        self.share.writable = False
        _, problem, _ = self.save(Place("Lake", "results"))
        self.assertIn("Allow upload and editing", problem)

    def test_a_run_names_its_dataset_and_schema_by_their_place(self):
        dataset = self.local / "remote" / "Lake" / "datasets" / "lake"

        def page(dataset):
            from pathlib import Path

            import streamlit as st
            from demo import run_results

            st.session_state["inputs"] = run_results.inputs_of(Path(dataset), "quickstart")

        _own().store(StorageSetup((_lake(),)))
        at = AppTest.from_function(page, args=(str(dataset),), default_timeout=60).run()
        self.assertEqual(at.session_state["inputs"], {
            "dataset": {"name": "lake", "storage": "Lake", "path": "datasets/lake"},
            "schema": {"name": "quickstart"}})

    def test_a_result_finds_its_dataset_where_the_run_names_it(self):
        _own().store(StorageSetup((_lake(),)))
        run = {"inputs": {"dataset": {"name": "lake", "storage": "Lake",
                                      "path": "datasets/lake"}}}
        catalog = {"root": "/tmp/metasource-sessions/user-x/lake",
                   "tables": ["/tmp/metasource-sessions/user-x/lake/data.csv"],
                   "codebooks": [], "documents": []}
        at = _page(lambda: _finding(None, run, catalog))
        dataset = self.local / "remote" / "Lake" / "datasets" / "lake"
        self.assertEqual(at.session_state["found"], str(dataset))
        self.assertEqual(at.session_state["catalog"]["tables"], [str(dataset / "data.csv")])
        self.assertTrue((dataset / "data.csv").is_file(), "fetched from the storage")

    def test_a_result_saved_before_runs_named_their_dataset_finds_it_by_the_layout(self):
        _own().store(StorageSetup((_lake(),), {DATASETS: Place("Lake", "datasets"),
                                               RESULTS: Place("Lake", "results")}))
        results = self.local / "remote" / "Lake" / "results" / "lake" / "lake_2026"
        catalog = {"root": "/elsewhere/lake", "tables": ["/elsewhere/lake/data.csv"]}
        at = _page(lambda: _finding(str(results), None, catalog))
        self.assertEqual(at.session_state["found"],
                         str(self.local / "remote" / "Lake" / "datasets" / "lake"))

    def test_a_dataset_moved_away_in_an_s3_store_is_found_by_the_layout(self):
        # An S3 store answers a moved folder with no keys rather than an error: the
        # place the run names is empty, not the dataset, and the layout is tried next.
        self.enterContext(mock.patch.dict(os.environ,
                                          {"METASOURCE_STORAGE_HOSTS": f"{HOST},{S3_HOST}"}))
        _through_the_fake(self, bucket=FakeBucket({"datasets/lake/data.csv": b"a,b\n1,2\n"}))
        store = RemoteStorage("Store", S3, f"https://{S3_HOST}", SECRET, key_id=KEY_ID,
                              bucket=BUCKET)
        _own().store(StorageSetup((store,), {DATASETS: Place("Store", "datasets"),
                                             RESULTS: Place("Store", "results")}))
        run = {"inputs": {"dataset": {"name": "lake", "storage": "Store", "path": "old/lake"}}}
        copy = self.local / "remote" / "Store"
        at = _page(lambda: _finding(str(copy / "results" / "lake" / "lake_2026"), run, None))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        self.assertEqual(at.session_state["found"], str(copy / "datasets" / "lake"))
        self.assertFalse((copy / "old").exists(), "no empty folder left for the moved one")

    LAKE = b"a,b\n1,2\n"
    #: A catalog saved on another server: its paths are nowhere here, its fingerprints
    #: what the run read.
    CATALOG = {"root": "/elsewhere/lake", "tables": ["/elsewhere/lake/data.csv"],
               "fingerprints": {"/elsewhere/lake/data.csv": f"8:{hashlib.sha256(LAKE).hexdigest()}"}}
    NAMED = {"inputs": {"dataset": {"name": "lake", "storage": "Lake", "path": "datasets/lake"}}}

    def finding(self, *, copy: bool = False) -> AppTest:
        """Look for the dataset of a run that named ``datasets/lake``; with ``copy``, a
        copy of it fetched before is in the workspace."""
        _own().store(StorageSetup((_lake(),), {DATASETS: Place("Lake", "datasets"),
                                               RESULTS: Place("Lake", "results")}))
        if copy:
            self.copied.mkdir(parents=True)
            (self.copied / "data.csv").write_bytes(self.LAKE)
        at = _page(lambda: _finding(None, self.NAMED, self.CATALOG))
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    @property
    def copied(self) -> Path:
        return self.local / "remote" / "Lake" / "datasets" / "lake"

    def test_a_dataset_moved_in_the_datasets_folder_is_found_by_its_fingerprints(self):
        del self.share.files["datasets/lake/data.csv"]
        self.share.change("datasets/2025/lake-v2/data.csv", self.LAKE)
        at = self.finding()
        moved = self.local / "remote" / "Lake" / "datasets" / "2025" / "lake-v2"
        self.assertEqual(at.session_state["found"], str(moved))
        self.assertEqual(at.session_state["note"],
                         ("The dataset this run read is now at ☁ Lake · datasets/2025/lake-v2.",
                          False))
        self.assertEqual(at.session_state["catalog"]["fingerprints"],
                         {str(moved / "data.csv"): self.CATALOG["fingerprints"]["/elsewhere/lake/data.csv"]})

    def test_a_copy_of_a_dataset_moved_out_of_the_storage_is_not_used(self):
        del self.share.files["datasets/lake/data.csv"]
        self.share.change("datasets/river/data.csv", b"a\n3\n")
        at = self.finding(copy=True)
        self.assertIsNone(at.session_state["found"])
        self.assertEqual(at.session_state["note"], (
            "The dataset this run read was not found, at ☁ Lake · datasets/lake nor "
            "anywhere in the Datasets folder.", True))
        self.assertFalse(self.copied.exists(), "the copy is deleted with it")

    def test_a_dataset_changed_since_the_run_says_so(self):
        self.share.change("datasets/lake/data.csv", b"a,b\n9,9\n")
        at = self.finding(copy=True)
        self.assertEqual(at.session_state["found"], str(self.copied))
        self.assertEqual((self.copied / "data.csv").read_bytes(), b"a,b\n9,9\n",
                         "the copy is what the storage holds now")
        self.assertEqual(at.session_state["note"], (
            "The file this run read changed since, or is gone from ☁ Lake · datasets/lake.",
            True))

    def test_a_storage_out_of_reach_leaves_the_copy_and_says_so(self):
        _out_of_reach(self)
        at = self.finding(copy=True)
        self.assertEqual(at.session_state["found"], str(self.copied))
        note, warning = at.session_state["note"]
        self.assertTrue(note.startswith("Lake could not be reached, so the dataset is the "
                                        "copy fetched before."), note)
        self.assertTrue(warning)

    def test_a_result_whose_dataset_is_nowhere_keeps_its_catalog(self):
        _own().store(StorageSetup())
        catalog = {"root": "/elsewhere/lake", "tables": ["/elsewhere/lake/data.csv"]}
        at = _page(lambda: _finding(None, None, catalog))
        self.assertIsNone(at.session_state["found"])
        self.assertEqual(at.session_state["catalog"], catalog)


class SavedNoticeTest(unittest.TestCase):
    """Under the buttons, the Pipeline page says where the last run's results were
    saved, and warns when they were not, or will not last."""

    def notice(self, saved):
        def page(where, problem, lasting):
            from demo import run_results
            from demo.pages import pipeline

            pipeline._render_saved(run_results.Saved(where, problem, lasting))

        at = AppTest.from_function(page, args=saved, default_timeout=60).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return [w.value for w in at.warning], [s.value for s in at.success]

    def test_saved_not_saved_and_saved_until_log_out(self):
        warnings, saved = self.notice(("☁ Lake · results/lake/lake_2026", "", True))
        self.assertEqual((warnings, saved),
                         ([], ["Results saved in `☁ Lake · results/lake/lake_2026`"]))
        warnings, _ = self.notice(("", "no Results folder is set", True))
        self.assertIn("not saved: no Results folder is set", warnings[0])
        warnings, _ = self.notice(("your workspace", "", False))
        self.assertIn("deleted when you log out", warnings[0])


if __name__ == "__main__":
    unittest.main()

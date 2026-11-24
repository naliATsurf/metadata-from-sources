"""A Nextcloud folder shared by link: the link read, the host checked, the folder fetched.

Nextcloud is a fake here, answering WebDAV through httpx's mock transport: no request
leaves the process.
"""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote, unquote

import httpx

from demo.nextcloud import NextcloudError, Share, ShareClient, share_of
from demo.storage import (
    FETCHED,
    StorageError,
    can_write,
    fetch,
    fetch_file,
    upload_folder,
)

HOST = "cloud.example.org"
TOKEN = "AbC123xyz"
PASSWORD = "s3cret"


class FakeShare:
    """A shared folder as Nextcloud serves it over public WebDAV.

    ``files`` maps a path in the share to its content; ``legacy`` serves only the
    address before Nextcloud 29.
    """

    def __init__(self, files, *, legacy=False, password=PASSWORD, writable=True):
        self.files = dict(files)
        self.etags = {path: "1" for path in files}
        self.legacy, self.password, self.writable = legacy, password, writable
        self.gets, self.listed, self.folders = [], [], set()

    def change(self, path, content):
        self.files[path] = content
        self.etags[path] = str(int(self.etags.get(path, "0")) + 1)

    @property
    def root(self):
        return "/public.php/webdav/" if self.legacy else f"/public.php/dav/files/{TOKEN}/"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        if not path.startswith(self.root):
            return httpx.Response(404)
        user = TOKEN if self.legacy else "anonymous"
        login = base64.b64encode(f"{user}:{self.password}".encode()).decode()
        if request.headers.get("Authorization") != f"Basic {login}":
            return httpx.Response(401)
        inside = path[len(self.root):]
        if request.method == "GET":
            if inside not in self.files:
                return httpx.Response(404)
            self.gets.append(inside)
            return httpx.Response(200, content=self.files[inside])
        if request.method in ("MKCOL", "PUT", "DELETE") and not self.writable:
            return httpx.Response(403)
        if request.method == "MKCOL":
            if inside in self.folders or any(p.startswith(inside) for p in self.files):
                return httpx.Response(405)
            self.folders.add(inside)
            return httpx.Response(201)
        if request.method == "PUT":
            self.change(inside, request.content)
            return httpx.Response(201)
        if request.method == "DELETE":
            return httpx.Response(204 if self.files.pop(inside, None) is not None else 404)
        if request.method == "PROPFIND":
            self.listed.append(inside)
            if inside and not any(path.startswith(inside) for path in self.files):
                return httpx.Response(404)
            return httpx.Response(207, content=self._listing(inside, request.headers["Depth"]))
        return httpx.Response(405)

    def _listing(self, folder, depth):
        entries = [(folder, True, 0, "")]
        if depth == "1":
            children = set()
            for path in self.files:
                if path.startswith(folder):
                    rest = path[len(folder):]
                    head, _, tail = rest.partition("/")
                    children.add((folder + head + ("/" if tail else ""), bool(tail)))
            for child, is_folder in sorted(children):
                entries.append((child, is_folder, 0 if is_folder else len(self.files[child]),
                                "" if is_folder else self.etags[child]))
        body = "".join(
            f"<d:response><d:href>{quote(self.root + path)}</d:href><d:propstat><d:prop>"
            f"<d:resourcetype>{'<d:collection/>' if is_folder else ''}</d:resourcetype>"
            f"<d:getcontentlength>{size}</d:getcontentlength>"
            f"<d:getetag>&quot;{etag}&quot;</d:getetag>"
            "</d:prop></d:propstat></d:response>"
            for path, is_folder, size, etag in entries)
        return f'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">{body}</d:multistatus>'


def _client(fake, password=PASSWORD):
    share = Share(f"https://{HOST}", TOKEN, password)
    return ShareClient(share, transport=httpx.MockTransport(fake))


class ShareLinkTest(unittest.TestCase):
    def test_a_share_link_names_its_server_and_token(self):
        for link, base in ((f"https://{HOST}/s/{TOKEN}", f"https://{HOST}"),
                           (f"https://{HOST}/index.php/s/{TOKEN}/", f"https://{HOST}"),
                           (f"https://{HOST}/nextcloud/index.php/s/{TOKEN}",
                            f"https://{HOST}/nextcloud")):
            share = share_of(link, PASSWORD, allowed=(HOST,))
            self.assertEqual((share.base, share.token, share.password), (base, TOKEN, PASSWORD))

    def test_a_host_not_listed_is_refused(self):
        with self.assertRaisesRegex(StorageError, "not a storage this app may reach"):
            share_of(f"https://intranet.local/s/{TOKEN}", allowed=(HOST,))
        with self.assertRaisesRegex(StorageError, "Allowed: none"):
            share_of(f"https://{HOST}/s/{TOKEN}", allowed=())

    def test_a_link_that_is_not_a_plain_https_share_link_is_refused(self):
        for link in (f"http://{HOST}/s/{TOKEN}", f"https://{HOST}:8443/s/{TOKEN}",
                     f"https://user@{HOST}/s/{TOKEN}", f"https://{HOST}/apps/files/",
                     f"https://{HOST}/s/{TOKEN}?dir=/", "not a link"):
            with self.subTest(link=link), self.assertRaises(StorageError):
                share_of(link, allowed=(HOST,))

    def test_the_password_is_not_shown_with_the_share(self):
        self.assertNotIn(PASSWORD, repr(share_of(f"https://{HOST}/s/{TOKEN}", PASSWORD,
                                                 allowed=(HOST,))))


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.into = Path(self.enterContext(tempfile.TemporaryDirectory())) / "copy"

    def test_the_folder_is_copied_and_then_only_what_changed(self):
        fake = FakeShare({"data.csv": b"a,b\n1,2\n", "docs/README.md": b"# Fish",
                          ".hidden": b"x"})
        with _client(fake) as client:
            done = fetch(client, self.into, limit=10_000)
        self.assertEqual((done.copied, done.unchanged), (2, 0))
        self.assertEqual((self.into / "docs" / "README.md").read_bytes(), b"# Fish")
        self.assertFalse((self.into / ".hidden").exists())

        fake.change("data.csv", b"a,b\n3,4\n")
        del fake.files["docs/README.md"]
        fake.gets.clear()
        with _client(fake) as client:
            done = fetch(client, self.into, limit=10_000)
        self.assertEqual((done.copied, done.unchanged, done.deleted), (1, 0, 1))
        self.assertEqual(fake.gets, ["data.csv"])
        self.assertEqual((self.into / "data.csv").read_bytes(), b"a,b\n3,4\n")
        self.assertFalse((self.into / "docs").exists())
        self.assertTrue((self.into / FETCHED).is_file())

    def test_a_nextcloud_before_29_is_reached_at_its_older_address(self):
        fake = FakeShare({"data.csv": b"a\n1\n"}, legacy=True)
        with _client(fake) as client:
            fetch(client, self.into, limit=10_000)
        self.assertTrue((self.into / "data.csv").is_file())

    def test_a_wrong_password_says_so(self):
        with _client(FakeShare({"data.csv": b"a"}), password="wrong") as client, \
                self.assertRaisesRegex(NextcloudError, "password is wrong"):
            client.check()

    def test_a_share_that_is_gone_says_so(self):
        gone = httpx.MockTransport(lambda request: httpx.Response(404))
        client = ShareClient(Share(f"https://{HOST}", TOKEN), transport=gone)
        with self.assertRaisesRegex(NextcloudError, "No share at this link"):
            client.check()

    def test_a_redirect_is_not_followed(self):
        def elsewhere(request):
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        client = ShareClient(Share(f"https://{HOST}", TOKEN), transport=httpx.MockTransport(elsewhere))
        with self.assertRaisesRegex(NextcloudError, "does not follow"):
            client.check()

    def test_a_share_larger_than_the_limit_is_not_fetched(self):
        fake = FakeShare({"big.csv": b"x" * 2000})
        with _client(fake) as client, self.assertRaisesRegex(StorageError, "more than"):
            fetch(client, self.into, limit=1000)
        self.assertEqual(fake.gets, [])

    def test_a_path_that_leaves_the_copy_is_refused(self):
        fake = FakeShare({"data.csv": b"a"})
        original = fake._listing

        def escaping(folder, depth):
            return original(folder, depth).replace(
                quote(fake.root + "data.csv"), quote(fake.root + "../outside.csv"))
        fake._listing = escaping
        with _client(fake) as client, self.assertRaisesRegex(StorageError, "does not copy"):
            fetch(client, self.into, limit=10_000)
        self.assertFalse((self.into.parent / "outside.csv").exists())


class OneFolderTest(unittest.TestCase):
    """The share is walked folder by folder, and only the folder chosen is fetched."""

    def setUp(self):
        self.into = Path(self.enterContext(tempfile.TemporaryDirectory())) / "copy"
        self.fake = FakeShare({"lake/2024/data.csv": b"a\n1\n", "lake/2025/data.csv": b"a\n2\n",
                               "river/data.csv": b"a\n3\n", "notes.txt": b"x",
                               ".trash/old.csv": b"x"})

    def test_the_folders_in_a_folder_are_listed_by_name(self):
        with _client(self.fake) as client:
            self.assertEqual(client.folders(), ["lake", "river"])
            self.assertEqual(client.folders("lake"), ["2024", "2025"])
            self.assertEqual(client.folders("lake/2024/"), [])
        self.assertEqual(self.fake.gets, [], "listing reads no file")

    def test_only_the_folder_chosen_is_fetched_and_others_are_left_as_they_are(self):
        with _client(self.fake) as client:
            fetch(client, self.into, limit=10_000, under="river")
            done = fetch(client, self.into, limit=10_000, under="lake/2024")
        self.assertEqual(done.copied, 1)
        self.assertEqual(sorted(self.fake.gets), ["lake/2024/data.csv", "river/data.csv"])
        self.assertFalse((self.into / "lake" / "2025").exists())
        self.assertFalse((self.into / "notes.txt").exists())

        del self.fake.files["lake/2024/data.csv"]
        self.fake.files["lake/2024/new.csv"] = b"a\n4\n"
        self.fake.etags["lake/2024/new.csv"] = "1"
        with _client(self.fake) as client:
            done = fetch(client, self.into, limit=10_000, under="lake/2024")
        self.assertEqual((done.copied, done.deleted), (1, 1))
        self.assertTrue((self.into / "river" / "data.csv").is_file(), "another folder kept")
        self.assertEqual(sorted(json.loads((self.into / FETCHED).read_text())),
                         ["lake/2024/new.csv", "river/data.csv"])

    def test_a_folder_gone_from_the_share_says_so(self):
        with _client(self.fake) as client, \
                self.assertRaisesRegex(NextcloudError, "lake/2030 is no longer in the share"):
            client.folders("lake/2030")

    def test_a_folder_that_would_leave_the_share_is_refused(self):
        with _client(self.fake) as client, self.assertRaisesRegex(StorageError, "does not copy"):
            fetch(client, self.into, limit=10_000, under="lake/../../etc")


class ListingTest(unittest.TestCase):
    """A folder is listed by its files' names, and one file fetched alone."""

    def setUp(self):
        self.fake = FakeShare({"top.csv": b"a", "a/b/c/d/deep.csv": b"a", "a/one.csv": b"a",
                               "a/std.yaml": b"x: 1", ".git/x": b"x"})

    def test_a_listing_reads_names_only_and_says_when_it_stopped(self):
        with _client(self.fake) as client:
            files, complete = client.listing("", depth=4)
            self.assertEqual([f.path for f in files],
                             ["a/b/c/d/deep.csv", "a/one.csv", "a/std.yaml", "top.csv"])
            self.assertTrue(complete)
            shallow, complete = client.listing("", depth=1)
            self.assertNotIn("a/b/c/d/deep.csv", [f.path for f in shallow])
            self.assertFalse(complete)
            under, _ = client.listing("a")
            self.assertTrue(all(f.path.startswith("a/") for f in under))
        self.assertEqual(self.fake.gets, [])

    def test_one_file_is_fetched_alone_and_not_again_while_unchanged(self):
        into = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with _client(self.fake) as client:
            files, _ = client.listing("a")
            std = next(f for f in files if f.path == "a/std.yaml")
            self.assertTrue(fetch_file(client, into, std, limit=10_000))
            self.assertFalse(fetch_file(client, into, std, limit=10_000))
        self.assertEqual(self.fake.gets, ["a/std.yaml"])
        self.assertEqual((into / "a" / "std.yaml").read_bytes(), b"x: 1")
        self.assertFalse((into / "a" / "one.csv").exists())


class WritingTest(unittest.TestCase):
    """A run's results are written back; a share without editing refuses them."""

    def test_a_folder_is_written_with_the_folders_it_is_in(self):
        fake = FakeShare({"datasets/lake/data.csv": b"a"})
        local = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (local / "lake_record.json").write_text("{}")
        (local / "lake_run.json").write_text("{}")
        with _client(fake) as client:
            written = upload_folder(client, local, "results/lake/lake_2026")
            can_write(client, "results")
        self.assertEqual(written, ["results/lake/lake_2026/lake_record.json",
                                   "results/lake/lake_2026/lake_run.json"])
        self.assertEqual(fake.files["results/lake/lake_2026/lake_record.json"], b"{}")
        self.assertIn("results/lake/", fake.folders)
        self.assertFalse([p for p in fake.files if ".metasource-write-check" in p],
                         "the check's file is deleted again")

    def test_a_share_without_editing_cannot_be_written_to(self):
        fake = FakeShare({"data.csv": b"a"}, writable=False)
        with _client(fake) as client, \
                self.assertRaisesRegex(NextcloudError, "Allow upload and editing"):
            can_write(client, "")


if __name__ == "__main__":
    unittest.main()

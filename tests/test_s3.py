"""A bucket of an S3 object store: requests signed as S3 checks them, keys listed by
folder and in pages, a folder fetched, results written back.

The store is a fake, answering through httpx's mock transport: no request leaves the
process. It checks each request's signature by signing it again.
"""

import hashlib
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote
from xml.sax.saxutils import escape

import httpx

from demo.s3 import S3Bucket, S3Error, signed
from demo.storage import StorageError, can_write, fetch

HOST, BUCKET, KEY_ID, SECRET = "s3.example.org", "lab", "AKIDEXAMPLE", "s3cret-key"
_NS = "http://s3.amazonaws.com/doc/2006-03-01/"


class FakeBucket:
    """A bucket as an S3 store serves it: ``objects`` maps a key to its content."""

    def __init__(self, objects, *, page=2):
        self.objects = dict(objects)
        self.page = page
        self.gets = []

    @staticmethod
    def _error(status, code):
        return httpx.Response(status, content=f"<Error><Code>{code}</Code></Error>".encode())

    def __call__(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("Authorization", "")
        if f"Credential={KEY_ID}/" not in auth:
            return self._error(403, "InvalidAccessKeyId")
        when = datetime.strptime(request.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc)
        payload = request.headers["x-amz-content-sha256"]
        if payload != hashlib.sha256(request.content).hexdigest():
            return self._error(400, "XAmzContentSHA256Mismatch")
        again = signed(request.method, str(request.url), {}, key_id=KEY_ID, secret=SECRET,
                       region="us-east-1", payload=payload, when=when)["Authorization"]
        if auth != again:
            return self._error(403, "SignatureDoesNotMatch")
        bucket, _, key = unquote(request.url.path).lstrip("/").partition("/")
        if bucket != BUCKET:
            return self._error(404, "NoSuchBucket")
        if request.method == "GET" and not key:
            return self._list(parse_qs(request.url.query.decode()))
        if request.method == "GET":
            if key not in self.objects:
                return self._error(404, "NoSuchKey")
            self.gets.append(key)
            return httpx.Response(200, content=self.objects[key])
        if request.method == "PUT":
            self.objects[key] = request.content
            return httpx.Response(200)
        if request.method == "DELETE":
            self.objects.pop(key, None)
            return httpx.Response(204)
        return httpx.Response(405)

    def _list(self, query):
        prefix = (query.get("prefix") or [""])[0]
        delimiter = (query.get("delimiter") or [""])[0]
        start = int((query.get("continuation-token") or ["0"])[0])
        keys, folders = [], set()
        for key in sorted(k for k in self.objects if k.startswith(prefix)):
            rest = key[len(prefix):]
            if delimiter and delimiter in rest:
                folders.add(prefix + rest.split(delimiter)[0] + delimiter)
            else:
                keys.append(key)
        shown = keys[start:start + self.page]
        more = start + self.page < len(keys)
        body = "".join(
            f"<Contents><Key>{escape(k)}</Key><Size>{len(self.objects[k])}</Size>"
            f"<ETag>&quot;{hashlib.md5(self.objects[k]).hexdigest()}&quot;</ETag></Contents>"
            for k in shown)
        body += "".join(f"<CommonPrefixes><Prefix>{escape(f)}</Prefix></CommonPrefixes>"
                        for f in (sorted(folders) if start == 0 else []))
        body += f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>"
        if more:
            body += f"<NextContinuationToken>{start + self.page}</NextContinuationToken>"
        return httpx.Response(200, content=(
            f'<ListBucketResult xmlns="{_NS}">{body}</ListBucketResult>').encode())


def _bucket(fake, *, secret=SECRET, bucket=BUCKET):
    return S3Bucket(f"https://{HOST}", bucket, key_id=KEY_ID, secret=secret,
                    transport=httpx.MockTransport(fake))


class SigningTest(unittest.TestCase):
    """The signature is AWS Signature Version 4, as its own published examples sign."""

    KEYS = dict(key_id="AKIAIOSFODNN7EXAMPLE",
                secret="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", region="us-east-1",
                when=datetime(2013, 5, 24, tzinfo=timezone.utc))

    def test_a_get_object_is_signed_as_the_published_example(self):
        headers = signed("GET", "https://examplebucket.s3.amazonaws.com/test.txt",
                         {"Range": "bytes=0-9"}, **self.KEYS)
        self.assertTrue(headers["Authorization"].endswith(
            "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
            "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"))

    def test_a_listing_is_signed_as_the_published_example(self):
        headers = signed("GET", "https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J",
                         {}, **self.KEYS)
        self.assertTrue(headers["Authorization"].endswith(
            "Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"))


class BucketTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict("os.environ", {"METASOURCE_STORAGE_HOSTS": HOST,
                                                         "METASOURCE_NEXTCLOUD_HOSTS": ""}))
        self.fake = FakeBucket({
            "datasets/lake/data.csv": b"a,b\n1,2\n", "datasets/lake/docs/README.md": b"# Fish",
            "datasets/river/data.csv": b"a\n3\n", "standards/fish.yaml": b"name: fish\n",
            "datasets/.hidden/x.csv": b"x", "results/": b""})

    def test_an_endpoint_not_allowed_is_refused_before_any_request(self):
        for endpoint in ("https://intranet.local", f"http://{HOST}", f"https://{HOST}:9000"):
            with self.subTest(endpoint=endpoint), self.assertRaises(StorageError):
                S3Bucket(endpoint, BUCKET, key_id=KEY_ID, secret=SECRET)

    def test_the_bucket_is_listed_by_folder_and_in_pages(self):
        with _bucket(self.fake) as bucket:
            bucket.check()
            self.assertEqual(bucket.folders(), ["datasets", "results", "standards"])
            self.assertEqual(bucket.folders("datasets"), ["lake", "river"])
            files = [f.path for f in bucket.files("datasets")]
            self.assertEqual(files, ["datasets/lake/data.csv", "datasets/lake/docs/README.md",
                                     "datasets/river/data.csv"])
            listed, complete = bucket.listing("datasets", depth=1)
            self.assertNotIn("datasets/lake/docs/README.md", [f.path for f in listed])
            self.assertFalse(complete)
        self.assertEqual(self.fake.gets, [], "listing reads no object")

    def test_a_folder_is_fetched_and_then_only_what_changed(self):
        into = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with _bucket(self.fake) as bucket:
            done = fetch(bucket, into, limit=10_000, under="datasets/lake")
            self.assertEqual(done.copied, 2)
            self.fake.objects["datasets/lake/data.csv"] = b"a,b\n9,9\n"
            done = fetch(bucket, into, limit=10_000, under="datasets/lake")
        self.assertEqual((done.copied, done.unchanged), (1, 1))
        self.assertEqual((into / "datasets/lake/data.csv").read_bytes(), b"a,b\n9,9\n")
        self.assertFalse((into / "datasets/river").exists())

    def test_results_are_written_and_the_check_leaves_nothing(self):
        with _bucket(self.fake) as bucket:
            can_write(bucket, "results")
            bucket.upload(b"{}", "results/lake/lake_2026/lake_record.json")
        self.assertEqual(self.fake.objects["results/lake/lake_2026/lake_record.json"], b"{}")
        self.assertFalse([k for k in self.fake.objects if "write-check" in k])

    def test_a_wrong_key_and_a_missing_bucket_say_so(self):
        with _bucket(self.fake, secret="wrong") as bucket, \
                self.assertRaisesRegex(S3Error, "access key may not do this"):
            bucket.check()
        with _bucket(self.fake, bucket="other") as bucket, \
                self.assertRaisesRegex(S3Error, "no bucket 'other'"):
            bucket.check()


if __name__ == "__main__":
    unittest.main()

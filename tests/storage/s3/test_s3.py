"""S3 on its real client (boto3), against a small S3 on localhost."""

from __future__ import annotations

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from shipvoice.storage import StorageError
from shipvoice.storage.s3 import S3


class Bucket:
    """Enough of S3 to keep files: path-style PUT, GET and DELETE."""

    def __init__(self) -> None:
        self.buckets = {"files"}
        self.kept: dict[str, bytes] = {}
        self.refuse = ""
        self.spoil = False
        self.url = ""


@pytest.fixture
def s3():
    held = Bucket()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _say(self, status: int, body: bytes = b"") -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _no(self, status: int, code: str) -> None:
            self._say(status, f"<Error><Code>{code}</Code></Error>".encode())

        def _body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def _serve(self) -> None:
            data = self._body()
            path = self.path.split("?")[0].strip("/")
            bucket, _, key = path.partition("/")
            if held.refuse:
                return self._no(403, held.refuse)
            if self.command == "PUT" and not key:
                held.buckets.add(bucket)
                return self._say(200)
            if bucket not in held.buckets:
                return self._no(404, "NoSuchBucket")
            if self.command == "PUT":
                held.kept[path] = data
                return self._say(200)
            if self.command == "DELETE":
                held.kept.pop(path, None)
                return self._say(204)
            if path not in held.kept:
                return self._no(404, "NoSuchKey")
            return self._say(200, b"else" if held.spoil else held.kept[path])

        do_GET = do_PUT = do_DELETE = _serve

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    held.url = f"http://127.0.0.1:{server.server_port}"
    yield held
    server.shutdown()
    server.server_close()


def files(s3: Bucket, bucket: str = "files", **more) -> S3:
    return S3(bucket, key="k", secret="s", endpoint=s3.url, addressing="path", **more)


def test_a_file_is_kept_read_back_and_removed(s3):
    async def go():
        store = files(s3)
        await store.put("calls/1.txt", b"hello")
        assert await store.get("calls/1.txt") == b"hello"
        await store.delete("calls/1.txt")
        with pytest.raises(StorageError) as gone:
            await store.get("calls/1.txt")
        assert gone.value.code == "NoSuchKey"

    asyncio.run(go())


def test_check_leaves_nothing_behind(s3):
    asyncio.run(files(s3).check())
    assert s3.kept == {}


def test_check_says_why_the_bucket_refused(s3):
    s3.refuse = "AccessDenied"
    with pytest.raises(StorageError, match="AccessDenied"):
        asyncio.run(files(s3).check())


def test_check_catches_a_bucket_that_gives_back_something_else(s3):
    s3.spoil = True
    with pytest.raises(StorageError, match="something else"):
        asyncio.run(files(s3).check())
    assert s3.kept == {}


def test_a_missing_bucket_is_made_only_when_asked(s3):
    with pytest.raises(StorageError, match="NoSuchBucket"):
        asyncio.run(files(s3, "new").put("a", b"1"))
    asyncio.run(files(s3, "new", make=True).put("a", b"1"))
    assert s3.kept == {"new/a": b"1"}


def test_a_blank_setting_is_named_before_anything_is_asked(monkeypatch):
    for name in ("BUCKET", "ACCESS_KEY", "SECRET_KEY", "ENDPOINT", "REGION"):
        monkeypatch.delenv(f"SHIPVOICE_S3_{name}", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_S3_BUCKET"):
        S3()
    monkeypatch.setenv("SHIPVOICE_S3_BUCKET", "files")
    with pytest.raises(ValueError, match="SHIPVOICE_S3_ACCESS_KEY"):
        S3()
    monkeypatch.setenv("SHIPVOICE_S3_ACCESS_KEY", "k")
    monkeypatch.setenv("SHIPVOICE_S3_SECRET_KEY", "s")
    store = S3()
    assert (store.bucket, store.endpoint, store.region) == ("files", None, "us-east-1")

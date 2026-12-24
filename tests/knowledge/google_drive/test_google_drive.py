"""Google Drive as a KnowledgeSource. Drive's REST API is stood in for by an
httpx transport; the service account's key is signed by google-auth for real,
against a token endpoint on localhost."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.google_drive import SCOPE, GoogleDrive, file_id
from tests.vectordb.test_vectordb import MemoryDB, letters

FOLDER = "folder_aaaaaaaaaaaa"
SUB = "folder_bbbbbbbbbbbb"
HOURS = "doc_hours_cccccccc"
PRICES = "txt_prices_dddddd"
PHOTO = "img_photo_eeeeeeee"
DEEP = "doc_deep_ffffffffff"
OTHER = "doc_other_gggggggg"  # shared with the account, not listed


class Drive:
    def __init__(self) -> None:
        self.files = {
            FOLDER: {
                "name": "Clinic",
                "mimeType": "application/vnd.google-apps.folder",
            },
            SUB: {"name": "Prices", "mimeType": "application/vnd.google-apps.folder"},
            HOURS: {
                "name": "Hours",
                "mimeType": "application/vnd.google-apps.document",
            },
            PRICES: {"name": "prices.txt", "mimeType": "text/plain"},
            PHOTO: {"name": "front.jpg", "mimeType": "image/jpeg"},
            DEEP: {"name": "Deep", "mimeType": "application/vnd.google-apps.document"},
            OTHER: {
                "name": "Other",
                "mimeType": "application/vnd.google-apps.document",
            },
        }
        self.parents = {
            HOURS: FOLDER,
            SUB: FOLDER,
            PHOTO: FOLDER,
            PRICES: SUB,
            DEEP: SUB,
        }
        self.text = {
            HOURS: "\ufeffOpen 8 to 5, Monday to Friday.",
            PRICES: "A cleaning is 145 dollars.",
            DEEP: "Deep text.",
            OTHER: "Never read.",
        }
        self.changed = dict.fromkeys(self.files, "2026-12-01T10:00:00Z")
        self.requests: list[httpx.Request] = []
        self.hidden: set[str] = set()

    def meta(self, fid: str) -> dict:
        return {
            "id": fid,
            **self.files[fid],
            "modifiedTime": self.changed[fid],
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
            "trashed": False,
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer drive-token"
        assert request.url.params["supportsAllDrives"] == "true"
        path = request.url.path.removeprefix("/drive/v3")
        if path == "/files":
            q = request.url.params["q"]
            folder = q.split("'")[1]
            kids = [self.meta(f) for f, p in self.parents.items() if p == folder]
            return httpx.Response(200, json={"files": kids})
        fid = path.split("/")[2]
        if fid in self.hidden or fid not in self.files:
            return httpx.Response(
                404, json={"error": {"errors": [{"reason": "notFound"}]}}
            )
        if path.endswith("/export"):
            assert request.url.params["mimeType"] == "text/plain"
            return httpx.Response(200, text=self.text[fid])
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, text=self.text[fid])
        return httpx.Response(200, json=self.meta(fid))


def drive_source(drive: Drive, items, **kw):
    http = httpx.AsyncClient(transport=httpx.MockTransport(drive.handle))
    return GoogleDrive(items=items, token="drive-token", http=http, **kw)


def test_a_listed_folder_gives_its_docs_and_text_files_and_nothing_else():
    drive = Drive()
    db = MemoryDB(embed=letters)
    k = Knowledge(source=drive_source(drive, [FOLDER]), db=db)

    report = asyncio.run(k.sync())

    assert report.added == 3
    stored = next(iter(db.rows.values()))
    texts = {d.metadata["item"]: d.text for d, _ in stored.values()}
    assert texts[HOURS] == "Hours\n\nOpen 8 to 5, Monday to Friday."
    assert set(texts) == {HOURS, PRICES, DEEP}
    assert OTHER not in str([r.url for r in drive.requests])
    assert all(r.method == "GET" for r in drive.requests)


def test_depth_bounds_the_folders_read():
    drive = Drive()
    db = MemoryDB(embed=letters)
    asyncio.run(Knowledge(source=drive_source(drive, [FOLDER], depth=1), db=db).sync())
    stored = next(iter(db.rows.values()))
    assert {d.metadata["item"] for d, _ in stored.values()} == {HOURS}


def test_an_unchanged_file_is_not_read_again():
    drive = Drive()
    db = MemoryDB(embed=letters)
    k = Knowledge(source=drive_source(drive, [HOURS]), db=db)
    asyncio.run(k.sync())
    before = len(drive.requests)

    assert asyncio.run(k.sync()).unchanged == 1
    assert not any("export" in str(r.url) for r in drive.requests[before:])


def test_a_listed_file_no_longer_shared_fails_and_keeps_its_text(caplog):
    caplog.set_level(logging.WARNING)
    drive = Drive()
    db = MemoryDB(embed=letters)
    k = Knowledge(source=drive_source(drive, [FOLDER]), db=db)
    asyncio.run(k.sync())
    drive.hidden.add(FOLDER)
    drive.changed[HOURS] = "2026-12-02T10:00:00Z"

    report = asyncio.run(k.sync())

    assert (report.failed, report.removed) == (1, 0)
    assert len(next(iter(db.rows.values()))) == 3
    assert "Open 8" not in caplog.text


def test_drive_down_stops_the_sync_and_removes_nothing():
    drive = Drive()
    db = MemoryDB(embed=letters)
    asyncio.run(Knowledge(source=drive_source(drive, [FOLDER]), db=db).sync())

    def down(request):
        return httpx.Response(
            503, json={"error": {"errors": [{"reason": "backendError"}]}}
        )

    broken = GoogleDrive(
        items=[FOLDER],
        token="drive-token",
        http=httpx.AsyncClient(transport=httpx.MockTransport(down)),
    )
    with pytest.raises(Exception, match="503"):
        asyncio.run(Knowledge(source=broken, db=db).sync())
    assert len(next(iter(db.rows.values()))) == 3


def test_share_links_and_ids_name_the_same_file():
    assert (
        file_id(f"https://drive.google.com/drive/folders/{FOLDER}?usp=sharing")
        == FOLDER
    )
    assert file_id(f"https://docs.google.com/document/d/{HOURS}/edit") == HOURS
    assert file_id(HOURS) == HOURS
    assert file_id("a b") is None


def test_a_key_is_needed(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    with pytest.raises(ValueError, match="GOOGLE_APPLICATION_CREDENTIALS"):
        GoogleDrive(items=[FOLDER])


def test_the_service_account_key_is_signed_for_the_read_only_scope(service, tmp_path):
    pytest.importorskip("google.auth")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.auth import jwt

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    info = {
        "type": "service_account",
        "client_email": "kb@example.iam.gserviceaccount.com",
        "private_key": pem,
        "private_key_id": "k1",
        "token_uri": f"{service.url}/token",
    }
    path = tmp_path / "key.json"
    path.write_text(json.dumps(info))
    service.on(
        "POST",
        "/token",
        lambda call: (200, {"access_token": "drive-token", "expires_in": 3600}),
    )

    drive = GoogleDrive(items=[HOURS], credentials=str(path))
    assert asyncio.run(drive._bearer()) == "drive-token"
    assert asyncio.run(drive._bearer()) == "drive-token"  # kept, not asked again

    (call,) = service.made("POST", "/token")
    assertion = call.body.split("assertion=")[1].split("&")[0]
    claims = jwt.decode(assertion, verify=False)
    assert claims["scope"] == SCOPE
    assert claims["iss"] == "kb@example.iam.gserviceaccount.com"

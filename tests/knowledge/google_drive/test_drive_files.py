"""One signed-in person's Drive, on their own access token. Drive's REST API is
stood in for by an httpx transport."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from shipvoice.knowledge.google_drive import (
    DriveError,
    DriveFiles,
    DriveSignIn,
    NotText,
)

KINDS = {
    "doc": ("Hours", "application/vnd.google-apps.document"),
    "sheet": ("Prices", "application/vnd.google-apps.spreadsheet"),
    "json": ("menu.json", "application/json"),
    "photo": ("front.jpg", "image/jpeg"),
}


def drive(asked: list[httpx.Request], status: int = 200) -> DriveFiles:
    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if status != 200:
            return httpx.Response(status)
        path = request.url.path.removeprefix("/drive/v3/files")
        if not path:
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "id": "f",
                            "name": "Clinic",
                            "mimeType": "application/vnd.google-apps.folder",
                        },
                        {
                            "id": "json",
                            "name": "menu.json",
                            "mimeType": "application/json",
                            "size": "12",
                            "modifiedTime": "2026-12-01T10:00:00Z",
                            "parents": ["f"],
                        },
                    ],
                    "nextPageToken": "next",
                },
            )
        file_id = path.split("/")[1]
        if path.endswith("/export"):
            return httpx.Response(200, text=f"as {request.url.params['mimeType']}")
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, text="as it is")
        name, kind = KINDS[file_id]
        return httpx.Response(200, json={"id": file_id, "name": name, "mimeType": kind})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return DriveFiles("their-token", http=client)


def test_browse_gives_a_page_on_the_persons_token():
    asked: list[httpx.Request] = []
    page = asyncio.run(drive(asked).browse("Bob's", cursor="here"))

    assert [(f.id, f.folder, f.size, f.parent) for f in page.items] == [
        ("f", True, None, None),
        ("json", False, 12, "f"),
    ]
    assert page.next_cursor == "next"
    (request,) = asked
    assert request.headers["authorization"] == "Bearer their-token"
    assert request.url.params["pageToken"] == "here"
    # A quote in the name stays inside Drive's own string.
    assert request.url.params["q"] == ("trashed = false and name contains 'Bob\\'s'")


@pytest.mark.parametrize(
    ("file_id", "read"),
    [
        ("doc", ("Hours", "as text/plain")),
        ("sheet", ("Prices", "as text/csv")),
        ("json", ("menu.json", "as it is")),
    ],
)
def test_a_file_is_read_as_text(file_id, read):
    assert asyncio.run(drive([]).content(file_id)) == read


def test_a_photo_is_refused_by_name():
    with pytest.raises(NotText, match=r"front\.jpg"):
        asyncio.run(drive([]).content("photo"))


@pytest.mark.parametrize("status", [401, 403])
def test_a_token_without_drive_asks_for_a_new_sign_in(status):
    with pytest.raises(DriveSignIn):
        asyncio.run(drive([], status).browse())


def test_any_other_failure_says_its_status():
    with pytest.raises(DriveError, match="500"):
        asyncio.run(drive([], 500).browse())

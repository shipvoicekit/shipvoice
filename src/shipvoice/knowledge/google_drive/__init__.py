"""Google Drive as a KnowledgeSource: the folders and files you list, read only.

    from shipvoice.knowledge import Knowledge
    from shipvoice.knowledge.google_drive import GoogleDrive

    drive = GoogleDrive(items=["https://drive.google.com/drive/folders/..."])
    knowledge = Knowledge(source=drive, db=db)

It signs in as a Google service account (GOOGLE_APPLICATION_CREDENTIALS, the
path to its JSON key, or `credentials=`), with the read-only Drive scope, and
sees only what you shared with that account. Of what it sees it reads only the
listed files, and the files in the listed folders down to `depth`. Google Docs
are read as plain text, and so are plain text and Markdown files; anything else
is left out.

For an app whose user signs in with Google instead, `DriveFiles` lists and reads
what that person can see, one page or one file at a time:

    files = DriveFiles(token)                 # their OAuth access token
    page = await files.browse("price list")
    name, text = await files.content(page.items[0].id)

The service account's key is signed by google-auth, Google's own library; Drive
is called on its REST API, since Google's full API client adds over 100 MB.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from shipvoice.knowledge import KnowledgeSource, SourceItem
from shipvoice.sdk.extras import require

#: Read-only, and the narrowest scope that reads files shared with the account.
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
API = "https://www.googleapis.com/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
DOC = "application/vnd.google-apps.document"
#: The kinds read, besides Google Docs.
TEXT = ("text/plain", "text/markdown", "text/x-markdown")
#: What `DriveFiles` exports Google's own kinds as: a Sheet as CSV, the rest as text.
EXPORTS = {
    DOC: "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
#: What `DriveFiles` reads as it is.
AS_IS = ("text/", "application/json", "application/csv")
FIELDS = "id,name,mimeType,modifiedTime,webViewLink,trashed"
#: Seconds one Drive call may take.
TIMEOUT = 20.0

_ID = re.compile(r"(?:/d/|/folders/|[?&]id=)([A-Za-z0-9_-]{10,})")
_BARE = re.compile(r"^[A-Za-z0-9_-]{10,}$")


def file_id(link_or_id: str) -> str | None:
    """The Drive id in a share link, or the id itself."""
    found = _ID.search(link_or_id)
    if found:
        return found.group(1)
    return link_or_id if _BARE.match(link_or_id) else None


class DriveError(RuntimeError):
    """Drive refused or failed a call. Only the status and Drive's reason are
    kept, never a file's text."""


class _Transport:
    """google-auth's transport interface on httpx, for the token request."""

    class _Response:
        def __init__(self, r: httpx.Response) -> None:
            self.status = r.status_code
            self.headers = dict(r.headers)
            self.data = r.content

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        **_: Any,
    ) -> _Transport._Response:
        from google.auth import exceptions

        try:
            r = httpx.request(
                method,
                url,
                content=body,
                headers=dict(headers or {}),
                timeout=timeout or TIMEOUT,
            )
        except httpx.HTTPError as error:
            raise exceptions.TransportError(type(error).__name__) from error  # type: ignore[no-untyped-call]
        return _Transport._Response(r)


class GoogleDrive(KnowledgeSource):
    name = "google_drive"

    def __init__(
        self,
        items: list[str],
        *,
        credentials: str | Mapping[str, Any] | None = None,
        depth: int = 3,
        limit: int = 500,
        http: httpx.AsyncClient | None = None,
        token: str | None = None,
    ) -> None:
        ids = [file_id(i) for i in items]
        bad = [i for i, f in zip(items, ids, strict=True) if f is None]
        if bad:
            raise ValueError(f"not a Google Drive link or id: {bad[0]!r}")
        if not ids:
            raise ValueError("list at least one Google Drive folder or file")
        self.items_listed = [i for i in ids if i]
        self._credentials = credentials or os.environ.get(
            "GOOGLE_APPLICATION_CREDENTIALS"
        )
        if not self._credentials and not token:
            raise ValueError(
                "Google Drive needs a service account key: pass credentials= (its "
                "JSON file path or contents), or set GOOGLE_APPLICATION_CREDENTIALS."
            )
        self._token = token  # for tests: a fixed bearer token
        self._signer: Any = None
        self._depth = depth
        self._limit = limit
        self._http = http
        self._kinds: dict[str, str] = {}
        # What a folder listing said of each file in it, until it is read.
        self._pending: dict[str, dict[str, Any]] = {}

    @property
    def key(self) -> str:
        chosen = ",".join(sorted(self.items_listed))
        return f"google_drive:{hashlib.sha256(chosen.encode()).hexdigest()[:12]}"

    async def _bearer(self) -> str:
        if self._token:
            return self._token
        if self._signer is None:
            require("google-drive", "Google Drive", "google.auth")
            from google.oauth2 import service_account

            creds = self._credentials
            if isinstance(creds, Mapping):
                info = dict(creds)
            elif isinstance(creds, str) and creds.lstrip().startswith("{"):
                info = json.loads(creds)
            else:
                with open(str(creds), encoding="utf-8") as f:
                    info = json.load(f)
            self._signer = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
                info, scopes=[SCOPE]
            )
        if not self._signer.valid:
            await asyncio.to_thread(self._signer.refresh, _Transport())
        return str(self._signer.token)

    async def _get(
        self, client: httpx.AsyncClient, path: str, params: Mapping[str, str]
    ) -> httpx.Response:
        r = await client.get(
            f"{API}{path}",
            params={**params, "supportsAllDrives": "true"},
            headers={"Authorization": f"Bearer {await self._bearer()}"},
            timeout=TIMEOUT,
        )
        if r.status_code >= 400:
            reason = ""
            with contextlib.suppress(ValueError, KeyError, IndexError, TypeError):
                reason = str(r.json()["error"]["errors"][0]["reason"])
            raise DriveError(f"Drive answered {r.status_code} {reason}".strip())
        return r

    async def items(self) -> list[SourceItem]:
        """The listed files, and the readable files in the listed folders. A
        listed file or folder the account can no longer see is still listed,
        so it fails to read and keeps its old text; any other failure stops the
        listing, so nothing is removed."""
        self._kinds = {}
        self._pending = {}
        found: list[SourceItem] = []
        async with _client(self._http) as client:
            queue: list[tuple[str, str, int]] = [(i, "", 0) for i in self.items_listed]
            seen: set[str] = set()
            while queue and len(found) < self._limit:
                fid, parent, level = queue.pop(0)
                if fid in seen:
                    continue
                seen.add(fid)
                if not parent:
                    try:
                        meta = (
                            await self._get(client, f"/files/{fid}", {"fields": FIELDS})
                        ).json()
                    except DriveError as error:
                        if " 404" in str(error) or " 403" in str(error):
                            found.append(SourceItem(id=fid, title=fid))
                            continue
                        raise
                else:
                    meta = {"id": fid, **self._pending.pop(fid)}
                if meta.get("trashed"):
                    continue
                kind = str(meta.get("mimeType", ""))
                if kind == FOLDER:
                    if level < self._depth:
                        # Files under a listed folder belong to it, however deep,
                        # so they are kept while it can't be read.
                        queue += await self._children(client, fid, parent or fid, level)
                    continue
                if kind != DOC and kind not in TEXT:
                    continue
                self._kinds[fid] = kind
                found.append(
                    SourceItem(
                        id=fid,
                        title=str(meta.get("name") or fid),
                        url=str(meta.get("webViewLink") or ""),
                        changed=str(meta.get("modifiedTime") or ""),
                        parent=parent,
                    )
                )
        return found

    async def _children(
        self, client: httpx.AsyncClient, folder: str, root: str, level: int
    ) -> list[tuple[str, str, int]]:
        out: list[tuple[str, str, int]] = []
        page = ""
        while True:
            params = {
                "q": f"'{folder}' in parents and trashed = false",
                "fields": f"nextPageToken,files({FIELDS})",
                "pageSize": "100",
                "includeItemsFromAllDrives": "true",
            }
            if page:
                params["pageToken"] = page
            data = (await self._get(client, "/files", params)).json()
            for f in data.get("files") or []:
                self._pending[str(f["id"])] = {k: v for k, v in f.items() if k != "id"}
                out.append((str(f["id"]), root, level + 1))
            page = str(data.get("nextPageToken") or "")
            if not page:
                return out

    async def read(self, item: SourceItem) -> str:
        kind = self._kinds.get(item.id)
        if kind is None:
            raise DriveError("Drive answered 404 notFound")
        async with _client(self._http) as client:
            if kind == DOC:
                r = await self._get(
                    client, f"/files/{item.id}/export", {"mimeType": "text/plain"}
                )
            else:
                r = await self._get(client, f"/files/{item.id}", {"alt": "media"})
        return f"{item.title}\n\n{r.text.lstrip(chr(0xFEFF)).strip()}".strip()


class DriveSignIn(DriveError):
    """The access token has run out, or does not allow Drive."""


class NotText(DriveError):
    """The file is not one that reads as text."""


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    kind: str
    folder: bool
    size: int | None
    changed: str
    parent: str | None


@dataclass(frozen=True)
class DrivePage:
    items: list[DriveFile]
    next_cursor: str | None


class DriveFiles:
    """The files one signed-in person can see, on their own access token with
    the read-only Drive scope. The token is yours to keep fresh."""

    def __init__(self, token: str, *, http: httpx.AsyncClient | None = None) -> None:
        self._token = token
        self._http = http

    async def _get(self, path: str, params: Mapping[str, str]) -> httpx.Response:
        async with _client(self._http) as client:
            r = await client.get(
                f"{API}{path}",
                params=dict(params),
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=TIMEOUT,
            )
        if r.status_code in (401, 403):
            raise DriveSignIn(f"Drive answered {r.status_code}")
        if r.status_code >= 300:
            raise DriveError(f"Drive answered {r.status_code}")
        return r

    async def browse(
        self, name: str = "", *, cursor: str | None = None, limit: int = 50
    ) -> DrivePage:
        """One page of files, newest change first; with `name`, those whose name
        contains it."""
        said = name.strip().replace("\\", "\\\\").replace("'", "\\'")
        params = {
            "q": "trashed = false" + (f" and name contains '{said}'" if said else ""),
            "pageSize": str(limit),
            "orderBy": "modifiedTime desc",
            "fields": "nextPageToken, files(id, name, mimeType, size, modifiedTime, parents)",
        }
        if cursor:
            params["pageToken"] = cursor
        body = (await self._get("/files", params)).json()
        return DrivePage(
            items=[
                DriveFile(
                    id=str(f["id"]),
                    name=str(f.get("name") or "Untitled"),
                    kind=str(f.get("mimeType") or ""),
                    folder=f.get("mimeType") == FOLDER,
                    size=int(f["size"]) if f.get("size") else None,
                    changed=str(f.get("modifiedTime") or ""),
                    parent=(f.get("parents") or [None])[0],
                )
                for f in body.get("files") or []
            ],
            next_cursor=body.get("nextPageToken"),
        )

    async def content(self, file_id: str) -> tuple[str, str]:
        """A file's name and its text: a Google Doc, Sheet or Slides, or a text
        file. Raises NotText for anything else."""
        path = f"/files/{quote(file_id, safe='')}"
        meta = (await self._get(path, {"fields": "id, name, mimeType"})).json()
        name = str(meta.get("name") or "Untitled")
        kind = str(meta.get("mimeType") or "")
        if kind in EXPORTS:
            r = await self._get(f"{path}/export", {"mimeType": EXPORTS[kind]})
        elif kind.startswith(AS_IS):
            r = await self._get(path, {"alt": "media"})
        else:
            raise NotText(f"{name} is not a Google Doc, Sheet, Slides or text file")
        return name, r.text


class _client:
    """The lent client, left open; or a new one, closed after."""

    def __init__(self, lent: httpx.AsyncClient | None) -> None:
        self._lent = lent
        self._own: httpx.AsyncClient | None = None

    async def __aenter__(self) -> httpx.AsyncClient:
        if self._lent is not None:
            return self._lent
        self._own = httpx.AsyncClient()
        return self._own

    async def __aexit__(self, *exc: object) -> None:
        if self._own is not None:
            await self._own.aclose()


__all__ = [
    "SCOPE",
    "DriveError",
    "DriveFile",
    "DriveFiles",
    "DrivePage",
    "DriveSignIn",
    "GoogleDrive",
    "NotText",
    "file_id",
]

"""Gmail as a mailbox (Integration.mail).

Read in the shape of open-crm's Gmail capture (MIT, github.com/every-app/
open-crm): the first read takes the last 30 days, then Google's history since
the saved history id, 'messageAdded' only. The position moves past a history
record only once all its messages are in the batch, so a read cut short
resumes there; when Google says the id is too old, the read restarts from
now. Drafts are never read.

Google's REST API is reached with httpx and the access token the host keeps
fresh: google-api-python-client is synchronous and would block the event
loop.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from shipvoice_sdk.integrations.mail import (
    Batch,
    Mail,
    MailProvider,
    MailRefused,
    Sent,
    addresses,
    bodies,
    is_bulk,
    message_ids,
    names,
)

API = "https://gmail.googleapis.com/gmail/v1/users/me"
FIRST_READ_DAYS = 30
# Where Gmail files mail that is not a conversation: its category tabs other
# than Primary, and spam.
NOT_PRIMARY = frozenset(
    {
        "CATEGORY_PROMOTIONS",
        "CATEGORY_SOCIAL",
        "CATEGORY_UPDATES",
        "CATEGORY_FORUMS",
        "SPAM",
    }
)


def _decoded(data: str | None) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def _delivered_to(payload: dict[str, Any]) -> list[str]:
    """Every address the message reached this mailbox through, from each
    Delivered-To and forwarding header (there may be several)."""
    found: list[str] = []
    for h in payload.get("headers") or []:
        name = str(h.get("name", "")).lower()
        if name in ("delivered-to", "x-forwarded-for", "x-forwarded-to"):
            found.extend(addresses(str(h.get("value", "")).replace(" ", ",")))
    return list(dict.fromkeys(found))


def _why(answer: httpx.Response) -> str:
    """Google's own words for a refusal, such as the Gmail API being off in
    the agency's Google project; empty when it gave none."""
    try:
        said = answer.json().get("error") or {}
    except ValueError:
        return ""
    message = said.get("message") if isinstance(said, dict) else None
    return str(message or "")[:300]


# The most inline images kept for one email.
MOST_INLINE = 20


def _inline(payload: dict[str, Any]) -> list[dict[str, str]]:
    """The images an HTML body shows by Content-ID, with the attachment id
    Gmail fetches each by."""
    found: list[dict[str, str]] = []

    def walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType") or "").lower()
        headers = {
            str(h.get("name", "")).lower(): str(h.get("value", ""))
            for h in part.get("headers") or []
        }
        cid = headers.get("content-id", "").strip().strip("<>").strip()
        attachment = (part.get("body") or {}).get("attachmentId")
        if (
            mime.startswith("image/")
            and cid
            and attachment
            and len(found) < MOST_INLINE
        ):
            found.append({"cid": cid, "type": mime, "attachment_id": str(attachment)})
        for inner in part.get("parts") or []:
            walk(inner)

    walk(payload)
    return found


def _parts(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType") or "")
        if part.get("filename"):
            return
        data = (part.get("body") or {}).get("data")
        if mime == "text/plain" and data:
            plain.append(_decoded(data))
        elif mime == "text/html" and data:
            html.append(_decoded(data))
        for inner in part.get("parts") or []:
            walk(inner)

    walk(payload)
    return plain, html


def to_mail(raw: dict[str, Any]) -> Mail | None:
    """A message as 'format=full' answers it, as a Mail."""
    payload = raw.get("payload") or {}
    headers = {
        str(h.get("name", "")).lower(): str(h.get("value", ""))
        for h in payload.get("headers") or []
    }
    message_id = headers.get("message-id", "").strip()
    if not message_id:
        return None
    try:
        at = parsedate_to_datetime(headers["date"]) if "date" in headers else None
    except (TypeError, ValueError):
        at = None
    if at is None:
        at = datetime.fromtimestamp(int(raw.get("internalDate") or 0) / 1000, UTC)
    if at.tzinfo is not None:
        at = at.astimezone(UTC).replace(tzinfo=None)
    body, html = bodies(*_parts(payload))
    return Mail(
        provider_id=str(raw.get("id") or ""),
        conversation_id=str(raw.get("threadId") or ""),
        message_id=message_id,
        sender=next(iter(addresses(headers.get("from"))), ""),
        to=addresses(headers.get("to")),
        cc=addresses(headers.get("cc")),
        subject=headers.get("subject", ""),
        at=at,
        body=body,
        html=html,
        refers_to=message_ids(headers.get("references"), headers.get("in-reply-to")),
        names=names(headers.get("from"), headers.get("to"), headers.get("cc")),
        noise=bool(NOT_PRIMARY & set(raw.get("labelIds") or [])) or is_bulk(headers),
        inline=_inline(payload) if html else [],
        delivered_to=_delivered_to(payload),
        sent="SENT" in (raw.get("labelIds") or []),
    )


class GmailProvider:
    """One Gmail mailbox, through its owner's access token."""

    def __init__(self, http: httpx.AsyncClient, token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        answer = await self._http.get(
            f"{API}{path}", params=params, headers=self._headers
        )
        if answer.status_code != 200:
            raise MailRefused(answer.status_code, _why(answer))
        return answer.json()

    async def _latest(self) -> str:
        return str((await self._get("/profile"))["historyId"])

    # Reading.

    async def read(self, position: Mapping[str, Any], most: int) -> Batch:
        if not position.get("history_id"):
            return await self._first_read(position, most)
        return await self._history(str(position["history_id"]), most)

    async def _first_read(self, position: Mapping[str, Any], most: int) -> Batch:
        """The last 30 days, newest first, 'most' a read; then history from
        the id Google gave when the read began."""
        start = position.get("backfill_history_id") or await self._latest()
        params: dict[str, Any] = {
            "q": f"newer_than:{FIRST_READ_DAYS}d",
            "maxResults": most,
        }
        if position.get("backfill_token"):
            params["pageToken"] = position["backfill_token"]
        listed = await self._get("/messages", params)
        ids = [m["id"] for m in listed.get("messages") or []][:most]
        # Oldest first, so a reply is filed after what it answers.
        ids.reverse()
        nxt = listed.get("nextPageToken")
        if nxt:
            return Batch(
                ids,
                {"backfill_token": nxt, "backfill_history_id": str(start)},
                more=True,
            )
        return Batch(
            ids,
            {
                "history_id": str(start),
                "backfill_token": None,
                "backfill_history_id": None,
            },
        )

    async def _history(self, start: str, most: int) -> Batch:
        # Every page of one read asks from the same start; 'cursor' is the
        # last record whose messages are all in the batch.
        cursor = start
        page: str | None = None
        ids: list[str] = []
        while True:
            params: dict[str, Any] = {
                "startHistoryId": start,
                "historyTypes": "messageAdded",
            }
            if page:
                params["pageToken"] = page
            try:
                answer = await self._get("/history", params)
            except MailRefused as refused:
                if refused.status != 404:
                    raise
                return Batch([], {"history_id": await self._latest()}, restarted=True)
            for record in answer.get("history") or []:
                added = [
                    a["message"]["id"]
                    for a in record.get("messagesAdded") or []
                    if "DRAFT" not in (a.get("message", {}).get("labelIds") or [])
                ]
                if ids and len(ids) + len(added) > most:
                    # The rest waits for the next read, from this record.
                    return Batch(ids, {"history_id": cursor}, more=True)
                ids.extend(added)
                cursor = str(record["id"])
            page = answer.get("nextPageToken")
            if not page:
                return Batch(
                    ids, {"history_id": str(answer.get("historyId") or cursor)}
                )

    async def fetch(self, provider_id: str) -> Mail | None:
        try:
            raw = await self._get(f"/messages/{provider_id}", {"format": "full"})
        except MailRefused as refused:
            if refused.status == 404:
                # Deleted between the list and the read.
                return None
            raise
        return to_mail(raw)

    async def aliases(self) -> list[str]:
        """The other addresses this mailbox sends as; none when Google will
        not say."""
        try:
            listed = await self._get("/settings/sendAs")
        except MailRefused:
            return []
        return [
            str(a.get("sendAsEmail") or "").lower()
            for a in listed.get("sendAs") or []
            if a.get("sendAsEmail")
        ]

    async def attachment(self, provider_id: str, attachment_id: str) -> bytes:
        found = await self._get(f"/messages/{provider_id}/attachments/{attachment_id}")
        data = str(found.get("data") or "")
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))

    # Sending.

    async def send(self, mime: EmailMessage, conversation_id: str | None) -> Sent:
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode().rstrip("=")
        body: dict[str, Any] = {"raw": raw}
        if conversation_id:
            body["threadId"] = conversation_id
        answer = await self._http.post(
            f"{API}/messages/send", json=body, headers=self._headers
        )
        if answer.status_code != 200:
            raise MailRefused(answer.status_code, _why(answer))
        found = answer.json()
        return Sent(str(found["id"]), str(found.get("threadId") or ""))


def mail(http: httpx.AsyncClient, token: str) -> MailProvider:
    """The factory: one signed-in person's mailbox."""
    return GmailProvider(http, token)

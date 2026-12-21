"""Gmail through ShipVoice's mail capability, against Gmail's REST API stood
in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any

import httpx
from shipvoice.integrations.gmail import mail as mailbox
from shipvoice.integrations.gmail import plugin
from shipvoice.integrations.gmail import test as check_token
from shipvoice.sdk.integrations import MailProvider, MailRefused
from shipvoice.sdk.integrations.testing import load_integration

TOKEN = "ya29.test"
ADDRESS = "dana@agency.test"


@dataclass
class Box:
    """One Gmail mailbox, as the API shows it."""

    address: str
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    history_id: int = 1000
    stale: bool = False
    # What was sent through it, as Gmail's send call received it.
    sent: list[dict[str, Any]] = field(default_factory=list)
    # Attachments by id, as Gmail's attachments call answers them.
    attachments: dict[str, bytes] = field(default_factory=dict)
    # Google refuses every call with this status and message, as it does
    # while the Gmail API is off in the agency's Google project.
    refusal: tuple[int, str] | None = None
    calls: int = 0
    # The other addresses it sends as, as Gmail's send-as settings list them.
    send_as: list[str] = field(default_factory=list)

    def add(self, raw: dict[str, Any]) -> None:
        """A new message arrives: in the list, and as a history record."""
        self.messages[raw["id"]] = raw
        self.history_id += 1
        self.history.append(
            {
                "id": str(self.history_id),
                "messagesAdded": [{"message": {"id": raw["id"], "labelIds": []}}],
            }
        )


_count = 0


def mail(
    sender: str,
    to: str,
    body: str,
    *,
    message_id: str | None = None,
    cc: str = "",
    references: str = "",
    html: bool = False,
    minutes_ago: int = 60,
    name: str = "Someone",
    labels: list[str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """A Gmail message as 'format=full' answers it."""
    global _count
    _count += 1
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago) + timedelta(seconds=_count)
    extra = [
        {"name": "From", "value": f"{name} <{sender}>"},
        {"name": "To", "value": to},
        {"name": "Subject", "value": f"Note {_count}"},
        {"name": "Date", "value": format_datetime(at)},
        {"name": "Message-ID", "value": message_id or f"<m{_count}@mail.test>"},
    ]
    if cc:
        extra.append({"name": "Cc", "value": cc})
    if references:
        extra.append({"name": "References", "value": references})
    extra.extend({"name": k, "value": v} for k, v in (headers or {}).items())
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    return {
        "id": f"g{_count}",
        "threadId": f"t{_count}",
        "internalDate": str(int(at.timestamp() * 1000)),
        "labelIds": labels or ["INBOX", "CATEGORY_PERSONAL"],
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": extra,
            "parts": [
                {
                    "mimeType": "text/html" if html else "text/plain",
                    "body": {"data": data},
                }
            ],
        },
    }


class Gmail:
    """One mailbox's Gmail API."""

    def __init__(self, box: Box) -> None:
        self.box = box

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"error": {"code": 401, "message": "Bad"}})
        box = self.box
        if box.refusal:
            status, message = box.refusal
            return httpx.Response(
                status, json={"error": {"code": status, "message": message}}
            )
        tail = request.url.path.removeprefix("/gmail/v1/users/me")
        params = dict(request.url.params)
        if tail == "/messages/send" and request.method == "POST":
            asked = json.loads(request.content)
            raw = base64.urlsafe_b64decode(
                asked["raw"] + "=" * (-len(asked["raw"]) % 4)
            )
            box.sent.append(
                {
                    "thread_id": asked.get("threadId"),
                    "message": message_from_bytes(raw, policy=policy.default),
                }
            )
            return httpx.Response(
                200, json={"id": "s1", "threadId": asked.get("threadId") or "st1"}
            )
        if tail == "/settings/sendAs":
            listed = [box.address, *box.send_as]
            return httpx.Response(
                200, json={"sendAs": [{"sendAsEmail": a} for a in listed]}
            )
        if tail == "/profile":
            return httpx.Response(
                200,
                json={"emailAddress": box.address, "historyId": str(box.history_id)},
            )
        if tail == "/messages":
            newest = sorted(box.messages, key=lambda i: box.messages[i]["internalDate"])
            ids = [{"id": i} for i in reversed(newest)]
            return httpx.Response(
                200, json={"messages": ids[: int(params["maxResults"])]}
            )
        if "/attachments/" in tail:
            data = box.attachments.get(tail.rsplit("/", 1)[-1])
            if data is None:
                return httpx.Response(404)
            return httpx.Response(
                200, json={"data": base64.urlsafe_b64encode(data).decode()}
            )
        if tail.startswith("/messages/"):
            found = box.messages.get(tail.rsplit("/", 1)[-1])
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if tail == "/history":
            if box.stale:
                return httpx.Response(404, json={"error": {"code": 404}})
            after = [
                r for r in box.history if int(r["id"]) > int(params["startHistoryId"])
            ]
            return httpx.Response(
                200, json={"history": after, "historyId": str(box.history_id)}
            )
        return httpx.Response(404)


def _run(box: Box, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(Gmail(box))
        ) as client:
            return await body(mailbox(client, TOKEN), client)

    return asyncio.run(go())


def test_the_plugin_loads_and_builds_a_mailbox():
    assert load_integration("gmail") is plugin
    assert plugin.mail is mailbox
    assert isinstance(mailbox(httpx.AsyncClient(), TOKEN), MailProvider)


def test_the_first_read_takes_recent_mail_and_later_reads_follow_history():
    box = Box(ADDRESS)
    box.add(mail("lead@client.test", ADDRESS, "Hello there", name="Lee Park"))

    async def body(m: MailProvider, c: httpx.AsyncClient) -> Any:
        first = await m.read({}, 50)
        box.add(mail("lead@client.test", ADDRESS, "One more"))
        later = await m.read(first.position, 50)
        return first, later, await m.fetch(later.ids[0])

    first, later, fetched = _run(box, body)
    assert len(first.ids) == 1 and len(later.ids) == 1
    assert fetched is not None and fetched.body == "One more"
    assert fetched.sender == "lead@client.test" and fetched.names["lead@client.test"]


def test_a_stale_position_restarts_from_now():
    box = Box(ADDRESS)
    box.stale = True

    async def body(m: MailProvider, c: httpx.AsyncClient) -> Any:
        return await m.read({"history_id": "1"}, 50)

    found = _run(box, body)
    assert found.restarted and found.ids == []


def test_promotions_are_noise_and_send_as_addresses_are_aliases():
    box = Box(ADDRESS, send_as=["sales@agency.test"])
    box.add(mail("news@shop.test", ADDRESS, "Sale", labels=["CATEGORY_PROMOTIONS"]))

    async def body(m: MailProvider, c: httpx.AsyncClient) -> Any:
        (one,) = (await m.read({}, 50)).ids
        return await m.fetch(one), await m.aliases()

    fetched, aliases = _run(box, body)
    assert fetched is not None and fetched.noise
    assert "sales@agency.test" in aliases


def test_a_message_is_sent_in_its_conversation():
    box = Box(ADDRESS)
    mime = EmailMessage()
    mime["From"], mime["To"], mime["Subject"] = ADDRESS, "lead@client.test", "Re: hi"
    mime.set_content("Thanks")

    async def body(m: MailProvider, c: httpx.AsyncClient) -> Any:
        return await m.send(mime, "t9")

    sent = _run(box, body)
    assert sent.conversation_id == "t9"
    assert (
        box.sent[0]["thread_id"] == "t9"
        and box.sent[0]["message"]["Subject"] == "Re: hi"
    )


def test_a_refusal_says_googles_reason():
    box = Box(ADDRESS, refusal=(403, "Gmail API has not been used in project 1"))

    async def body(m: MailProvider, c: httpx.AsyncClient) -> Any:
        try:
            await m.read({}, 50)
        except MailRefused as refused:
            return refused.status, refused.reason
        return None

    status, reason = _run(box, body)
    assert status == 403 and "Gmail API" in reason


def test_the_token_test_names_the_mailbox():
    box = Box(ADDRESS)
    ok = _run(box, lambda m, c: check_token(c, {"access_token": TOKEN}))
    bad = _run(box, lambda m, c: check_token(c, {"access_token": "old"}))
    assert ok.ok and ADDRESS in ok.message
    assert not bad.ok and "Sign in with Google again" in bad.message

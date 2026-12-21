"""An integration offers mailboxes: a factory on Integration.mail that builds a
MailProvider; and the RFC 5322 helpers any mail provider reads with."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from shipvoice_sdk.integrations import (
    Batch,
    Integration,
    Mail,
    MailProvider,
    MailRefused,
    Outcome,
    Sent,
)
from shipvoice_sdk.integrations.mail import (
    MOST_BODY,
    addresses,
    bodies,
    is_bulk,
    message_ids,
    names,
)


class Fake:
    def __init__(self, http: Any, token: str) -> None:
        self.token = token

    async def read(self, position: Mapping[str, Any], most: int) -> Batch:
        return Batch(ids=["m1"], position={"at": 1})

    async def fetch(self, provider_id: str) -> Mail | None:
        return Mail(
            provider_id,
            "c1",
            "<a@x>",
            "a@x.example",
            [],
            [],
            "Hi",
            datetime.now(UTC),
            "",
        )

    async def aliases(self) -> list[str]:
        return []

    async def attachment(self, provider_id: str, attachment_id: str) -> bytes:
        return b""

    async def send(self, mime: EmailMessage, conversation_id: str | None) -> Sent:
        return Sent("m2", conversation_id or "c2")


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_a_factory_on_mail_builds_a_mail_provider():
    plugin = Integration(id="box", name="Box", test=_ok, mail=Fake)
    assert isinstance(plugin.mail(None, "t"), MailProvider)
    assert Integration(id="box", name="Box", test=_ok).mail is None


def test_a_refusal_keeps_its_status_and_reason():
    refused = MailRefused(403, "insufficientPermissions")
    assert refused.status == 403 and "insufficientPermissions" in str(refused)


def test_addresses_and_names_are_read_from_headers():
    header = '"Priya Shah" <Priya@Example.com>, ops@example.com'
    assert addresses(header, None) == ["priya@example.com", "ops@example.com"]
    assert names(header) == {"priya@example.com": "Priya Shah"}
    assert message_ids("<a@x> <b@x>", "<a@x>") == ["<a@x>", "<b@x>"]


def test_list_mail_is_bulk_and_a_person_is_not():
    assert is_bulk({"list-unsubscribe": "<mailto:u@x>"})
    assert is_bulk({"auto-submitted": "auto-replied"})
    assert not is_bulk({"auto-submitted": "no"})


def test_html_alone_gives_its_text_and_long_text_is_cut():
    text, html = bodies([], ["<p>Hello<br>there</p><script>x()</script>"])
    assert text == "Hello\nthere" and html is not None
    long, _ = bodies(["x" * (MOST_BODY + 5)], [])
    assert len(long) == MOST_BODY

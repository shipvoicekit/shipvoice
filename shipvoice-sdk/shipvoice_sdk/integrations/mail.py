"""A mailbox an integration may read and send from (clean-Core step 11): what
arrived since a saved position, one message as a Mail, its aliases and
attachments, and sending a message given whole.

A provider is built for one signed-in mailbox from the HTTP client the host
lends and the access token the host keeps fresh. It never files, threads,
limits or decides who may send: the host does that once for every provider.
The helpers here read the parts of RFC 5322 any provider needs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    import httpx

# The most of a body kept, in characters.
MOST_BODY = 20_000
# A formatted email is kept to show as it was written; a bigger one (a heavy
# newsletter) shows as its text.
MOST_HTML = 200_000


@dataclass
class Mail:
    """One email, as much of it as filing needs."""

    # The provider's own id for the message and its conversation.
    provider_id: str
    conversation_id: str
    # The RFC Message-ID, the same in every mailbox that holds it.
    message_id: str
    sender: str
    to: list[str]
    cc: list[str]
    subject: str
    at: datetime
    body: str
    refers_to: list[str] = field(default_factory=list)
    html: str | None = None
    # The names the email gives its people, by address ("Priya Shah").
    names: dict[str, str] = field(default_factory=dict)
    # Not a conversation: a newsletter, a mailing list, a notification, or
    # what the provider files away from the main inbox (Gmail's Promotions,
    # Social, Updates and Forums). It never makes a contact.
    noise: bool = False
    # Images the HTML shows by 'cid:' (a signature's logo, a pasted picture),
    # each as {"cid", "type", "attachment_id"}: fetched from the mailbox when
    # the email is read, never kept here.
    inline: list[dict[str, str]] = field(default_factory=list)
    # The mailbox's own addresses this message was delivered or forwarded
    # to (Delivered-To, X-Forwarded-For): the owner's other addresses.
    delivered_to: list[str] = field(default_factory=list)
    # The mailbox sent it, from whichever of its addresses.
    sent: bool = False


# Headers that only bulk and machine mail carries.
_BULK_PRECEDENCE = ("bulk", "list", "junk")


def is_bulk(headers: dict[str, str]) -> bool:
    """Mail sent to a list or by a machine, by its own headers (RFC 2369,
    RFC 3834): a List-Id or List-Unsubscribe, bulk Precedence, or
    Auto-Submitted."""
    if headers.get("list-id") or headers.get("list-unsubscribe"):
        return True
    if headers.get("precedence", "").strip().lower() in _BULK_PRECEDENCE:
        return True
    submitted = headers.get("auto-submitted", "").strip().lower()
    return bool(submitted) and submitted != "no"


def addresses(*values: str | None) -> list[str]:
    return [
        a.strip().lower()
        for _name, a in getaddresses([v for v in values if v])
        if a and "@" in a
    ]


def names(*values: str | None) -> dict[str, str]:
    """The display name given for each address, where there is one."""
    return {
        a.strip().lower(): name.strip().strip('"')
        for name, a in getaddresses([v for v in values if v])
        if a and "@" in a and name.strip()
    }


def message_ids(*values: str | None) -> list[str]:
    """Every <id> named in References and In-Reply-To, once each, in order."""
    return list(
        dict.fromkeys(re.findall(r"<[^>]+>", " ".join(v or "" for v in values)))
    )


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("style", "script"):
            self._skip += 1
        if tag in ("br", "p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    text = "".join(parser.parts)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def bodies(plain: list[str], html: list[str]) -> tuple[str, str | None]:
    """The text to keep, and the HTML to show the email as it was written. It
    is only ever drawn in a sandboxed frame that runs no script and loads
    nothing until asked."""
    markup = "\n".join(html)
    text = "\n".join(plain) if plain else html_to_text(markup)
    return text[:MOST_BODY], (markup if markup and len(markup) <= MOST_HTML else None)


class MailRefused(Exception):
    """The provider answered with an error a read or send cannot go past."""

    def __init__(self, status: int, reason: str = "") -> None:
        said = f": {reason}" if reason else ""
        super().__init__(f"The mail provider answered {status}{said}")
        self.status = status
        self.reason = reason


@dataclass
class Batch:
    """What one read found: message ids to file, oldest first, and the
    position to save once they are filed. Filing is idempotent, so a read
    cut short before the save simply reads them again."""

    ids: list[str] = field(default_factory=list)
    position: dict[str, Any] = field(default_factory=dict)
    # The saved position was too old to read from, so the read began again
    # from now and mail in the gap was not read.
    restarted: bool = False
    # More mail was waiting than one read takes.
    more: bool = False


@dataclass
class Sent:
    provider_id: str
    conversation_id: str


@runtime_checkable
class MailProvider(Protocol):
    """One connected mailbox, as a provider reaches it."""

    async def read(self, position: Mapping[str, Any], most: int) -> Batch:
        """New mail since 'position' (empty on the first read, which goes back
        30 days), at most 'most' messages; a position too old to read from
        restarts from now."""
        ...

    async def fetch(self, provider_id: str) -> Mail | None:
        """One message; None when it is gone or has no Message-ID."""
        ...

    async def aliases(self) -> list[str]:
        """The mailbox's other addresses, such as send-as ones."""
        ...

    async def attachment(self, provider_id: str, attachment_id: str) -> bytes:
        """One attachment of a message, such as an image its HTML shows."""
        ...

    async def send(self, mime: EmailMessage, conversation_id: str | None) -> Sent:
        """Send it from this mailbox, in that conversation when given."""
        ...


# What Integration.mail holds: a factory for one mailbox, from the lent HTTP
# client and the mailbox's access token: factory(http, token).
MailFactory = Callable[["httpx.AsyncClient", str], MailProvider]

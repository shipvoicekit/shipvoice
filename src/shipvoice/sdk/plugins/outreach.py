"""Cold-email outreach an integration may offer (clean-Core step 6): sending
mailboxes, campaigns with their steps and send window, and leads added to a
campaign, and the emails the workspace sent and received, read for filing on
contacts and answered. The host keeps everything else: which person sends as a mailbox,
contacts, opt-outs, the values each lead's email names, and what a click
means. The plugin maps its vendor's API to these shapes and back.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from shipvoice.sdk.plugins.crm import Session

if TYPE_CHECKING:
    import httpx


class OutreachRefused(Exception):
    """The service answered, and said no: its status and its own words."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class OutreachUnreachable(Exception):
    """The service did not answer in time, or the network failed: what was
    asked may have been done."""


@dataclass(frozen=True)
class Mailbox:
    """One sending mailbox. state is healthy, warming, paused or problem;
    problem says what is wrong when the service says."""

    address: str
    state: str = "healthy"
    problem: str | None = None
    warmup_score: int | None = None
    daily_limit: int | None = None


@dataclass(frozen=True)
class MailboxDay:
    """What one mailbox sent on one day, and the replies a person wrote."""

    address: str
    day: date
    sent: int = 0
    replies: int = 0


@dataclass(frozen=True)
class Variant:
    """One version of a step's email. The body is HTML; {{name}} is a value
    filled per lead."""

    subject: str
    body: str


@dataclass(frozen=True)
class Step:
    """One email of a sequence, sent wait_days and wait_minutes after the one
    before."""

    wait_days: int
    variants: tuple[Variant, ...]
    wait_minutes: int = 0


@dataclass(frozen=True)
class Window:
    """When a campaign sends: days with Monday 0 to Sunday 6, hours as
    'HH:MM' in time_zone (an IANA name; None for the host's own)."""

    days: tuple[int, ...] = (0, 1, 2, 3, 4)
    start: str = "09:00"
    end: str = "17:00"
    time_zone: str | None = None


@dataclass(frozen=True)
class Campaign:
    """One campaign. status is draft, active, paused or completed. A list of
    campaigns may leave steps empty; one read by id has them."""

    id: str
    name: str
    status: str = "draft"
    leads: int = 0
    sent: int = 0
    replies: int = 0
    mailboxes: tuple[str, ...] = ()
    window: Window | None = None
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class NewCampaign:
    """A campaign to make as a draft. One reply ends that lead's sequence;
    an auto-reply does not. Clicks are counted when track_clicks."""

    name: str
    mailboxes: tuple[str, ...]
    window: Window
    steps: tuple[Step, ...]
    track_clicks: bool = True


@dataclass(frozen=True)
class EmailLead:
    """One person added to an email campaign, with the values its emails name.
    (A Lead is a number to call; this is its email twin.)"""

    email: str
    first_name: str = ""
    last_name: str = ""
    company: str = ""
    phone: str = ""
    website: str = ""
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Click:
    """A lead who clicked a link in a campaign's email: how often, the last when."""

    email: str
    count: int
    last_at: str


@dataclass(frozen=True)
class Email:
    """One email in the workspace's inbox, sent or received.

    message_id is the raw Message-ID header; to and cc are header-style
    address lists (names allowed, comma or semicolon separated). automatic
    marks an auto-reply such as an out-of-office. created_at is when the
    service saw it, which orders the reads; at is when it was sent."""

    id: str
    thread_id: str
    message_id: str
    sender: str
    to: str = ""
    cc: str = ""
    subject: str = ""
    at: datetime | None = None
    created_at: datetime | None = None
    text: str = ""
    html: str = ""
    sent: bool = False
    mailbox: str = ""
    automatic: bool = False


@dataclass(frozen=True)
class EmailPage:
    """One read of the inbox, oldest first; after is where the next page of
    the same read starts, None at the end."""

    emails: tuple[Email, ...] = ()
    after: str | None = None


@runtime_checkable
class Outreach(Protocol):
    """Mailboxes, campaigns and leads in one connected workspace."""

    def fills(self, name: str) -> bool:
        """Whether the service fills {{name}} itself, from the lead or the
        sender. Any other name in a step is a value the host gives per lead."""
        ...

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def mailboxes(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[Mailbox]: ...

    async def days(
        self,
        client: httpx.AsyncClient,
        s: Session,
        start: date,
        end: date,
        addresses: Sequence[str],
    ) -> list[MailboxDay]: ...

    async def campaigns(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[Campaign]: ...

    async def campaign(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> Campaign: ...

    async def create_campaign(
        self, client: httpx.AsyncClient, s: Session, new: NewCampaign
    ) -> Campaign: ...

    async def set_steps(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        steps: Sequence[Step],
    ) -> None: ...

    async def set_mailboxes(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        addresses: Sequence[str],
    ) -> None: ...

    async def set_window(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        window: Window,
    ) -> None: ...

    async def start(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> None: ...

    async def pause(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> None: ...

    async def add_leads(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        leads: Sequence[EmailLead],
        *,
        once_ever: bool = False,
        skip_if_in_campaign: bool = True,
    ) -> set[str]:
        """Add leads; the emails the service took, lowercased. once_ever
        leaves out anyone the workspace has ever had; skip_if_in_campaign
        leaves out anyone in a campaign now."""
        ...

    async def remove_lead(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str, email: str
    ) -> None:
        """Take one person out of a campaign, so it sends them nothing more.
        Nobody by that address there is not an error."""
        ...

    async def clicks(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> list[Click]: ...

    async def emails(
        self,
        client: httpx.AsyncClient,
        s: Session,
        since: datetime,
        after: str | None,
        most: int,
    ) -> EmailPage:
        """Emails the service saw at or after since, oldest first, at most
        most; after continues a read cut into pages."""
        ...

    async def email(
        self, client: httpx.AsyncClient, s: Session, email_id: str
    ) -> Email | None:
        """One email; None when it is gone."""
        ...

    async def reply(
        self,
        client: httpx.AsyncClient,
        s: Session,
        email_id: str,
        *,
        mailbox: str,
        subject: str,
        text: str,
        html: str = "",
        cc: Sequence[str] = (),
    ) -> Email:
        """Answer one email of the inbox, from the mailbox it reached, to
        whoever wrote it; the email as it was sent. OutreachRefused means
        nothing went out. OutreachUnreachable means it may have: the host does
        not send it again."""
        ...

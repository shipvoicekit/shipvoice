"""CRM capabilities an integration may offer, with the shapes ShipVoice Pro
has used since phase 65. Core asks for a capability, never for a vendor.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    import httpx


# A connection value: 'off' asks the host to log no calls in this CRM.
CALL_NOTES = "call_notes"
# A connection value: where each new contact's deal starts, as 'NewDeal.kept'
# writes it. Empty starts none.
NEW_DEAL = "new_deal"
# A connection value: 'off' reads the CRM and writes nothing to it.
WRITES = "writes"


class CrmRefused(Exception):
    """The CRM answered, and said no. Its words, made plain."""


@dataclass
class Session:
    """What one sweep or lookup needs to reach the CRM: a token, an address."""

    token: str
    base: str = ""
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CallLog:
    """One finished call, as a CRM keeps it."""

    at: datetime
    title: str
    body: str
    duration_ms: int
    from_number: str
    to_number: str
    inbound: bool
    status: str = "COMPLETED"


@dataclass(frozen=True)
class Pipeline:
    """A team pipeline: its sub-pipelines, each with its stages in order."""

    external_id: str
    name: str
    subs: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class NewDeal:
    """Where the host starts a deal for each contact new since 'since' (an ISO
    time in UTC): a stage of one sub-pipeline."""

    pipeline: str
    sub: str
    stage: str
    since: str

    def kept(self) -> str:
        """The connection value this is kept as."""
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def read(cls, values: Mapping[str, str]) -> NewDeal | None:
        """The one a connection's values hold, or None when it is off."""
        try:
            found = json.loads(values.get(NEW_DEAL) or "null")
            return cls(**{k: str(v) for k, v in found.items()}) if found else None
        except (AttributeError, TypeError, ValueError):
            return None


@dataclass(frozen=True)
class Deal:
    """One deal as the CRM holds it."""

    external_id: str
    name: str
    pipeline: str | None
    sub_pipeline: str | None
    stage: str
    amount: float | None = None
    contact: str | None = None
    contact_name: str | None = None
    closing_date: str | None = None
    modified_at: datetime | None = None
    # Who last changed the deal in the CRM, as it names them.
    modified_by: str | None = None
    created_at: datetime | None = None
    # The CRM's own fields on it, by 'DealField.key': text, a number, an ISO
    # date, or a tuple of words for 'choices'. A field with nothing in it is
    # left out.
    values: Mapping[str, str | float | tuple[str, ...]] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    # The sign its amounts are written with, such as '$'.
    currency: str | None = None


# What a deal field holds: 'long' is text of several lines, 'choice' one of a
# list, 'choices' several of it, 'person' someone on the client's team.
DealFieldKind = Literal[
    "text", "long", "money", "number", "date", "choice", "choices", "person"
]


@dataclass(frozen=True)
class DealField:
    """One of the CRM's own fields on a deal, named as the client sees it."""

    key: str
    name: str
    kind: DealFieldKind


@dataclass(frozen=True)
class DealTask:
    """A task on a deal in the CRM."""

    external_id: str
    deal: str
    title: str
    due: str | None = None
    done: bool = False


@dataclass(frozen=True)
class Person:
    """A CRM contact as the host's two-way sync compares it: the same five
    things for every CRM. The plugin maps its vendor's fields to and from it."""

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    tags: tuple[str, ...] = ()
    # When the CRM last changed it, for 'newer side wins'.
    at: datetime | None = None


@runtime_checkable
class Crm(Protocol):
    """Finds the caller's contact by number and keeps each call on it."""

    name: str

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def find_or_create(
        self, client: httpx.AsyncClient, s: Session, phone: str
    ) -> str: ...

    async def log_call(
        self, client: httpx.AsyncClient, s: Session, contact: str, log: CallLog
    ) -> str: ...

    async def caller(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> dict[str, str] | None: ...

    def contact_url(self, s: Session, contact: str) -> str | None: ...


@runtime_checkable
class CrmPipelines(Protocol):
    """A CRM whose deals sit in pipelines the console mirrors."""

    async def pipelines(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[Pipeline]: ...

    async def deals(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[Deal]: ...

    async def move_deal(
        self,
        client: httpx.AsyncClient,
        s: Session,
        deal: str,
        *,
        stage: str,
        sub_pipeline: str | None,
    ) -> None: ...

    async def create_deal(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        name: str,
        contact: str,
        pipeline: str,
        sub_pipeline: str,
        stage: str,
    ) -> str: ...


@runtime_checkable
class DealDetails(Protocol):
    """A CRM whose deals carry fields of the client's own, tags and tasks."""

    async def deal_fields(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[DealField]:
        """Every field a deal has past the ones 'Deal' names, in the CRM's order."""
        ...

    async def detailed_deals(
        self,
        client: httpx.AsyncClient,
        s: Session,
        since: datetime | None,
        fields: Sequence[DealField],
    ) -> list[Deal]:
        """'CrmPipelines.deals', with each deal's values of these fields, its
        tags and its currency."""
        ...

    async def deal_tasks(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[DealTask]:
        """Every task on a deal, or those changed since a moment."""
        ...

    async def deleted_tasks(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[str]: ...


@runtime_checkable
class ContactSync(Protocol):
    """Contacts kept in step both ways with ShipVoice's own."""

    async def contact(
        self, client: httpx.AsyncClient, s: Session, contact: str
    ) -> dict[str, Any] | None: ...

    async def find_by_email(
        self, client: httpx.AsyncClient, s: Session, email: str
    ) -> str | None: ...

    async def create_person(
        self, client: httpx.AsyncClient, s: Session, fields: Mapping[str, str]
    ) -> str: ...

    async def update_contact(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        fields: Mapping[str, str],
    ) -> None: ...

    async def contacts_changed(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[dict[str, Any]]: ...

    async def contacts_by_ids(
        self, client: httpx.AsyncClient, s: Session, ids: list[str]
    ) -> dict[str, dict[str, Any]]: ...

    async def tag(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        *,
        add: list[str],
        remove: list[str],
    ) -> None: ...

    def person(self, row: Mapping[str, Any]) -> Person:
        """One of this CRM's contact rows, as a Person."""
        ...

    def person_fields(self, changes: Mapping[str, Any]) -> dict[str, str]:
        """The vendor's fields that write these Person changes ('name',
        'email', 'phone'); a new contact is written the same way."""
        ...


@runtime_checkable
class KeptNote(Protocol):
    """One note on a contact that the host rewrites as things change."""

    async def keep_note(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        note: str | None,
        title: str,
        body: str,
    ) -> str:
        """Rewrite this note, or write a new one when there is none or the
        CRM no longer has it. The note's id, to pass the next time."""
        ...


@runtime_checkable
class Watch(Protocol):
    """A vendor's push channel: started, renewed before it lapses, stopped."""

    async def watch(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        channel_id: str,
        notify_url: str,
        token: str,
        until: datetime,
        renew: bool = False,
    ) -> None: ...

    async def unwatch(
        self, client: httpx.AsyncClient, s: Session, channel_id: str
    ) -> None: ...

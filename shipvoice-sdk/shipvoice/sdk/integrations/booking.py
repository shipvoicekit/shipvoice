"""A calendar an agent books a caller in (clean-Core step 10): the open
times on a day, a booking at one of them, how a booking went once it ended,
and moving or cancelling a booking the caller already has.

The host keeps which calendar a client uses, the appointments it booked,
and when to ask how one went. The plugin reaches its vendor. A vendor's
refusal is raised as CalendarRefused with words a caller can be told.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from shipvoice.sdk.integrations.crm import Session

if TYPE_CHECKING:
    import httpx

# How a booking went, as its calendar reports it.
Attendance = Literal["kept", "no_show", "cancelled"]
MOVE_FAILED = "That booking could not be moved just now."
CANCEL_FAILED = "That booking could not be cancelled just now."


class CalendarRefused(Exception):
    """The calendar said no; the message is safe to tell the caller."""


@dataclass(frozen=True)
class Booked:
    external_id: str
    starts_at: datetime
    minutes: int


@runtime_checkable
class Booking(Protocol):
    """One client's calendar, as an agent books in it."""

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    def ready(self, values: Mapping[str, str]) -> bool:
        """Whether these values name what to book, such as an event type."""
        ...

    async def open_times(
        self, client: httpx.AsyncClient, s: Session, day: date, zone: ZoneInfo
    ) -> list[datetime]: ...

    async def book(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        start: datetime,
        zone: ZoneInfo,
        name: str,
        email: str | None,
        phone: str | None,
        title: str,
        reference: str | None = None,
    ) -> Booked: ...

    async def attendance(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> Attendance | None: ...

    async def move(
        self,
        client: httpx.AsyncClient,
        s: Session,
        external_id: str,
        *,
        start: datetime,
        zone: ZoneInfo,
        minutes: int,
    ) -> Booked: ...

    async def cancel(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> None: ...

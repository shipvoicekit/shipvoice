"""A team member's own calendar (clean-Core step 10): what changed since a
saved position, busy times, and making, moving and deleting one event.

A provider is built for one person's calendar from the HTTP client the host
lends, the credential the host keeps for it and, where one account holds
many calendars (a staff member), which one. It never decides who may book,
what is shown or how long a booking runs: the host does that once for every
provider.

Every time here is naive UTC, as the database keeps it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, runtime_checkable


class ProviderRefused(Exception):
    """The provider answered with an error the call cannot go past."""

    def __init__(self, status: int) -> None:
        super().__init__(f"The calendar provider answered {status}")
        self.status = status


class SyncExpired(Exception):
    """The saved position is too old: read everything again."""


@dataclass(frozen=True)
class Attendee:
    """A guest on an event: always an email, maybe a name, and their answer
    ('yes', 'no', 'maybe') once the provider has one."""

    email: str
    name: str = ""
    answer: str | None = None


@dataclass(frozen=True)
class ProviderEvent:
    external_id: str
    starts_at: datetime
    ends_at: datetime
    all_day: bool = False
    # None for a private event: only its time is kept.
    title: str | None = None
    url: str | None = None
    cancelled: bool = False
    description: str = ""
    location: str = ""
    guests: tuple[Attendee, ...] = ()
    # What the host wrote on an event it made, as (key, value) pairs.
    marks: tuple[tuple[str, str], ...] = ()
    # The repeat rules (RFC 5545 lines, such as 'RRULE:FREQ=WEEKLY') of an
    # event that repeats itself; empty on one occurrence of a series.
    recurrence: tuple[str, ...] = ()
    # The repeating event this is one occurrence of.
    series_id: str | None = None
    # Its colour as '#rrggbb': the one picked here, else the provider's own.
    color: str | None = None


@dataclass(frozen=True)
class Change:
    """What to change on an event; None leaves a field as it is."""

    title: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    description: str | None = None
    location: str | None = None
    guests: tuple[Attendee, ...] | None = None
    # Repeat rules to set; an empty tuple stops the repeat.
    recurrence: tuple[str, ...] | None = None
    # The time zone a repeat follows; sent with any new start or end.
    zone: str = ""
    # '#rrggbb'; the provider keeps its nearest colour.
    color: str | None = None
    # Everything the host keeps on the event, written whole.
    marks: tuple[tuple[str, str], ...] | None = None


@dataclass
class Changes:
    """What one read found, and the position to save once it is kept."""

    events: list[ProviderEvent] = field(default_factory=list)
    position: str = ""
    # The read began from nothing: anything kept that it did not name is gone.
    full: bool = False


@dataclass(frozen=True)
class Draft:
    """An event to make on a person's calendar."""

    title: str
    starts_at: datetime
    ends_at: datetime
    description: str = ""
    location: str = ""
    guests: tuple[Attendee, ...] = ()
    # Ask the provider to email the guests about it.
    notify: bool = False
    marks: tuple[tuple[str, str], ...] = ()
    recurrence: tuple[str, ...] = ()
    # The time zone the start and end are kept in, so a repeat follows it.
    zone: str = ""
    # '#rrggbb'; the provider keeps its nearest colour.
    color: str = ""
    # A whole day or days: the start's date to the end's date, end not included.
    all_day: bool = False


@runtime_checkable
class CalendarProvider(Protocol):
    """One person's connected calendar, as a provider reaches it."""

    async def changes(self, position: str, since: datetime) -> Changes:
        """What changed since 'position'; an empty one reads every event from
        'since' on. Raises SyncExpired when the position is too old."""
        ...

    async def busy(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        """The busy stretches between 'start' and 'end'."""
        ...

    async def create(self, draft: Draft) -> ProviderEvent: ...

    async def get(self, external_id: str) -> ProviderEvent | None:
        """One event in full, or None when it is gone."""
        ...

    async def update(
        self, external_id: str, change: Change, *, notify: bool = False
    ) -> ProviderEvent: ...

    async def move(
        self,
        external_id: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        notify: bool = False,
    ) -> ProviderEvent: ...

    async def delete(self, external_id: str, *, notify: bool = False) -> None:
        """Gone already counts as deleted. 'notify' emails the guests."""
        ...


# What Integration.team_calendar holds: a factory for one person's calendar,
# from the lent HTTP client, the credential and, where one account holds many
# calendars, which one: factory(http, token, calendar="").
Factory = Callable[..., CalendarProvider]

"""An integration offers team members' own calendars: a factory on
Integration.team_calendar that builds a CalendarProvider."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shipvoice_sdk.integrations import (
    CalendarProvider,
    Changes,
    Draft,
    Integration,
    Outcome,
    ProviderEvent,
    ProviderRefused,
)

AT = datetime(2026, 12, 21, 9)


class Fake:
    def __init__(self, http: Any, token: str, calendar: str = "") -> None:
        self.calendar = calendar

    async def changes(self, position: str, since: datetime) -> Changes:
        return Changes(position="p1", full=not position)

    async def busy(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        return []

    async def create(self, draft: Draft) -> ProviderEvent:
        return ProviderEvent("e1", draft.starts_at, draft.ends_at, title=draft.title)

    async def get(self, external_id: str) -> ProviderEvent | None:
        return None

    async def update(
        self, external_id: str, change: Any, *, notify: bool = False
    ) -> ProviderEvent:
        return ProviderEvent(external_id, AT, AT)

    async def move(
        self,
        external_id: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        notify: bool = False,
    ) -> ProviderEvent:
        return ProviderEvent(external_id, starts_at, ends_at)

    async def delete(self, external_id: str, *, notify: bool = False) -> None:
        return None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_a_factory_on_team_calendar_builds_a_calendar_provider():
    plugin = Integration(id="cal", name="Cal", test=_ok, team_calendar=Fake)
    made = plugin.team_calendar(None, "token", calendar="staff-1")
    assert isinstance(made, CalendarProvider)
    assert made.calendar == "staff-1"
    assert Integration(id="cal", name="Cal", test=_ok).team_calendar is None


def test_a_refusal_keeps_the_providers_status():
    assert ProviderRefused(403).status == 403

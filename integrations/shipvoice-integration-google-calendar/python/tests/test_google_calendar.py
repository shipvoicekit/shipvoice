"""Google Calendar through ShipVoice's team calendar and booking
capabilities, against the Calendar API v3 stood in for with httpx's
MockTransport."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from shipvoice_integrations.google_calendar import BOOKING, plugin, team_calendar
from shipvoice_integrations.google_calendar import test as check_token
from shipvoice_sdk.integrations import Booking, CalendarProvider, Draft
from shipvoice_sdk.integrations.testing import load_integration

ACCESS = "ya29.test"
ZONE = ZoneInfo("America/Toronto")
DAY = date(2026, 12, 21)  # a Monday


class Google:
    """One person's primary calendar."""

    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}
        self.busy: list[dict[str, str]] = []
        self._made = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != f"Bearer {ACCESS}":
            return httpx.Response(401)
        path, method = request.url.path, request.method
        base = "/calendar/v3/calendars/primary/events"
        if path == "/calendar/v3/users/me/calendarList/primary":
            return httpx.Response(200, json={"summary": "dana@clinic.example"})
        if path == "/calendar/v3/freeBusy":
            return httpx.Response(
                200, json={"calendars": {"primary": {"busy": self.busy}}}
            )
        if path == base and method == "GET":
            if request.url.params.get("syncToken"):
                return httpx.Response(200, json={"items": [], "nextSyncToken": "s2"})
            return httpx.Response(
                200, json={"items": list(self.events.values()), "nextSyncToken": "s1"}
            )
        if path == base and method == "POST":
            self._made += 1
            event = {"id": f"g{self._made}", **json.loads(request.content)}
            self.events[event["id"]] = event
            return httpx.Response(200, json=event)
        event_id = path.rsplit("/", 1)[-1]
        if method == "GET":
            found = self.events.get(event_id)
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if method == "PATCH":
            self.events[event_id].update(json.loads(request.content))
            return httpx.Response(200, json=self.events[event_id])
        if method == "DELETE":
            self.events.pop(event_id, None)
            return httpx.Response(204)
        return httpx.Response(404)


def _run(google: Google, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(google)) as client:
            return await body(client)

    return asyncio.run(go())


def test_the_plugin_loads_with_both_calendars():
    assert load_integration("google_calendar") is plugin
    assert isinstance(plugin.booking, Booking)
    assert plugin.team_calendar is team_calendar


def test_a_persons_calendar_reads_makes_moves_and_deletes_an_event():
    google = Google()
    start, end = datetime(2026, 12, 21, 15), datetime(2026, 12, 21, 16)

    async def body(c: httpx.AsyncClient) -> Any:
        cal = team_calendar(c, ACCESS)
        assert isinstance(cal, CalendarProvider)
        made = await cal.create(Draft(title="Intake", starts_at=start, ends_at=end))
        first = await cal.changes("", datetime(2026, 12, 1))
        moved = await cal.move(made.external_id, end, datetime(2026, 12, 21, 17))
        later = await cal.changes(first.position, datetime(2026, 12, 1))
        await cal.delete(made.external_id)
        return made, first, moved, later, await cal.get(made.external_id)

    made, first, moved, later, gone = _run(google, body)
    assert made.title == "Intake" and made.starts_at == start
    assert first.full and first.position == "s1" and len(first.events) == 1
    assert moved.starts_at == end
    assert later.position == "s2" and not later.full
    assert gone is None and google.events == {}


def test_open_times_leave_out_the_busy_hour_and_weekends():
    google = Google()
    google.busy = [
        {"start": "2026-12-21T10:00:00-05:00", "end": "2026-12-21T11:00:00-05:00"}
    ]

    async def body(c: httpx.AsyncClient) -> Any:
        s = await BOOKING.open(c, {"access_token": ACCESS})
        return (
            await BOOKING.open_times(c, s, DAY, ZONE),
            await BOOKING.open_times(c, s, date(2026, 12, 19), ZONE),
        )

    weekday, saturday = _run(google, body)
    hours = [t.strftime("%H:%M") for t in weekday]
    assert hours[0] == "09:00" and "10:00" not in hours and "10:30" not in hours
    assert len(hours) == 14 and saturday == []


def test_a_booking_is_made_moved_and_cancelled_for_the_caller():
    google = Google()
    at = datetime(2026, 12, 21, 14, tzinfo=ZONE)

    async def body(c: httpx.AsyncClient) -> Any:
        s = await BOOKING.open(c, {"access_token": ACCESS})
        booked = await BOOKING.book(
            c,
            s,
            start=at,
            zone=ZONE,
            name="Ana",
            email="ana@example.com",
            phone="+15555550188",
            title="Consult",
        )
        moved = await BOOKING.move(
            c, s, booked.external_id, start=at.replace(hour=15), zone=ZONE, minutes=30
        )
        await BOOKING.cancel(c, s, booked.external_id)
        return booked, moved, await BOOKING.attendance(c, s, booked.external_id)

    booked, moved, attendance = _run(google, body)
    assert booked.minutes == 30 and moved.starts_at.hour == 15
    assert attendance == "cancelled"


def test_booking_is_ready_only_with_an_access_token():
    assert BOOKING.ready({"access_token": ACCESS})
    assert not BOOKING.ready({})


def test_the_token_test_names_the_calendar_or_asks_to_sign_in_again():
    ok = _run(Google(), lambda c: check_token(c, {"access_token": ACCESS}))
    bad = _run(Google(), lambda c: check_token(c, {"access_token": "old"}))
    assert ok.ok and "dana@clinic.example" in ok.message
    assert not bad.ok and "Sign in with Google again" in bad.message

"""Cal.com through ShipVoice's Booking capability, against Cal.com's v2 API
stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from shipvoice.integrations.calcom import BOOKING, plugin
from shipvoice.integrations.calcom import test as check_key
from shipvoice.sdk.integrations import Booking, CalendarRefused
from shipvoice.sdk.integrations.testing import load_integration

# Built at run time so it never reads as a key in the source.
KEY = "cal_live_" + "northbeam" + "0" * 16
EVENT = "4242"
ZONE = ZoneInfo("America/Toronto")


class CalCom:
    def __init__(self) -> None:
        self.booked: list[dict[str, Any]] = []
        self.seen: list[httpx.Request] = []
        self.refuse = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"error": {"message": "Invalid API key"}})
        path = request.url.path
        if path == "/v2/me":
            return httpx.Response(200, json={"data": {"email": "front@northbeam.test"}})
        if path == "/v2/slots":
            assert request.headers["cal-api-version"] == "2024-09-04"
            assert request.url.params["eventTypeId"] == EVENT
            day = request.url.params["start"]
            return httpx.Response(
                200,
                json={
                    "data": {
                        day: [
                            {"start": f"{day}T09:00:00.000-05:00"},
                            {"start": f"{day}T10:30:00.000-05:00"},
                        ]
                    }
                },
            )
        if path == "/v2/bookings":
            assert request.headers["cal-api-version"] == "2024-08-13"
            if self.refuse:
                return httpx.Response(400, json={"status": "error"})
            body = json.loads(request.content)
            self.booked.append(body)
            return httpx.Response(
                201,
                json={"data": {"uid": "bk-1", "start": body["start"], "duration": 45}},
            )
        if path == "/v2/bookings/bk-1":
            return httpx.Response(
                200,
                json={"data": {"status": "accepted", "attendees": [{"absent": True}]}},
            )
        if path == "/v2/bookings/bk-1/reschedule":
            body = json.loads(request.content)
            return httpx.Response(
                201, json={"data": {"uid": "bk-2", "start": body["start"]}}
            )
        if path == "/v2/bookings/bk-1/cancel":
            return httpx.Response(200, json={"data": {}})
        return httpx.Response(404)


def _run(cal: CalCom, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(cal)) as client:
            s = await BOOKING.open(client, {"api_key": KEY, "event_type_id": EVENT})
            return await body(client, s)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_booking():
    assert load_integration("calcom") is plugin
    assert isinstance(plugin.booking, Booking)
    assert BOOKING.ready({"api_key": KEY, "event_type_id": EVENT})
    assert not BOOKING.ready({"api_key": KEY, "event_type_id": "the consult"})


def test_calcom_is_asked_for_the_profile_with_its_version_header():
    cal = CalCom()
    outcome = _run(
        cal, lambda c, s: check_key(c, {"api_key": KEY, "event_type_id": EVENT})
    )
    assert outcome.ok and "front@northbeam.test" in outcome.message
    assert str(cal.seen[0].url) == "https://api.cal.com/v2/me"
    assert cal.seen[0].headers["cal-api-version"]


def test_a_refused_calcom_key_says_what_calcom_said_and_how_to_fix_it():
    outcome = _run(
        CalCom(),
        lambda c, s: check_key(
            c, {"api_key": "cal_live_wrong", "event_type_id": EVENT}
        ),
    )
    assert not outcome.ok
    assert "Cal.com refused these details (401): Invalid API key." in outcome.message
    assert "API keys" in outcome.message


def test_open_times_come_back_in_the_caller_s_zone():
    found = _run(
        CalCom(), lambda c, s: BOOKING.open_times(c, s, date(2026, 12, 22), ZONE)
    )
    assert [t.strftime("%H:%M") for t in found] == ["09:00", "10:30"]
    assert all(t.tzinfo == ZONE for t in found)


def test_a_booking_is_made_for_the_event_type_and_asked_how_it_went():
    cal = CalCom()
    start = datetime(2026, 12, 22, 9, tzinfo=ZONE)

    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        booked = await BOOKING.book(
            c,
            s,
            start=start,
            zone=ZONE,
            name="Ana",
            email="ana@x.io",
            phone=None,
            title="Consult",
        )
        return booked, await BOOKING.attendance(c, s, booked.external_id)

    booked, went = _run(cal, body)
    assert (booked.external_id, booked.minutes) == ("bk-1", 45)
    assert cal.booked[0]["eventTypeId"] == int(EVENT)
    assert cal.booked[0]["attendee"]["email"] == "ana@x.io"
    assert went == "no_show"


def test_without_an_email_a_refused_booking_asks_for_one():
    cal = CalCom()
    cal.refuse = True

    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        try:
            await BOOKING.book(
                c,
                s,
                start=datetime(2026, 12, 22, 9, tzinfo=ZONE),
                zone=ZONE,
                name="Ana",
                email=None,
                phone="+15145550100",
                title="Consult",
            )
        except CalendarRefused as refused:
            return str(refused)
        return None

    assert _run(cal, body) == "This calendar needs the caller's email address to book."


def test_a_booking_moves_to_a_new_uid_and_cancels():
    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        moved = await BOOKING.move(
            c,
            s,
            "bk-1",
            start=datetime(2026, 12, 23, 10, tzinfo=ZONE),
            zone=ZONE,
            minutes=45,
        )
        await BOOKING.cancel(c, s, "bk-1")
        return moved

    moved = _run(CalCom(), body)
    assert (moved.external_id, moved.minutes) == ("bk-2", 45)

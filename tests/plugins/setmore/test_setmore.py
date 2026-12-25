"""Setmore through ShipVoice's booking and team calendar capabilities,
against Setmore's v2 API stood in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from shipvoice.plugins.setmore import BOOKING, plugin, team_calendar
from shipvoice.plugins.setmore import test as check_values
from shipvoice.sdk.plugins import Booking, CalendarProvider
from shipvoice.sdk.plugins.testing import load_integration

ZONE = ZoneInfo("America/Toronto")

REFRESH = "setmore-refresh"
STAFF = "staff-1"
FREE = "svc-free"
PAID_PAGE = "https://acme.setmore.com/paid"


class Setmore:
    """Setmore's v2 API as far as this package uses it."""

    def __init__(self) -> None:
        self.tokens = 0
        self.bookings: dict[str, dict[str, Any]] = {}
        self.customers: dict[str, dict[str, Any]] = {}
        self.expire_once = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v2")
        if path == "/o/oauth2/token":
            if request.url.params.get("refreshToken") != REFRESH:
                return httpx.Response(
                    401, json={"errors": [{"message": "Invalid refresh token"}]}
                )
            self.tokens += 1
            return httpx.Response(
                200,
                json={
                    "response": True,
                    "data": {
                        "token": {
                            "access_token": f"at-{self.tokens}",
                            "token_type": "BEARER",
                            "expires_in": 604799,
                        }
                    },
                },
            )
        if not request.headers.get("authorization", "").startswith("Bearer at-"):
            return httpx.Response(401)
        if self.expire_once:
            self.expire_once = False
            return httpx.Response(401)
        method = request.method
        if path == "/staff":
            return httpx.Response(
                200,
                json={"data": [{"id": STAFF, "first_name": "Ada", "last_name": "K"}]},
            )
        if path == "/services" and method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": FREE,
                            "title": "Free consult",
                            "duration": 15,
                            "cost": 0,
                            "currency": "CAD",
                        },
                        {
                            "id": "svc-paid",
                            "title": "Paid consult",
                            "duration": 60,
                            "cost": 150,
                            "currency": "CAD",
                        },
                    ]
                },
            )
        if path == f"/services/{FREE}":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": FREE,
                        "account_id": "acct-1",
                        "duration": 15,
                        "title": "Free consult",
                    }
                },
            )
        if path == "/slots":
            day = request.url.params["start_at"][:10]
            return httpx.Response(
                200,
                json={
                    "data": {
                        "days": {
                            day: [
                                {
                                    "start_at": f"{day}T14:00:00Z",
                                    "end_at": f"{day}T14:15:00Z",
                                }
                            ]
                        }
                    }
                },
            )
        if path == "/customers" and method == "POST":
            body = json.loads(request.content)
            made = {"id": f"cus-{len(self.customers) + 1}", **body}
            self.customers[made["id"]] = made
            return httpx.Response(201, json={"data": made})
        if path.startswith("/customers/"):
            found = self.customers.get(path.rsplit("/", 1)[1])
            return httpx.Response(200 if found else 404, json={"data": found or {}})
        if path == "/bookings" and method == "POST":
            body = json.loads(request.content)
            made = {"id": f"bk-{len(self.bookings) + 1}", "status": "CONFIRMED", **body}
            self.bookings[made["id"]] = made
            return httpx.Response(201, json={"data": made})
        if path == f"/bookings/staffs/{STAFF}":
            return httpx.Response(
                200, json={"data": list(self.bookings.values()), "cursor": None}
            )
        if path.startswith("/bookings/"):
            key = path.rsplit("/", 1)[1]
            found = self.bookings.get(key)
            if found is None:
                return httpx.Response(404)
            if method == "GET":
                return httpx.Response(200, json={"data": found})
            if method == "PUT":
                body = json.loads(request.content)
                assert body["consumer_ids"] == found["consumer_ids"]
                found.update(body)
                return httpx.Response(200, json={"data": found})
            if method == "DELETE":
                found["status"] = "CANCELLED"
                return httpx.Response(204)
        return httpx.Response(404)


VALUES = {"refresh_token": REFRESH, "staff_id": STAFF, "service_id": FREE}


@pytest.fixture(autouse=True)
def _fresh_tokens() -> None:
    BOOKING.forget_all()


def _run(vendor: Setmore, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(vendor)) as client:
            return await body(client)

    return asyncio.run(go())


def test_the_plugin_loads_with_booking_and_team_calendar():
    assert load_integration("setmore") is plugin
    assert isinstance(plugin.booking, Booking)
    assert plugin.team_calendar is team_calendar


def test_the_test_names_the_staff_and_services_when_a_key_is_missing():
    found = _run(Setmore(), lambda c: check_values(c, {"refresh_token": REFRESH}))
    assert not found.ok and f"Ada K ({STAFF})" in found.message
    named = _run(Setmore(), lambda c: check_values(c, VALUES))
    assert named.ok and "Free consult" in named.message and "Ada K" in named.message


def test_a_wrong_refresh_token_is_refused_in_setmores_words():
    found = _run(Setmore(), lambda c: check_values(c, {**VALUES, "refresh_token": "x"}))
    assert not found.ok and "Invalid refresh token" in found.message


def test_booking_is_ready_only_with_token_staff_and_service():
    assert BOOKING.ready(VALUES)
    assert not BOOKING.ready({**VALUES, "service_id": ""})
    assert BOOKING.calendar({"refresh_token": REFRESH}) is None


def test_the_free_consult_is_booked_moved_and_cancelled():
    vendor = Setmore()
    day = datetime(2026, 12, 21, tzinfo=ZONE).date()

    async def body(c: httpx.AsyncClient) -> Any:
        s = await BOOKING.open(c, VALUES)
        (slot,) = await BOOKING.open_times(c, s, day, ZONE)
        booked = await BOOKING.book(
            c,
            s,
            start=slot,
            zone=ZONE,
            name="Ana Diaz",
            email=None,
            phone="+14165550142",
            title="Free consult",
            reference="call-1",
        )
        moved = await BOOKING.move(
            c, s, booked.external_id, start=slot, zone=ZONE, minutes=15
        )
        await BOOKING.cancel(c, s, booked.external_id)
        return booked, moved, await BOOKING.attendance(c, s, booked.external_id)

    booked, moved, attendance = _run(vendor, body)
    assert booked.minutes == 15 and moved.external_id == booked.external_id
    (customer,) = vendor.customers.values()
    assert customer["first_name"] == "Ana" and customer["last_name"] == "Diaz"
    assert vendor.bookings[booked.external_id]["meta_data"] == {
        "shipvoice_call": "call-1"
    }
    assert attendance == "cancelled"


def test_an_ended_access_token_is_bought_again_once():
    vendor = Setmore()

    async def body(c: httpx.AsyncClient) -> Any:
        calendar = BOOKING.calendar(VALUES)
        assert calendar is not None
        await calendar.consult_types(c)
        vendor.expire_once = True
        return await calendar.consult_types(c)

    kinds = _run(vendor, body)
    assert [k.title for k in kinds] == ["Free consult", "Paid consult"]
    assert vendor.tokens == 2


def test_a_staff_members_bookings_show_on_their_team_calendar():
    vendor = Setmore()
    vendor.bookings["bk-1"] = {
        "id": "bk-1",
        "status": "CONFIRMED",
        "title": "Free consult",
        "start_at": "2026-12-22T14:00:00Z",
        "end_at": "2026-12-22T14:15:00Z",
    }

    async def body(c: httpx.AsyncClient) -> Any:
        token = await BOOKING.access_token(c, REFRESH)
        cal = team_calendar(c, token, STAFF)
        assert isinstance(cal, CalendarProvider)
        return await cal.changes("", datetime(2026, 12, 20))

    found = _run(vendor, body)
    (event,) = found.events
    assert event.external_id == "bk-1" and event.starts_at == datetime(2026, 12, 22, 14)


def test_the_accounts_staff_are_listed_to_link_people_to():
    found = _run(Setmore(), lambda c: BOOKING.staff(c, REFRESH))
    assert found == [{"id": STAFF, "name": "Ada K"}]

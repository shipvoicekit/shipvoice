"""Setmore through ShipVoice's booking and team calendar capabilities,
against Setmore's v2 API stood in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from shipvoice.plugins.setmore import BOOKING, plugin, team_calendar
from shipvoice.plugins.setmore import test as check_values
from shipvoice.sdk.plugins import Booking, CalendarProvider, RouteRequest
from shipvoice.sdk.plugins.booking import CalendarRefused
from shipvoice.sdk.plugins.testing import context, load_integration

ZONE = ZoneInfo("America/Toronto")

REFRESH = "setmore-refresh"
STAFF = "staff-1"
FREE = "svc-free"
PAGE = "https://acme.setmore.com"


class Setmore:
    """Setmore's v2 API as far as this package uses it."""

    def __init__(self) -> None:
        self.tokens = 0
        self.bookings: dict[str, dict[str, Any]] = {}
        self.customers: dict[str, dict[str, Any]] = {}
        self.expire_once = False
        self.slots: list[dict[str, str]] = []
        self.more_services = False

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
            who = request.url.params.get("provider_id")
            if request.url.params.get("cursor"):
                return httpx.Response(
                    200, json={"data": [{"id": "svc-page-2", "title": "One more"}]}
                )
            services = [
                ("svc-free", "Free consult", 15, 0, STAFF, "SERVICE"),
                ("svc-paid", "Paid consult", 60, 150, STAFF, "SERVICE"),
                ("svc-lit", "Litigation consult", 30, 70, "staff-2", "SERVICE"),
                ("svc-class", "Group talk", 60, 0, STAFF, "CLASS"),
            ]
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": id_,
                            "title": title,
                            "duration": minutes,
                            "cost": cost,
                            "currency": "CAD",
                            "provider_ids": [staff],
                            "type": kind,
                        }
                        for id_, title, minutes, cost, staff, kind in services
                        if who in (None, staff)
                    ],
                    **({"cursor": "2"} if self.more_services else {}),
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
            self.slots.append(dict(request.url.params))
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


def test_a_token_alone_connects_and_a_wrong_key_is_answered_with_the_right_ones():
    alone = _run(Setmore(), lambda c: check_values(c, {"refresh_token": REFRESH}))
    assert alone.ok and "knows this token" in alone.message
    wrong = _run(Setmore(), lambda c: check_values(c, {**VALUES, "staff_id": "x"}))
    assert not wrong.ok and f"Ada K ({STAFF})" in wrong.message
    named = _run(Setmore(), lambda c: check_values(c, VALUES))
    assert named.ok and "Free consult with Ada K" in named.message


def test_connecting_asks_for_the_token_alone():
    assert [f.name for f in plugin.fields if f.shown] == ["refresh_token"]


def _settings(vendor: Setmore, values: dict[str, str], *changes: Any) -> Any:
    """The page's settings, or its answer to each change in turn."""
    routes = {r.method: r for r in plugin.routes if r.path == "/settings"}
    fake = context(
        values=dict(values),
        http=httpx.AsyncClient(transport=httpx.MockTransport(vendor)),
    )

    async def go() -> Any:
        if not changes:
            return await routes["GET"].handle(
                fake.context, RouteRequest(query={}, body=None)
            )
        return [
            await routes["POST"].handle(
                fake.context, RouteRequest(query={}, body=change)
            )
            for change in changes
        ]

    return asyncio.run(go())


def _offers(shown: dict[str, Any]) -> dict[str, str]:
    return {s["id"]: s["offer"] for s in shown["services"]}


def test_settings_list_every_service_with_who_does_it_and_what_agents_do():
    shown = _settings(Setmore(), {"refresh_token": REFRESH, "booking_link": PAGE})
    assert shown["services"][1] == {
        "id": "svc-paid",
        "title": "Paid consult",
        "minutes": 60,
        "cost": 150,
        "currency": "CAD",
        "people": ["Ada K"],
        "offer": "link",
    }
    # Free ones are booked and paid ones sent, until someone chooses.
    assert _offers(shown) == {FREE: "book", "svc-paid": "link", "svc-lit": "link"}
    assert (shown["booking_page"], shown["problem"]) == (PAGE, None)


def test_a_choice_for_a_service_and_the_booking_page_are_kept():
    (booked, off, paged) = _settings(
        Setmore(),
        {"refresh_token": REFRESH},
        {"service": {"id": "svc-paid", "offer": "book"}},
        {"service": {"id": "svc-lit", "offer": "off"}},
        {"booking_page": PAGE},
    )
    assert booked["refused"] is None and _offers(booked)["svc-paid"] == "book"
    assert _offers(off) == {FREE: "book", "svc-paid": "book", "svc-lit": "off"}
    assert paged["booking_page"] == PAGE and _offers(paged) == _offers(off)


@pytest.mark.parametrize(
    "change",
    [
        {"service": {"id": "svc-gone", "offer": "book"}},
        {"service": {"id": FREE, "offer": "maybe"}},
        {"service": None},
        {"booking_page": "acme.setmore.com"},
    ],
)
def test_an_unknown_service_or_a_half_address_is_refused_and_nothing_changes(change):
    before = _settings(Setmore(), VALUES)
    (after,) = _settings(Setmore(), VALUES, change)
    assert after.pop("refused")
    assert after == {k: v for k, v in before.items() if k != "refused"}


def test_a_service_sent_as_a_link_with_no_booking_page_is_said():
    shown = _settings(Setmore(), {"refresh_token": REFRESH})
    assert "Add your booking page" in shown["problem"]


def test_services_past_the_first_page_are_read():
    vendor = Setmore()
    vendor.more_services = True
    shown = _settings(vendor, VALUES)
    assert "svc-page-2" in _offers(shown)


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


def test_a_booking_moves_only_to_a_time_that_is_open():
    vendor = Setmore()
    vendor.bookings["bk-1"] = {
        "id": "bk-1",
        "type": "APPOINTMENT",
        "account_id": "acct-1",
        "provider_id": "staff-2",
        "consumer_ids": ["cus-1"],
        "start_at": "2026-12-22T14:00:00Z",
        "end_at": "2026-12-22T15:00:00Z",
    }
    before = dict(vendor.bookings["bk-1"])
    taken = datetime(2026, 12, 23, 20, tzinfo=UTC)
    free = datetime(2026, 12, 23, 14, tzinfo=UTC)

    async def body(c: httpx.AsyncClient) -> Any:
        calendar = BOOKING.calendar(VALUES)
        assert calendar is not None
        with pytest.raises(CalendarRefused, match="not open"):
            await calendar.move(c, "bk-1", start=taken, zone=ZONE, minutes=60)
        assert vendor.bookings["bk-1"] == before
        can = [
            await calendar.can_move(c, "bk-1", start=at, zone=ZONE)
            for at in (taken, free)
        ]
        return can, await calendar.move(c, "bk-1", start=free, zone=ZONE, minutes=60)

    can, moved = _run(vendor, body)
    assert can == [False, True]
    assert (moved.starts_at, moved.minutes) == (free, 60)
    # The times read are the booking's own staff member's, for its own length.
    assert {(s["provider_id"], s["duration"]) for s in vendor.slots} == {
        ("staff-2", "60")
    }


def test_everyones_services_are_told_and_a_class_is_not():
    async def body(c: httpx.AsyncClient) -> Any:
        calendar = BOOKING.calendar(VALUES)
        assert calendar is not None
        return await calendar.services(c), await calendar.services(c, everyone=True)

    own, everyones = _run(Setmore(), body)
    assert [k.title for k in own] == ["Free consult", "Paid consult"]
    assert [(k.title, k.staff_ids) for k in everyones] == [
        ("Free consult", (STAFF,)),
        ("Paid consult", (STAFF,)),
        ("Litigation consult", ("staff-2",)),
    ]


def test_an_ended_access_token_is_bought_again_once():
    vendor = Setmore()

    async def body(c: httpx.AsyncClient) -> Any:
        calendar = BOOKING.calendar(VALUES)
        assert calendar is not None
        await calendar.services(c)
        vendor.expire_once = True
        return await calendar.services(c)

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

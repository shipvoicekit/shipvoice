"""An integration offers a calendar to book in: an object with the Booking
methods, on Integration.booking."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from shipvoice.sdk.integrations import (
    Attendance,
    Booked,
    Booking,
    Integration,
    Outcome,
    Session,
)


class Fake:
    async def open(self, client: Any, values: Mapping[str, str]) -> Session:
        return Session(token=values["api_key"])

    def ready(self, values: Mapping[str, str]) -> bool:
        return bool(values.get("event"))

    async def open_times(
        self, client: Any, s: Session, day: date, zone: ZoneInfo
    ) -> list[datetime]:
        return [datetime(day.year, day.month, day.day, 9, tzinfo=zone)]

    async def book(self, client: Any, s: Session, **kw: Any) -> Booked:
        return Booked("b1", kw["start"], 30)

    async def attendance(
        self, client: Any, s: Session, external_id: str
    ) -> Attendance | None:
        return None

    async def move(
        self, client: Any, s: Session, external_id: str, **kw: Any
    ) -> Booked:
        return Booked(external_id, kw["start"], kw["minutes"])

    async def cancel(self, client: Any, s: Session, external_id: str) -> None:
        return None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_booking_methods_is_booking_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Booking)
    assert Integration(id="cal", name="Cal", test=_ok, booking=fake).booking is fake
    assert Integration(id="cal", name="Cal", test=_ok).booking is None

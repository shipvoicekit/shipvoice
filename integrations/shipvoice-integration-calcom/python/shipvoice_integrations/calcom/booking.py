"""Cal.com's v2 API behind ShipVoice's Booking capability: one connection
books one event type."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from shipvoice_sdk.integrations import (
    CANCEL_FAILED,
    MOVE_FAILED,
    Attendance,
    Booked,
    CalendarRefused,
    Session,
)

CALCOM = "https://api.cal.com/v2"
TIMEOUT_S = 10.0


def headers(key: str, version: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "cal-api-version": version}


def _event(s: Session) -> int:
    return int(s.extra["event_type_id"])


class CalComBooking:
    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=values.get("api_key") or "",
            extra={"event_type_id": (values.get("event_type_id") or "").strip()},
        )

    def ready(self, values: Mapping[str, str]) -> bool:
        return (
            bool(values.get("api_key"))
            and (values.get("event_type_id") or "").strip().isdigit()
        )

    async def attendance(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> Attendance | None:
        """Cancelled, or a no-show when the host marked an attendee absent."""
        answer = await client.get(
            f"{CALCOM}/bookings/{external_id}",
            headers=headers(s.token, "2024-08-13"),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise CalendarRefused("The booking could not be read just now.")
        data = answer.json().get("data") or {}
        if str(data.get("status", "")).lower() in ("cancelled", "rejected"):
            return "cancelled"
        if any(a.get("absent") for a in data.get("attendees") or []):
            return "no_show"
        return None

    async def open_times(
        self, client: httpx.AsyncClient, s: Session, day: date, zone: ZoneInfo
    ) -> list[datetime]:
        answer = await client.get(
            f"{CALCOM}/slots",
            params={
                "eventTypeId": _event(s),
                "start": day.isoformat(),
                "end": day.isoformat(),
                "timeZone": str(zone),
            },
            headers=headers(s.token, "2024-09-04"),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise CalendarRefused("The calendar could not be read just now.")
        found: dict[str, list[dict[str, Any]]] = answer.json().get("data") or {}
        return [
            datetime.fromisoformat(slot["start"]).astimezone(zone)
            for slot in found.get(day.isoformat(), [])
            if slot.get("start")
        ]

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
    ) -> Booked:
        attendee: dict[str, Any] = {"name": name, "timeZone": str(zone)}
        if email:
            attendee["email"] = email
        if phone:
            attendee["phoneNumber"] = phone
        answer = await client.post(
            f"{CALCOM}/bookings",
            json={
                "eventTypeId": _event(s),
                "start": start.astimezone(ZoneInfo("UTC")).isoformat(),
                "attendee": attendee,
                "metadata": {"booked_by": "shipvoice"},
            },
            headers=headers(s.token, "2024-08-13"),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            if not email and answer.status_code == 400:
                raise CalendarRefused(
                    "This calendar needs the caller's email address to book."
                )
            raise CalendarRefused("That time could not be booked.")
        data = answer.json().get("data") or {}
        starts = datetime.fromisoformat(str(data.get("start") or start.isoformat()))
        return Booked(
            external_id=str(data.get("uid") or data.get("id") or ""),
            starts_at=starts,
            minutes=int(data.get("duration") or 30),
        )

    async def move(
        self,
        client: httpx.AsyncClient,
        s: Session,
        external_id: str,
        *,
        start: datetime,
        zone: ZoneInfo,
        minutes: int,
    ) -> Booked:
        """Cal.com makes a new booking at the new time; its uid is the one kept."""
        answer = await client.post(
            f"{CALCOM}/bookings/{external_id}/reschedule",
            json={
                "start": start.astimezone(ZoneInfo("UTC")).isoformat(),
                "reschedulingReason": "The caller asked for another time by phone.",
            },
            headers=headers(s.token, "2024-08-13"),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise CalendarRefused(MOVE_FAILED)
        data = answer.json().get("data") or {}
        return Booked(
            external_id=str(data.get("uid") or external_id),
            starts_at=datetime.fromisoformat(
                str(data.get("start") or start.isoformat()).replace("Z", "+00:00")
            ),
            minutes=int(data.get("duration") or minutes),
        )

    async def cancel(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> None:
        answer = await client.post(
            f"{CALCOM}/bookings/{external_id}/cancel",
            json={"cancellationReason": "The caller cancelled by phone."},
            headers=headers(s.token, "2024-08-13"),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise CalendarRefused(CANCEL_FAILED)

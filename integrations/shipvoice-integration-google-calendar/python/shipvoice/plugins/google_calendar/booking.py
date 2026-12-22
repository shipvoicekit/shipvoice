"""Google Calendar as the calendar an agent books a caller in (Booking).

The host signs the client in with Google and hands the access token over as
the value 'access_token'. Google keeps no attendance, only whether an event
was cancelled.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from shipvoice.sdk.integrations import Session
from shipvoice.sdk.integrations.booking import (
    CANCEL_FAILED,
    MOVE_FAILED,
    Attendance,
    Booked,
    CalendarRefused,
)

GOOGLE = "https://www.googleapis.com/calendar/v3"
TIMEOUT_S = 10.0
GOOGLE_MINUTES = 30
GOOGLE_DAY = (time(9), time(17))


def _headers(s: Session) -> dict[str, str]:
    return {"Authorization": f"Bearer {s.token}"}


def _calendar(s: Session) -> str:
    return str(s.extra.get("calendar_id") or "primary")


class GoogleBooking:
    """A client's Google calendar, booked on weekdays 9 to 5 in 30 minutes."""

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=(values.get("access_token") or "").strip(),
            extra={"calendar_id": (values.get("calendar_id") or "primary").strip()},
        )

    def ready(self, values: Mapping[str, str]) -> bool:
        return bool((values.get("access_token") or "").strip())

    async def attendance(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> Attendance | None:
        """Google keeps no attendance: only whether the event was cancelled."""
        answer = await client.get(
            f"{GOOGLE}/calendars/{_calendar(s)}/events/{external_id}",
            headers=_headers(s),
            timeout=TIMEOUT_S,
        )
        if answer.status_code == 404:
            return "cancelled"
        if answer.status_code != 200:
            raise CalendarRefused("The booking could not be read just now.")
        return "cancelled" if answer.json().get("status") == "cancelled" else None

    async def open_times(
        self, client: httpx.AsyncClient, s: Session, day: date, zone: ZoneInfo
    ) -> list[datetime]:
        if day.weekday() >= 5:
            return []
        opens = datetime.combine(day, GOOGLE_DAY[0], tzinfo=zone)
        closes = datetime.combine(day, GOOGLE_DAY[1], tzinfo=zone)
        answer = await client.post(
            f"{GOOGLE}/freeBusy",
            json={
                "timeMin": opens.isoformat(),
                "timeMax": closes.isoformat(),
                "items": [{"id": _calendar(s)}],
            },
            headers=_headers(s),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise CalendarRefused("The calendar could not be read just now.")
        busy = [
            (datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]))
            for b in answer.json()
            .get("calendars", {})
            .get(_calendar(s), {})
            .get("busy", [])
        ]
        step = timedelta(minutes=GOOGLE_MINUTES)
        out: list[datetime] = []
        at = opens
        while at + step <= closes:
            if not any(at < end and at + step > begin for begin, end in busy):
                out.append(at)
            at += step
        return out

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
        end = start + timedelta(minutes=GOOGLE_MINUTES)
        about = [f"Booked by phone for {name}."]
        if phone:
            about.append(f"Number: {phone}")
        event: dict[str, Any] = {
            "summary": f"{title}: {name}",
            "description": "\n".join(about),
            "start": {"dateTime": start.isoformat(), "timeZone": str(zone)},
            "end": {"dateTime": end.isoformat(), "timeZone": str(zone)},
        }
        if email:
            event["attendees"] = [{"email": email, "displayName": name}]
        answer = await client.post(
            f"{GOOGLE}/calendars/{_calendar(s)}/events",
            json=event,
            headers=_headers(s),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise CalendarRefused("That time could not be booked.")
        data = answer.json()
        return Booked(
            external_id=str(data.get("id") or ""),
            starts_at=start,
            minutes=GOOGLE_MINUTES,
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
        end = start + timedelta(minutes=minutes)
        answer = await client.patch(
            f"{GOOGLE}/calendars/{_calendar(s)}/events/{external_id}",
            json={
                "start": {"dateTime": start.isoformat(), "timeZone": str(zone)},
                "end": {"dateTime": end.isoformat(), "timeZone": str(zone)},
            },
            headers=_headers(s),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise CalendarRefused(MOVE_FAILED)
        return Booked(external_id=external_id, starts_at=start, minutes=minutes)

    async def cancel(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> None:
        answer = await client.delete(
            f"{GOOGLE}/calendars/{_calendar(s)}/events/{external_id}",
            headers=_headers(s),
            timeout=TIMEOUT_S,
        )
        # Gone already is cancelled too.
        if answer.status_code not in (200, 204, 404, 410):
            raise CalendarRefused(CANCEL_FAILED)

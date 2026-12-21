"""Google Calendar as a team member's own calendar (Integration.team_calendar).

Reads and writes the person's primary calendar through the Calendar API v3
over httpx, as booking.py does for a client's one calendar. Changes
are read with events.list and a sync token: the first read lists every event
from a start time and keeps the token Google gives on its last page; each
later read sends only that token and gets what changed, cancelled events
included. Google answers 410 when the token is too old, and the read starts
over.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

import httpx
from shipvoice_sdk.integrations.team_calendars import (
    Attendee,
    CalendarProvider,
    Change,
    Changes,
    Draft,
    ProviderEvent,
    ProviderRefused,
    SyncExpired,
)

API = "https://www.googleapis.com/calendar/v3"
CALENDAR = "primary"
TIMEOUT_S = 15.0
PAGE = 250
# The prefix of what the host writes in an event's private properties.
MARK = "shipvoice_"
# A full read pages through at most this many pages, so one huge calendar
# cannot hold the loop.
MOST_PAGES = 40


def _utc(moment: datetime) -> datetime:
    """Naive UTC, as the database keeps it."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)


def _rfc3339(moment: datetime) -> str:
    return _utc(moment).replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _at(moment: datetime, zone: str) -> dict[str, str]:
    """A start or end; with a time zone, which a repeating event needs."""
    out = {"dateTime": _rfc3339(moment)}
    if zone:
        out["timeZone"] = zone
    return out


def _on(day: datetime) -> dict[str, str]:
    """An all-day start or end: the date alone, as Google keeps one."""
    return {"date": day.date().isoformat()}


def _attendee(guest: Attendee) -> dict[str, str]:
    out = {"email": guest.email}
    if guest.name:
        out["displayName"] = guest.name
    return out


# Google's eleven event colours, by colorId.
COLORS = {
    "1": "#7986cb",
    "2": "#33b679",
    "3": "#8e24aa",
    "4": "#e67c73",
    "5": "#f6bf26",
    "6": "#f4511e",
    "7": "#039be5",
    "8": "#616161",
    "9": "#3f51b5",
    "10": "#0b8043",
    "11": "#d50000",
}
# The console's own event colours, each to the Google colour a person would
# call the same (by distance alone, red lands on orange).
PICKED = {
    "#0a84ff": "7",
    "#30a46c": "2",
    "#e5484d": "11",
    "#f5a524": "5",
    "#8e4ec6": "3",
}


def color_id(hex_color: str) -> str | None:
    """The Google colorId for '#rrggbb': the console's own colours by name,
    any other by the nearest of Google's."""
    value = hex_color.strip().lower()
    if value in PICKED:
        return PICKED[value]
    if len(value) != 7 or not value.startswith("#"):
        return None
    try:
        rgb = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
    except ValueError:
        return None

    def far(other: str) -> int:
        theirs = [int(other[i : i + 2], 16) for i in (1, 3, 5)]
        return sum((a - b) ** 2 for a, b in zip(rgb, theirs, strict=True))

    return min(COLORS, key=lambda k: far(COLORS[k]))


ANSWERS = {"accepted": "yes", "declined": "no", "tentative": "maybe"}


def _guests(item: dict[str, Any]) -> tuple[Attendee, ...]:
    out = []
    for a in item.get("attendees") or []:
        if not isinstance(a, dict) or not a.get("email") or a.get("self"):
            continue
        out.append(
            Attendee(
                email=str(a["email"]),
                name=str(a.get("displayName") or ""),
                answer=ANSWERS.get(str(a.get("responseStatus") or "")),
            )
        )
    return tuple(out)


def _marks(item: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    private = (item.get("extendedProperties") or {}).get("private") or {}
    return tuple(
        (str(k)[len(MARK) :], str(v))
        for k, v in sorted(private.items())
        if str(k).startswith(MARK)
    )


def _updates(notify: bool) -> str:
    """Google's sendUpdates: email every guest, or no one."""
    return "all" if notify else "none"


def _when(value: dict[str, Any]) -> tuple[datetime, bool]:
    """A start or end: a time, or a date for an all-day event."""
    if value.get("dateTime"):
        return _utc(datetime.fromisoformat(str(value["dateTime"]))), False
    day = datetime.fromisoformat(str(value["date"])).date()
    return datetime.combine(day, time()), True


def parse(item: dict[str, Any]) -> ProviderEvent | None:
    """One of Google's events, or None for one with no times."""
    event_id = str(item.get("id") or "")
    if not event_id:
        return None
    if item.get("status") == "cancelled":
        # A cancelled event in a sync read names only its id.
        return ProviderEvent(
            external_id=event_id,
            starts_at=datetime.min,
            ends_at=datetime.min,
            cancelled=True,
        )
    start, end = item.get("start"), item.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        return None
    starts_at, all_day = _when(start)
    ends_at, _ = _when(end)
    private = item.get("visibility") in ("private", "confidential")
    return ProviderEvent(
        external_id=event_id,
        starts_at=starts_at,
        ends_at=ends_at,
        all_day=all_day,
        title=None if private else str(item.get("summary") or "(No title)"),
        url=str(item.get("htmlLink") or "") or None,
        description="" if private else str(item.get("description") or ""),
        location="" if private else str(item.get("location") or ""),
        guests=() if private else _guests(item),
        marks=_marks(item),
        recurrence=tuple(str(r) for r in item.get("recurrence") or []),
        series_id=str(item.get("recurringEventId") or "") or None,
        color=dict(_marks(item)).get("color")
        or COLORS.get(str(item.get("colorId") or "")),
    )


class GoogleCalendarProvider:
    def __init__(self, http: httpx.AsyncClient, token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return await self._http.request(
            method,
            f"{API}{path}",
            headers=self._headers,
            timeout=TIMEOUT_S,
            **kwargs,
        )

    async def changes(self, position: str, since: datetime) -> Changes:
        params: dict[str, Any] = {"singleEvents": "true", "maxResults": PAGE}
        if position:
            params["syncToken"] = position
        else:
            params["timeMin"] = _rfc3339(since)
        out = Changes(full=not position)
        for _ in range(MOST_PAGES):
            answer = await self._send(
                "GET", f"/calendars/{CALENDAR}/events", params=params
            )
            if answer.status_code == 410:
                raise SyncExpired()
            if answer.status_code != 200:
                raise ProviderRefused(answer.status_code)
            data = answer.json()
            for item in data.get("items") or []:
                event = parse(item)
                if event is not None:
                    out.events.append(event)
            following = data.get("nextPageToken")
            if not following:
                out.position = str(data.get("nextSyncToken") or "")
                return out
            params["pageToken"] = following
        # Too many pages: keep what was read and start over next time.
        out.position = ""
        return out

    async def busy(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        answer = await self._send(
            "POST",
            "/freeBusy",
            json={
                "timeMin": _rfc3339(start),
                "timeMax": _rfc3339(end),
                "items": [{"id": CALENDAR}],
            },
        )
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        found = (answer.json().get("calendars") or {}).get(CALENDAR) or {}
        return [
            (
                _utc(datetime.fromisoformat(str(b["start"]))),
                _utc(datetime.fromisoformat(str(b["end"]))),
            )
            for b in found.get("busy") or []
        ]

    async def create(self, draft: Draft) -> ProviderEvent:
        body: dict[str, Any] = {
            "summary": draft.title,
            "start": _on(draft.starts_at)
            if draft.all_day
            else _at(draft.starts_at, draft.zone),
            "end": _on(draft.ends_at)
            if draft.all_day
            else _at(draft.ends_at, draft.zone),
        }
        if draft.recurrence:
            body["recurrence"] = list(draft.recurrence)
        if draft.color and color_id(draft.color):
            body["colorId"] = color_id(draft.color)
        if draft.description:
            body["description"] = draft.description
        if draft.location:
            body["location"] = draft.location
        if draft.guests:
            body["attendees"] = [_attendee(g) for g in draft.guests]
        if draft.marks:
            body["extendedProperties"] = {
                "private": {f"{MARK}{k}": v for k, v in draft.marks}
            }
        answer = await self._send(
            "POST",
            f"/calendars/{CALENDAR}/events",
            json=body,
            params={"sendUpdates": _updates(draft.notify and bool(draft.guests))},
        )
        if answer.status_code not in (200, 201):
            raise ProviderRefused(answer.status_code)
        made = parse(answer.json())
        if made is None:
            raise ProviderRefused(answer.status_code)
        return made

    async def get(self, external_id: str) -> ProviderEvent | None:
        answer = await self._send("GET", f"/calendars/{CALENDAR}/events/{external_id}")
        if answer.status_code in (404, 410):
            return None
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        found = parse(answer.json())
        return None if found is None or found.cancelled else found

    async def update(
        self, external_id: str, change: Change, *, notify: bool = False
    ) -> ProviderEvent:
        body: dict[str, Any] = {}
        if change.title is not None:
            body["summary"] = change.title
        if change.starts_at is not None:
            body["start"] = _at(change.starts_at, change.zone)
        if change.ends_at is not None:
            body["end"] = _at(change.ends_at, change.zone)
        if change.recurrence is not None:
            body["recurrence"] = list(change.recurrence)
        if change.color is not None:
            # An empty colour goes back to the calendar's own.
            body["colorId"] = color_id(change.color) if change.color else None
        if change.marks is not None:
            body["extendedProperties"] = {
                "private": {f"{MARK}{k}": v for k, v in change.marks}
            }
        if change.description is not None:
            body["description"] = change.description
        if change.location is not None:
            body["location"] = change.location
        if change.guests is not None:
            body["attendees"] = [_attendee(g) for g in change.guests]
        answer = await self._send(
            "PATCH",
            f"/calendars/{CALENDAR}/events/{external_id}",
            json=body,
            params={"sendUpdates": _updates(notify)},
        )
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        changed = parse(answer.json())
        if changed is None:
            raise ProviderRefused(answer.status_code)
        return changed

    async def move(
        self,
        external_id: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        notify: bool = False,
    ) -> ProviderEvent:
        answer = await self._send(
            "PATCH",
            f"/calendars/{CALENDAR}/events/{external_id}",
            json={
                "start": {"dateTime": _rfc3339(starts_at)},
                "end": {"dateTime": _rfc3339(ends_at)},
            },
            params={"sendUpdates": _updates(notify)},
        )
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        moved = parse(answer.json())
        if moved is None:
            raise ProviderRefused(answer.status_code)
        return moved

    async def delete(self, external_id: str, *, notify: bool = False) -> None:
        answer = await self._send(
            "DELETE",
            f"/calendars/{CALENDAR}/events/{external_id}",
            params={"sendUpdates": _updates(notify)},
        )
        if answer.status_code not in (200, 204, 404, 410):
            raise ProviderRefused(answer.status_code)


def team_calendar(
    http: httpx.AsyncClient, token: str, calendar: str = ""
) -> CalendarProvider:
    """The factory: the person's primary calendar from their access token,
    whatever 'calendar' names."""
    return GoogleCalendarProvider(http, token)

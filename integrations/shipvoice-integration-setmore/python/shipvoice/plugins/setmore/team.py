"""Setmore as a team member's own calendar (Integration.team_calendar).

A Setmore account keeps one calendar per staff member, all reached with the
account's one key. A person on the team is linked to their staff member, and
this provider reads and writes that staff member's calendar through
Setmore's v2 API over httpx (decision 0009):

- bookings of the staff member in a span, page by page (GET
  /bookings/staffs/{id}). Setmore has no change feed and no webhooks, so
  every read is a whole read of the span: the service keeps what it names.
- an event, a calendar entry not tied to a service (POST /bookings/events,
  PUT /bookings/events/{id}); a booking of a service is moved with PUT
  /bookings/{id}, which takes the whole booking; both are cancelled with
  DELETE /bookings/{id}.

Setmore keeps no colour, place, repeat or guest emails on an event. A place
and the guests are written into the event's notes; a repeat is refused.
Every time here is naive UTC, as the database keeps it.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from shipvoice.sdk.integrations.team_calendars import (
    CalendarProvider,
    Change,
    Changes,
    Draft,
    ProviderEvent,
    ProviderRefused,
)

API = "https://developer.setmore.com/api/v2"
TIMEOUT_S = 15.0
PAGE = 100
# A read pages through at most this many pages, so one huge calendar cannot
# hold the loop.
MOST_PAGES = 40
# How far ahead a read of the calendar looks, from where it starts.
READ_AHEAD = timedelta(days=180)
# Setmore takes at most this much in an event's notes.
NOTES_MAX = 1500
# What a whole booking carries when it is moved: Setmore's update replaces it.
KEPT_ON_MOVE = (
    "type",
    "account_id",
    "provider_id",
    "consumer_ids",
    "service_id",
    "cost",
    "title",
    "notes",
    "label",
    "source",
    "meta_data",
    "location",
)


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)


def _stamp(moment: datetime) -> str:
    """RFC 3339 in UTC, whole seconds, as Setmore takes it."""
    return (_utc(moment).replace(microsecond=0, tzinfo=UTC).isoformat()).replace(
        "+00:00", "Z"
    )


def _at(value: object) -> datetime:
    return _utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _data(answer: httpx.Response) -> Any:
    try:
        body = answer.json()
    except ValueError:
        return {}
    return body.get("data", body) if isinstance(body, dict) else body


def _notes(description: str, location: str, guests: tuple[Any, ...]) -> str:
    """The notes Setmore keeps: what was written, then the place and guests."""
    lines = [description.strip()] if description.strip() else []
    if location.strip():
        lines.append(f"Where: {location.strip()}")
    named = [g.name or g.email for g in guests if g.name or g.email]
    if named:
        lines.append("Guests: " + ", ".join(named))
    return "\n".join(lines)[:NOTES_MAX]


def parse(item: dict[str, Any]) -> ProviderEvent | None:
    """One Setmore booking as an event, or None when it has no time."""
    if not item.get("id") or not item.get("start_at") or not item.get("end_at"):
        return None
    location = item.get("location") or {}
    links = location.get("video_type") if isinstance(location, dict) else None
    url = next(
        (
            str(v.get("link"))
            for v in links or []
            if isinstance(v, dict) and v.get("link")
        ),
        None,
    )
    return ProviderEvent(
        external_id=str(item["id"]),
        starts_at=_at(item["start_at"]),
        ends_at=_at(item["end_at"]),
        title=str(item.get("title") or "") or None,
        url=url,
        cancelled=str(item.get("status") or "").upper() == "CANCELLED",
        description=str(item.get("notes") or ""),
    )


class SetmoreCalendarProvider:
    """One staff member's calendar on a Setmore account."""

    def __init__(self, http: httpx.AsyncClient, token: str, staff_id: str) -> None:
        if not staff_id:
            raise ProviderRefused(409)
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}
        self._staff = staff_id
        self._account: str | None = None

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return await self._http.request(
            method,
            f"{API}{path}",
            headers=self._headers,
            timeout=TIMEOUT_S,
            **kwargs,
        )

    async def _account_id(self) -> str:
        """The account the staff member's calendar belongs to: a staff record
        does not name it, so it is read off the account's services."""
        if self._account:
            return self._account
        answer = await self._send("GET", "/services", params={"limit": 1})
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        found = _data(answer)
        first = found[0] if isinstance(found, list) and found else {}
        account = str(first.get("account_id") or "") if isinstance(first, dict) else ""
        if not account:
            raise ProviderRefused(409)
        self._account = account
        return account

    async def _between(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        params: dict[str, Any] = {
            "start_at": _stamp(start),
            "end_at": _stamp(end),
            "limit": PAGE,
        }
        for _ in range(MOST_PAGES):
            answer = await self._send(
                "GET", f"/bookings/staffs/{self._staff}", params=params
            )
            if answer.status_code != 200:
                raise ProviderRefused(answer.status_code)
            body = answer.json()
            data = body.get("data") if isinstance(body, dict) else None
            page = data.get("bookings") if isinstance(data, dict) else data
            out += [b for b in page or [] if isinstance(b, dict)]
            cursor = body.get("cursor") if isinstance(body, dict) else None
            if not cursor and isinstance(data, dict):
                cursor = data.get("cursor")
            if not cursor:
                break
            params["cursor"] = cursor
        return out

    async def changes(self, position: str, since: datetime) -> Changes:
        """Setmore has no change feed: each read names every booking in the span."""
        found = await self._between(since, since + READ_AHEAD)
        out = Changes(full=True)
        for item in found:
            event = parse(item)
            if event is not None:
                out.events.append(event)
        return out

    async def busy(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]:
        return [
            (e.starts_at, e.ends_at)
            for item in await self._between(start, end)
            if (e := parse(item)) is not None and not e.cancelled
        ]

    def _span(self, draft: Draft) -> tuple[datetime, datetime]:
        """A whole day is its midnights where the person keeps their calendar."""
        if not draft.all_day:
            return draft.starts_at, draft.ends_at
        zone = _zone(draft.zone)
        start = datetime.combine(draft.starts_at.date(), time(), tzinfo=zone)
        end = datetime.combine(draft.ends_at.date(), time(), tzinfo=zone)
        return _utc(start), _utc(end)

    async def create(self, draft: Draft) -> ProviderEvent:
        if draft.recurrence:
            # Setmore keeps no repeat on an event.
            raise ProviderRefused(422)
        start, end = self._span(draft)
        body: dict[str, Any] = {
            "type": "EVENT",
            "account_id": await self._account_id(),
            "provider_id": self._staff,
            "start_at": _stamp(start),
            "end_at": _stamp(end),
            "title": draft.title,
            "source": "ShipVoice",
        }
        notes = _notes(draft.description, draft.location, draft.guests)
        if notes:
            body["notes"] = notes
        answer = await self._send("POST", "/bookings/events", json=body)
        if answer.status_code not in (200, 201):
            raise ProviderRefused(answer.status_code)
        made = parse(_data(answer) or {})
        if made is None:
            raise ProviderRefused(502)
        return made

    async def _booking(self, external_id: str) -> dict[str, Any] | None:
        answer = await self._send("GET", f"/bookings/{external_id}")
        if answer.status_code == 404:
            return None
        if answer.status_code != 200:
            raise ProviderRefused(answer.status_code)
        found = _data(answer)
        return found if isinstance(found, dict) else None

    async def get(self, external_id: str) -> ProviderEvent | None:
        found = await self._booking(external_id)
        return parse(found) if found else None

    async def _put(self, found: dict[str, Any], **changed: Any) -> ProviderEvent:
        """Write a whole booking back: an event to its own route, a booking of
        a service to the booking route, which takes every field."""
        body = {k: found[k] for k in KEPT_ON_MOVE if found.get(k) is not None}
        body.update({k: v for k, v in changed.items() if v is not None})
        event = str(found.get("type") or "").upper() == "EVENT"
        if event:
            for key in ("service_id", "cost", "label"):
                body.pop(key, None)
        path = (
            f"/bookings/events/{found['id']}" if event else f"/bookings/{found['id']}"
        )
        answer = await self._send("PUT", path, json=body)
        if answer.status_code not in (200, 201):
            raise ProviderRefused(answer.status_code)
        made = parse(_data(answer) or {}) or parse({**found, **body})
        if made is None:
            raise ProviderRefused(502)
        return made

    async def update(
        self, external_id: str, change: Change, *, notify: bool = False
    ) -> ProviderEvent:
        if change.recurrence:
            raise ProviderRefused(422)
        found = await self._booking(external_id)
        if found is None:
            raise ProviderRefused(404)
        notes = None
        if (
            change.description is not None
            or change.location is not None
            or change.guests is not None
        ):
            notes = _notes(
                change.description
                if change.description is not None
                else str(found.get("notes") or ""),
                change.location or "",
                change.guests or (),
            )
        return await self._put(
            found,
            title=change.title,
            start_at=_stamp(change.starts_at) if change.starts_at else None,
            end_at=_stamp(change.ends_at) if change.ends_at else None,
            notes=notes,
        )

    async def move(
        self,
        external_id: str,
        starts_at: datetime,
        ends_at: datetime,
        *,
        notify: bool = False,
    ) -> ProviderEvent:
        found = await self._booking(external_id)
        if found is None:
            raise ProviderRefused(404)
        return await self._put(
            found, start_at=_stamp(starts_at), end_at=_stamp(ends_at)
        )

    async def delete(self, external_id: str, *, notify: bool = False) -> None:
        answer = await self._send("DELETE", f"/bookings/{external_id}")
        if answer.status_code not in (200, 202, 204, 404):
            raise ProviderRefused(answer.status_code)


def team_calendar(
    http: httpx.AsyncClient, token: str, calendar: str = ""
) -> CalendarProvider:
    """The factory: 'token' is an access token (api.access_token buys one
    from the account's refresh token) and 'calendar' the staff member's id."""
    return SetmoreCalendarProvider(http, token, calendar)

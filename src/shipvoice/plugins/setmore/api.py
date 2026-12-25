"""Setmore, as a calendar the agent books in.

Setmore's v2 API (https://developer.setmore.com/api/v2): no SDK, a handful of
REST calls httpx already makes (decision 0009). The account's owner asks
Setmore for API access and pastes the refresh token Setmore emails them; it
does not end. It buys an access token that lives about 7 days, kept here per
refresh token and bought again when Setmore says it ended.

One calendar here books one staff member for one service, the way a Cal.com
connection books one event type. The account's owner says what agents do with
each service: book it on the call, send the booking page (where the caller can
pay), or not offer it (offer).

Setmore v2 cannot find a customer by phone, so a returning caller's customer
is read off their earlier booking (customer_of), and a new caller is made a
customer. Setmore has no sandbox and no webhooks: bookings made on Setmore's
own page are read by polling (bookings).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

from shipvoice.sdk.plugins.booking import (
    CANCEL_FAILED,
    MOVE_FAILED,
    Attendance,
    Booked,
    CalendarRefused,
)

SETMORE = "https://developer.setmore.com/api/v2"
TIMEOUT_S = 10.0
NOT_OPEN = "That time is not open. Offer the caller the next open times."
# Setmore's access token lives 604,799 seconds; it is bought again an hour
# before that, or as soon as Setmore answers 401.
TOKEN_S = 604_799
SPARE_S = 3600
_tokens: dict[str, tuple[str, float]] = {}
_locks: dict[tuple[int, str], asyncio.Lock] = {}


def _key(refresh_token: str) -> str:
    return hashlib.sha256(refresh_token.strip().encode()).hexdigest()


def _data(answer: httpx.Response) -> Any:
    try:
        body = answer.json()
    except ValueError:
        return {}
    return body.get("data", body) if isinstance(body, dict) else body


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    errors = body.get("errors") if isinstance(body, dict) else None
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return str(errors[0].get("message") or errors[0].get("code") or "")
    return ""


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _length(booking: dict[str, Any], otherwise: int) -> int:
    """How long a booking runs, in minutes."""
    start, end = booking.get("start_at"), booking.get("end_at")
    if not start or not end:
        return otherwise
    return int((_at(end) - _at(start)).total_seconds() // 60)


def _stamp(moment: datetime) -> str:
    """RFC 3339 with its offset, in whole seconds, as Setmore takes it."""
    return moment.replace(microsecond=0).isoformat()


async def access_token(client: httpx.AsyncClient, refresh_token: str) -> str:
    """The access token for a refresh token, kept until it nearly ends."""
    key = _key(refresh_token)
    kept = _tokens.get(key)
    if kept and kept[1] > time.monotonic():
        return kept[0]
    lock = _locks.setdefault((id(asyncio.get_running_loop()), key), asyncio.Lock())
    async with lock:
        kept = _tokens.get(key)
        if kept and kept[1] > time.monotonic():
            return kept[0]
        answer = await client.get(
            f"{SETMORE}/o/oauth2/token",
            params={"refreshToken": refresh_token.strip()},
            timeout=TIMEOUT_S,
        )
        data = _data(answer) if answer.status_code == 200 else {}
        got = data.get("token") if isinstance(data, dict) else None
        got = got if isinstance(got, dict) else {}
        token = got.get("access_token")
        if not token:
            said = _said(answer)
            raise CalendarRefused(
                "Setmore refused the refresh token"
                + (f": {said.rstrip('.')}." if said else ".")
            )
        life = got.get("expires_in")
        seconds = life if isinstance(life, int) and life > 0 else TOKEN_S
        _tokens[key] = (str(token), time.monotonic() + seconds - SPARE_S)
        return str(token)


def forget(refresh_token: str) -> None:
    _tokens.pop(_key(refresh_token), None)


def forget_all() -> None:
    """Drop every kept access token, so the next call buys one."""
    _tokens.clear()


@dataclass(frozen=True)
class Service:
    """A service on the account, as the agent tells a caller about it."""

    id: str
    title: str
    minutes: int
    cost: float
    currency: str
    # Who on the account does it.
    staff_ids: tuple[str, ...] = ()


Offer = Literal["book", "link", "off"]
OFFERS: tuple[Offer, ...] = ("book", "link", "off")
# The connection's value that keeps the choices made, as JSON: service id to offer.
CHOICES = "services"


def choices(values: Mapping[str, str]) -> dict[str, Offer]:
    """What was chosen for each service, by the service's id."""
    try:
        kept = json.loads(values.get(CHOICES) or "{}")
    except ValueError:
        return {}
    if not isinstance(kept, dict):
        return {}
    return {str(k): v for k, v in kept.items() if v in OFFERS}


def offer(values: Mapping[str, str], service: Service) -> Offer:
    """What an agent does with a service on a call. Until someone chooses, a
    free one is booked and a paid one is sent as the booking page, where the
    caller can pay."""
    return choices(values).get(service.id) or ("link" if service.cost else "book")


@dataclass(frozen=True)
class SetmoreCalendar:
    refresh_token: str
    staff_id: str
    service_id: str
    # The caller's Setmore customer, when an earlier booking of theirs names it.
    customer_id: str | None = None
    source: str = "setmore"

    async def request(
        self, client: httpx.AsyncClient, method: str, path: str, **kwargs: Any
    ) -> httpx.Response:
        """One request with the access token; a 401 buys a new token once."""
        for attempt in (1, 2):
            token = await access_token(client, self.refresh_token)
            answer = await client.request(
                method,
                f"{SETMORE}{path}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=TIMEOUT_S,
                **kwargs,
            )
            if answer.status_code != 401 or attempt == 2:
                return answer
            forget(self.refresh_token)
        raise AssertionError("unreachable")

    async def _service(self, client: httpx.AsyncClient) -> dict[str, Any]:
        answer = await self.request(client, "GET", f"/services/{self.service_id}")
        found = _data(answer) if answer.status_code == 200 else None
        if not isinstance(found, dict) or not found.get("account_id"):
            raise CalendarRefused("The calendar could not be read just now.")
        return found

    async def open_times(
        self, client: httpx.AsyncClient, day: date, zone: ZoneInfo
    ) -> list[datetime]:
        service = await self._service(client)
        minutes = int(service.get("duration") or 30)
        return await self._slots(client, service["account_id"], minutes, day, zone)

    async def _slots(
        self,
        client: httpx.AsyncClient,
        account_id: str,
        minutes: int,
        day: date,
        zone: ZoneInfo,
    ) -> list[datetime]:
        start = datetime.combine(day, datetime.min.time(), tzinfo=zone)
        answer = await self.request(
            client,
            "GET",
            "/slots",
            params={
                "account_id": account_id,
                "provider_id": self.staff_id,
                "duration": minutes,
                "start_at": _stamp(start),
                "end_at": _stamp(start + timedelta(days=1)),
                "timezone": str(zone),
                "slot_limit": 100,
            },
        )
        if answer.status_code != 200:
            raise CalendarRefused("The calendar could not be read just now.")
        days = (_data(answer) or {}).get("days") or {}
        return [
            _at(str(slot["start_at"])).astimezone(zone)
            for slot in days.get(day.isoformat()) or []
            if slot.get("start_at")
        ]

    async def _customer(
        self,
        client: httpx.AsyncClient,
        name: str,
        email: str | None,
        phone: str | None,
    ) -> str:
        if self.customer_id:
            return self.customer_id
        first, _, last = name.strip().partition(" ")
        body: dict[str, Any] = {"first_name": first or "Caller", "last_name": last}
        if phone:
            body["phone_numbers"] = [{"value": phone, "primary": True}]
        if email:
            body["email_addresses"] = [{"value": email, "primary": True}]
        answer = await self.request(client, "POST", "/customers", json=body)
        made = _data(answer) if answer.status_code in (200, 201) else None
        if not isinstance(made, dict) or not made.get("id"):
            raise CalendarRefused("That time could not be booked.")
        return str(made["id"])

    async def book(
        self,
        client: httpx.AsyncClient,
        *,
        start: datetime,
        zone: ZoneInfo,
        name: str,
        email: str | None,
        phone: str | None,
        title: str,
        reference: str | None = None,
    ) -> Booked:
        service = await self._service(client)
        minutes = int(service.get("duration") or 30)
        # The time may have gone since it was offered: read the day again.
        offered = await self.open_times(client, start.astimezone(zone).date(), zone)
        if not any(abs((t - start).total_seconds()) < 60 for t in offered):
            raise CalendarRefused(
                "That time was just taken. Offer the caller the next open times."
            )
        customer = await self._customer(client, name, email, phone)
        booking: dict[str, Any] = {
            "type": "APPOINTMENT",
            "account_id": service["account_id"],
            "provider_id": self.staff_id,
            "consumer_ids": [customer],
            "service_id": self.service_id,
            "start_at": _stamp(start),
            "end_at": _stamp(start + timedelta(minutes=minutes)),
            "title": title,
            "source": "ShipVoice",
        }
        if reference:
            booking["meta_data"] = {"shipvoice_call": reference}
        answer = await self.request(client, "POST", "/bookings", json=booking)
        made = _data(answer) if answer.status_code in (200, 201) else None
        if not isinstance(made, dict) or not made.get("id"):
            raise CalendarRefused("That time could not be booked.")
        return Booked(
            external_id=str(made["id"]),
            starts_at=_at(str(made.get("start_at") or _stamp(start))),
            minutes=minutes,
        )

    async def _booking(
        self, client: httpx.AsyncClient, external_id: str
    ) -> dict[str, Any]:
        answer = await self.request(client, "GET", f"/bookings/{external_id}")
        found = _data(answer) if answer.status_code == 200 else None
        if not isinstance(found, dict):
            raise CalendarRefused("The booking could not be read just now.")
        return found

    async def customer_of(
        self, client: httpx.AsyncClient, external_id: str
    ) -> str | None:
        """The Setmore customer an earlier booking was for."""
        found = await self._booking(client, external_id)
        ids = found.get("consumer_ids") or []
        return str(ids[0]) if ids else None

    async def attendance(
        self, client: httpx.AsyncClient, external_id: str
    ) -> Attendance | None:
        """Setmore reports a cancellation; its v2 API shows no no-show."""
        found = await self._booking(client, external_id)
        return "cancelled" if found.get("status") == "CANCELLED" else None

    async def _offers(
        self,
        client: httpx.AsyncClient,
        found: dict[str, Any],
        minutes: int,
        start: datetime,
        zone: ZoneInfo,
    ) -> bool:
        """Whether the booking's own staff member is open for it at a time."""
        with_them = replace(self, staff_id=str(found.get("provider_id") or ""))
        day = start.astimezone(zone).date()
        account = str(found.get("account_id") or "")
        times = await with_them._slots(client, account, minutes, day, zone)
        return any(abs((t - start).total_seconds()) < 60 for t in times)

    async def can_move(
        self,
        client: httpx.AsyncClient,
        external_id: str,
        *,
        start: datetime,
        zone: ZoneInfo,
    ) -> bool:
        """Whether a booking can move to a time: open in the staff member's
        working hours and clear of their other bookings."""
        found = await self._booking(client, external_id)
        return await self._offers(client, found, _length(found, 30), start, zone)

    async def move(
        self,
        client: httpx.AsyncClient,
        external_id: str,
        *,
        start: datetime,
        zone: ZoneInfo,
        minutes: int,
    ) -> Booked:
        """Setmore's update takes the whole booking, so it is read first. Its
        docs do not say it refuses a time that is taken, so that is read too."""
        found = await self._booking(client, external_id)
        length = _length(found, minutes)
        if not await self._offers(client, found, length, start, zone):
            raise CalendarRefused(NOT_OPEN)
        body = {
            key: found[key]
            for key in (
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
            )
            if found.get(key) is not None
        }
        body["start_at"] = _stamp(start)
        body["end_at"] = _stamp(start + timedelta(minutes=length))
        answer = await self.request(
            client, "PUT", f"/bookings/{external_id}", json=body
        )
        if answer.status_code not in (200, 201):
            raise CalendarRefused(MOVE_FAILED)
        return Booked(external_id=external_id, starts_at=start, minutes=length)

    async def cancel(self, client: httpx.AsyncClient, external_id: str) -> None:
        answer = await self.request(client, "DELETE", f"/bookings/{external_id}")
        if answer.status_code not in (200, 202, 204, 404):
            raise CalendarRefused(CANCEL_FAILED)

    async def services(
        self, client: httpx.AsyncClient, *, everyone: bool = False
    ) -> list[Service]:
        """The staff member's services, or everyone's on the account: name,
        length and price, from Setmore, page by page. Not its classes, which
        are not booked as an appointment."""
        found: list[dict[str, Any]] = []
        params: dict[str, Any] = {"limit": 100}
        if not everyone:
            params["provider_id"] = self.staff_id
        for _ in range(20):
            answer = await self.request(client, "GET", "/services", params=params)
            if answer.status_code != 200:
                raise CalendarRefused("The services could not be read just now.")
            body = answer.json()
            found += body.get("data") or []
            if not body.get("cursor"):
                break
            params["cursor"] = body["cursor"]
        return [
            Service(
                id=str(s.get("id") or ""),
                title=str(s.get("title") or ""),
                minutes=int(s.get("duration") or 0),
                cost=float(s.get("cost") or 0),
                currency=str(s.get("currency") or ""),
                staff_ids=tuple(str(p) for p in s.get("provider_ids") or []),
            )
            for s in found
            if s.get("visibility") != "UNAVAILABLE" and s.get("type") != "CLASS"
        ]

    async def bookings(
        self, client: httpx.AsyncClient, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        """Every booking of the staff member between two moments, page by page."""
        out: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(50):
            params: dict[str, Any] = {
                "start_at": _stamp(start),
                "end_at": _stamp(end),
                "limit": 100,
            }
            if cursor:
                params["cursor"] = cursor
            answer = await self.request(
                client, "GET", f"/bookings/staffs/{self.staff_id}", params=params
            )
            if answer.status_code != 200:
                raise CalendarRefused("The bookings could not be read just now.")
            body = answer.json()
            data = body.get("data")
            # The list is the data itself, or under its 'bookings'.
            page = data.get("bookings") if isinstance(data, dict) else data
            out += [b for b in page or [] if isinstance(b, dict)]
            cursor = body.get("cursor") or (
                data.get("cursor") if isinstance(data, dict) else None
            )
            if not cursor:
                break
        return out


async def staff(client: httpx.AsyncClient, refresh_token: str) -> list[dict[str, str]]:
    """Every staff member on the account, as id and name, page by page.
    Raises CalendarRefused for the token and httpx's error for the rest."""
    token = await access_token(client, refresh_token)
    out: list[dict[str, str]] = []
    params: dict[str, Any] = {"limit": 100}
    for _ in range(20):
        answer = await client.get(
            f"{SETMORE}/staff",
            params=params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT_S,
        )
        answer.raise_for_status()
        body = answer.json()
        for person in body.get("data") or []:
            name = " ".join(
                str(v) for v in (person.get("first_name"), person.get("last_name")) if v
            )
            out.append({"id": str(person.get("id") or ""), "name": name})
        if not body.get("cursor"):
            break
        params["cursor"] = body["cursor"]
    return [s for s in out if s["id"]]


async def check(client: httpx.AsyncClient, values: Mapping[str, str]) -> str | None:
    """The token, then the staff and services it reads. What agents book, such
    as "Free consult with Ada K", or None when nothing is picked yet. A key
    Setmore does not have is refused with the ones it does. Raises
    CalendarRefused."""
    token = await access_token(client, values.get("refresh_token", ""))
    headers = {"Authorization": f"Bearer {token}"}
    staff = await client.get(f"{SETMORE}/staff", headers=headers, timeout=TIMEOUT_S)
    services = await client.get(
        f"{SETMORE}/services", headers=headers, timeout=TIMEOUT_S
    )
    if staff.status_code != 200 or services.status_code != 200:
        said = _said(staff) or _said(services)
        raise CalendarRefused(
            "Setmore refused to list the staff and services"
            + (f": {said.rstrip('.')}." if said else ". Is the account on Setmore Pro?")
        )
    people = {
        str(p.get("id")): " ".join(
            v for v in (p.get("first_name"), p.get("last_name")) if v
        )
        for p in _data(staff) or []
    }
    kinds = {str(s.get("id")): str(s.get("title") or "") for s in _data(services) or []}
    wanted_staff = values.get("staff_id", "").strip()
    wanted_service = values.get("service_id", "").strip()
    if not wanted_staff and not wanted_service:
        return None
    if wanted_staff not in people:
        raise CalendarRefused(
            ("No staff member has that key" if wanted_staff else "Name the staff key")
            + ". Setmore lists: "
            + "; ".join(f"{n} ({i})" for i, n in people.items())
            + "."
        )
    if wanted_service not in kinds:
        raise CalendarRefused(
            ("No service has that key" if wanted_service else "Name the service key")
            + ". Setmore lists: "
            + "; ".join(f"{n} ({i})" for i, n in kinds.items())
            + "."
        )
    return f"{kinds[wanted_service]} with {people[wanted_staff] or 'that staff member'}"

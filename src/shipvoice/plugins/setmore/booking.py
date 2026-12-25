"""Setmore behind ShipVoice's Booking capability: one staff member's one free
service, booked on the account's refresh token.

'calendar' gives the SetmoreCalendar behind a session, for what only Setmore
does: the staff member's services with prices, the bookings made on
Setmore's own page, and the customer an earlier booking was for.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

from shipvoice.plugins.setmore.api import (
    SetmoreCalendar,
    access_token,
    forget,
    forget_all,
    offer,
    staff,
)
from shipvoice.sdk.plugins import Session
from shipvoice.sdk.plugins.booking import Attendance, Booked


class SetmoreBooking:
    # Buying and dropping the access token, for the team calendar's factory.
    access_token = staticmethod(access_token)
    forget = staticmethod(forget)
    forget_all = staticmethod(forget_all)
    staff = staticmethod(staff)
    # What an agent does with a service on a call: book, link or off.
    offer = staticmethod(offer)

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=(values.get("refresh_token") or "").strip(),
            extra={
                "staff_id": (values.get("staff_id") or "").strip(),
                "service_id": (values.get("service_id") or "").strip(),
                "customer_id": (values.get("customer_id") or "").strip(),
            },
        )

    def ready(self, values: Mapping[str, str]) -> bool:
        return all(
            (values.get(name) or "").strip()
            for name in ("refresh_token", "staff_id", "service_id")
        )

    def calendar(self, values: Mapping[str, str]) -> SetmoreCalendar | None:
        """The staff member's calendar on these values, or None when they do
        not name one."""
        if not self.ready(values):
            return None
        return SetmoreCalendar(
            values["refresh_token"].strip(),
            values["staff_id"].strip(),
            values["service_id"].strip(),
        )

    def _of(self, s: Session) -> SetmoreCalendar:
        made = SetmoreCalendar(s.token, s.extra["staff_id"], s.extra["service_id"])
        customer = s.extra.get("customer_id")
        return replace(made, customer_id=customer) if customer else made

    async def open_times(
        self, client: httpx.AsyncClient, s: Session, day: date, zone: ZoneInfo
    ) -> list[datetime]:
        return await self._of(s).open_times(client, day, zone)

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
        return await self._of(s).book(
            client,
            start=start,
            zone=zone,
            name=name,
            email=email,
            phone=phone,
            title=title,
            reference=reference,
        )

    async def attendance(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> Attendance | None:
        return await self._of(s).attendance(client, external_id)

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
        return await self._of(s).move(
            client, external_id, start=start, zone=zone, minutes=minutes
        )

    async def cancel(
        self, client: httpx.AsyncClient, s: Session, external_id: str
    ) -> None:
        await self._of(s).cancel(client, external_id)

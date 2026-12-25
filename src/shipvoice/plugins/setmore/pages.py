"""Setmore's console page: what agents do with each of the account's services,
and the booking page they send. Both live in the connection's own values,
where the calendar already reads them."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from shipvoice.plugins.setmore.api import (
    CHOICES,
    OFFERS,
    Service,
    SetmoreCalendar,
    choices,
    offer,
    staff,
)
from shipvoice.sdk.plugins import Context, RouteRequest
from shipvoice.sdk.plugins.booking import CalendarRefused

BOOKING_PAGE = "booking_link"


class Refused(ValueError):
    """A change the page cannot make, in words for the person who asked."""


async def _read(ctx: Context) -> tuple[dict[str, str], list[Service]]:
    """The account's staff by id, and its services, live. Raises Refused."""
    token = (ctx.values.get("refresh_token") or "").strip()
    try:
        people = await staff(ctx.http, token)
        services = await SetmoreCalendar(token, "", "").services(
            ctx.http, everyone=True
        )
    except CalendarRefused as refused:
        raise Refused(str(refused)) from refused
    except httpx.HTTPError as error:
        raise Refused(f"Could not read Setmore ({type(error).__name__}).") from error
    return {p["id"]: p["name"] for p in people}, services


async def _shown(ctx: Context, refused: str | None = None) -> dict[str, Any]:
    page = (ctx.values.get(BOOKING_PAGE) or "").strip()
    listed: list[dict[str, Any]] = []
    problem: str | None = None
    try:
        people, services = await _read(ctx)
    except Refused as error:
        problem = str(error)
    else:
        listed = [
            {
                "id": s.id,
                "title": s.title,
                "minutes": s.minutes,
                "cost": s.cost,
                "currency": s.currency,
                "people": [people[p] for p in s.staff_ids if p in people],
                "offer": offer(ctx.values, s),
            }
            for s in services
        ]
        if not listed:
            problem = "Setmore has no services yet. Add one there first."
        elif not page and any(s["offer"] == "link" for s in listed):
            problem = "Add your booking page, so agents have a link to send."
    return {
        "services": listed,
        "booking_page": page,
        "problem": problem,
        "refused": refused,
    }


async def settings(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Every service with what agents do with it, and the booking page."""
    return await _shown(ctx)


def _page(asked: Any) -> str:
    page = str(asked or "").strip()
    parts = urlsplit(page)
    if page and (parts.scheme != "https" or not parts.hostname):
        raise Refused("Paste the page's whole address, starting with https://.")
    return page


async def _chosen(ctx: Context, asked: Any) -> str:
    """The choices kept, with this one made. One for a service Setmore no
    longer has is dropped."""
    asked = asked if isinstance(asked, Mapping) else {}
    known = {s.id for s in (await _read(ctx))[1]}
    if asked.get("id") not in known:
        raise Refused("Setmore no longer has this service.")
    if asked.get("offer") not in OFFERS:
        raise Refused("Pick what agents do with this service.")
    kept = {k: v for k, v in choices(ctx.values).items() if k in known}
    return json.dumps({**kept, asked["id"]: asked["offer"]}, sort_keys=True)


async def save(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Change one or both: 'service' (its 'id' and an 'offer': book, link or
    off) and 'booking_page' (an https address, or empty for none). A change
    that cannot be made is said in 'refused', and nothing is saved."""
    body = request.body if isinstance(request.body, Mapping) else {}
    changes: dict[str, str] = {}
    try:
        if "service" in body:
            changes[CHOICES] = await _chosen(ctx, body["service"])
        if "booking_page" in body:
            changes[BOOKING_PAGE] = _page(body["booking_page"])
    except ValueError as refused:
        return await _shown(ctx, str(refused))
    if changes:
        await ctx.host.save_values(changes)
    return await _shown(ctx)

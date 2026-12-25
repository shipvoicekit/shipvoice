"""Setmore's console page: what agents book on a call, and the page they send
for a paid consult. Both live in the connection's own values, where the
calendar already reads them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from shipvoice.plugins.setmore.api import ConsultType, SetmoreCalendar, staff
from shipvoice.sdk.plugins import Context, RouteRequest
from shipvoice.sdk.plugins.booking import CalendarRefused

STAFF = "staff_id"
SERVICE = "service_id"
PAID_PAGE = "booking_link"


class Refused(ValueError):
    """A change the page cannot make, in words for the person who asked."""


def _value(ctx: Context, name: str) -> str:
    return (ctx.values.get(name) or "").strip()


async def _read(ctx: Context) -> tuple[list[dict[str, str]], list[ConsultType]]:
    """The account's staff and services, live. Raises Refused."""
    token = _value(ctx, "refresh_token")
    try:
        people = await staff(ctx.http, token)
        kinds = await SetmoreCalendar(token, "", "").consult_types(
            ctx.http, everyone=True
        )
    except CalendarRefused as refused:
        raise Refused(str(refused)) from refused
    except httpx.HTTPError as error:
        raise Refused(f"Could not read Setmore ({type(error).__name__}).") from error
    return people, kinds


def _picked(ctx: Context) -> tuple[str, str] | None:
    person, service = _value(ctx, STAFF), _value(ctx, SERVICE)
    return (person, service) if person and service else None


def _offered(
    people: list[dict[str, str]], kinds: list[ConsultType]
) -> list[dict[str, Any]]:
    """Each staff member with the free consults they do. A paid one is not
    booked on a call: the caller pays on Setmore's own page."""
    listed = [
        {
            "id": person["id"],
            "name": person["name"],
            "consults": [
                {"id": k.id, "title": k.title}
                for k in kinds
                if not k.cost and person["id"] in k.staff_ids
            ],
        }
        for person in people
    ]
    return [person for person in listed if person["consults"]]


def _has(people: list[dict[str, Any]], picked: tuple[str, str]) -> bool:
    return any(
        (person["id"], consult["id"]) == picked
        for person in people
        for consult in person["consults"]
    )


async def _shown(ctx: Context, refused: str | None = None) -> dict[str, Any]:
    people: list[dict[str, Any]] = []
    problem: str | None = None
    picked = _picked(ctx)
    try:
        people = _offered(*await _read(ctx))
    except Refused as error:
        problem = str(error)
    else:
        if not people:
            problem = "No one in Setmore has a free consult for agents to book."
        elif picked and not _has(people, picked):
            problem = "Setmore no longer has the consult agents book. Pick another."
            picked = None
    return {
        "consult": {"staff": picked[0], "service": picked[1]} if picked else None,
        "people": people,
        "paid_page": _value(ctx, PAID_PAGE),
        "problem": problem,
        "refused": refused,
    }


async def settings(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The settings as they stand, with the consults there are to pick from."""
    return await _shown(ctx)


def _page(asked: Any) -> str:
    page = str(asked or "").strip()
    parts = urlsplit(page)
    if page and (parts.scheme != "https" or not parts.hostname):
        raise Refused("Paste the page's whole address, starting with https://.")
    return page


async def save(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Change one or both: 'consult' (its 'staff' and 'service') and
    'paid_page' (an https address, or empty for none). A change that cannot be
    made is said in 'refused', and nothing is saved."""
    body = request.body if isinstance(request.body, Mapping) else {}
    changes: dict[str, str] = {}
    try:
        if "consult" in body:
            asked = body["consult"] if isinstance(body["consult"], Mapping) else {}
            picked = (str(asked.get("staff") or ""), str(asked.get("service") or ""))
            if not _has(_offered(*await _read(ctx)), picked):
                raise Refused("Setmore has no such free consult.")
            changes |= {STAFF: picked[0], SERVICE: picked[1]}
        if "paid_page" in body:
            changes[PAID_PAGE] = _page(body["paid_page"])
    except (Refused, ValueError) as refused:
        return await _shown(ctx, str(refused))
    if changes:
        await ctx.host.save_values(changes)
    return await _shown(ctx)

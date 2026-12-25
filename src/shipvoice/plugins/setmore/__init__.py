"""Setmore for ShipVoice: agents book, move and cancel the caller's
appointment ('booking'), and each staff member's calendar shows as a team
member's own ('team_calendar').

ShipVoice reaches Setmore only through those capabilities; this package
names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.setmore import pages
from shipvoice.plugins.setmore.api import Service, SetmoreCalendar, check
from shipvoice.plugins.setmore.booking import SetmoreBooking
from shipvoice.plugins.setmore.team import team_calendar
from shipvoice.sdk.plugins import Field, Integration, Outcome, Route
from shipvoice.sdk.plugins.booking import CalendarRefused
from shipvoice.sdk.version import __version__

BOOKING = SetmoreBooking()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Setmore's token, and the staff member and service named, when they are."""
    try:
        books = await check(client, values)
    except CalendarRefused as refused:
        return Outcome(False, str(refused))
    except httpx.HTTPError as error:
        return Outcome(
            False,
            f"Could not reach Setmore ({type(error).__name__}). Check the address "
            "and that this server can reach the internet, then test again.",
        )
    said = f" Agents book {books}." if books else ""
    return Outcome(True, f"Setmore knows this token.{said}")


plugin = Integration(
    id="setmore",
    name="Setmore",
    category="Calendar",
    source="Setmore, which emails it to the account's owner",
    sign_in="Refresh token",
    does="Book, move and cancel the caller's appointment, and send the booking page.",
    fields=(
        Field(
            "refresh_token",
            "Refresh token",
            secret=True,
            hint="On Setmore Pro, write to api@setmore.com from the account's email. Setmore emails it back.",
        ),
        # One staff member's one service, for an agent outside ShipVoice Pro.
        Field("staff_id", "Staff key", required=False, shown=False),
        Field("service_id", "Service key", required=False, shown=False),
        # The page's settings (pages.py), off the connect form.
        Field(
            "services", "What agents do with each service", required=False, shown=False
        ),
        Field("booking_link", "Booking page", required=False, shown=False),
    ),
    test=test,
    routes=(
        Route("GET", "/settings", pages.settings),
        Route("POST", "/settings", pages.save, access="write"),
    ),
    booking=BOOKING,
    team_calendar=team_calendar,
)

__all__ = [
    "BOOKING",
    "Service",
    "SetmoreBooking",
    "SetmoreCalendar",
    "__version__",
    "plugin",
    "team_calendar",
]

"""Setmore for ShipVoice: agents book, move and cancel the caller's
appointment ('booking'), and each staff member's calendar shows as a team
member's own ('team_calendar').

ShipVoice reaches Setmore only through those capabilities; this package
names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.setmore.api import ConsultType, SetmoreCalendar, check
from shipvoice.plugins.setmore.booking import SetmoreBooking
from shipvoice.plugins.setmore.team import team_calendar
from shipvoice.sdk.plugins import Field, Integration, Outcome
from shipvoice.sdk.plugins.booking import CalendarRefused
from shipvoice.sdk.version import __version__

BOOKING = SetmoreBooking()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Setmore's token, and the staff member and service it names."""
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
    return Outcome(
        True, f"Setmore knows this token. Agents book {books}.", detail=books
    )


plugin = Integration(
    id="setmore",
    name="Setmore",
    category="Calendar",
    source="Setmore, which emails it to the account's owner",
    sign_in="Refresh token",
    does="Book, move and cancel the caller's appointment, and send the paid consult's page.",
    fields=(
        Field(
            "refresh_token",
            "Refresh token",
            secret=True,
            hint="On Setmore Pro, write to api@setmore.com from the account's email. Setmore emails it back.",
        ),
        Field(
            "staff_id",
            "Staff key",
            required=False,
            hint="The person agents book with. Leave it empty to see the list.",
        ),
        Field(
            "service_id",
            "Service key",
            required=False,
            hint="The free consult agents book. Leave it empty to see the list.",
        ),
        Field(
            "booking_link",
            "Paid consult page",
            required=False,
            placeholder="https://....setmore.com/...",
            hint="The page agents send for a paid consult.",
        ),
    ),
    test=test,
    booking=BOOKING,
    team_calendar=team_calendar,
)

__all__ = [
    "BOOKING",
    "ConsultType",
    "SetmoreBooking",
    "SetmoreCalendar",
    "__version__",
    "plugin",
    "team_calendar",
]

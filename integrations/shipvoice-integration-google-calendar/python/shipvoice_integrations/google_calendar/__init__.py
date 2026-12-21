"""Google Calendar for ShipVoice: each team member's own calendar
('team_calendar'), and the client's calendar an agent books callers in
('booking').

The host signs people in with Google; this package gets the access token and
never sees the sign-in. It names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice_integrations.google_calendar.booking import (
    GOOGLE,
    TIMEOUT_S,
    GoogleBooking,
)
from shipvoice_integrations.google_calendar.team import team_calendar
from shipvoice_integrations.google_calendar.version import __version__
from shipvoice_sdk.integrations import Integration, Outcome

BOOKING = GoogleBooking()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The primary calendar, read with the signed-in person's access token."""
    token = (values.get("access_token") or "").strip()
    if not token:
        return Outcome(False, "Sign in with Google first.")
    try:
        answer = await client.get(
            f"{GOOGLE}/users/me/calendarList/primary",
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError:
        return Outcome(False, "Could not reach Google. Try again in a moment.")
    if answer.status_code in (401, 403):
        return Outcome(False, "Google refused this sign-in. Sign in with Google again.")
    if answer.status_code != 200:
        return Outcome(
            False, f"Google answered {answer.status_code}. Try again in a moment."
        )
    name = str(answer.json().get("summary") or "the primary calendar")
    return Outcome(True, f"Google Calendar reads {name}.", name)


plugin = Integration(
    id="google_calendar",
    name="Google Calendar",
    category="Calendar",
    source="Google, with each person's own sign-in",
    sign_in="Sign in with Google",
    does="Each person on the team connects their own calendar; agents book "
    "on the calendar of the person the caller asks for.",
    test=test,
    booking=BOOKING,
    team_calendar=team_calendar,
)

__all__ = ["BOOKING", "GoogleBooking", "__version__", "plugin", "team_calendar"]

"""Cal.com for ShipVoice: an agent offers the caller open times and books,
moves and cancels their booking in the client's own Cal.com.

ShipVoice reaches Cal.com through the capability on 'booking' (Booking);
this package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice.integrations.calcom.booking import (
    CALCOM,
    TIMEOUT_S,
    CalComBooking,
    headers,
)
from shipvoice.integrations.calcom.version import __version__
from shipvoice.sdk.integrations import Field, Integration, Outcome

BOOKING = CalComBooking()
FIX = "Make a key in Cal.com under Settings, Developer, API keys, and paste it whole."


def _said(answer: httpx.Response) -> str:
    try:
        body: Any = answer.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "")
    for key in ("message", "detail", "error"):
        if isinstance(body.get(key), str):
            return str(body[key])
    return ""


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Cal.com's own profile, read with the key. v2 needs its version header."""
    try:
        answer = await client.get(
            f"{CALCOM}/me",
            headers=headers(values.get("api_key") or "", "2024-08-13"),
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError as error:
        return Outcome(
            False,
            f"Could not reach Cal.com ({type(error).__name__}). Check the address"
            " and that this server can reach the internet, then test again.",
        )
    if answer.status_code != 200:
        said = _said(answer)
        words = f"Cal.com refused these details ({answer.status_code})"
        words += f": {said.rstrip('.')}." if said else "."
        return Outcome(False, f"{words} {FIX}")
    event = (values.get("event_type_id") or "").strip()
    if event and not event.isdigit():
        return Outcome(False, "The event type ID is the number in the event's address.")
    data = answer.json().get("data") or {}
    who = data.get("email") or data.get("username") or data.get("name")
    return Outcome(
        True, f"Cal.com knows this key: {who}." if who else "Cal.com knows this key."
    )


plugin = Integration(
    id="calcom",
    name="Cal.com",
    category="Calendar",
    source="Cal.com, under Settings, Developer, API keys",
    sign_in="API key",
    does="Book the time the caller agreed to, and confirm it out loud.",
    fields=(
        Field("api_key", "API key", secret=True, placeholder="cal_live_..."),
        Field(
            "event_type_id",
            "Event type ID",
            placeholder="123456",
            hint="The event agents book: open it in Cal.com, the number in its address.",
        ),
    ),
    test=test,
    booking=BOOKING,
)

__all__ = ["BOOKING", "CalComBooking", "__version__", "plugin"]

"""Google Calendar's booking tools in a plain LiveKit Agents agent, with no ShipVoice:
the access token from the agent's own Google sign-in, Google stood in for at
the network."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.google_calendar import plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.google_calendar.test_google_calendar import ACCESS, Google


def _tools(google: Google) -> dict[str, RawFunctionTool]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(google))
    found = tools(
        plugin, {"access_token": ACCESS}, zone="America/Toronto", client=client
    )
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def _next_weekday() -> str:
    day = datetime.now(UTC).date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.isoformat()


def test_a_livekit_agent_offers_open_times_and_books_one_on_google():
    google = Google()
    found = _tools(google)
    assert "book_appointment" in found and "find_free_slots" in found

    offered = _say(found["find_free_slots"], person="owner", date=_next_weekday())
    start = re.findall(r"\(start ([0-9T:-]+)\)", offered)[0]
    booked = _say(
        found["book_appointment"],
        person="owner",
        start=start,
        name="Ana",
        email="ana@example.com",
        phone="+15555550188",
    )

    assert booked.startswith("Booked for ")
    (event,) = google.events.values()
    assert "Ana" in str(event)


def test_without_a_sign_in_the_agent_is_told_to_take_a_message():
    found = {t.info.name: t for t in tools(plugin, {})}
    assert (
        _say(found["find_free_slots"], person="owner")
        == "No calendar is connected. Offer to take a message instead."
    )

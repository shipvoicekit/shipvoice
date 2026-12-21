"""Google Calendar's booking tools in a plain Pipecat bot, with no ShipVoice:
the access token from the bot's own Google sign-in, Google stood in for at
the network."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams
from shipvoice.integrations.google_calendar import plugin
from shipvoice.sdk.pipecat import tools
from tests.test_google_calendar import ACCESS, Google


def _tools(google: Google) -> dict[str, FunctionSchema]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(google))
    found = tools(
        plugin, {"access_token": ACCESS}, zone="America/Toronto", client=client
    )
    return {t.name: t for t in found}


def _say(tool: FunctionSchema, **arguments: Any) -> str:
    said: list[Any] = []

    async def answered(result: Any, *, properties: Any = None) -> None:
        said.append(result)

    async def go() -> None:
        assert tool.handler is not None
        await tool.handler(
            FunctionCallParams(
                function_name=tool.name,
                tool_call_id="call-1",
                arguments=arguments,
                llm=None,  # type: ignore[arg-type]
                pipeline_worker=None,  # type: ignore[arg-type]
                context=LLMContext(),
                result_callback=answered,
            )
        )

    asyncio.run(go())
    (answer,) = said
    return str(answer)


def _next_weekday() -> str:
    day = datetime.now(UTC).date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.isoformat()


def test_a_pipecat_bot_offers_open_times_and_books_one_on_google():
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


def test_without_a_sign_in_the_bot_is_told_to_take_a_message():
    found = {t.name: t for t in tools(plugin, {})}
    assert (
        _say(found["find_free_slots"], person="owner")
        == "No calendar is connected. Offer to take a message instead."
    )

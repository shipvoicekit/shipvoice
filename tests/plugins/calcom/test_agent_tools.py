"""Cal.com's agent tools in a plain LiveKit Agents agent, with no ShipVoice:
the keys from the environment, Cal.com stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.calcom import plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.calcom.test_calcom import EVENT, KEY, CalCom

ZONE = "America/Toronto"


def _tools(cal: CalCom, monkeypatch: pytest.MonkeyPatch) -> dict[str, RawFunctionTool]:
    monkeypatch.setenv("SHIPVOICE_CALCOM_API_KEY", KEY)
    monkeypatch.setenv("SHIPVOICE_CALCOM_EVENT_TYPE_ID", EVENT)
    client = httpx.AsyncClient(transport=httpx.MockTransport(cal))
    return {t.info.name: t for t in tools(plugin, zone=ZONE, client=client)}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    # As LiveKit runs a tool the model called: its arguments as JSON.
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def _tomorrow() -> str:
    return (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%d")


def test_a_livekit_agent_gets_the_six_booking_tools_from_the_environment(monkeypatch):
    found = _tools(CalCom(), monkeypatch)
    assert sorted(found) == [
        "book_appointment",
        "cancel_appointment",
        "find_appointment",
        "find_free_slots",
        "list_people",
        "move_appointment",
    ]
    assert found["book_appointment"].info.raw_schema["parameters"]["required"] == [
        "person",
        "start",
        "name",
    ]
    assert _say(found["list_people"]) == "One calendar, Cal.com's: use person 'owner'."


def test_the_agent_offers_open_times_books_one_and_finds_it_again(monkeypatch):
    cal = CalCom()
    found = _tools(cal, monkeypatch)
    day = _tomorrow()

    offered = _say(found["find_free_slots"], person="owner", date=day)
    assert "9:00 AM" in offered and f"(start {day}T09:00)" in offered
    assert offered.endswith("Never read the start aloud.")

    booked = _say(
        found["book_appointment"],
        person="owner",
        start=f"{day}T09:00",
        name="Ada Lovelace",
        email="ada@example.com",
        phone="+14165550142",
    )
    assert booked.startswith("Booked for ") and "at 9:00 AM" in booked
    assert cal.booked[0]["attendee"]["name"] == "Ada Lovelace"

    upcoming = _say(found["find_appointment"], phone="+14165550142")
    assert "(appointment_id a1)" in upcoming

    gone = _say(found["cancel_appointment"], appointment_id="a1")
    assert gone.startswith("Cancelled the booking on ") and gone.endswith(
        "Tell the caller."
    )
    assert _say(found["find_appointment"], phone="+14165550142").startswith(
        "No upcoming booking like that."
    )


def test_without_keys_the_agent_is_told_to_take_a_message(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_CALCOM_API_KEY", raising=False)
    monkeypatch.delenv("SHIPVOICE_CALCOM_EVENT_TYPE_ID", raising=False)
    found = {t.info.name: t for t in tools(plugin)}
    assert (
        _say(found["find_free_slots"], person="owner")
        == "No calendar is connected. Offer to take a message instead."
    )


def test_a_time_given_wrong_is_answered_with_the_shape_to_use(monkeypatch):
    found = _tools(CalCom(), monkeypatch)
    said = _say(
        found["book_appointment"], person="owner", start="tomorrow 9", name="Ada"
    )
    assert said == "Give start as YYYY-MM-DDTHH:MM, for example 2026-12-14T14:30."

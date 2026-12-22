"""Setmore's booking tools in a plain LiveKit Agents agent, with no ShipVoice:
the keys from the environment, Setmore stood in for at the network."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.setmore import BOOKING, plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.setmore.test_setmore import VALUES, Setmore


@pytest.fixture(autouse=True)
def _fresh_tokens() -> None:
    BOOKING.forget_all()


def _tools(
    vendor: Setmore, monkeypatch: pytest.MonkeyPatch
) -> dict[str, RawFunctionTool]:
    for name, value in VALUES.items():
        monkeypatch.setenv(f"SHIPVOICE_SETMORE_{name.upper()}", value)
    client = httpx.AsyncClient(transport=httpx.MockTransport(vendor))
    found = tools(plugin, zone="America/Toronto", client=client)
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def test_a_livekit_agent_books_the_free_consult_on_setmore(monkeypatch):
    vendor = Setmore()
    found = _tools(vendor, monkeypatch)
    assert sorted(found) == [
        "book_appointment",
        "cancel_appointment",
        "find_appointment",
        "find_free_slots",
        "list_people",
        "move_appointment",
    ]
    day = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%d")

    offered = _say(found["find_free_slots"], person="owner", date=day)
    (start,) = re.findall(r"\(start ([0-9T:-]+)\)", offered)
    booked = _say(
        found["book_appointment"],
        person="owner",
        start=start,
        name="Ana Diaz",
        phone="+14165550142",
    )

    assert booked.startswith("Booked for ")
    (customer,) = vendor.customers.values()
    assert (customer["first_name"], customer["last_name"]) == ("Ana", "Diaz")

"""Twilio's texting tools in a plain LiveKit Agents agent, with no ShipVoice:
the keys and sending number from the environment, Twilio stood in for at the
network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.twilio import plugin
from shipvoice.sdk.livekit import tools
from shipvoice.sdk.tools import Call
from tests.plugins.twilio.test_twilio import KEY, Account

CALLER = "+14165550142"


class Texting(Account):
    """The account's Messages: texts sent, and each one's status."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/Messages.json") and request.method == "POST":
            self.texts.append(dict(httpx.QueryParams(request.content.decode())))
            return httpx.Response(201, json={"sid": f"SM{len(self.texts)}"})
        if "/Messages/SM" in path:
            return httpx.Response(200, json={"status": "delivered", "error_code": None})
        return super().__call__(request)


def _tools(
    account: Account, monkeypatch: pytest.MonkeyPatch
) -> dict[str, RawFunctionTool]:
    for name, value in KEY.items():
        monkeypatch.setenv(f"SHIPVOICE_TWILIO_{name.upper()}", value)
    monkeypatch.setenv("SHIPVOICE_TWILIO_FROM_NUMBER", "+14155550100")
    client = httpx.AsyncClient(transport=httpx.MockTransport(account))
    found = tools(plugin, call=lambda _context: Call(caller=CALLER), client=client)
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def test_a_livekit_agent_texts_the_caller_and_hears_it_arrived(monkeypatch):
    account = Texting()
    found = _tools(account, monkeypatch)
    assert sorted(found) == ["get_message_status", "send_sms"]

    said = _say(found["send_sms"], body="Our address is 12 King St.")
    assert said == (
        "Texted the caller. Tell the caller it is on its way."
        " Its ID is SM1, for get_message_status."
    )
    assert account.texts == [
        {"From": "+14155550100", "To": CALLER, "Body": "Our address is 12 King St."}
    ]
    assert _say(found["get_message_status"], message_sid="SM1") == (
        "The text was delivered. Ask the caller whether they have it."
    )
    assert _say(found["get_message_status"], message_sid="SM99") == (
        "That is not a text this call sent."
    )


def test_one_call_texts_at_most_two_numbers(monkeypatch):
    found = _tools(Texting(), monkeypatch)
    _say(found["send_sms"], body="a")
    _say(found["send_sms"], body="b", to="+14165550100")
    assert _say(found["send_sms"], body="c", to="+14165550111") == (
        "This call has texted all the numbers it may. Offer to email it instead."
    )


def test_without_a_sending_number_the_agent_offers_email(monkeypatch):
    found = _tools(Texting(), monkeypatch)
    monkeypatch.delenv("SHIPVOICE_TWILIO_FROM_NUMBER")
    assert _say(found["send_sms"], body="a") == (
        "Texts cannot be sent on this call. Offer to email it instead."
    )


class Slow(Texting):
    """Twilio taking a moment to answer, so texts asked for at once overlap."""

    async def __call__(self, request: httpx.Request) -> httpx.Response:  # type: ignore[override]
        await asyncio.sleep(0.01)
        return super().__call__(request)


def test_texts_sent_at_once_stay_within_the_limit(monkeypatch):
    account = Slow()
    send = _tools(account, monkeypatch)["send_sms"]

    async def at_once() -> list[str]:
        async def one() -> str:
            args, kwargs = prepare_function_arguments(
                fnc=send, json_arguments=json.dumps({"body": "Hello"})
            )
            said: str = await send(*args, **kwargs)
            return said

        return await asyncio.gather(*(one() for _ in range(6)))

    said = asyncio.run(at_once())
    assert len(account.texts) == 3
    assert sum("all the texts it may" in s for s in said) == 3

"""Twilio through ShipVoice's carrier capability, against Twilio's REST API
stood in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import httpx
import pytest
from shipvoice.integrations.twilio import Twilio, plugin, twilio_login
from shipvoice.integrations.twilio import test as check_values
from shipvoice.sdk.integrations import Carrier, CarrierRefused, Offer
from shipvoice.sdk.integrations.testing import load_integration

# Built here, so no scanner reads a made-up value as a real account.
SID = "AC" + "0" * 32
KEY = {"account_sid": SID, "api_key_sid": "SKkey", "api_key_secret": "secret"}
TOKEN = {"account_sid": SID, "auth_token": "token"}


def _login(request: httpx.Request) -> tuple[str, str]:
    raw = request.headers["authorization"].removeprefix("Basic ")
    user, _, password = base64.b64decode(raw).decode().partition(":")
    return user, password


class Account:
    """Twilio's REST API for one account, with a Restricted key that cannot
    reach Verify."""

    def __init__(self, restricted: bool = False) -> None:
        self.restricted = restricted
        self.bought: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if _login(request) not in (("SKkey", "secret"), (SID, "token")):
            return httpx.Response(401, json={"message": "Authenticate"})
        if path.endswith("/IncomingPhoneNumbers.json") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "incoming_phone_numbers": [
                        {
                            "phone_number": "+14155550100",
                            "friendly_name": "Front desk",
                            "capabilities": {"voice": True, "sms": True},
                            "trunk_sid": "TK1",
                        },
                        {
                            "phone_number": "+18005550199",
                            "capabilities": {"voice": True},
                        },
                    ]
                },
            )
        if path.endswith("/IncomingPhoneNumbers.json"):
            number = dict(httpx.QueryParams(request.content.decode()))["PhoneNumber"]
            if number.startswith("+44"):
                return httpx.Response(400, json={"code": 21631, "message": "Address"})
            self.bought.append(number)
            return httpx.Response(201, json={"phone_number": number, "sid": "PN9"})
        if "pricing.twilio.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "price_unit": "usd",
                    "phone_number_prices": [
                        {"number_type": "local", "current_price": "1.15"},
                        {"number_type": "toll free", "current_price": "2.15"},
                    ],
                },
            )
        if "verify.twilio.com" in str(request.url) and self.restricted:
            return httpx.Response(403, json={"message": "Forbidden"})
        if path.endswith(f"{SID}.json"):
            return httpx.Response(
                200, json={"friendly_name": "Kai's clinic", "status": "active"}
            )
        return httpx.Response(200, json={})


def _run(account: Account, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(account)) as c:
            return await body(c)

    return asyncio.run(go())


def test_the_plugin_loads_as_a_carrier_a_client_may_connect_twice():
    assert load_integration("twilio") is plugin
    assert isinstance(plugin.carrier(), Carrier) and plugin.multiple


def test_an_api_key_is_preferred_over_the_auth_token():
    assert twilio_login({**TOKEN, **KEY}) == ("SKkey", "secret")
    assert twilio_login(TOKEN) == (SID, "token")


def test_the_account_numbers_say_their_type_trunk_and_price():
    owned = _run(Account(), lambda c: Twilio().numbers(c, KEY))
    local, toll_free = owned
    assert (local.type, local.trunk, local.points, local.monthly_price) == (
        "local",
        "TK1",
        "sip",
        "1.15",
    )
    assert toll_free.type == "toll_free" and toll_free.points == "none"


def test_a_number_that_needs_an_address_says_so_in_plain_words():
    account = Account()
    offer = Offer(
        "+442071838750", "GB", "local", "London", True, False, False, None, None
    )
    with pytest.raises(CarrierRefused, match="address on file"):
        _run(account, lambda c: Twilio().buy(c, TOKEN, offer))
    ok = Offer("+14155550123", "US", "local", "", True, True, False, None, None)
    assert _run(account, lambda c: Twilio().buy(c, TOKEN, ok)).carrier_id == "PN9"
    assert account.bought == ["+14155550123"]


def test_the_test_names_the_account_and_what_a_restricted_key_cannot_reach():
    found = _run(Account(restricted=True), lambda c: check_values(c, KEY))
    assert found.ok and "Kai's clinic" in found.message
    assert "cannot reach verify" in found.message
    assert found.detail == "2 numbers"


def test_a_wrong_secret_is_refused_with_the_fix():
    wrong = {**KEY, "api_key_secret": "nope"}
    found = _run(Account(), lambda c: check_values(c, wrong))
    assert not found.ok and "API key SID" in found.message

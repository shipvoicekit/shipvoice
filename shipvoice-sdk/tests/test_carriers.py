"""An integration carries a client's phone numbers: a factory for an object
with the Carrier methods, on Integration.carrier."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice.sdk.integrations import (
    Bought,
    Carrier,
    Integration,
    Number,
    Offer,
    Outcome,
    Search,
    Signed,
    TrustStep,
)


class Fake:
    async def numbers(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> list[Number]:
        return [Number("+15550100", "Main", "US", "local", True, True, False, "sip")]

    async def search(
        self, client: Any, values: Mapping[str, str], query: Search
    ) -> list[Offer]:
        return []

    async def quote(
        self, client: Any, values: Mapping[str, str], offer: Offer
    ) -> Offer | None:
        return offer

    async def buy(self, client: Any, values: Mapping[str, str], offer: Offer) -> Bought:
        return Bought(offer.number, "PN1", "active")

    async def reputation(
        self, client: Any, values: Mapping[str, str], number: str
    ) -> list[TrustStep]:
        return [
            TrustStep("cnam", "Caller name", "missing", "https://example.com", "Why")
        ]

    async def outbound(
        self, client: Any, values: Mapping[str, str], **kw: Any
    ) -> list[Signed] | None:
        return None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_a_carrier_factory_and_more_than_one_account_ride_on_the_integration():
    plugin = Integration(
        id="phones", name="Phones", test=_ok, carrier=Fake, multiple=True
    )
    carrier = plugin.carrier()
    assert isinstance(carrier, Carrier) and plugin.multiple
    owned = asyncio.run(carrier.numbers(httpx.AsyncClient(), {}))
    assert owned[0].points == "sip"


def test_an_integration_is_one_account_unless_it_says_more_and_x_is_an_id():
    assert Integration(id="phones", name="Phones", test=_ok).multiple is False
    assert Integration(id="x", name="X", test=_ok).id == "x"

"""An integration offers a market: an object with the Market methods, on
Integration.market, the way outreach sits on Integration.outreach."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.integrations import (
    PEOPLE,
    USES,
    Integration,
    Market,
    MarketTool,
    Outcome,
    Paid,
    Session,
)


class Fake:
    uses: Mapping[str, str] = {PEOPLE: "people.search"}

    async def open(self, client: Any, values: Any) -> Session:
        return Session(token=values["token"])

    async def catalog(self, client: Any) -> list[MarketTool]:
        return [MarketTool("people.search", "People search", price_usd=0.01)]

    async def balance(self, client: Any, s: Session) -> float | None:
        return 3.5

    async def call(
        self,
        client: Any,
        s: Session,
        tool: str,
        given: Mapping[str, Any],
        *,
        max_usd: float,
        label: str = "",
    ) -> Paid:
        return Paid(True, {"people": []}, cost_usd=0.01)

    def read(self, use: str, output: Any) -> Any:
        return list(output.get("people") or [])


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_market_methods_is_a_market_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Market)
    assert Integration(id="market", name="Market", test=_ok, market=fake).market is fake
    assert Integration(id="market", name="Market", test=_ok).market is None


def test_every_use_a_market_may_serve_is_named_once():
    assert len(USES) == len(set(USES)) and PEOPLE in USES

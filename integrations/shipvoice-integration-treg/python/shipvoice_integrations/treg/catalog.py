"""Treg's whole catalog, listed.

Treg's search answers only words ('/catalog/search?q=' with no words returns
nothing), so the whole list is read the way treg.to's own catalog page reads
it: '/catalog/platforms' names every platform with its category, and
'/catalog/platforms/<slug>' lists each one's tools. Both are public and need
no token (checked 2026-12-15: 121 platforms, about 4,400 tools). A tool that
sits on several platforms is listed once, under the first one's category.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice_sdk.integrations import CatalogUnreachable, MarketTool

TREG = "https://treg.to"
# Platforms read at once, to be gentle with Treg.
AT_ONCE = 6
TIMEOUT_S = 30.0
ROUTED = "Routed across providers"


def _price(cost: Any) -> tuple[float | None, str]:
    """The listed price and what it is per; None when Treg gives no number."""
    if not isinstance(cost, Mapping):
        return None, "call"
    per = str(cost.get("unit") or "call")
    if cost.get("type") == "free":
        return 0.0, per
    usd = cost.get("usd", cost.get("value"))
    if isinstance(usd, int | float) and not isinstance(usd, bool):
        return float(usd), per
    return None, per


def tool_of(
    endpoint: Mapping[str, Any], category: str, job: str | None = None
) -> MarketTool | None:
    """One catalog endpoint, or None without an id."""
    tool_id = str(endpoint.get("id") or "").strip()
    if not tool_id:
        return None
    routed = endpoint.get("kind") == "routed"
    name = str(endpoint.get("name") or "").strip()
    # A routed tool's name is Treg's note ("routed: best of 20 providers"),
    # so the job it does names it instead.
    if routed or not name or name.lower().startswith("routed"):
        name = job or str(endpoint.get("summary") or tool_id)
    price, per = _price(endpoint.get("cost"))
    return MarketTool(
        id=tool_id,
        name=name[:1].upper() + name[1:],
        provider=ROUTED
        if routed
        else str(endpoint.get("provider_display") or endpoint.get("provider") or ""),
        # A routed tool's price is the provider Treg picks: it varies.
        price_usd=None if routed else price,
        per=per,
        summary=str(endpoint.get("summary") or "").strip(),
        category=category,
    )


def tools_of(platform: Mapping[str, Any], category: str) -> list[MarketTool]:
    """Every tool one platform lists, its grouped ones and its extended ones."""
    found: list[MarketTool] = []
    for capability in platform.get("capabilities") or []:
        if not isinstance(capability, Mapping):
            continue
        job = capability.get("description")
        for endpoint in capability.get("endpoints") or []:
            if isinstance(endpoint, Mapping):
                tool = tool_of(
                    endpoint, category, job if isinstance(job, str) else None
                )
                if tool:
                    found.append(tool)
    for endpoint in platform.get("extended") or []:
        if isinstance(endpoint, Mapping):
            tool = tool_of(endpoint, category)
            if tool:
                found.append(tool)
    return found


async def _get(client: httpx.AsyncClient, path: str) -> Mapping[str, Any]:
    try:
        answer = await client.get(
            f"{TREG}{path}", headers={"Accept": "application/json"}, timeout=TIMEOUT_S
        )
    except httpx.HTTPError as error:
        raise CatalogUnreachable(
            f"Treg could not be reached ({type(error).__name__})."
        ) from error
    if answer.status_code >= 400:
        raise CatalogUnreachable(f"Treg's catalog answered {answer.status_code}.")
    try:
        body = answer.json()
    except ValueError as error:
        raise CatalogUnreachable("Treg's catalog was not JSON.") from error
    if not isinstance(body, Mapping):
        raise CatalogUnreachable("Treg's catalog was not a list.")
    return body


async def read(client: httpx.AsyncClient) -> list[MarketTool]:
    """Every tool, once each. Raises CatalogUnreachable."""
    listed = await _get(client, "/catalog/platforms")
    platforms = [
        p
        for p in (listed.get("platforms") or [])
        if isinstance(p, Mapping) and p.get("slug")
    ]
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(slug: str) -> Mapping[str, Any]:
        async with gate:
            return await _get(client, f"/catalog/platforms/{slug}")

    got = await asyncio.gather(
        *(one(str(p["slug"])) for p in platforms), return_exceptions=True
    )
    seen: set[str] = set()
    tools: list[MarketTool] = []
    for platform, page in zip(platforms, got, strict=True):
        if isinstance(page, BaseException):
            continue
        category = str(platform.get("category") or "Other")
        for tool in tools_of(page, category):
            if tool.id not in seen:
                seen.add(tool.id)
                tools.append(tool)
    if not tools:
        raise CatalogUnreachable("Treg's catalog listed no tools.")
    return tools

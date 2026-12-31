"""own_client: headers of one's own without changing the client the host lends."""

from __future__ import annotations

import asyncio

import httpx

from shipvoice.sdk.plugins.lent import own_client


def test_own_headers_go_on_the_own_client_only_and_closing_it_keeps_the_lent_one():
    seen: list[httpx.Request] = []

    def stand(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    async def go() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(stand), headers={"X-Host": "1"}, timeout=7
        ) as lent:
            async with own_client(
                lent, headers={"Authorization": "Bearer a"}, timeout=3
            ) as own:
                await own.get("https://vendor.example/x")
                assert own.timeout == httpx.Timeout(3)
            assert "authorization" not in lent.headers
            assert lent.timeout == httpx.Timeout(7)
            await lent.get("https://other.example/y")  # still open, its transport too

    asyncio.run(go())
    assert seen[0].headers["Authorization"] == "Bearer a"
    assert seen[0].headers["X-Host"] == "1"  # the host's own headers still go
    assert "authorization" not in seen[1].headers

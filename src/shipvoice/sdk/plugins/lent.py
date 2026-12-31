"""A client of one's own on top of the client the host lends.

The host lends one ``httpx.AsyncClient`` to many connections and plugins. A plugin that
needs its own headers or timeout for a whole session (an MCP session, for example) must
not set them on that client: every later request on it, by any connection, would carry
them. ``own_client`` gives a separate client that sends through the lent client's
transport, so the host's address checks still apply, and closing it leaves the lent
client open.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx


class _Shared(httpx.AsyncBaseTransport):
    """Sends through another client's transport and never closes it."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        return None


def own_client(
    lent: httpx.AsyncClient,
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float | httpx.Timeout | None = None,
) -> httpx.AsyncClient:
    """A new client with ``headers`` and ``timeout``, sending through ``lent``'s transport.

    ``lent`` is not changed. Close the new client when done; ``lent`` stays open.
    """
    merged = httpx.Headers(lent.headers)
    merged.update(headers or {})
    return httpx.AsyncClient(
        transport=_Shared(lent._transport),
        headers=merged,
        timeout=lent.timeout if timeout is None else timeout,
        follow_redirects=lent.follow_redirects,
        event_hooks=lent.event_hooks,
    )

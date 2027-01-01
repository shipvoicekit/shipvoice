"""The agent's side of the queue: four small calls to your backend, nothing kept here.

SHIPVOICE_QUEUE_API is where the queue's router answers (its prefix included), and
SHIPVOICE_QUEUE_TOKEN the Bearer token it asks for.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import aiohttp

API_ENV = "SHIPVOICE_QUEUE_API"
TOKEN_ENV = "SHIPVOICE_QUEUE_TOKEN"
TIMEOUT_S = 3.0


class QueueAPI:
    """One backend, shared by every call in this process."""

    def __init__(self, url: str | None = None, token: str | None = None) -> None:
        found = url if url is not None else os.environ.get(API_ENV, "")
        if not found:
            raise ValueError(f"Set {API_ENV} to where your queue's router answers.")
        self.url = found.rstrip("/")
        token = token if token is not None else os.environ.get(TOKEN_ENV, "")
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http: dict[asyncio.AbstractEventLoop, aiohttp.ClientSession] = {}

    def _session(self) -> aiohttp.ClientSession:
        # One session a loop: a job process runs its own.
        loop = asyncio.get_running_loop()
        found = self._http.get(loop)
        if found is None or found.closed:
            found = self._http[loop] = aiohttp.ClientSession(
                headers=self._headers, timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)
            )
        return found

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        async with self._session().post(self.url + path, json=body) as r:
            if r.status >= 400:
                raise QueueAPIError(r.status, (await r.text())[:200])
            found: dict[str, Any] = await r.json()
            return found

    async def join(self, queue: str, token: str, **call: Any) -> dict[str, Any]:
        return await self._post("/calls", {"queue": queue, "token": token, **call})

    async def beat(
        self, queue: str, call_id: str, token: str, keyed: bool = False
    ) -> dict[str, Any]:
        return await self._post(
            f"/calls/{call_id}/beat", {"queue": queue, "token": token, "keyed": keyed}
        )

    async def callback(
        self,
        queue: str,
        call_id: str,
        token: str,
        accepted: bool,
        number: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"queue": queue, "token": token, "accepted": accepted}
        if number is not None:
            body["number"] = number
        return await self._post(f"/calls/{call_id}/callback", body)

    async def left(self, queue: str, call_id: str, token: str, reason: str) -> None:
        body = {"queue": queue, "token": token, "reason": reason}
        await self._post(f"/calls/{call_id}/left", body)

    async def aclose(self) -> None:
        for session in self._http.values():
            await session.close()
        self._http.clear()


class QueueAPIError(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(f"HTTP {status}: {text}")
        self.status = status


_shared: QueueAPI | None = None


def shared_api() -> QueueAPI:
    """The process's client, made from the environment the first time it's asked for."""
    global _shared
    if _shared is None:
        _shared = QueueAPI()
    return _shared

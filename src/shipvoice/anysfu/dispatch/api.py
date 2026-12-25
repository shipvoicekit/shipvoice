"""Place, list and end calls from your own code, wherever it runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._link import Gone, Link, by_room


class DispatchError(Exception):
    """The call was not placed: every worker is full, or a worker refused it."""


@dataclass(frozen=True)
class DispatchCall:
    """One live call."""

    id: str
    worker: str
    direction: str = "out"  # "in" (phone), "out" (phone) or "browser"
    started_at: float = 0.0  # seconds since 1970


class DispatchAPI:
    """The workers that share ``SHIPVOICE_DISPATCH_URL``.

        async with DispatchAPI() as dispatch:
            call = await dispatch.dial("+15551234567", metadata={"name": "John Doe"})
            print(call.id, call.worker)
            await dispatch.end_call(call.id)

    ``agent_name`` picks the agent when several share one Redis: the name given to
    ``@server.rtc_session(agent_name=...)``. Each call can name another.
    """

    def __init__(self, url: str | None = None, *, agent_name: str = "") -> None:
        self._url = Link.url(url)
        self._agent_name = agent_name
        self._links: dict[str, Link] = {}

    async def __aenter__(self) -> DispatchAPI:
        await self._link(None)
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        for link in self._links.values():
            await link.aclose()
        self._links.clear()

    async def _link(self, agent_name: str | None) -> Link:
        name = self._agent_name if agent_name is None else agent_name
        link = self._links.get(name)
        if link is None:
            link = Link(self._url, name)
            try:
                await link.start()
            except BaseException:
                await link.aclose()
                raise
            self._links[name] = link
        return link

    async def dial(
        self,
        number: str,
        *,
        metadata: dict[str, Any] | str | None = None,
        agent_name: str | None = None,
    ) -> DispatchCall:
        """Call ``number`` from the least busy worker. Returns once it is being placed,
        before anyone picks up; the agent starts when they do.

        ``metadata`` reaches the agent as ``ctx.job.metadata``. Raises ``DispatchError``.
        """
        link = await self._link(agent_name)
        workers = await link.workers()
        if not workers:
            raise DispatchError("no worker is running")
        asked = {"k2": "dial", "number": number, "metadata": metadata}
        for wid in by_room({w: r for w, r in workers.items() if r.get("dials")}):
            done = await link.offer(wid, asked)
            if done is None or done.get("full"):
                continue
            if done.get("error"):
                raise DispatchError(done["error"])
            return DispatchCall(id=done["call"], worker=wid)
        if not any(r.get("dials") for r in workers.values()):
            raise DispatchError("no running worker can call out: set TWILIO_* on them")
        raise DispatchError("every worker is full")

    async def list_calls(self, *, agent_name: str | None = None) -> list[DispatchCall]:
        """Every live call, oldest first."""
        import json

        link = await self._link(agent_name)
        calls = []
        for wid in await link.workers():
            for cid, raw in (await link.redis.hgetall(link.keys.calls(wid))).items():
                row = json.loads(raw)
                calls.append(DispatchCall(cid, wid, row["direction"], row["at"]))
        return sorted(calls, key=lambda c: c.started_at)

    async def end_call(self, call_id: str, *, agent_name: str | None = None) -> bool:
        """Hang up. False if there is no such live call."""
        link = await self._link(agent_name)
        wid = await link.redis.get(link.keys.owner(call_id))
        if wid is None:
            return False
        try:
            return bool((await link.request(wid, {"k": "end", "call": call_id}))["ok"])
        except Gone:
            return False

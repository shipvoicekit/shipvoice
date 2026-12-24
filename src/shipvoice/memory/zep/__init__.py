"""The Zep adapter for Memory, on Zep's v4 API (zep-cloud 4).

v4 addresses a user, a thread and a graph by a UUID Zep makes. A caller arrives
with our own id for them (``phone-<digits>``), so ``person`` finds their Zep user
once: it makes the user with our id as its ``user_id``, or, when one already has
it, looks that user up. That is the one place this adapter uses Zep's lookup,
which Zep plans to retire; a builder who keeps the UUIDs passes ``user_uuid`` and
skips it. Every other call goes to the caller's own graph by its UUID, so no
call can reach another caller's graph.

``add`` stores the text as an episode on that graph and returns its UUID. Zep
turns episodes into facts in the background, so ``search`` and ``get_all``
return facts (edges), each with its own UUID. ``delete`` takes either, and
looks for it only in the caller's own graph.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from shipvoice.memory import Memory, MemoryRecord
from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal

# Zep refuses a message longer than this.
MESSAGE_CHARS = 4096


@dataclass(frozen=True)
class ZepPerson:
    """One caller's Zep user and graph."""

    user_uuid: str
    graph_uuid: str


class ZepMemory(Memory):
    """Keeps and recalls memories in Zep."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.key):
            raise ValueError(
                "This client's Zep memory has no key. Set it in the console, Memory."
            )
        self._settings = settings
        # A blank address is Zep's own cloud; a set one is a self-hosted Zep,
        # whose API lives under /api/v4 as the cloud's does.
        url = (getattr(settings, "url", "") or "").rstrip("/")
        self._base_url = f"{url}/api/v4" if url else None
        self._client_obj: Any = None
        self._people: dict[str, ZepPerson] = {}
        self._finding: dict[str, asyncio.Lock] = {}

    def _make_client(self) -> Any:
        require("zep", "Zep", "zep_cloud")
        from zep_cloud.client import AsyncZep

        return AsyncZep(api_key=reveal(self._settings.key), base_url=self._base_url)

    @property
    def client(self) -> Any:
        """The zep-cloud client, made on first use."""
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def person(
        self, user_id: str | None = None, *, user_uuid: str | None = None
    ) -> ZepPerson:
        """The caller's Zep user and graph, by our id or by Zep's own UUID. Two
        calls from the same new caller at once make one user."""
        from zep_cloud.errors import ConflictError

        key = user_uuid or user_id
        if not key:
            raise ValueError("a Zep person needs a user id or a user UUID")
        if key in self._people:
            return self._people[key]
        lock = self._finding.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._people:
                return self._people[key]
            if user_uuid:
                user = await self.client.user.get(user_uuid)
            else:
                try:
                    # No retries: a conflict is the answer, not a fault.
                    user = await self.client.user.create(
                        user_id=user_id, request_options={"max_retries": 0}
                    )
                except ConflictError:
                    # Another call, or an earlier one, made this caller already.
                    user = await self.client.user.lookup(user_id=user_id)
            if not user.graph_uuid:
                user = await self.client.user.get(user.uuid_)
            if not user.uuid_ or not user.graph_uuid:
                raise RuntimeError("Zep gave no user or graph for this caller")
            found = ZepPerson(str(user.uuid_), str(user.graph_uuid))
            self._people[key] = found
            return found

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        graph = (await self.person(user_id)).graph_uuid
        extra = {"metadata": metadata} if metadata else {}
        added = await self.client.graph.episode.add(
            graph, data=text[:MESSAGE_CHARS], type="text", **extra
        )
        episode = getattr(added, "episode", None)
        return str(getattr(episode, "uuid_", "") or "")

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        graph = (await self.person(user_id)).graph_uuid
        page = await self.client.graph.search_edges(graph, query=query, page_size=limit)
        return [self._to_record(e) for e in (page.items or [])[:limit]]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        graph = (await self.person(user_id)).graph_uuid
        page = await self.client.graph.edge.list(graph, page_size=limit)
        return [self._to_record(e) for e in (page.items or [])[:limit]]

    async def delete(self, user_id: str, memory_id: str) -> None:
        from zep_cloud.errors import NotFoundError

        graph = (await self.person(user_id)).graph_uuid
        for kind in (self.client.graph.edge, self.client.graph.episode):
            try:
                await kind.get(graph, memory_id)
            except NotFoundError:
                continue
            await kind.delete(graph, memory_id)
            return
        raise ValueError(f"Zep memory {memory_id} is not in this caller's graph.")

    @staticmethod
    def _to_record(edge: Any) -> MemoryRecord:
        return MemoryRecord(id=str(edge.uuid_), text=edge.fact or "", score=edge.score)


plugin = Feature("memory", "zep", ZepMemory, credentials=())


def __getattr__(name: str) -> object:
    # ZepAgent needs LiveKit Agents, so it loads only when asked for.
    if name == "ZepAgent":
        require("livekit", "ZepAgent", "livekit.agents")
        require("zep", "ZepAgent", "zep_cloud")
        from shipvoice.memory.zep.agent import ZepAgent

        return ZepAgent
    raise AttributeError(name)

"""The Graphiti adapter for LongTermMemory. Memories are grouped by end-user id."""

from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.memory import LongTermMemory, MemoryRecord
from shipvoice.sdk.secrets import reveal


class GraphitiMemory(LongTermMemory):
    """Keeps and recalls memories in a Graphiti knowledge graph."""

    def __init__(self, settings: Any) -> None:
        if not settings.url:
            raise ValueError(
                "This client's Graphiti memory has no address. Set it in the console, Memory."
            )
        if not reveal(settings.key):
            raise ValueError(
                "This client's Graphiti memory has no key. Set it in the console, Memory."
            )
        self._settings = settings
        self._client_obj = None

    def _make_client(self):  # pragma: no cover - exercised via a stub in tests
        require("graphiti", "Graphiti", "graphiti_core")
        from graphiti_core import Graphiti

        return Graphiti(self._settings.url, api_key=reveal(self._settings.key))

    @property
    def _client(self):
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        res = await self._client.add_episode(
            name=f"call:{user_id}", episode_body=text, group_ids=[user_id]
        )
        return str(res.episode.uuid)

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        edges = await self._client.search(query, group_ids=[user_id], num_results=limit)
        return [MemoryRecord(id=str(e.uuid), text=e.fact) for e in edges]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        edges = await self._client.search("", group_ids=[user_id], num_results=limit)
        return [MemoryRecord(id=str(e.uuid), text=e.fact) for e in edges]

    async def delete(self, user_id: str, memory_id: str) -> None:
        await self._client.remove_episode(memory_id)


plugin = Feature(
    "memory",
    "graphiti",
    GraphitiMemory,
    credentials=(),
)

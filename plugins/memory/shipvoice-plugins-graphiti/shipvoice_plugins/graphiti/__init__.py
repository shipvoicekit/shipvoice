"""The Graphiti adapter for LongTermMemory. Memories are grouped by end-user id."""

from typing import Any

from core.features.memory.contract import LongTermMemory, MemoryRecord
from core.secrets import reveal

from plugins.feature import Feature


class GraphitiMemory(LongTermMemory):
    """Keeps and recalls memories in a Graphiti knowledge graph."""

    def __init__(self, settings: Any) -> None:
        if not settings.graphiti_url:
            raise ValueError(
                "Graphiti memory selected but SHIPVOICE_GRAPHITI_URL is empty. "
                "Cause: SHIPVOICE_MEMORY_PROVIDER=graphiti with no endpoint. "
                "Fix: set SHIPVOICE_GRAPHITI_URL or blank the provider for Null."
            )
        if not reveal(settings.graphiti_api_key):
            raise ValueError(
                "Graphiti memory selected but SHIPVOICE_GRAPHITI_API_KEY is "
                "empty. Cause: an authenticated endpoint needs a key; without "
                "one the SDK fails opaquely on the first call. "
                "Fix: set SHIPVOICE_GRAPHITI_API_KEY or blank the provider for Null."
            )
        self._settings = settings
        self._client_obj = None

    def _make_client(self):  # pragma: no cover - exercised via a stub in tests
        from graphiti_core import Graphiti

        return Graphiti(
            self._settings.graphiti_url, api_key=reveal(self._settings.graphiti_api_key)
        )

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
    credentials=("SHIPVOICE_GRAPHITI_URL", "SHIPVOICE_GRAPHITI_API_KEY"),
)

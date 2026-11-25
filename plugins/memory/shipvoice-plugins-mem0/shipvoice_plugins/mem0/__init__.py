"""The Mem0 adapter for LongTermMemory."""

from typing import Any

from core.features.memory.contract import LongTermMemory, MemoryRecord
from core.secrets import reveal

from plugins.feature import Feature


class Mem0Memory(LongTermMemory):
    """Keeps and recalls memories in Mem0."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.mem0_api_key):
            raise ValueError(
                "Mem0 memory selected but SHIPVOICE_MEM0_API_KEY is empty. "
                "Cause: SHIPVOICE_MEMORY_PROVIDER=mem0 with no key. "
                "Fix: set SHIPVOICE_MEM0_API_KEY or blank the provider for Null."
            )
        self._settings = settings
        self._client_obj = None

    def _make_client(self):  # pragma: no cover - exercised via a stub in tests
        from mem0 import AsyncMemoryClient

        return AsyncMemoryClient(api_key=reveal(self._settings.mem0_api_key))

    @property
    def _client(self):
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        res = await self._client.add(
            [{"role": "user", "content": text}],
            user_id=user_id,
            metadata=metadata,
        )
        results = res.get("results", []) if isinstance(res, dict) else res
        return str(results[0]["id"]) if results else ""

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        res = await self._client.search(query, user_id=user_id, limit=limit)
        return [self._to_record(r) for r in _results(res)]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        res = await self._client.get_all(user_id=user_id, limit=limit)
        return [self._to_record(r) for r in _results(res)]

    async def delete(self, user_id: str, memory_id: str) -> None:
        await self._client.delete(memory_id)

    @staticmethod
    def _to_record(row: dict) -> MemoryRecord:
        return MemoryRecord(
            id=str(row["id"]),
            text=row.get("memory", row.get("text", "")),
            metadata=row.get("metadata", {}) or {},
            score=row.get("score"),
        )


def _results(res: Any) -> list[dict]:
    return res.get("results", []) if isinstance(res, dict) else list(res)


plugin = Feature("memory", "mem0", Mem0Memory, credentials=("SHIPVOICE_MEM0_API_KEY",))

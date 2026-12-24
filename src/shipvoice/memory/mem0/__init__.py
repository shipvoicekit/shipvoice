"""The Mem0 adapter for Memory, on Mem0's v3 memories API.

Every call names the caller: add passes user_id, search and get_all filter on
it, and delete first reads the memory and refuses one that is not the caller's.
Mem0 extracts memories in the background, so add returns the new memory's id
when Mem0 already has one and Mem0's event id otherwise; search and get_all
return memory ids, which is what delete takes.
"""

import os
from typing import Any

from shipvoice.memory import Memory, MemoryRecord
from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal

# mem0ai sends usage events to its maker unless told not to. Off by default here,
# before mem0 is imported; a value the builder set is kept.
os.environ.setdefault("MEM0_TELEMETRY", "False")


class Mem0Memory(Memory):
    """Keeps and recalls memories in Mem0."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.key):
            raise ValueError(
                "This client's Mem0 memory has no key. Set it in the console, Memory."
            )
        self._settings = settings
        self._client_obj: Any = None

    def _make_client(self) -> Any:
        require("mem0", "Mem0", "mem0")
        from mem0 import AsyncMemoryClient

        # A blank address is Mem0's own cloud.
        return AsyncMemoryClient(
            api_key=reveal(self._settings.key), host=self._settings.url or None
        )

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        res = await self._client.add(
            [{"role": "user", "content": text}],
            user_id=user_id,
            metadata=metadata or None,
        )
        results = _results(res)
        if results:
            return str(results[0]["id"])
        return str(res.get("event_id", "")) if isinstance(res, dict) else ""

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        res = await self._client.search(
            query, filters={"user_id": user_id}, top_k=limit
        )
        return [self._to_record(r) for r in _results(res)]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        res = await self._client.get_all(
            filters={"user_id": user_id}, page=1, page_size=limit
        )
        return [self._to_record(r) for r in _results(res)]

    async def delete(self, user_id: str, memory_id: str) -> None:
        row = await self._client.get(memory_id)
        if not isinstance(row, dict) or row.get("user_id") != user_id:
            raise ValueError(f"Mem0 memory {memory_id} is not this caller's.")
        await self._client.delete(memory_id)

    @staticmethod
    def _to_record(row: dict[str, Any]) -> MemoryRecord:
        return MemoryRecord(
            id=str(row["id"]),
            text=row.get("memory", row.get("text", "")),
            metadata=row.get("metadata", {}) or {},
            score=row.get("score"),
        )


def _results(res: Any) -> list[dict[str, Any]]:
    return res.get("results", []) if isinstance(res, dict) else list(res)


plugin = Feature("memory", "mem0", Mem0Memory, credentials=())


def __getattr__(name: str) -> object:
    # Mem0Agent needs LiveKit Agents, so it loads only when asked for.
    if name == "Mem0Agent":
        require("livekit", "Mem0Agent", "livekit.agents")
        require("mem0", "Mem0Agent", "mem0")
        from shipvoice.memory.mem0.agent import Mem0Agent

        return Mem0Agent
    raise AttributeError(name)

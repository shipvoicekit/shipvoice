"""The LongTermMemory contract: keep and recall memories per end user."""

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel


class MemoryRecord(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = {}
    score: float | None = None


@runtime_checkable
class LongTermMemory(Protocol):
    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str: ...

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]: ...

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]: ...

    async def delete(self, user_id: str, memory_id: str) -> None: ...

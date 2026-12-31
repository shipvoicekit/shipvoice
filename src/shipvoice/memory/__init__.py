"""Memory: what your agent remembers about each caller between calls.

`Memory` is the base a memory service fills in: add, search, get_all and delete,
always for one caller's id. `Mem0Agent`, `ZepAgent` and `MemantoAgent` are drop-ins for
LiveKit's `Agent` that use it before every reply; `MemoryAgent` is their shared
base, for a service of your own.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class MemoryRecord(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = {}
    score: float | None = None


class Memory(ABC):
    """The base for a memory service. Every call names the caller, and a
    service never reads or changes another caller's memories."""

    @abstractmethod
    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        """Keep this text for the caller. Returns the new memory's id."""

    @abstractmethod
    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        """The caller's memories closest to the query, best first."""

    @abstractmethod
    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        """The caller's memories."""

    @abstractmethod
    async def delete(self, user_id: str, memory_id: str) -> None:
        """Remove one of the caller's memories; another caller's is refused."""


def __getattr__(name: str) -> object:
    # MemoryAgent needs LiveKit Agents, so it loads only when asked for.
    if name == "MemoryAgent":
        from shipvoice.sdk.extras import require

        require("livekit", "MemoryAgent", "livekit.agents")
        from shipvoice.memory.agent import MemoryAgent

        return MemoryAgent
    raise AttributeError(name)


__all__ = ["Memory", "MemoryAgent", "MemoryRecord"]

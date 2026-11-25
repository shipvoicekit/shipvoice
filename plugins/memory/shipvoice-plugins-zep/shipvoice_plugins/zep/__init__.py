"""The Zep adapter for LongTermMemory."""

from typing import Any

from core.features.memory.contract import LongTermMemory, MemoryRecord
from core.secrets import reveal

from plugins.feature import Feature

_DEFAULT_ZEP_URL = "https://api.getzep.com"


class ZepMemory(LongTermMemory):
    """Keeps and recalls memories in Zep."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.zep_api_key):
            raise ValueError(
                "Zep memory selected but SHIPVOICE_ZEP_API_KEY is empty. "
                "Cause: SHIPVOICE_MEMORY_PROVIDER=zep with no key. "
                "Fix: set SHIPVOICE_ZEP_API_KEY or blank the provider for Null."
            )
        self._settings = settings
        # A blank URL falls back to the hosted default.
        self._base_url = settings.zep_url or _DEFAULT_ZEP_URL
        self._client_obj = None

    def _make_client(self):  # pragma: no cover - exercised via a stub in tests
        from zep_cloud.client import AsyncZep

        return AsyncZep(
            api_key=reveal(self._settings.zep_api_key), base_url=self._base_url
        )

    @property
    def _client(self):
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        res = await self._client.memory.add(
            user_id, messages=[{"role": "user", "content": text}]
        )
        return str(getattr(res, "uuid", ""))

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        hits = await self._client.memory.search(user_id, query, limit=limit)
        return [self._to_record(h) for h in hits]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        hits = await self._client.memory.search(user_id, "", limit=limit)
        return [self._to_record(h) for h in hits]

    async def delete(self, user_id: str, memory_id: str) -> None:
        await self._client.memory.delete(memory_id)

    @staticmethod
    def _to_record(hit: Any) -> MemoryRecord:
        return MemoryRecord(
            id=str(getattr(hit, "uuid", "")),
            text=getattr(hit, "content", ""),
            score=getattr(hit, "score", None),
        )


plugin = Feature("memory", "zep", ZepMemory, credentials=("SHIPVOICE_ZEP_API_KEY",))

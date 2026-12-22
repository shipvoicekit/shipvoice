"""The Zep adapter for LongTermMemory."""

from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.memory import LongTermMemory, MemoryRecord
from shipvoice.sdk.secrets import reveal

_DEFAULT_ZEP_URL = "https://api.getzep.com"


class ZepMemory(LongTermMemory):
    """Keeps and recalls memories in Zep."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.key):
            raise ValueError(
                "This client's Zep memory has no key. Set it in the console, Memory."
            )
        self._settings = settings
        # A blank URL falls back to the hosted default.
        self._base_url = settings.url or _DEFAULT_ZEP_URL
        self._client_obj = None

    def _make_client(self):  # pragma: no cover - exercised via a stub in tests
        require("zep", "Zep", "zep_cloud")
        from zep_cloud.client import AsyncZep

        return AsyncZep(api_key=reveal(self._settings.key), base_url=self._base_url)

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


plugin = Feature("memory", "zep", ZepMemory, credentials=())

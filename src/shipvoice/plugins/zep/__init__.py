"""The Zep adapter for LongTermMemory, on each caller's own Zep graph.

A caller is a Zep user, made on their first memory. add stores the text as an
episode on that user's graph and returns the episode's id. Zep turns episodes
into facts in the background, so search and get_all return facts, each with its
own id. delete takes either id, and only after finding it in the caller's own
graph: an id from another caller's graph is refused and nothing is deleted.
"""

from collections.abc import AsyncIterator
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.memory import LongTermMemory, MemoryRecord
from shipvoice.sdk.secrets import reveal

_PAGE = 100


class ZepMemory(LongTermMemory):
    """Keeps and recalls memories in Zep."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.key):
            raise ValueError(
                "This client's Zep memory has no key. Set it in the console, Memory."
            )
        self._settings = settings
        # A blank address is Zep's own cloud; a set one is a self-hosted Zep,
        # whose API lives under /api/v2 as the cloud's does.
        url = (settings.url or "").rstrip("/")
        self._base_url = f"{url}/api/v2" if url else None
        self._client_obj = None
        self._users: set[str] = set()

    def _make_client(self):
        require("zep", "Zep", "zep_cloud")
        from zep_cloud.client import AsyncZep

        return AsyncZep(api_key=reveal(self._settings.key), base_url=self._base_url)

    @property
    def _client(self):
        if self._client_obj is None:
            self._client_obj = self._make_client()
        return self._client_obj

    async def _user(self, user_id: str) -> None:
        """Make the caller a Zep user the first time they keep a memory."""
        if user_id in self._users:
            return
        from zep_cloud.errors import NotFoundError

        try:
            await self._client.user.get(user_id)
        except NotFoundError:
            await self._client.user.add(user_id=user_id)
        self._users.add(user_id)

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        await self._user(user_id)
        extra = {"metadata": metadata} if metadata else {}
        episode = await self._client.graph.add(
            user_id=user_id, type="text", data=text, **extra
        )
        return str(episode.uuid_)

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        found = await self._client.graph.search(
            user_id=user_id, query=query, limit=limit, scope="edges"
        )
        return [self._to_record(e) for e in found.edges or []]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        edges = await self._client.graph.edge.get_by_user_id(user_id, limit=limit)
        return [self._to_record(e) for e in edges]

    async def delete(self, user_id: str, memory_id: str) -> None:
        graph = self._client.graph
        async for edge in _every(graph.edge.with_raw_response.get_by_user_id, user_id):
            if edge.uuid_ == memory_id:
                await graph.edge.delete(memory_id)
                return
        async for episode in _every(
            graph.episode.with_raw_response.list_by_user_id, user_id
        ):
            if episode.uuid_ == memory_id:
                await graph.episode.delete(memory_id)
                return
        raise ValueError(f"Zep memory {memory_id} is not in this caller's graph.")

    @staticmethod
    def _to_record(edge: Any) -> MemoryRecord:
        return MemoryRecord(id=str(edge.uuid_), text=edge.fact, score=edge.score)


async def _every(listing: Any, user_id: str) -> AsyncIterator[Any]:
    """Every item of a paged per-user listing, following Zep's next-page cursor."""
    cursor: str | None = None
    while True:
        page = await listing(
            user_id, limit=_PAGE, **({"cursor": cursor} if cursor else {})
        )
        for item in page.data:
            yield item
        headers = {k.lower(): v for k, v in page.headers.items()}
        cursor = headers.get("zep-next-cursor")
        if not cursor or not page.data:
            return


plugin = Feature("memory", "zep", ZepMemory, credentials=())

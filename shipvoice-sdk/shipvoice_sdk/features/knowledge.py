"""The KnowledgeStore contract: index documents, query by text, delete by id.

The adapter owns embedding, so callers pass text.
"""

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel


class Document(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = {}


class RetrievedChunk(BaseModel):
    id: str
    text: str
    score: float
    metadata: dict[str, Any] = {}


@runtime_checkable
class KnowledgeStore(Protocol):
    async def index(self, collection: str, docs: list[Document]) -> int: ...
    async def query(
        self, collection: str, text: str, top_k: int = 5
    ) -> list[RetrievedChunk]: ...
    async def delete(self, collection: str, ids: list[str]) -> None: ...

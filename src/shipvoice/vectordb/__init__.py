"""VectorDB: store text and find it again by meaning, per collection.

Each database stores and searches vectors; the base turns text into vectors once,
with OpenAI by default, or with any embedding function you pass:

    from shipvoice.vectordb.qdrant import Qdrant

    db = Qdrant()                        # OpenAI's text-embedding-3-small
    db = Qdrant(embed=my_embed)          # async (texts) -> vectors

A database here is three calls, `index`, `query` and `delete`, plus `stored`,
which says what a collection holds so `Knowledge.sync` can skip what has not
changed. `check` tells whether the credentials work, without writing.

Each stored document records which embedding made its vector. Writing to, or
searching, a collection with a different embedding or vector size raises
`EmbeddingMismatch` instead of mixing vectors that can't be compared.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from pydantic import BaseModel

#: Turns texts into vectors, one per text, in order.
Embed = Callable[[list[str]], Awaitable[list[list[float]]]]


#: The collection `VectorDB.check` reads; nothing is ever written to it.
CHECK_COLLECTION = "shipvoice-check"

#: The metadata key that records which embedding made a document's vector.
EMBEDDING_KEY = "embedding"


class EmbeddingMismatch(ValueError):
    """The collection was filled by another embedding, or vectors of another size."""


def embedding_name(embed: Embed) -> str:
    """A stable name for an embedding function: its `name` attribute, or its
    qualified name."""
    name = getattr(embed, "name", None)
    if isinstance(name, str) and name:
        return name
    return f"{getattr(embed, '__module__', '')}.{getattr(embed, '__qualname__', type(embed).__qualname__)}"


class Document(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = {}


class RetrievedChunk(BaseModel):
    id: str
    text: str
    score: float
    metadata: dict[str, Any] = {}


class OpenAIEmbedding:
    """OpenAI's embeddings, the default. The key is `OPENAI_API_KEY`."""

    #: How many texts go in one request; OpenAI takes up to 2,048.
    BATCH = 256

    def __init__(
        self, model: str = "text-embedding-3-small", api_key: str | None = None
    ) -> None:
        self.model = model
        self.name = f"openai/{model}"
        self._key = api_key
        self._client: Any = None

    async def __call__(self, texts: list[str]) -> list[list[float]]:
        if self._client is None:
            from openai import AsyncOpenAI

            key = self._key or os.environ.get("OPENAI_API_KEY", "")
            if not key:
                raise ValueError(
                    "Embedding with OpenAI needs OPENAI_API_KEY, or pass your own "
                    "embed= function."
                )
            self._client = AsyncOpenAI(api_key=key)
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            res = await self._client.embeddings.create(
                model=self.model, input=texts[i : i + self.BATCH]
            )
            vectors += [list(d.embedding) for d in res.data]
        return vectors


class VectorDB(ABC):
    """The base for a vector database. A subclass stores and searches vectors;
    this class embeds the text."""

    def __init__(self, *, embed: Embed | None = None) -> None:
        self.embed: Embed = embed or OpenAIEmbedding()
        # Each collection's embedding, once read or written.
        self._signatures: dict[str, str] = {}

    async def index(self, collection: str, docs: list[Document]) -> int:
        """Store these documents, replacing any with the same id. Returns how
        many were stored."""
        if not docs:
            return 0
        vectors = await self.embed([d.text for d in docs])
        if len(vectors) != len(docs):
            raise ValueError("the embedding gave a different number of vectors")
        signature = await self._check(collection, len(vectors[0]))
        stamped = [
            d.model_copy(update={"metadata": {**d.metadata, EMBEDDING_KEY: signature}})
            for d in docs
        ]
        await self.upsert(collection, stamped, vectors)
        self._signatures[collection] = signature
        return len(docs)

    async def query(
        self,
        collection: str,
        text: str,
        top_k: int = 5,
        where: Mapping[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        """The documents closest in meaning to this text, best first. `where`
        keeps only documents whose metadata has these values."""
        (vector,) = await self.embed([text])
        await self._check(collection, len(vector))
        return await self.search(collection, vector, top_k, dict(where or {}))

    async def _check(self, collection: str, size: int) -> str:
        signature = f"{embedding_name(self.embed)}:{size}"
        held = self._signatures.get(collection)
        if held is None:
            found = {
                str(m[EMBEDDING_KEY])
                for m in (await self.stored(collection)).values()
                if EMBEDDING_KEY in m
            }
            if len(found) > 1:
                raise EmbeddingMismatch(
                    f"collection {collection!r} holds vectors from more than one "
                    "embedding; empty it and sync again"
                )
            held = found.pop() if found else signature
            self._signatures[collection] = held
        if held != signature:
            raise EmbeddingMismatch(
                f"collection {collection!r} was filled by {held}, not {signature}; "
                "use that embedding, or a new collection"
            )
        return signature

    async def load(self, collection: str) -> None:
        """Get the collection ready to search, such as loading it into memory.
        Most databases need nothing; a call is safe to repeat."""
        return None

    async def check(self) -> None:
        """Raise if the database can't be reached with these credentials: the
        cheap call a settings page makes when the key is saved. It reads one
        collection that is never written, and changes nothing."""
        await self.stored(CHECK_COLLECTION)

    @abstractmethod
    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        """Store each document with its vector, making the collection if needed."""

    @abstractmethod
    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        """The stored documents closest to this vector whose metadata has the
        values in `where`. An unknown collection gives none."""

    @abstractmethod
    async def delete(self, collection: str, ids: list[str]) -> None:
        """Remove these documents. Ids that are not stored are ignored."""

    @abstractmethod
    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        """Every document id in the collection, with its metadata."""


__all__ = [
    "CHECK_COLLECTION",
    "EMBEDDING_KEY",
    "Document",
    "Embed",
    "EmbeddingMismatch",
    "OpenAIEmbedding",
    "RetrievedChunk",
    "VectorDB",
    "embedding_name",
]

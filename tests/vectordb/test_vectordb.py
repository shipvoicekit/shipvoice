"""The VectorDB base: it embeds once, and a database only stores and searches."""

from __future__ import annotations

import asyncio
import math
from typing import Any

import pytest

from shipvoice.vectordb import (
    Document,
    EmbeddingMismatch,
    OpenAIEmbedding,
    RetrievedChunk,
    VectorDB,
)


async def letters(texts: list[str]) -> list[list[float]]:
    """A tiny embedding: how often each of a few letters appears."""
    return [[t.count(c) + 0.01 for c in "aeiost"] for t in texts]


class MemoryDB(VectorDB):
    """A vector database in a dict, for tests."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.rows: dict[str, dict[str, tuple[Document, list[float]]]] = {}

    async def upsert(self, collection, docs, vectors):
        rows = self.rows.setdefault(collection, {})
        for d, v in zip(docs, vectors, strict=True):
            rows[d.id] = (d, v)

    async def search(self, collection, vector, top_k, where):
        def cos(a, b):
            return sum(x * y for x, y in zip(a, b, strict=True)) / (
                math.hypot(*a) * math.hypot(*b)
            )

        scored = [
            RetrievedChunk(id=i, text=d.text, score=cos(v, vector), metadata=d.metadata)
            for i, (d, v) in self.rows.get(collection, {}).items()
            if all(d.metadata.get(k) == w for k, w in where.items())
        ]
        return sorted(scored, key=lambda c: -c.score)[:top_k]

    async def delete(self, collection, ids):
        for i in ids:
            self.rows.get(collection, {}).pop(i, None)

    async def stored(self, collection):
        return {i: d.metadata for i, (d, _) in self.rows.get(collection, {}).items()}


def test_index_embeds_the_text_and_query_finds_it():
    db = MemoryDB(embed=letters)

    async def go():
        n = await db.index(
            "c", [Document(id="a", text="aaaa"), Document(id="t", text="ttt")]
        )
        return n, await db.query("c", "tt", top_k=1)

    n, (hit,) = asyncio.run(go())
    assert n == 2 and hit.id == "t"


def test_nothing_to_index_embeds_nothing():
    calls = []

    async def counting(texts):
        calls.append(texts)
        return await letters(texts)

    assert asyncio.run(MemoryDB(embed=counting).index("c", [])) == 0
    assert calls == []


def test_an_embedding_that_drops_a_vector_is_refused():
    async def short(texts):
        return [[1.0]]

    with pytest.raises(ValueError, match="different number of vectors"):
        asyncio.run(
            MemoryDB(embed=short).index(
                "c", [Document(id="a", text="x"), Document(id="b", text="y")]
            )
        )


def test_openai_is_the_default_and_asks_for_its_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    db = MemoryDB()
    assert isinstance(db.embed, OpenAIEmbedding)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        asyncio.run(db.query("c", "hello"))


def test_openai_embedding_goes_in_batches(monkeypatch):
    seen = []

    class Embeddings:
        async def create(self, model, input):
            seen.append((model, len(input)))
            return type(
                "R",
                (),
                {"data": [type("D", (), {"embedding": [1.0]})() for _ in input]},
            )()

    emb = OpenAIEmbedding(api_key="k")
    emb._client = type("C", (), {"embeddings": Embeddings()})()
    out = asyncio.run(emb([str(i) for i in range(600)]))
    assert len(out) == 600
    assert seen == [
        ("text-embedding-3-small", 256),
        ("text-embedding-3-small", 256),
        ("text-embedding-3-small", 88),
    ]


async def wide(texts: list[str]) -> list[list[float]]:
    return [[*v, 0.0] for v in await letters(texts)]


def test_another_vector_size_on_a_filled_collection_is_refused():
    db = MemoryDB(embed=letters)
    asyncio.run(db.index("c", [Document(id="a", text="aaa")]))
    db.embed = wide

    with pytest.raises(EmbeddingMismatch, match="was filled by"):
        asyncio.run(db.index("c", [Document(id="b", text="bbb")]))
    with pytest.raises(EmbeddingMismatch):
        asyncio.run(db.query("c", "aaa"))
    assert list(db.rows["c"]) == ["a"]


def test_another_embedding_is_refused_even_by_a_fresh_client():
    first = MemoryDB(embed=letters)
    asyncio.run(first.index("c", [Document(id="a", text="aaa")]))
    again = MemoryDB(embed=OpenAIEmbedding(model="text-embedding-3-large", api_key="k"))
    again.rows = first.rows

    with pytest.raises(EmbeddingMismatch, match="openai/text-embedding-3-large"):
        asyncio.run(again._check("c", 6))


def test_each_document_records_its_embedding():
    db = MemoryDB(embed=letters)
    asyncio.run(db.index("c", [Document(id="a", text="aaa", metadata={"x": 1})]))
    meta = asyncio.run(db.stored("c"))["a"]
    assert meta["x"] == 1 and meta["embedding"].endswith("letters:6")

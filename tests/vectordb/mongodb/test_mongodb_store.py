"""MongoDB on its real client (pymongo's AsyncMongoClient). The settings tests
run everywhere. The store tests need a MongoDB with Vector Search (Atlas, the
mongodb-atlas-local image, or MongoDB 8.2+ with mongot): set
SHIPVOICE_TEST_MONGODB to its connection string to run them; without it they
are skipped. Vector Search builds its index and picks up writes a moment
later, so these tests wait for both, as an app would."""

import asyncio
import os
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.mongodb import MongoDB, from_settings

SERVER = os.environ.get("SHIPVOICE_TEST_MONGODB", "")
needs_server = pytest.mark.skipif(
    not SERVER, reason="set SHIPVOICE_TEST_MONGODB to a connection string"
)


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                mongodb_uri="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
            ),
            **values,
        }
    )


async def letters(texts: list[str]) -> list[list[float]]:
    """A tiny embedding: how often a, b, c and d appear in the text."""
    return [[float(t.count(c)) + 0.01 for c in "abcd"] for t in texts]


letters.name = "test/letters:4"  # type: ignore[attr-defined]


async def three(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0, 0.0] for _ in texts]


def make(collection: str | None = None, embed=letters) -> MongoDB:
    from pymongo import AsyncMongoClient

    return MongoDB(
        client=AsyncMongoClient(SERVER),
        database="shipvoice_test",
        collection=collection or f"k{uuid.uuid4().hex[:12]}",
        embed=embed,
    )


async def until(check, seconds: float = 120.0):
    """Poll `check` until it returns something truthy."""
    for _ in range(int(seconds * 2)):
        if found := await check():
            return found
        await asyncio.sleep(0.5)
    raise AssertionError("Vector Search did not catch up in time")


def run(db: MongoDB, work):
    async def go():
        try:
            return await work()
        finally:
            await db._collection.drop()
            await db.close()

    return asyncio.run(go())


def test_settings_fail_fast_with_problem_cause_fix(monkeypatch):
    with pytest.raises(ValueError, match="SHIPVOICE_MONGODB_URI is blank"):
        from_settings(Settings(openai_api_key="o"))
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(Settings(mongodb_uri="mongodb+srv://u:p@c.mongodb.net"))
    monkeypatch.delenv("SHIPVOICE_MONGODB_URI", raising=False)
    with pytest.raises(ValueError, match="connection string"):
        MongoDB()
    db = from_settings(
        Settings(mongodb_uri="mongodb+srv://u:p@c.mongodb.net", openai_api_key="o")
    )
    assert db.filters == ("source", "item", "parent")
    assert MongoDB(uri="mongodb://x", filters=("lang", "source")).filters == (
        "source",
        "item",
        "parent",
        "lang",
    )


@needs_server
def test_index_search_with_filters_reads_metadata_back_exactly():
    db = make()
    meta = {"source": "notion", "title": "Hours", "part": 1, "lang": "en", "x": None}

    async def work():
        await db.check()
        await db.index(
            "brand-a-client-1",
            [
                Document(id="notion:p1:0", text="aaaa", metadata=meta),
                Document(
                    id="notion:p2:0", text="aaab", metadata={**meta, "lang": "fr"}
                ),
                Document(id="drive:f1:0", text="aaac", metadata={"source": "drive"}),
            ],
        )
        await until(db.ready)
        both = await until(
            lambda: db.query(
                "brand-a-client-1", "aaaa", top_k=5, where={"source": "notion"}
            )
        )
        await until(lambda: _count(db, "brand-a-client-1", 3))
        english = await db.query(
            "brand-a-client-1",
            "aaaa",
            top_k=5,
            where={"source": "notion", "lang": "en"},
        )
        other = await db.query("brand-b-client-1", "aaaa", top_k=5)
        return both, english, other

    both, english, other = run(db, work)
    assert [h.id for h in both] == ["notion:p1:0", "notion:p2:0"]
    assert both[0].text == "aaaa" and both[0].score > 0.99
    assert both[0].metadata == {**meta, "embedding": "test/letters:4:4"}
    assert [h.id for h in english] == ["notion:p1:0"]
    assert other == []


async def _count(db: MongoDB, collection: str, n: int):
    hits = await db.query(collection, "aaaa", top_k=10)
    return hits if len(hits) == n else None


@needs_server
def test_same_ids_in_two_clients_never_mix_and_delete_and_drop():
    db = make()

    async def work():
        await db.index("a", [Document(id=f"s:{i}", text="ab") for i in range(600)])
        await db.index("b", [Document(id="s:0", text="cd")])
        first = await db.stored("a")
        await db.delete("a", ["s:0", "s:1", "never-stored"])
        after_a, after_b = await db.stored("a"), await db.stored("b")
        await db.drop("a")
        return first, after_a, after_b, await db.stored("a"), await db.stored("b")

    first, after_a, after_b, dropped, kept = run(db, work)
    assert len(first) == 600
    assert len(after_a) == 598 and "s:0" not in after_a
    assert list(after_b) == ["s:0"]
    assert dropped == {} and list(kept) == ["s:0"]


@needs_server
def test_missing_collection_reads_empty_and_another_size_is_refused():
    name = f"k{uuid.uuid4().hex[:12]}"
    db = make(name)

    async def work():
        empty = (
            await db.query("none", "aaaa", top_k=3),
            await db.stored("none"),
            await db.delete("none", ["x"]),
        )
        await db.index("c", [Document(id="x", text="a")])
        other = make(name, embed=three)
        try:
            with pytest.raises(EmbeddingMismatch, match="4 numbers"):
                await other.index("d", [Document(id="y", text="a")])
        finally:
            await other.close()
        return empty

    assert run(db, work) == ([], {}, None)

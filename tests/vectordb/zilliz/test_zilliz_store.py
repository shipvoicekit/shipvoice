"""Zilliz on its real client (pymilvus). The settings tests run everywhere.
The store tests run on Milvus Lite, a local Milvus in a file that serves the
same client, and are skipped when milvus-lite is not installed (CI installs
it)."""

import asyncio
import importlib.util

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.zilliz import Zilliz, from_settings

needs_lite = pytest.mark.skipif(
    importlib.util.find_spec("milvus_lite") is None, reason="needs milvus-lite"
)


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                zilliz_uri="",
                zilliz_token="",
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


three.name = "test/three"  # type: ignore[attr-defined]


@pytest.fixture
def db(tmp_path):
    from pymilvus import MilvusClient

    store = Zilliz(client=MilvusClient(uri=str(tmp_path / "milvus.db")), embed=letters)
    yield store
    asyncio.run(store.close())


def test_settings_fail_fast_with_problem_cause_fix():
    with pytest.raises(ValueError, match="SHIPVOICE_ZILLIZ_URI is blank"):
        from_settings(Settings(zilliz_token="t", openai_api_key="o"))
    with pytest.raises(ValueError, match="SHIPVOICE_ZILLIZ_TOKEN is blank"):
        from_settings(
            Settings(zilliz_uri="https://x.zillizcloud.com", openai_api_key="o")
        )
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(
            Settings(zilliz_uri="https://x.zillizcloud.com", zilliz_token="t")
        )
    made = from_settings(
        Settings(
            zilliz_uri="https://x.zillizcloud.com", zilliz_token="t", openai_api_key="o"
        )
    )
    assert made.uri == "https://x.zillizcloud.com"


def test_env_vars_and_missing_values(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_ZILLIZ_URI", raising=False)
    monkeypatch.delenv("SHIPVOICE_ZILLIZ_TOKEN", raising=False)
    with pytest.raises(ValueError, match="public endpoint"):
        Zilliz(token="t")
    with pytest.raises(ValueError, match="API key"):
        Zilliz(uri="https://x.zillizcloud.com")
    monkeypatch.setenv("SHIPVOICE_ZILLIZ_URI", "https://y.zillizcloud.com")
    monkeypatch.setenv("SHIPVOICE_ZILLIZ_TOKEN", "t")
    assert Zilliz().uri == "https://y.zillizcloud.com"


@needs_lite
def test_index_query_with_filter_reads_metadata_back_exactly(db):
    meta = {"source": "notion", "title": 'Say "hi"', "part": 1, "of": 2, "url": None}

    async def work():
        await db.check()
        await db.index(
            "brand-a-client-1",
            [
                Document(id="notion:p1:0", text="aaaa", metadata=meta),
                Document(id="drive:f1:0", text="aaab", metadata={"source": "drive"}),
            ],
        )
        hits = await db.query(
            "brand-a-client-1", "aaaa", top_k=5, where={"source": "notion"}
        )
        both = await db.query("brand-a-client-1", "aaaa", top_k=5)
        other = await db.query("brand-b-client-1", "aaaa", top_k=5)
        return hits, both, other

    hits, both, other = asyncio.run(work())
    assert [h.id for h in hits] == ["notion:p1:0"]
    assert hits[0].text == "aaaa" and hits[0].score > 0.99
    assert hits[0].metadata == {**meta, "embedding": "test/letters:4:4"}
    assert [h.id for h in both] == ["notion:p1:0", "drive:f1:0"]
    assert other == []


@needs_lite
def test_same_ids_in_two_clients_never_mix_and_delete_and_drop(db):
    async def work():
        await db.index("a", [Document(id=f"s:{i}", text="ab") for i in range(1200)])
        await db.index("b", [Document(id="s:0", text="cd")])
        first = await db.stored("a")
        await db.delete("a", ["s:0", "s:1", "never-stored"])
        after_a, after_b = await db.stored("a"), await db.stored("b")
        await db.drop("a")
        return first, after_a, after_b, await db.stored("a"), await db.stored("b")

    first, after_a, after_b, dropped, kept = asyncio.run(work())
    assert len(first) == 1200
    assert len(after_a) == 1198 and "s:0" not in after_a
    assert list(after_b) == ["s:0"]
    assert dropped == {} and list(kept) == ["s:0"]


@needs_lite
def test_reindex_replaces_and_a_missing_collection_reads_empty(db):
    async def work():
        empty = (
            await db.query("none", "aaaa", top_k=3),
            await db.stored("none"),
            await db.delete("none", ["x"]),
            await db.drop("none"),
        )
        await db.index("c", [Document(id="x", text="aaaa")])
        await db.index("c", [Document(id="x", text="bbbb")])
        return empty, await db.query("c", "bbbb", top_k=5)

    empty, hits = asyncio.run(work())
    assert empty == ([], {}, None, None)
    assert [(h.id, h.text) for h in hits] == [("x", "bbbb")]


@needs_lite
def test_another_embedding_size_is_refused(db, tmp_path):
    from pymilvus import MilvusClient

    asyncio.run(db.index("c", [Document(id="x", text="a")]))
    asyncio.run(db.close())
    other = Zilliz(client=MilvusClient(uri=str(tmp_path / "milvus.db")), embed=three)
    with pytest.raises(EmbeddingMismatch, match="4 numbers"):
        asyncio.run(other.index("d", [Document(id="y", text="a")]))
    asyncio.run(other.close())

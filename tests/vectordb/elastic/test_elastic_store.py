"""Elastic on its real client (elasticsearch's AsyncElasticsearch). The
settings tests run everywhere. The store tests need an Elasticsearch 8.12 or
later: set SHIPVOICE_TEST_ELASTIC to its URL, and SHIPVOICE_TEST_ELASTIC_API_KEY
when it has security on, to run them; without it they are skipped."""

import asyncio
import os
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.elastic import Elastic, from_settings

SERVER = os.environ.get("SHIPVOICE_TEST_ELASTIC", "")
KEY = os.environ.get("SHIPVOICE_TEST_ELASTIC_API_KEY") or None
needs_server = pytest.mark.skipif(
    not SERVER, reason="set SHIPVOICE_TEST_ELASTIC to an Elasticsearch URL"
)


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                elastic_url="",
                elastic_api_key="",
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


def make(index: str | None = None, embed=letters, api_key=KEY) -> Elastic:
    from elasticsearch import AsyncElasticsearch

    return Elastic(
        client=AsyncElasticsearch(SERVER, api_key=api_key),
        index=index or f"shipvoice-test-{uuid.uuid4().hex[:12]}",
        embed=embed,
    )


def run(db: Elastic, work):
    async def go():
        try:
            return await work()
        finally:
            await db._client.indices.delete(
                index=db.index_name, ignore_unavailable=True
            )
            await db.close()

    return asyncio.run(go())


def test_settings_fail_fast_with_problem_cause_fix(monkeypatch):
    with pytest.raises(ValueError, match="SHIPVOICE_ELASTIC_URL is blank"):
        from_settings(Settings(elastic_api_key="k", openai_api_key="o"))
    with pytest.raises(ValueError, match="SHIPVOICE_ELASTIC_API_KEY is blank"):
        from_settings(
            Settings(elastic_url="https://x.elastic.cloud", openai_api_key="o")
        )
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(
            Settings(elastic_url="https://x.elastic.cloud", elastic_api_key="k")
        )
    monkeypatch.delenv("SHIPVOICE_ELASTIC_URL", raising=False)
    monkeypatch.delenv("SHIPVOICE_ELASTIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="endpoint"):
        Elastic(api_key="k")
    with pytest.raises(ValueError, match="API key"):
        Elastic(url="https://x.elastic.cloud")
    db = from_settings(
        Settings(
            elastic_url="https://x.elastic.cloud",
            elastic_api_key="k",
            openai_api_key="o",
        )
    )
    assert (db.url, db.index_name) == ("https://x.elastic.cloud", "shipvoice-knowledge")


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
        both = await db.query(
            "brand-a-client-1", "aaaa", top_k=5, where={"source": "notion"}
        )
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
    assert both[0].text == "aaaa" and both[0].score == pytest.approx(1.0, abs=1e-3)
    assert both[0].metadata == {**meta, "embedding": "test/letters:4:4"}
    assert [h.id for h in english] == ["notion:p1:0"]
    assert other == []


@needs_server
def test_same_ids_in_two_clients_never_mix_and_stored_pages_delete_drop(monkeypatch):
    import shipvoice.vectordb.elastic as es

    monkeypatch.setattr(es, "PAGE", 70)
    db = make()

    async def work():
        await db.index("a", [Document(id=f"s:{i}", text="ab") for i in range(300)])
        await db.index("b", [Document(id="s:0", text="cd")])
        first = await db.stored("a")
        await db.delete("a", ["s:0", "s:1", "never-stored"])
        after_a, after_b = await db.stored("a"), await db.stored("b")
        await db.drop("a")
        return first, after_a, after_b, await db.stored("a"), await db.stored("b")

    first, after_a, after_b, dropped, kept = run(db, work)
    assert len(first) == 300
    assert len(after_a) == 298 and "s:0" not in after_a
    assert list(after_b) == ["s:0"]
    assert dropped == {} and list(kept) == ["s:0"]


@needs_server
def test_reindex_replaces_missing_index_reads_empty_and_another_size_is_refused():
    name = f"shipvoice-test-{uuid.uuid4().hex[:12]}"
    db = make(name)

    async def work():
        empty = (
            await db.query("none", "aaaa", top_k=3),
            await db.stored("none"),
            await db.delete("none", ["x"]),
            await db.drop("none"),
        )
        await db.index("c", [Document(id="x", text="aaaa")])
        await db.index("c", [Document(id="x", text="bbbb")])
        hits = await db.query("c", "bbbb", top_k=5)
        other = make(name, embed=three)
        try:
            with pytest.raises(EmbeddingMismatch, match="4 numbers"):
                await other.index("d", [Document(id="y", text="a")])
        finally:
            await other.close()
        return empty, hits

    empty, hits = run(db, work)
    assert empty == ([], {}, None, None)
    assert [(h.id, h.text) for h in hits] == [("x", "bbbb")]


@needs_server
@pytest.mark.skipif(KEY is None, reason="needs a server with security on")
def test_check_raises_on_a_refused_key():
    db = make(api_key="bm90LWEta2V5Om5vcGU=")

    async def work():
        with pytest.raises(Exception, match=r"(?i)authentication|401"):
            await db.check()

    asyncio.run(work())
    asyncio.run(db.close())

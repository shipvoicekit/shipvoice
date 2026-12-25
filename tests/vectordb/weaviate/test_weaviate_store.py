"""Weaviate on its real client (weaviate-client). The settings and naming
tests run everywhere. The store tests need a Weaviate server: set
SHIPVOICE_TEST_WEAVIATE to its host:port:grpc_port, for example
127.0.0.1:8080:50051, to run them; without it they are skipped."""

import asyncio
import os
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import EMBEDDING_KEY, Document
from shipvoice.vectordb.weaviate import Weaviate, from_settings, tenant

SERVER = os.environ.get("SHIPVOICE_TEST_WEAVIATE", "")
needs_server = pytest.mark.skipif(
    not SERVER, reason="set SHIPVOICE_TEST_WEAVIATE=host:port:grpc_port"
)


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                weaviate_url="",
                weaviate_api_key="",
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


def make() -> Weaviate:
    import weaviate

    host, port, grpc = SERVER.split(":")
    client = weaviate.use_async_with_local(
        host=host, port=int(port), grpc_port=int(grpc)
    )
    # A collection of its own for each test, so tests never see each other.
    return Weaviate(
        client=client, collection=f"Test{uuid.uuid4().hex[:12]}", embed=letters
    )


async def cleanup(db: Weaviate) -> None:
    client = await db._client()
    await client.collections.delete(db.collection_name)
    await db.close()


def run(db: Weaviate, work):
    async def go():
        try:
            return await work()
        finally:
            await cleanup(db)

    return asyncio.run(go())


def test_settings_fail_fast_with_problem_cause_fix():
    with pytest.raises(ValueError, match="SHIPVOICE_WEAVIATE_URL is blank"):
        from_settings(Settings(weaviate_api_key="k", openai_api_key="o"))
    with pytest.raises(ValueError, match="SHIPVOICE_WEAVIATE_API_KEY is blank"):
        from_settings(
            Settings(weaviate_url="https://x.weaviate.cloud", openai_api_key="o")
        )
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(
            Settings(weaviate_url="https://x.weaviate.cloud", weaviate_api_key="k")
        )
    db = from_settings(
        Settings(
            weaviate_url="https://x.weaviate.cloud",
            weaviate_api_key="k",
            openai_api_key="o",
        )
    )
    assert db.url == "https://x.weaviate.cloud" and db.collection_name


def test_a_url_and_key_reach_the_cluster_when_the_extra_is_installed(monkeypatch):
    weaviate = pytest.importorskip("weaviate")
    asked = {}

    class Cluster:
        def is_connected(self):
            return "connected" in asked

        async def connect(self):
            asked["connected"] = True

    def cloud(cluster_url, auth_credentials):
        asked["url"] = cluster_url
        return Cluster()

    monkeypatch.setattr(weaviate, "use_async_with_weaviate_cloud", cloud)
    db = Weaviate(url="https://x.weaviate.cloud", api_key="k", embed=letters)
    asyncio.run(db._client())
    assert asked == {"url": "https://x.weaviate.cloud", "connected": True}


def test_env_vars_and_missing_values(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_WEAVIATE_URL", raising=False)
    monkeypatch.delenv("WEAVIATE_URL", raising=False)
    monkeypatch.delenv("SHIPVOICE_WEAVIATE_API_KEY", raising=False)
    monkeypatch.delenv("WEAVIATE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="URL"):
        Weaviate(api_key="k")
    with pytest.raises(ValueError, match="API key"):
        Weaviate(url="https://x.weaviate.cloud")
    monkeypatch.setenv("SHIPVOICE_WEAVIATE_URL", "https://y.weaviate.cloud")
    monkeypatch.setenv("SHIPVOICE_WEAVIATE_API_KEY", "k")
    assert Weaviate().url == "https://y.weaviate.cloud"


def test_each_collection_gets_its_own_valid_tenant_name():
    assert tenant("brand1-client2") == "brand1-client2"
    odd = [tenant("brand 1/client"), tenant("brand_1/client"), tenant("x" * 80)]
    assert all(
        len(t) <= 64 and t.replace("-", "").replace("_", "").isalnum() for t in odd
    )
    assert len(set(odd)) == 3


@needs_server
def test_index_query_with_filter_reads_metadata_back_exactly():
    db = make()
    meta = {"source": "notion", "title": "Hours", "part": 1, "of": 2, "url": None}

    async def work():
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
        other = await db.query("brand-b-client-1", "aaaa", top_k=5)
        return hits, other

    hits, other = run(db, work)
    assert [h.id for h in hits] == ["notion:p1:0"]
    assert hits[0].text == "aaaa" and hits[0].score > 0.99
    assert {k: v for k, v in hits[0].metadata.items() if k != EMBEDDING_KEY} == meta
    assert other == []


@needs_server
def test_stored_pages_and_delete_and_drop():
    db = make()
    docs = [Document(id=f"s:{i}", text="ab" * (i % 5 + 1)) for i in range(450)]

    async def work():
        await db.index("c", docs)
        first = await db.stored("c")
        await db.delete("c", ["s:0", "s:1", "never-stored"])
        after = await db.stored("c")
        await db.drop("c")
        return first, after, await db.stored("c")

    first, after, dropped = run(db, work)
    assert len(first) == 450 and set(first) == {d.id for d in docs}
    assert len(after) == 448 and "s:0" not in after
    assert dropped == {}


@needs_server
def test_reindex_replaces_and_check_writes_nothing():
    db = make()

    async def work():
        await db.check()
        client = await db._client()
        made = await client.collections.exists(db.collection_name)
        await db.index("c", [Document(id="x", text="aaaa")])
        await db.index("c", [Document(id="x", text="bbbb")])
        await db.check()
        return made, await db.query("c", "bbbb", top_k=5)

    made, hits = run(db, work)
    assert made is False
    assert [(h.id, h.text) for h in hits] == [("x", "bbbb")]


@needs_server
def test_missing_collection_reads_empty():
    db = make()

    async def work():
        return (
            await db.query("none", "aaaa", top_k=3),
            await db.stored("none"),
            await db.delete("none", ["x"]),
        )

    assert run(db, work) == ([], {}, None)

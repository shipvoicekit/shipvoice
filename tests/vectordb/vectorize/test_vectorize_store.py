"""Cloudflare Vectorize on its real clients (cloudflare and openai), against a
small Vectorize served on localhost: it keeps each index's configuration,
metadata indexes and vectors, ranks by cosine, filters on indexed metadata,
lists ids by cursor and reads them back, as Vectorize's v2 API does, and
OpenAI's embeddings API."""

import asyncio
import json
import math

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.vectorize import Vectorize, from_settings
from tests.plugins.service import Call, Service, openai_embeddings

ACCOUNT = "acc123"
TOKEN = "cf-token-test"
VECTOR = [0.1, 0.2, 0.3, 0.4]
LONG = "brand-0d6f6b9e-2a51-4b8e-9d55-6c1d2a7f3e10-client-91c7d0f4-58aa-4a3e"
COLLECTIONS = [
    "brand-a-client-1",
    "brand-b-client-1",
    "a",
    "b",
    "c",
    "none",
    "shipvoice-check",
    LONG,
]


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                vectorize_account_id="",
                vectorize_api_token="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
            ),
            **values,
        }
    )


def ok(result):
    return 200, {"success": True, "errors": [], "messages": [], "result": result}


def fail(status: int, code: int, message: str):
    return status, {
        "success": False,
        "errors": [{"code": code, "message": message}],
        "messages": [],
    }


class Cloudflare:
    """One Cloudflare account's Vectorize indexes, kept in memory."""

    def __init__(self, service: Service, names: list[str]):
        self.indexes: dict[str, dict] = {}
        self.page_sizes: list[int] = []
        root = f"/accounts/{ACCOUNT}/vectorize/v2/indexes"
        service.on("POST", root, self.create)
        for name in names:
            base = f"{root}/{name}"
            service.on("GET", base, self.answer(name, self.get))
            service.on("DELETE", base, self.answer(name, self.delete))
            service.on("POST", f"{base}/upsert", self.answer(name, self.upsert))
            service.on("POST", f"{base}/query", self.answer(name, self.query))
            service.on("POST", f"{base}/get_by_ids", self.answer(name, self.get_by_ids))
            service.on(
                "POST", f"{base}/delete_by_ids", self.answer(name, self.delete_by_ids)
            )
            service.on("GET", f"{base}/list", self.answer(name, self.list))
            service.on(
                "POST", f"{base}/metadata_index/create", self.answer(name, self.meta)
            )
            service.on(
                "GET", f"{base}/metadata_index/list", self.answer(name, self.metas)
            )

    def _refused(self, call: Call):
        if call.headers.get("authorization") != f"Bearer {TOKEN}":
            return fail(401, 10000, "Authentication error")
        return None

    def answer(self, name: str, how):
        def serve(call: Call):
            if refused := self._refused(call):
                return refused
            if name not in self.indexes:
                return fail(404, 3000, "vectorize.index.not_found")
            return how(self.indexes[name], name, call)

        return serve

    def create(self, call: Call):
        if refused := self._refused(call):
            return refused
        body = call.body
        assert body["config"]["metric"] == "cosine" and len(body["name"]) <= 64
        if body["name"] in self.indexes:
            return fail(409, 3002, "vectorize.index.duplicate_name")
        self.indexes[body["name"]] = {
            "config": body["config"],
            "meta": [],
            "vectors": {},
        }
        return ok(
            {
                "name": body["name"],
                "config": body["config"],
                "description": body["description"],
            }
        )

    def get(self, index, name, call):
        return ok({"name": name, "config": index["config"]})

    def delete(self, index, name, call):
        del self.indexes[name]
        return ok(None)

    def meta(self, index, name, call):
        assert call.body["indexType"] == "string"
        assert not index["vectors"], "metadata indexes must come before vectors"
        index["meta"].append(call.body["propertyName"])
        return ok({"mutationId": "m"})

    def metas(self, index, name, call):
        return ok(
            {
                "metadataIndexes": [
                    {"propertyName": p, "indexType": "string"} for p in index["meta"]
                ]
            }
        )

    def upsert(self, index, name, call):
        assert call.headers["content-type"] == "application/x-ndjson"
        raw = call.body if isinstance(call.body, str) else json.dumps(call.body)
        for line in raw.splitlines():
            row = json.loads(line)
            assert len(row["values"]) == index["config"]["dimensions"]
            index["vectors"][row["id"]] = row
        return ok({"mutationId": "m"})

    def query(self, index, name, call):
        body = call.body
        assert body["returnMetadata"] == "all" and body["topK"] <= 50
        rows = list(index["vectors"].values())
        for key, want in (body.get("filter") or {}).items():
            assert key in index["meta"], f"{key} has no metadata index"
            rows = [r for r in rows if r["metadata"].get(key) == want]
        q = body["vector"]

        def cos(v):
            return sum(x * y for x, y in zip(v, q, strict=True)) / (
                math.hypot(*v) * math.hypot(*q)
            )

        ranked = sorted(rows, key=lambda r: -cos(r["values"]))[: body["topK"]]
        matches = [
            {"id": r["id"], "score": cos(r["values"]), "metadata": r["metadata"]}
            for r in ranked
        ]
        return ok({"count": len(matches), "matches": matches})

    def get_by_ids(self, index, name, call):
        assert len(call.body["ids"]) <= 20
        return ok(
            [index["vectors"][i] for i in call.body["ids"] if i in index["vectors"]]
        )

    def delete_by_ids(self, index, name, call):
        for i in call.body["ids"]:
            index["vectors"].pop(i, None)
        return ok({"mutationId": "m"})

    def list(self, index, name, call):
        count = int(call.query["count"][0])
        ids = sorted(index["vectors"])
        start = int(call.query.get("cursor", ["0"])[0])
        page = ids[start : start + count]
        self.page_sizes.append(len(page))
        more = start + count < len(ids)
        return ok(
            {
                "count": len(page),
                "totalCount": len(ids),
                "isTruncated": more,
                "nextCursor": str(start + count) if more else None,
                "vectors": [{"id": i} for i in page],
            }
        )


async def letters(texts: list[str]) -> list[list[float]]:
    """A tiny embedding: how often a, b, c and d appear in the text."""
    return [[float(t.count(c)) + 0.01 for c in "abcd"] for t in texts]


letters.name = "test/letters:4"  # type: ignore[attr-defined]


async def three(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0, 0.0] for _ in texts]


def make(service: Service, token: str = TOKEN, embed=letters) -> Vectorize:
    from cloudflare import AsyncCloudflare

    client = AsyncCloudflare(api_token=token, base_url=service.url, max_retries=0)
    return Vectorize(account_id=ACCOUNT, api_token=token, embed=embed, client=client)


@pytest.fixture
def cloudflare(service: Service, monkeypatch: pytest.MonkeyPatch) -> Cloudflare:
    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings(VECTOR))
    namer = Vectorize(account_id=ACCOUNT, api_token="x")
    return Cloudflare(service, [namer.index_name(c) for c in COLLECTIONS])


def run(db: Vectorize, work):
    async def go():
        try:
            return await work()
        finally:
            await db.close()

    return asyncio.run(go())


def test_settings_fail_fast_with_problem_cause_fix(monkeypatch):
    with pytest.raises(ValueError, match="SHIPVOICE_VECTORIZE_ACCOUNT_ID is blank"):
        from_settings(Settings(vectorize_api_token="t", openai_api_key="o"))
    with pytest.raises(ValueError, match="SHIPVOICE_VECTORIZE_API_TOKEN is blank"):
        from_settings(Settings(vectorize_account_id="a", openai_api_key="o"))
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(Settings(vectorize_account_id="a", vectorize_api_token="t"))
    monkeypatch.delenv("SHIPVOICE_VECTORIZE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("SHIPVOICE_VECTORIZE_API_TOKEN", raising=False)
    with pytest.raises(ValueError, match="account ID"):
        Vectorize(api_token="t")
    with pytest.raises(ValueError, match="Vectorize Edit"):
        Vectorize(account_id="a")


def test_index_names_are_valid_and_never_shared():
    db = Vectorize(account_id="a", api_token="t")
    assert db.index_name("brand1-client2") == "shipvoice-brand1-client2"
    odd = {db.index_name(n) for n in ("A/b", "a b", "x" * 200, LONG, "Brand1-Client2")}
    assert len(odd) == 5
    assert all(len(n) <= 64 and n[0].isalpha() and n == n.lower() for n in odd)
    assert all(set(n) <= set("abcdefghijklmnopqrstuvwxyz0123456789-") for n in odd)


def test_check_passes_on_an_empty_account_and_fails_on_a_refused_token(
    cloudflare, service
):
    run(make(service), lambda: make(service).check())
    with pytest.raises(Exception, match="Authentication error"):
        db = make(service, token="wrong")
        run(db, db.check)
    assert cloudflare.indexes == {}  # checking writes nothing


def test_index_search_with_filters_reads_metadata_back_exactly(cloudflare, service):
    db = make(service)
    meta = {"source": "notion", "title": "Hours", "part": 1, "lang": "en", "x": None}

    async def work():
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
    assert both[0].text == "aaaa" and both[0].score == pytest.approx(1.0, abs=1e-6)
    assert both[0].metadata == {**meta, "embedding": "test/letters:4:4"}
    assert [h.id for h in english] == ["notion:p1:0"]
    assert other == []
    assert cloudflare.indexes["shipvoice-brand-a-client-1"]["meta"] == [
        "source",
        "item",
        "parent",
    ]


def test_each_client_has_its_own_index_stored_pages_delete_drop(
    cloudflare, service, monkeypatch
):
    import shipvoice.vectordb.vectorize as vz

    monkeypatch.setattr(vz, "PAGE", 70)
    monkeypatch.setattr(vz, "BATCH", 40)
    db = make(service)

    async def work():
        await db.index("a", [Document(id=f"s:{i}", text="ab") for i in range(300)])
        await db.index("b", [Document(id="s:0", text="cd")])
        first = await db.stored("a")
        await db.delete("a", ["s:0", "s:1", "never-stored"])
        after_a, after_b = await db.stored("a"), await db.stored("b")
        await db.drop("a")
        return first, after_a, after_b, await db.stored("a"), await db.stored("b")

    first, after_a, after_b, dropped, kept = run(db, work)
    assert len(first) == 300 and cloudflare.page_sizes[:5] == [70, 70, 70, 70, 20]
    assert len(after_a) == 298 and "s:0" not in after_a
    assert list(after_b) == ["s:0"]
    assert dropped == {} and list(kept) == ["s:0"]
    assert set(cloudflare.indexes) == {"shipvoice-b"}


def test_reindex_replaces_missing_index_reads_empty_and_another_embedding_is_refused(
    cloudflare, service
):
    db = make(service)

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
        other = make(service, embed=three)
        try:
            # The collection's own index already says which embedding filled it.
            with pytest.raises(EmbeddingMismatch, match="test/letters:4"):
                await other.index("c", [Document(id="y", text="a")])
        finally:
            await other.close()
        return empty, hits

    empty, hits = run(db, work)
    assert empty == ([], {}, None, None)
    assert [(h.id, h.text) for h in hits] == [("x", "bbbb")]
    assert "shipvoice-none" not in cloudflare.indexes


def test_too_long_a_document_is_refused_before_writing(cloudflare, service):
    db = make(service)
    with pytest.raises(ValueError, match="too long for Vectorize"):
        run(db, lambda: db.index("c", [Document(id="big", text="a" * 11_000)]))


def test_openai_embeddings_through_from_settings_and_a_long_collection(
    cloudflare, service
):
    from cloudflare import AsyncCloudflare

    db = from_settings(
        Settings(
            vectorize_account_id=ACCOUNT, vectorize_api_token=TOKEN, openai_api_key="sk"
        )
    )
    db._client_obj = AsyncCloudflare(
        api_token=TOKEN, base_url=service.url, max_retries=0
    )

    async def work():
        await db.index(LONG, [Document(id="x", text="hours 9 to 5")])
        return await db.query(LONG, "hours", top_k=1)

    (hit,) = run(db, work)
    assert (
        hit.id == "x" and hit.metadata["embedding"] == "openai/text-embedding-3-small:4"
    )

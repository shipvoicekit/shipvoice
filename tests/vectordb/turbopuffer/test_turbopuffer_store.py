"""Turbopuffer on its real clients (turbopuffer and openai), against a small
turbopuffer served on localhost: it keeps the rows each namespace is written,
ranks them by cosine distance, filters, pages by id and deletes, as
turbopuffer's v2 API does, and OpenAI's embeddings API."""

import asyncio
import base64
import json
import math
import struct
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document
from shipvoice.vectordb.turbopuffer import Turbopuffer, from_settings
from tests.plugins.service import Call, Service, openai_embeddings

VECTOR = [0.1, 0.2, 0.3, 0.4]
SIGNATURE = "openai/text-embedding-3-small:4"
NAMESPACES = ["client-a", "client-b", "shipvoice-check"]


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                turbopuffer_api_key="",
                turbopuffer_region="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
            ),
            **values,
        }
    )


def _vector(value) -> list[float]:
    if isinstance(value, str):
        raw = base64.b64decode(value)
        return list(struct.unpack(f"<{len(raw) // 4}f", raw))
    return list(value)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return 1.0 - dot / (math.hypot(*a) * math.hypot(*b))


def _match(row: dict, condition) -> bool:
    if condition is None:
        return True
    if condition[0] == "And":
        return all(_match(row, c) for c in condition[1])
    key, op, value = condition
    if op == "Eq":
        return row.get(key) == value
    if op == "Gt":
        return row.get(key) is not None and row.get(key) > value
    raise AssertionError(f"filter op {op} not served here")


class Puffer:
    """turbopuffer's namespaces, kept in memory."""

    def __init__(self, service: Service, key: str = "tpuf-test"):
        self.rows: dict[str, dict[str, dict]] = {}
        self.key = key
        for name in NAMESPACES:
            ns = f"shipvoice-{name}"
            service.on("POST", f"/v2/namespaces/{ns}", self.write(ns))
            service.on("POST", f"/v2/namespaces/{ns}/query", self.query(ns))
            service.on("DELETE", f"/v2/namespaces/{ns}", self.delete_all(ns))

    def _refused(self, call: Call):
        if call.headers.get("authorization") != f"Bearer {self.key}":
            return 401, {"status": "error", "error": "unauthorized: bad api key"}
        return None

    def _missing(self, ns: str):
        return 404, {"status": "error", "error": f"namespace '{ns}' was not found"}

    def write(self, ns: str):
        def answer(call: Call):
            if refused := self._refused(call):
                return refused
            body = call.body
            if "upsert_rows" in body:
                assert body["distance_metric"] == "cosine_distance"
                rows = self.rows.setdefault(ns, {})
                for row in body["upsert_rows"]:
                    rows[row["id"]] = {**row, "vector": _vector(row["vector"])}
            elif ns not in self.rows:
                return self._missing(ns)
            for row_id in body.get("deletes", []):
                self.rows[ns].pop(row_id, None)
            return 200, {"status": "OK", "message": "ok", "rows_affected": 1}

        return answer

    def query(self, ns: str):
        def answer(call: Call):
            if refused := self._refused(call):
                return refused
            if ns not in self.rows:
                return self._missing(ns)
            body = call.body
            rows = [r for r in self.rows[ns].values() if _match(r, body.get("filters"))]
            field, *how = body["rank_by"]
            if field == "vector":
                assert how[0] == "ANN"
                ranked = sorted(
                    ({**r, "$dist": _cosine(r["vector"], how[1])} for r in rows),
                    key=lambda r: r["$dist"],
                )
            else:
                assert (field, how) == ("id", ["asc"])
                ranked = sorted(rows, key=lambda r: r["id"])
            keep = set(body.get("include_attributes", [])) | {"id", "$dist"}
            out = [
                {k: v for k, v in r.items() if k in keep}
                for r in ranked[: body["top_k"]]
            ]
            return 200, {"rows": out, "billing": {}, "performance": {}}

        return answer

    def delete_all(self, ns: str):
        def answer(call: Call):
            if refused := self._refused(call):
                return refused
            if self.rows.pop(ns, None) is None:
                return self._missing(ns)
            return 200, {"status": "OK"}

        return answer


def make(service: Service, key: str = "tpuf-test") -> Turbopuffer:
    from turbopuffer import AsyncTurbopuffer

    db = from_settings(
        Settings(
            turbopuffer_api_key=key,
            turbopuffer_region="gcp-us-central1",
            openai_api_key="sk-test",
        )
    )
    db._client_obj = AsyncTurbopuffer(api_key=key, base_url=service.url, max_retries=0)
    return db


@pytest.fixture
def puffer(service: Service, monkeypatch: pytest.MonkeyPatch) -> Puffer:
    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings(VECTOR))
    return Puffer(service)


def test_settings_fail_fast_with_problem_cause_fix():
    with pytest.raises(ValueError, match="SHIPVOICE_TURBOPUFFER_API_KEY is blank"):
        from_settings(
            Settings(turbopuffer_region="gcp-us-central1", openai_api_key="o")
        )
    with pytest.raises(ValueError, match="SHIPVOICE_TURBOPUFFER_REGION is blank"):
        from_settings(Settings(turbopuffer_api_key="k", openai_api_key="o"))
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(
            Settings(turbopuffer_api_key="k", turbopuffer_region="gcp-us-central1")
        )


def test_env_vars_and_namespace_names(monkeypatch):
    for name in (
        "SHIPVOICE_TURBOPUFFER_API_KEY",
        "TURBOPUFFER_API_KEY",
        "SHIPVOICE_TURBOPUFFER_REGION",
        "TURBOPUFFER_REGION",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="API key"):
        Turbopuffer(region="gcp-us-central1")
    with pytest.raises(ValueError, match="region"):
        Turbopuffer(api_key="k")
    monkeypatch.setenv("SHIPVOICE_TURBOPUFFER_API_KEY", "k")
    monkeypatch.setenv("SHIPVOICE_TURBOPUFFER_REGION", "aws-us-east-1")
    db = Turbopuffer()
    assert db.region == "aws-us-east-1"
    assert db.namespace("brand1-client2") == "shipvoice-brand1-client2"
    odd = {db.namespace("a/b"), db.namespace("a b"), db.namespace("x" * 200)}
    assert len(odd) == 3 and all(len(n) <= 128 for n in odd)


def test_index_writes_rows_into_the_collections_namespace(puffer, service):
    db = make(service)
    meta = {"source": "notion", "part": 0, "url": None, "tags": ["a"]}
    docs = [Document(id="notion:é/1:0", text="hours 9 to 5", metadata=meta)]
    assert asyncio.run(db.index("client-a", docs)) == 1

    (write,) = service.made("POST", "/v2/namespaces/shipvoice-client-a")
    assert write.headers["authorization"] == "Bearer tpuf-test"
    assert write.body["schema"]["text"] == {"type": "string", "full_text_search": True}
    (row,) = write.body["upsert_rows"]
    assert uuid.UUID(row.pop("id"))
    assert _vector(row.pop("vector")) == pytest.approx(VECTOR)
    stamped = {**meta, "embedding": SIGNATURE}
    assert row == {
        "source": "notion",
        "part": 0,
        "embedding": SIGNATURE,
        "text": "hours 9 to 5",
        "shipvoice_id": "notion:é/1:0",
        "shipvoice_metadata": json.dumps(stamped),
    }


def test_query_ranks_filters_and_reads_metadata_back_exactly(puffer, service):
    db = make(service)
    meta = {"source": "notion", "title": "Hours", "part": 1, "of": 2}

    async def work():
        await db.index(
            "client-a",
            [
                Document(id="n:1", text="a", metadata=meta),
                Document(id="d:1", text="b", metadata={"source": "drive"}),
            ],
        )
        one = await db.query("client-a", "a", top_k=5, where={"source": "notion"})
        return one, await db.query("client-a", "a", top_k=5)

    (hit,), both = asyncio.run(work())
    assert (hit.id, hit.text) == ("n:1", "a")
    assert hit.score == pytest.approx(1.0)
    assert hit.metadata == {**meta, "embedding": SIGNATURE}
    assert {h.id for h in both} == {"n:1", "d:1"}
    queries = service.made("POST", "/v2/namespaces/shipvoice-client-a/query")
    (filtered,) = [c for c in queries if "filters" in c.body]
    assert filtered.body["filters"] == ["source", "Eq", "notion"]


def test_clients_never_mix_and_a_missing_namespace_reads_empty(puffer, service):
    db = make(service)

    async def work():
        await db.index("client-a", [Document(id="x", text="a")])
        found = await db.query("client-b", "a", top_k=5), await db.stored("client-b")
        await db.delete("client-b", ["x"])
        await db.drop("client-b")
        return found, await db.stored("client-a")

    (hits, held), kept = asyncio.run(work())
    assert hits == [] and held == {}
    assert list(kept) == ["x"]


def test_stored_pages_by_id_and_delete_and_drop(puffer, service, monkeypatch):
    import shipvoice.vectordb.turbopuffer as tp

    monkeypatch.setattr(tp, "PAGE", 7)
    db = make(service)
    docs = [Document(id=f"s:{i}", text="ab") for i in range(30)]

    async def work():
        await db.index("client-a", docs)
        before = len(service.made("POST", "/v2/namespaces/shipvoice-client-a/query"))
        first = await db.stored("client-a")
        pages = len(service.made("POST", "/v2/namespaces/shipvoice-client-a/query"))
        second = service.made("POST", "/v2/namespaces/shipvoice-client-a/query")
        pages -= before
        assert second[before + 1].body["filters"][1] == "Gt"
        await db.delete("client-a", ["s:0", "s:1", "never-stored"])
        after = await db.stored("client-a")
        await db.drop("client-a")
        return first, pages, after, await db.stored("client-a")

    first, pages, after, dropped = asyncio.run(work())
    assert set(first) == {d.id for d in docs}
    assert pages == 5
    assert len(after) == 28 and "s:0" not in after
    assert dropped == {}


def test_check_passes_with_a_working_key_and_raises_on_a_refused_one(puffer, service):
    asyncio.run(make(service).check())
    with pytest.raises(Exception, match=r"(?i)unauthori"):
        asyncio.run(make(service, key="wrong").check())
    assert all("upsert_rows" not in (c.body or {}) for c in service.calls)

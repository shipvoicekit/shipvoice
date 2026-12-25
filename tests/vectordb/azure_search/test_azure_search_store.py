"""Azure AI Search on its real clients (azure-search-documents and openai),
against a small Azure AI Search served on localhost: it keeps the index
definition and the documents written, filters with the OData the module
writes, ranks by cosine and scores as Azure does, sorts and pages, and
OpenAI's embeddings API."""

import asyncio
import math
import re

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.azure_search import AzureSearch, from_settings
from tests.plugins.service import Call, Service, openai_embeddings

KEY = "admin-key-test"
INDEX = "shipvoice-knowledge"
BASE = f"/indexes('{INDEX}')"
VECTOR = [0.1, 0.2, 0.3, 0.4]


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                azure_search_endpoint="",
                azure_search_api_key="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
            ),
            **values,
        }
    )


_CLAUSE = re.compile(r"(\w+) (eq|gt) '((?:[^']|'')*)'")


def _match(doc: dict, odata: str | None) -> bool:
    """The OData filters the module writes: clauses joined by `and`."""
    if not odata:
        return True
    clauses = odata.split(" and ")
    for clause in clauses:
        found = _CLAUSE.fullmatch(clause)
        assert found, f"filter not served here: {odata}"
        field, op, value = (
            found.group(1),
            found.group(2),
            found.group(3).replace("''", "'"),
        )
        have = doc.get(field)
        if op == "eq" and have != value:
            return False
        if op == "gt" and (have is None or not have > value):
            return False
    return True


class Search:
    """One Azure AI Search service, kept in memory."""

    def __init__(self, service: Service):
        self.index: dict | None = None
        self.docs: dict[str, dict] = {}
        service.on("GET", BASE, self.get_index)
        service.on("PUT", BASE, self.create_index)
        service.on("POST", f"{BASE}/docs/search.index", self.write)
        service.on("POST", f"{BASE}/docs/search.post.search", self.search)

    def _refused(self, call: Call):
        if call.headers.get("api-key") != KEY:
            return 403, {"error": {"code": "", "message": "Authorization failed."}}
        return None

    def _missing(self):
        return 404, {
            "error": {"code": "", "message": f"The index '{INDEX}' was not found."}
        }

    def get_index(self, call: Call):
        if refused := self._refused(call):
            return refused
        return (200, self.index) if self.index else self._missing()

    def create_index(self, call: Call):
        if refused := self._refused(call):
            return refused
        if self.index:
            return 409, {
                "error": {"code": "ResourceNameAlreadyInUse", "message": "taken"}
            }
        body = call.body
        assert body["name"] == INDEX
        fields = {f["name"]: f for f in body["fields"]}
        assert fields["id"]["key"] and fields["tenant"]["filterable"]
        assert fields["shipvoice_id"]["sortable"] and fields["text"]["searchable"]
        assert fields["vector"]["type"] == "Collection(Edm.Single)"
        assert (
            body["vectorSearch"]["algorithms"][0]["hnswParameters"]["metric"]
            == "cosine"
        )
        self.index = body
        return 201, body

    def write(self, call: Call):
        if refused := self._refused(call):
            return refused
        if not self.index:
            return self._missing()
        names = {f["name"] for f in self.index["fields"]}
        dims = next(f for f in self.index["fields"] if f["name"] == "vector")[
            "dimensions"
        ]
        out = []
        for action in call.body["value"]:
            kind = action.pop("@search.action")
            key = action["id"]
            if kind == "upload":
                assert set(action) <= names, set(action) - names
                assert len(action["vector"]) == dims
                self.docs[key] = action
            else:
                assert kind == "delete"
                self.docs.pop(key, None)
            out.append(
                {"key": key, "status": True, "errorMessage": None, "statusCode": 200}
            )
        return 200, {"value": out}

    def search(self, call: Call):
        if refused := self._refused(call):
            return refused
        if not self.index:
            return self._missing()
        body = call.body
        assert body.get("search") in (None, "*")
        docs = [d for d in self.docs.values() if _match(d, body.get("filter"))]
        if queries := body.get("vectorQueries"):
            (q,) = queries
            assert (q["kind"], q["fields"]) == ("vector", "vector")
            scored = []
            for d in docs:
                a, b = d["vector"], q["vector"]
                cos = sum(x * y for x, y in zip(a, b, strict=True)) / (
                    math.hypot(*a) * math.hypot(*b)
                )
                scored.append({**d, "@search.score": 1 / (1 + (1 - cos))})
            docs = sorted(scored, key=lambda d: -d["@search.score"])[: q["k"]]
        else:
            assert body["orderby"] == "shipvoice_id asc"
            docs = [
                {**d, "@search.score": 1.0}
                for d in sorted(docs, key=lambda d: d["shipvoice_id"])
            ]
        keep = set(body["select"].split(",")) | {"@search.score"}
        out = [{k: v for k, v in d.items() if k in keep} for d in docs[: body["top"]]]
        return 200, {"value": out}


def make(service: Service, key: str = KEY, embed=None) -> AzureSearch:
    if embed is None:
        db = from_settings(
            Settings(
                azure_search_endpoint=service.url,
                azure_search_api_key=key,
                openai_api_key="sk-test",
            )
        )
    else:
        db = AzureSearch(endpoint=service.url, api_key=key, embed=embed)
    return db


@pytest.fixture
def azure(service: Service, monkeypatch: pytest.MonkeyPatch) -> Search:
    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings(VECTOR))
    return Search(service)


async def letters(texts: list[str]) -> list[list[float]]:
    """A tiny embedding: how often a, b, c and d appear in the text."""
    return [[float(t.count(c)) + 0.01 for c in "abcd"] for t in texts]


letters.name = "test/letters:4"  # type: ignore[attr-defined]


async def three(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0, 0.0] for _ in texts]


def run(db: AzureSearch, work):
    async def go():
        try:
            return await work()
        finally:
            await db.close()

    return asyncio.run(go())


def test_settings_fail_fast_with_problem_cause_fix(monkeypatch):
    with pytest.raises(ValueError, match="SHIPVOICE_AZURE_SEARCH_ENDPOINT is blank"):
        from_settings(Settings(azure_search_api_key="k", openai_api_key="o"))
    with pytest.raises(ValueError, match="SHIPVOICE_AZURE_SEARCH_API_KEY is blank"):
        from_settings(
            Settings(
                azure_search_endpoint="https://x.search.windows.net", openai_api_key="o"
            )
        )
    with pytest.raises(ValueError, match="OPENAI_API_KEY is blank"):
        from_settings(
            Settings(
                azure_search_endpoint="https://x.search.windows.net",
                azure_search_api_key="k",
            )
        )
    monkeypatch.delenv("SHIPVOICE_AZURE_SEARCH_ENDPOINT", raising=False)
    monkeypatch.delenv("SHIPVOICE_AZURE_SEARCH_API_KEY", raising=False)
    with pytest.raises(ValueError, match="endpoint"):
        AzureSearch(api_key="k")
    with pytest.raises(ValueError, match="admin API key"):
        AzureSearch(endpoint="https://x.search.windows.net")
    db = AzureSearch(endpoint="https://x.search.windows.net", api_key="k")
    assert (db.index_name, db.filters) == (INDEX, ("source", "item", "parent"))


def test_check_passes_on_an_empty_service_and_fails_on_a_refused_key(azure, service):
    asyncio.run(make(service).check())
    with pytest.raises(Exception, match="Authorization failed"):
        asyncio.run(make(service, key="wrong").check())
    assert azure.index is None  # checking writes nothing


def test_index_search_with_filters_reads_metadata_back_exactly(azure, service):
    db = make(service, embed=letters)
    meta = {
        "source": "notion",
        "title": "It's open",
        "part": 1,
        "lang": "en",
        "x": None,
    }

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
        quoted = await db.query(
            "brand-a-client-1", "aaaa", top_k=5, where={"item": "it's"}
        )
        other = await db.query("brand-b-client-1", "aaaa", top_k=5)
        return both, english, quoted, other

    both, english, quoted, other = run(db, work)
    assert [h.id for h in both] == ["notion:p1:0", "notion:p2:0"]
    assert both[0].text == "aaaa" and both[0].score == pytest.approx(1.0, abs=1e-6)
    assert both[0].metadata == {**meta, "embedding": "test/letters:4:4"}
    assert [h.id for h in english] == ["notion:p1:0"]
    assert quoted == [] and other == []
    written = next(iter(azure.docs.values()))
    assert written["meta_source"] == "notion" and written["meta_item"] is None


def test_same_ids_in_two_clients_never_mix_and_stored_pages_delete_drop(
    azure, service, monkeypatch
):
    import shipvoice.vectordb.azure_search as az

    monkeypatch.setattr(az, "PAGE", 70)
    monkeypatch.setattr(az, "BATCH", 40)
    db = make(service, embed=letters)

    async def work():
        await db.index("a", [Document(id=f"s:{i:03}", text="ab") for i in range(300)])
        await db.index("b", [Document(id="s:000", text="cd")])
        first = await db.stored("a")
        await db.delete("a", ["s:000", "s:001", "never-stored"])
        after_a, after_b = await db.stored("a"), await db.stored("b")
        await db.drop("a")
        return first, after_a, after_b, await db.stored("a"), await db.stored("b")

    first, after_a, after_b, dropped, kept = run(db, work)
    assert len(first) == 300
    assert len(after_a) == 298 and "s:000" not in after_a
    assert list(after_b) == ["s:000"]
    assert dropped == {} and list(kept) == ["s:000"]
    assert len(azure.docs) == 1


def test_reindex_replaces_missing_index_reads_empty_and_another_size_is_refused(
    azure, service
):
    db = make(service, embed=letters)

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
            with pytest.raises(EmbeddingMismatch, match="4 numbers"):
                await other.index("d", [Document(id="y", text="a")])
        finally:
            await other.close()
        return empty, hits

    empty, hits = run(db, work)
    assert empty == ([], {}, None, None)
    assert [(h.id, h.text) for h in hits] == [("x", "bbbb")]
    assert len(service.made("PUT", BASE)) == 1  # made once, on the first write


def test_openai_embeddings_through_from_settings(azure, service):
    db = make(service)

    async def work():
        await db.index("c", [Document(id="x", text="hours 9 to 5")])
        return await db.query("c", "hours", top_k=1)

    (hit,) = run(db, work)
    assert (
        hit.id == "x" and hit.metadata["embedding"] == "openai/text-embedding-3-small:4"
    )

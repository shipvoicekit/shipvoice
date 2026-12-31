"""Moss on a fake MossClient: Moss's SDK searches in a native core on the
worker, so there is no HTTP API to serve on localhost. The fake keeps the
calls' shapes: indexes by name, documents with text metadata and a payload,
a query that only answers once the index is loaded."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("moss")

from moss import MossError

from shipvoice.knowledge import Knowledge, KnowledgeSource, SourceItem
from shipvoice.sdk.testing import load, settings
from shipvoice.vectordb import Document
from shipvoice.vectordb.moss import MODEL, Moss, from_settings


class FakeMoss:
    """MossClient's calls, kept in memory."""

    def __init__(self) -> None:
        self.indexes: dict[str, dict[str, object]] = {}
        self.models: dict[str, str] = {}
        self.loaded: dict[str, dict[str, object]] = {}
        self.calls: list[tuple] = []
        self.refused = False

    async def list_indexes(self):
        self.calls.append(("list",))
        if self.refused:
            raise MossError("unauthorized")
        return [SimpleNamespace(name=n) for n in self.indexes]

    async def create_index(self, name, docs, model_id=None):
        self.calls.append(("create", name, model_id))
        self.indexes[name] = {d.id: d for d in docs}
        self.models[name] = model_id

    async def add_docs(self, name, docs, options=None):
        self.calls.append(("add", name, options.upsert))
        self.indexes[name].update({d.id: d for d in docs})

    async def delete_docs(self, name, ids):
        self.calls.append(("delete", name, list(ids)))
        for i in ids:
            self.indexes[name].pop(i, None)

    async def get_docs(self, name, options=None):
        return list(self.indexes[name].values())

    async def load_index(
        self, name, auto_refresh=False, polling_interval_in_seconds=600
    ):
        self.calls.append(("load", name, auto_refresh, polling_interval_in_seconds))
        self.loaded[name] = dict(self.indexes[name])

    async def query(self, name, text, options=None):
        if name not in self.loaded:
            error = MossError("not loaded")
            error.code = "NOT_FOUND"
            raise error
        words = set(text.lower().split())
        conditions = []
        if options.filter:
            conditions = options.filter.get("$and", [options.filter])
        hits = []
        for d in self.loaded[name].values():
            meta = d.metadata or {}
            if all(meta.get(c["field"]) == c["condition"]["$eq"] for c in conditions):
                score = len(words & set(d.text.lower().split())) / max(len(words), 1)
                if score:
                    hits.append(
                        SimpleNamespace(
                            id=d.id,
                            text=d.text,
                            score=score,
                            metadata=meta,
                            payload=d.payload,
                        )
                    )
        hits.sort(key=lambda h: -h.score)
        return SimpleNamespace(docs=hits[: options.top_k])

    async def unload_index(self, name):
        self.calls.append(("unload", name))
        self.loaded.pop(name, None)

    async def delete_index(self, name):
        self.calls.append(("drop", name))
        self.indexes.pop(name)

    async def close(self):
        self.calls.append(("close",))


@pytest.fixture
def fake():
    return FakeMoss()


@pytest.fixture
def db(fake):
    return Moss(client=fake)


HOURS = Document(
    id="h",
    text="We open at nine and close at five",
    metadata={"source": "pages", "part": 0, "of": 1, "live": True},
)
PRICES = Document(
    id="p",
    text="A cleaning costs eighty dollars",
    metadata={"source": "other", "part": 0, "of": 1},
)


def test_the_first_write_makes_the_index_with_mosss_model_and_later_writes_upsert(
    db, fake
):
    asyncio.run(db.index("client-a", [HOURS]))
    asyncio.run(db.index("client-a", [PRICES]))

    assert ("create", "client-a", MODEL) in fake.calls
    assert ("add", "client-a", True) in fake.calls
    assert sorted(fake.indexes["client-a"]) == ["h", "p"]


def test_moss_embeds_itself_so_no_openai_key_is_needed(monkeypatch, fake):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    db = Moss(client=fake)

    asyncio.run(db.index("c", [HOURS]))
    hits = asyncio.run(db.query("c", "when do you open"))

    assert [h.id for h in hits] == ["h"]


def test_metadata_reads_back_exactly_as_written_and_where_filters_on_text(db, fake):
    asyncio.run(db.index("c", [HOURS, PRICES]))

    hits = asyncio.run(db.query("c", "open cleaning", where={"source": "pages"}))
    stored = asyncio.run(db.stored("c"))

    assert [h.id for h in hits] == ["h"]
    assert hits[0].metadata == HOURS.metadata  # ints and booleans, not text
    assert stored["h"]["of"] == 1 and stored["h"]["live"] is True
    assert fake.indexes["c"]["h"].metadata["live"] == "true"


def test_a_search_loads_the_index_once_and_again_after_a_write(db, fake):
    asyncio.run(db.index("c", [HOURS]))
    asyncio.run(db.query("c", "open"))
    asyncio.run(db.query("c", "open"))
    asyncio.run(db.index("c", [PRICES]))
    hits = asyncio.run(db.query("c", "cleaning"))

    loads = [c for c in fake.calls if c[0] == "load"]
    assert loads == [("load", "c", True, 300)] * 2
    assert [h.id for h in hits] == ["p"]


def test_an_unknown_collection_has_nothing_and_loads_nothing(db, fake):
    assert asyncio.run(db.query("nope", "open")) == []
    assert asyncio.run(db.stored("nope")) == {}
    asyncio.run(db.delete("nope", ["h"]))

    assert not [c for c in fake.calls if c[0] in {"load", "delete"}]


def test_an_index_another_worker_made_later_is_seen(db, fake):
    other = Moss(client=fake)
    assert asyncio.run(db.query("pages", "open")) == []  # not there yet
    asyncio.run(other.index("pages", [HOURS]))  # another worker makes it

    hits = asyncio.run(db.query("pages", "open"))

    assert [h.id for h in hits] == ["h"]


def test_moss_is_left_out_of_plugins_and_all_for_its_licence():
    import tomllib
    from pathlib import Path

    extras = tomllib.loads((Path(__file__).parents[3] / "pyproject.toml").read_text())[
        "project"
    ]["optional-dependencies"]
    assert extras["moss"] == ["moss==1.30.0"]
    assert "shipvoice[moss]" not in extras["plugins"]
    assert not any("moss" in e for e in extras["all"])


def test_delete_removes_documents_and_the_next_search_sees_it(db, fake):
    asyncio.run(db.index("c", [HOURS, PRICES]))
    asyncio.run(db.query("c", "open"))
    asyncio.run(db.delete("c", ["h"]))

    assert asyncio.run(db.query("c", "open")) == []
    assert list(asyncio.run(db.stored("c"))) == ["p"]


def test_the_vector_calls_are_refused_by_name(db):
    with pytest.raises(TypeError, match="index"):
        asyncio.run(db.upsert("c", [HOURS], [[0.1]]))
    with pytest.raises(TypeError, match="query"):
        asyncio.run(db.search("c", [0.1], 3, {}))


def test_check_lists_indexes_and_raises_on_a_refused_key(db, fake):
    asyncio.run(db.check())
    fake.refused = True
    with pytest.raises(MossError):
        asyncio.run(db.check())


def test_close_sends_mosss_final_report(db, fake):
    asyncio.run(db.close())
    assert fake.calls[-1] == ("close",)


class Pages(KnowledgeSource):
    name = "pages"

    async def items(self):
        return [SourceItem(id="h", title="Hours", changed="1")]

    async def read(self, item):
        return "We open at nine and close at five."


def test_knowledge_syncs_into_moss_skips_what_did_not_change_and_searches(db, fake):
    k = Knowledge(source=Pages(), db=db)

    first = asyncio.run(k.sync())
    second = asyncio.run(k.sync())
    found = asyncio.run(k.search("when do you open"))

    assert (first.added, second.unchanged) == (1, 1)
    assert [p.title for p in found] == ["Hours"]


class ManyPages(KnowledgeSource):
    name = "pages"

    async def items(self):
        return [
            SourceItem(id=f"p{i}", title=f"Page {i}", changed="1") for i in range(14)
        ]

    async def read(self, item):
        return f"{item.title} says we open at nine."


def test_a_first_sync_of_many_pages_is_one_moss_write(db, fake):
    """Moss rebuilds the index on every write (about 3 s each in our test on
    a real account), so a sync writes every changed page at once."""
    report = asyncio.run(Knowledge(source=ManyPages(), db=db).sync())

    writes = [c for c in fake.calls if c[0] in ("create", "add")]
    assert report.added == 14
    assert writes == [("create", "shipvoice-pages", MODEL)]
    assert len(fake.indexes["shipvoice-pages"]) == 14


def test_load_brings_the_index_in_before_the_first_search(db, fake):
    asyncio.run(db.index("c", [HOURS]))

    asyncio.run(db.load("c"))
    asyncio.run(db.query("c", "open"))
    asyncio.run(db.load("missing"))

    assert [c for c in fake.calls if c[0] == "load"] == [("load", "c", True, 300)]


def test_drop_deletes_the_whole_index(db, fake):
    asyncio.run(db.index("c", [HOURS]))
    asyncio.run(db.query("c", "open"))

    asyncio.run(db.drop("c"))
    asyncio.run(db.drop("c"))

    assert "c" not in fake.indexes and "c" not in fake.loaded
    assert asyncio.run(db.query("c", "open")) == []
    assert [c[0] for c in fake.calls].count("drop") == 1


def test_moss_needs_its_project_id_and_key(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_MOSS_PROJECT_ID", raising=False)
    monkeypatch.delenv("SHIPVOICE_MOSS_PROJECT_KEY", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_MOSS_PROJECT_KEY"):
        Moss()
    monkeypatch.setenv("SHIPVOICE_MOSS_PROJECT_ID", "p")
    monkeypatch.setenv("SHIPVOICE_MOSS_PROJECT_KEY", "k")
    assert Moss()._project_id == "p"


def test_the_plugin_builds_from_settings_and_names_what_is_missing():
    plugin = load("knowledge", "moss")
    assert plugin.credentials == (
        "SHIPVOICE_MOSS_PROJECT_ID",
        "SHIPVOICE_MOSS_PROJECT_KEY",
    )
    with pytest.raises(ValueError, match=r"moss\.dev"):
        from_settings(settings(moss_project_id="p", moss_project_key=""))
    db = from_settings(settings(moss_project_id="p", moss_project_key="k"))
    assert isinstance(db, Moss) and db.model == MODEL

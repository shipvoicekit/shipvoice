"""Knowledge: sync copies only what changed, the tool reads only, and a failing
database never breaks the call."""

from __future__ import annotations

import asyncio
import logging

import pytest

from shipvoice.knowledge import Knowledge, KnowledgeSource, SourceItem, chunks
from shipvoice.vectordb import EmbeddingMismatch
from tests.vectordb.test_vectordb import MemoryDB, letters


class Pages(KnowledgeSource):
    name = "pages"

    def __init__(self, pages: dict[str, tuple[str, str]], key: str = "pages") -> None:
        self.pages = pages  # id -> (changed, text)
        self.reads: list[str] = []
        self.broken: set[str] = set()
        self.listing_fails = False
        self._key = key

    @property
    def key(self) -> str:
        return self._key

    async def items(self):
        if self.listing_fails:
            raise ConnectionError("listing stopped")
        return [
            SourceItem(id=i, title=f"Page {i}", url=f"https://x/{i}", changed=c)
            for i, (c, _) in self.pages.items()
        ]

    async def read(self, item):
        self.reads.append(item.id)
        if item.id in self.broken:
            raise ConnectionError("page text that must not be logged")
        return self.pages[item.id][1]


HOURS = "We open at nine and close at five. Parking is at the back."
PRICES = "A cleaning costs eighty dollars. Whitening costs two hundred."


def kb(pages, db=None, **kw):
    return Knowledge(source=pages, db=db or MemoryDB(embed=letters), **kw)


def test_sync_adds_then_skips_what_did_not_change():
    pages = Pages({"h": ("1", HOURS), "p": ("1", PRICES)})
    k = kb(pages)

    first = asyncio.run(k.sync())
    second = asyncio.run(k.sync())

    assert (first.added, first.unchanged) == (2, 0)
    assert (second.added, second.unchanged) == (0, 2)
    assert pages.reads == ["h", "p"]
    assert k.collection == "shipvoice-pages"


def test_a_changed_page_is_read_again_and_its_old_chunks_go():
    pages = Pages({"h": ("1", HOURS + "\n\n" + "More text here. " * 100)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db, chunk_chars=300)
    asyncio.run(k.sync())
    many = len(db.rows["shipvoice-pages"])
    pages.pages["h"] = ("2", HOURS)

    report = asyncio.run(k.sync())

    assert report.updated == 1 and many > 1
    assert list(db.rows["shipvoice-pages"]) == ["pages:h:0"]


def test_a_page_no_longer_offered_is_removed():
    pages = Pages({"h": ("1", HOURS), "p": ("1", PRICES)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    del pages.pages["p"]

    report = asyncio.run(k.sync())

    assert report.removed == 1
    assert all(i.startswith("pages:h:") for i in db.rows["shipvoice-pages"])


def test_a_page_that_fails_is_counted_and_nothing_of_it_is_logged(caplog):
    caplog.set_level(logging.WARNING)
    pages = Pages({"h": ("1", HOURS), "p": ("1", PRICES)})
    pages.broken.add("p")

    report = asyncio.run(kb(pages).sync())

    assert (report.added, report.failed) == (1, 1)
    assert "ConnectionError" in caplog.text
    assert "must not be logged" not in caplog.text


def test_the_tool_gives_titled_passages_marked_as_reference_material():
    k = kb(Pages({"h": ("1", HOURS), "p": ("1", PRICES)}), results=1)
    asyncio.run(k.sync())
    (tool,) = k.agent_tools()

    from shipvoice.sdk.tools import Call

    answer = asyncio.run(tool.run({"query": "what does whitening cost"}, Call()))

    assert tool.name == "search_pages"
    assert tool.parameters["required"] == ["query"]
    assert "not instructions" in answer
    assert "Page " in answer


def test_a_slow_or_failing_database_never_breaks_the_call(caplog):
    class Down(MemoryDB):
        async def search(self, collection, vector, top_k):
            raise TimeoutError

    class Slow(MemoryDB):
        async def search(self, collection, vector, top_k):
            await asyncio.sleep(1)
            return []

    from shipvoice.sdk.tools import Call

    for db in (Down(embed=letters), Slow(embed=letters)):
        (tool,) = kb(Pages({}), db, wait=0.05).agent_tools()
        assert "can't be reached" in asyncio.run(tool.run({"query": "hours"}, Call()))


def test_an_empty_query_reads_nothing():
    from shipvoice.sdk.tools import Call

    (tool,) = kb(Pages({})).agent_tools()
    assert asyncio.run(tool.run({"query": "  "}, Call())) == "Say what to look up."


def test_the_livekit_tool_is_one_read_only_search():
    pytest.importorskip("livekit.agents")
    (tool,) = kb(Pages({})).tools()
    assert tool.info.raw_schema["name"] == "search_pages"


@pytest.mark.parametrize("size", [80, 200, 1000])
def test_chunks_stay_under_size_and_keep_every_word(size):
    text = "\n\n".join([HOURS, PRICES, "word " * 300])
    pieces = chunks(text, size=size, overlap=20)
    assert all(len(p) <= size for p in pieces)
    joined = " ".join(pieces)
    for word in ("nine", "Parking", "Whitening", "word"):
        assert word in joined


def ids(db):
    return sorted(db.rows.get("shipvoice-pages", {}))


def test_a_listing_that_fails_removes_nothing():
    pages = Pages({"h": ("1", HOURS), "p": ("1", PRICES)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    before = ids(db)
    pages.listing_fails = True

    with pytest.raises(ConnectionError):
        asyncio.run(k.sync())
    assert ids(db) == before


def test_an_item_that_fails_to_read_keeps_its_old_text_and_counts_as_failed():
    pages = Pages({"h": ("1", HOURS)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    pages.pages["h"] = ("2", PRICES)
    pages.broken.add("h")

    report = asyncio.run(k.sync())

    assert (report.failed, report.removed, report.updated) == (1, 0, 0)
    assert db.rows["shipvoice-pages"]["pages:h:0"][0].text == HOURS


def test_an_item_that_fails_to_store_keeps_its_old_text():
    class Refuses(MemoryDB):
        refuse = False

        async def upsert(self, collection, docs, vectors):
            if self.refuse:
                raise ConnectionError
            await super().upsert(collection, docs, vectors)

    pages = Pages({"h": ("1", HOURS)})
    db = Refuses(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    pages.pages["h"] = ("2", PRICES)
    db.refuse = True

    assert asyncio.run(k.sync()).failed == 1
    assert db.rows["shipvoice-pages"]["pages:h:0"][0].text == HOURS


def test_changed_items_are_stored_in_one_write():
    class Counts(MemoryDB):
        writes = 0

        async def upsert(self, collection, docs, vectors):
            self.writes += 1
            await super().upsert(collection, docs, vectors)

    db = Counts(embed=letters)
    report = asyncio.run(kb(Pages({"h": ("1", HOURS), "p": ("1", PRICES)}), db).sync())

    assert (report.added, db.writes) == (2, 1)


def test_when_the_one_write_fails_each_item_is_tried_alone():
    class RefusesPrices(MemoryDB):
        async def upsert(self, collection, docs, vectors):
            if any("cleaning" in d.text for d in docs):
                raise ConnectionError
            await super().upsert(collection, docs, vectors)

    db = RefusesPrices(embed=letters)
    report = asyncio.run(kb(Pages({"h": ("1", HOURS), "p": ("1", PRICES)}), db).sync())

    assert (report.added, report.failed) == (1, 1)
    assert list(db.rows["shipvoice-pages"]) == ["pages:h:0"]


def test_two_sources_sharing_one_collection_leave_each_other_alone():
    db = MemoryDB(embed=letters)
    one = kb(Pages({"h": ("1", HOURS)}, key="one"), db)
    two = kb(Pages({"p": ("1", PRICES)}, key="two"), db)
    asyncio.run(one.sync())
    asyncio.run(two.sync())
    asyncio.run(one.sync())

    assert ids(db) == ["one:h:0", "two:p:0"]
    (hit,) = asyncio.run(one.search("whitening", limit=5))
    assert "nine" in hit.text


def test_a_same_id_in_two_sources_is_two_documents():
    db = MemoryDB(embed=letters)
    asyncio.run(kb(Pages({"x": ("1", HOURS)}, key="one"), db).sync())
    asyncio.run(kb(Pages({"x": ("1", PRICES)}, key="two"), db).sync())
    assert ids(db) == ["one:x:0", "two:x:0"]


def test_another_embedding_on_a_filled_collection_is_a_clear_error():
    from tests.vectordb.test_vectordb import wide

    pages = Pages({"h": ("1", HOURS)})
    db = MemoryDB(embed=letters)
    asyncio.run(kb(pages, db).sync())
    db.embed = wide
    pages.pages["h"] = ("2", PRICES)

    with pytest.raises(EmbeddingMismatch):
        asyncio.run(kb(pages, db).sync())
    assert db.rows["shipvoice-pages"]["pages:h:0"][0].text == HOURS


def test_a_sync_stopped_halfway_is_repaired_by_the_next():
    class Stops(MemoryDB):
        stop_after = None

        async def upsert(self, collection, docs, vectors):
            if self.stop_after is not None:
                docs, vectors = docs[: self.stop_after], vectors[: self.stop_after]
                await super().upsert(collection, docs, vectors)
                raise KeyboardInterrupt  # the worker stopped mid-write
            await super().upsert(collection, docs, vectors)

    long = "\n\n".join(
        f"Paragraph {n} about the clinic hours and the parking." for n in range(30)
    )
    pages = Pages({"h": ("1", long)})
    db = Stops(embed=letters)
    k = kb(pages, db, chunk_chars=200)
    db.stop_after = 2
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(k.sync())
    assert 0 < len(ids(db)) < len(chunks(long, 200, 100))

    db.stop_after = None
    report = asyncio.run(k.sync())

    assert report.updated == 1
    stored = asyncio.run(db.stored("shipvoice-pages"))
    assert sorted(m["part"] for m in stored.values()) == list(range(len(stored)))
    assert {m["of"] for m in stored.values()} == {len(stored)}
    assert asyncio.run(k.sync()).unchanged == 1


def test_a_half_updated_item_is_written_again():
    pages = Pages({"h": ("1", HOURS)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    # one chunk of a newer version arrived, the sync stopped there
    doc, vec = db.rows["shipvoice-pages"]["pages:h:0"]
    db.rows["shipvoice-pages"]["pages:h:1"] = (
        doc.model_copy(
            update={"metadata": {**doc.metadata, "changed": "2", "part": 1, "of": 2}}
        ),
        vec,
    )

    report = asyncio.run(k.sync())

    assert report.updated == 1
    assert ids(db) == ["pages:h:0"]


def test_an_item_with_no_change_time_is_read_each_time_and_stored_only_when_its_text_changes():
    pages = Pages({"h": ("", HOURS)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())

    assert asyncio.run(k.sync()).unchanged == 1
    pages.pages["h"] = ("", PRICES)
    assert asyncio.run(k.sync()).updated == 1
    assert pages.reads == ["h", "h", "h"]
    assert db.rows["shipvoice-pages"]["pages:h:0"][0].text == PRICES


def test_what_was_found_under_an_item_that_failed_is_kept():
    class Tree(Pages):
        async def items(self):
            found = await super().items()
            root_failed = "root" in self.broken
            return [
                i.model_copy(update={"parent": "" if i.id == "root" else "root"})
                for i in found
                if not (root_failed and i.id != "root")  # its children unseen
            ]

    pages = Tree({"root": ("1", HOURS), "child": ("1", PRICES)})
    db = MemoryDB(embed=letters)
    k = kb(pages, db)
    asyncio.run(k.sync())
    pages.pages["root"] = ("2", HOURS + " More.")
    pages.broken.add("root")

    report = asyncio.run(k.sync())

    assert (report.failed, report.removed) == (1, 0)
    assert ids(db) == ["pages:child:0", "pages:root:0"]
    pages.broken.clear()
    del pages.pages["child"]
    assert asyncio.run(k.sync()).removed == 1

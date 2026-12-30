"""Both stores keep suggestions and quotes between calls."""

from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import (
    PostgresStore,
    Quote,
    SQLiteStore,
    Store,
    Suggestion,
    open_store,
)

# Any Postgres, such as postgresql://postgres:postgres@127.0.0.1:5432/postgres.
SERVER = os.environ.get("SHIPVOICE_TEST_POSTGRES", "")


@pytest.fixture(params=["sqlite", "postgres"])
async def store(request, tmp_path):
    if request.param == "sqlite":
        yield open_store(f"sqlite:///{tmp_path / 'learning.db'}")
        return
    if not SERVER:
        pytest.skip("set SHIPVOICE_TEST_POSTGRES=url")
    import asyncpg

    name = f"learning_{uuid.uuid4().hex}"
    db = await asyncpg.connect(SERVER)
    await db.execute(f"create schema {name}")
    try:
        mark = "&" if "?" in SERVER else "?"
        yield open_store(f"{SERVER}{mark}search_path={name}")
    finally:
        await db.execute(f"drop schema {name} cascade")
        await db.close()


async def test_suggestions_are_kept_with_their_quotes_newest_first(store):
    assert isinstance(store, Store)
    first = await store.add(
        Suggestion("Parking?", "Behind the building.", (Quote("out back", "AJ_1"),))
    )
    second = await store.add(
        Suggestion("Hours?", "Nine to five.", (Quote("nine to five", "AJ_2"),))
    )
    assert first.id and second.id and first.id != second.id
    assert [s.question for s in await store.recent(10)] == ["Hours?", "Parking?"]

    again = await store.add_quote(first.id, Quote("behind the building", "AJ_3"))
    assert again is not None
    assert again.quotes == (
        Quote("out back", "AJ_1"),
        Quote("behind the building", "AJ_3"),
    )
    assert [s.question for s in await store.recent(1)] == ["Parking?"]


async def test_a_decision_is_kept_and_a_rejected_one_still_listed(store):
    kept = await store.add(Suggestion("Parking?", "Behind the building."))
    await store.decide(kept.id, "rejected")
    assert await store.recent(10, "open") == []
    assert await store.decide("42", "approved") is None
    assert [(s.id, s.status) for s in await store.recent(10)] == [(kept.id, "rejected")]


async def test_a_quote_for_a_suggestion_that_is_gone_is_not_kept(store):
    assert await store.add_quote("42", Quote("hi")) is None


def test_the_file_comes_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIPVOICE_LEARNING_URL", f"sqlite:///{tmp_path / 'x.db'}")
    assert SQLiteStore().path == str(tmp_path / "x.db")


@pytest.mark.parametrize(
    "url",
    [
        "mysql://kai:secret@db/learning",
        "redis://:secret@cache:6379",
        ":memory:",
        "sqlite:///:memory:",
    ],
)
def test_a_store_that_cannot_keep_anything_here_is_refused_without_the_url(url):
    with pytest.raises(ValueError) as e:
        SQLiteStore(url)
    assert "secret" not in str(e.value) and "Store" in str(e.value)


def test_the_learner_refuses_a_bad_url_when_it_is_made(monkeypatch):
    from shipvoice.learning import Learner

    monkeypatch.setenv("SHIPVOICE_LEARNING_URL", "mysql://kai:secret@db/learning")
    with pytest.raises(ValueError):
        Learner()


async def test_a_teammates_answer_fills_in_an_unanswered_one_and_never_replaces_an_answer(
    store,
):
    asked = Quote("is there parking", "AJ_1", "caller")
    kept = await store.add(Suggestion("Parking?", "", (asked,), status="unanswered"))
    assert kept.quotes == (asked,) and kept.needs_person
    filled = await store.add_quote(kept.id, Quote("out back", "AJ_2"), "Out back.")
    assert (filled.status, filled.answer) == ("open", "Out back.")
    again = await store.add_quote(kept.id, Quote("in front", "AJ_3"), "In front.")
    assert (again.status, again.answer, len(again.quotes)) == ("open", "Out back.", 3)
    done = await store.decide(kept.id, "approved", "Free, out back.")
    assert (done.status, done.answer) == ("approved", "Free, out back.")
    assert await store.recent(10, "approved") == [done]


async def test_two_agents_can_make_the_postgres_tables_at_once(store):
    import asyncio

    if not isinstance(store, PostgresStore):
        pytest.skip("Postgres only")
    others = [PostgresStore(store._url) for _ in range(8)]
    assert await asyncio.gather(*(o.recent(1) for o in others)) == [[]] * 8

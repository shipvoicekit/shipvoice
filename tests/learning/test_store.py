"""Both stores keep suggestions and quotes between calls."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import (
    PostgresStore,
    Quote,
    SQLiteStore,
    Store,
    Suggestion,
    _store,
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


async def test_the_same_question_is_kept_once_even_when_added_at_once(store):
    import asyncio

    asked = Suggestion("Parking?", "", (Quote("parking", "AJ", "caller"),))
    asked = replace(asked, status="unanswered")
    lower = replace(asked, question="parking?")
    kept = await asyncio.gather(*(store.add(s) for s in [asked, lower] * 4))
    assert len({s.id for s in kept}) == 1
    [only] = await store.recent(10)
    assert len(only.quotes) == 8
    await store.decide(only.id, "rejected")
    assert (await store.add(asked)).status == "rejected"


@pytest.mark.parametrize("answer", ["", "  ", "At [ADDRESS]."])
async def test_an_answer_that_is_not_whole_cannot_be_approved(store, answer):
    kept = await store.add(Suggestion("Where?", "", status="unanswered"))
    with pytest.raises(ValueError):
        await store.decide(kept.id, "approved", answer)
    assert await store.recent(10) == [kept]


async def test_a_neon_url_works(store):
    if not isinstance(store, PostgresStore):
        pytest.skip("Postgres only")
    url = store._url + "&channel_binding=require"
    assert await open_store(url).recent(1) == []


async def test_once_the_tables_exist_a_call_needs_no_lock_and_no_right_to_create(store):
    import asyncio

    import asyncpg

    if not isinstance(store, PostgresStore):
        pytest.skip("Postgres only")
    await store.add(Suggestion("Parking?", "Out back."))
    admin = await asyncpg.connect(store._url)
    role = f"reader_{uuid.uuid4().hex}"
    schema = await admin.fetchval("select current_schema()")
    await admin.execute(f"create role {role}")
    try:
        await admin.execute(f"grant usage on schema {schema} to {role}")
        await admin.execute(f"grant all on all tables in schema {schema} to {role}")
        async with admin.transaction():
            await admin.execute("select pg_advisory_xact_lock($1)", _store._PG_LOCK)
            reader = PostgresStore(f"{store._url}&role={role}")
            assert len(await asyncio.wait_for(reader.recent(1), 5)) == 1
    finally:
        await admin.execute(f"drop owned by {role}")
        await admin.execute(f"drop role {role}")
        await admin.close()


async def test_another_answer_waits_beside_the_approved_one_until_a_person_decides(
    store,
):
    kept = await store.add(Suggestion("Parking?", "Free."))
    await store.decide(kept.id, "approved")
    same = await store.add_quote(kept.id, Quote("free", "AJ_1"), "Free.")
    assert not same.waits
    again = await store.add_quote(kept.id, Quote("five now", "AJ_2"), "Five dollars.")
    assert (again.status, again.answer) == ("approved", "Free.")
    assert again.newer == "Five dollars." and again.waits
    assert await store.recent(10, "approved") == [again]
    later = await store.add_quote(kept.id, Quote("parking", "AJ_3", "caller"))
    assert later.newer == "Five dollars."
    old = await store.decide(kept.id, "approved")
    assert (old.answer, old.newer) == ("Free.", "")
    await store.add_quote(kept.id, Quote("five now", "AJ_4"), "Five dollars.")
    new = await store.decide(kept.id, "approved", "Five dollars.")
    assert (new.answer, new.newer, new.waits) == ("Five dollars.", "", False)

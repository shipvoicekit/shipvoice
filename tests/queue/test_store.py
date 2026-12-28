"""The queue's rows, the same on a SQLite file and on a Redis.

The Redis half runs when SHIPVOICE_TEST_REDIS is set, as in CI.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from collections.abc import Callable

import pytest

from shipvoice.queue import _store
from shipvoice.queue._store import Call, Person, Place, Store, open_store

REDIS = os.environ.get("SHIPVOICE_TEST_REDIS", "")
SEATED = ("seated", 0)

Open = Callable[[int], Store]


def at(place: Place) -> tuple[str, int]:
    return place.state, place.position


@pytest.fixture(params=["sqlite", "redis"])
def opened(request, tmp_path) -> Open:
    if request.param == "redis" and not REDIS:
        pytest.skip("SHIPVOICE_TEST_REDIS is not set")
    pytest.importorskip("redis") if request.param == "redis" else None
    url = REDIS if request.param == "redis" else f"sqlite:///{tmp_path / 'queue.db'}"
    name = secrets.token_hex(4)
    return lambda seats: open_store(name, seats, url)


async def test_seats_go_out_in_order_and_the_line_moves_up(opened: Open):
    store = opened(1)
    assert at(await store.step(Call("a"), "ta", join=True)) == SEATED
    assert at(await store.step(Call("b"), "tb", join=True)) == ("waiting", 1)
    assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 2)
    assert await store.leave("a", "ta")
    # The free seat is b's, even when c asks first.
    assert at(await store.step(Call("c"), "tc")) == ("waiting", 2)
    assert at(await store.step(Call("b"), "tb")) == SEATED
    assert at(await store.step(Call("c"), "tc")) == ("waiting", 1)


async def test_twenty_calls_at_once_never_take_more_than_the_seats(opened: Open):
    stores = [opened(3) for _ in range(20)]
    places = await asyncio.gather(
        *(s.step(Call(str(n)), "t", join=True) for n, s in enumerate(stores))
    )
    assert sum(at(p) == SEATED for p in places) == 3
    assert sorted(p.position for p in places if at(p) != SEATED) == list(range(1, 18))
    for store in stores:
        await store.aclose()


async def test_a_dead_call_loses_its_seat_and_a_dead_waiter_its_place(
    opened: Open, monkeypatch
):
    store = opened(1)
    monkeypatch.setattr(_store, "LEASE_S", 0.2)
    await store.step(Call("dead"), "t", join=True)
    await store.step(Call("dead-waiter"), "t", join=True)
    monkeypatch.setattr(_store, "LEASE_S", 10.0)
    assert at(await store.step(Call("b"), "tb", join=True)) == ("waiting", 2)
    await asyncio.sleep(0.3)
    assert await store.entries() != []
    assert at(await store.step(Call("b"), "tb")) == SEATED
    assert [e.call.id for e in await store.entries()] == ["b"]


async def test_a_live_call_whose_lease_ran_out_keeps_talking(opened: Open, monkeypatch):
    store = opened(1)
    monkeypatch.setattr(_store, "LEASE_S", 0.1)
    await store.step(Call("a"), "ta", join=True)
    monkeypatch.setattr(_store, "LEASE_S", 10.0)
    await asyncio.sleep(0.2)
    assert at(await store.step(Call("b"), "tb", join=True)) == SEATED
    assert at(await store.step(Call("a"), "ta", seated=True)) == SEATED
    # One too many now, so nobody else gets in until both have left.
    assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 1)
    await store.leave("a", "ta")
    assert at(await store.step(Call("c"), "tc")) == ("waiting", 1)
    await store.leave("b", "tb")
    assert at(await store.step(Call("c"), "tc")) == SEATED


async def test_a_restarted_job_keeps_its_place_and_the_old_one_cannot_free_it(
    opened: Open,
):
    store = opened(1)
    await store.step(Call("a"), "ta", join=True)
    await store.step(Call("b"), "old", join=True)
    await store.step(Call("c"), "tc", join=True)
    assert at(await store.step(Call("b"), "new", join=True)) == ("waiting", 1)
    assert at(await store.step(Call("b"), "old")) == ("replaced", 0)
    assert not await store.leave("b", "old")
    assert at(await store.step(Call("b"), "new")) == ("waiting", 1)


async def test_entries_list_the_seated_then_the_line(opened: Open):
    store = opened(1)
    for name in "abc":
        call = Call(name, room=f"room-{name}", number="+14165550100")
        await store.step(call, "t", join=True)
    first, second, third = await store.entries()
    assert (first.call.id, first.state, first.position) == ("a", "seated", 0)
    assert first.seated_at and first.seated_at >= first.joined_at
    assert (second.call.id, second.position, third.call.id, third.position) == (
        "b",
        1,
        "c",
        2,
    )
    assert (second.call.room, second.call.number, second.seated_at) == (
        "room-b",
        "+14165550100",
        None,
    )


async def test_two_queues_do_not_share_seats(tmp_path):
    url = f"sqlite:///{tmp_path / 'queue.db'}"
    for name in ("front-desk", "billing"):
        assert (
            at(await open_store(name, 1, url).step(Call("a"), "t", join=True)) == SEATED
        )


def test_an_unknown_url_is_refused():
    with pytest.raises(ValueError, match="redis://"):
        open_store("q", 1, "http://example.com")


async def test_a_waiting_call_that_stalled_gets_its_own_place_back(
    opened: Open, monkeypatch
):
    store = opened(1)
    await store.step(Call("a"), "ta", join=True)
    monkeypatch.setattr(_store, "LEASE_S", 0.1)
    before = await store.step(Call("b"), "tb", join=True)
    monkeypatch.setattr(_store, "LEASE_S", 10.0)
    await asyncio.sleep(0.2)
    assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 1)
    again = await store.step(Call("b"), "tb", since=before.joined_at)
    assert at(again) == ("waiting", 1)
    assert at(await store.step(Call("c"), "tc")) == ("waiting", 2)


async def test_who_a_teammate_talks_to_is_noted_and_ages_out(opened: Open, monkeypatch):
    store = opened(1)
    now = time.time()
    await store.set_person("a", Person(Call("a"), "Kai", "ringing", now))
    await store.set_person("b", Person(Call("b"), "Kai", "with_person", now - 60))
    assert [p.call.id for p in await store.people()] == ["b", "a"]
    await store.set_person("a", None)
    assert [p.state for p in await store.people()] == ["with_person"]
    monkeypatch.setattr(_store, "PERSON_S", 30.0)
    assert await store.people() == []

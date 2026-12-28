"""The tests a queue's store should pass, for a store of your own.

    import secrets

    import pytest

    from shipvoice.queue.testing import StoreTests


    @pytest.mark.asyncio
    class TestMyStore(StoreTests):
        @pytest.fixture(autouse=True)
        def a_new_queue(self):
            self.name = secrets.token_hex(4)

        def open(self, seats, lease_s):
            return MyStore(self.name, seats, lease_s=lease_s)

``open`` gives a store on this test's queue. A test opens several on the same
rows, as several calls would, and some with a short lease to see it run out.
"""

from __future__ import annotations

import asyncio
import contextlib
import time

from ._store import LEASE_S, PERSON_S, Call, Person, Place, Store

SEATED = ("seated", 0)
SHORT_S = 0.3


def at(place: Place) -> tuple[str, int]:
    return place.state, place.position


class StoreTests:
    def open(self, seats: int, lease_s: float) -> Store:
        raise NotImplementedError

    def _open(self, seats: int, lease_s: float = LEASE_S) -> contextlib.aclosing[Store]:
        return contextlib.aclosing(self.open(seats, lease_s))

    async def test_seats_go_out_in_order_and_the_line_moves_up(self) -> None:
        async with self._open(1) as store:
            assert at(await store.step(Call("a"), "ta", join=True)) == SEATED
            assert at(await store.step(Call("b"), "tb", join=True)) == ("waiting", 1)
            assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 2)
            assert await store.leave("a", "ta")
            # The free seat is b's, even when c asks first.
            assert at(await store.step(Call("c"), "tc")) == ("waiting", 2)
            assert at(await store.step(Call("b"), "tb")) == SEATED
            assert at(await store.step(Call("c"), "tc")) == ("waiting", 1)

    async def test_twenty_calls_at_once_never_take_more_than_the_seats(self) -> None:
        stores = [self.open(3, LEASE_S) for _ in range(20)]
        places = await asyncio.gather(
            *(s.step(Call(str(n)), "t", join=True) for n, s in enumerate(stores))
        )
        for store in stores:
            await store.aclose()
        assert sum(at(p) == SEATED for p in places) == 3
        line = sorted(p.position for p in places if at(p) != SEATED)
        assert line == list(range(1, 18))

    async def test_a_dead_call_loses_its_seat_and_a_dead_waiter_its_place(self) -> None:
        async with self._open(1, SHORT_S) as dying, self._open(1) as store:
            await dying.step(Call("dead"), "t", join=True)
            await dying.step(Call("dead-waiter"), "t", join=True)
            assert at(await store.step(Call("b"), "tb", join=True)) == ("waiting", 2)
            await asyncio.sleep(2 * SHORT_S)
            assert [e.call.id for e in await store.entries()] == ["b"]
            assert at(await store.step(Call("b"), "tb")) == SEATED
            assert [e.call.id for e in await store.entries()] == ["b"]

    async def test_a_live_call_whose_lease_ran_out_keeps_talking(self) -> None:
        async with self._open(1, SHORT_S) as late, self._open(1) as store:
            await late.step(Call("a"), "ta", join=True)
            await asyncio.sleep(2 * SHORT_S)
            assert at(await store.step(Call("b"), "tb", join=True)) == SEATED
            assert at(await store.step(Call("a"), "ta", seated=True)) == SEATED
            # One too many now, so nobody else gets in until both have left.
            assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 1)
            await store.leave("a", "ta")
            assert at(await store.step(Call("c"), "tc")) == ("waiting", 1)
            await store.leave("b", "tb")
            assert at(await store.step(Call("c"), "tc")) == SEATED

    async def test_a_restarted_job_keeps_its_place_and_the_old_one_cannot_free_it(
        self,
    ) -> None:
        async with self._open(1) as store:
            await store.step(Call("a"), "ta", join=True)
            await store.step(Call("b"), "old", join=True)
            await store.step(Call("c"), "tc", join=True)
            assert at(await store.step(Call("b"), "new", join=True)) == ("waiting", 1)
            assert at(await store.step(Call("b"), "old")) == ("replaced", 0)
            assert not await store.leave("b", "old")
            assert at(await store.step(Call("b"), "new")) == ("waiting", 1)

    async def test_a_waiting_call_that_stalled_gets_its_own_place_back(self) -> None:
        async with self._open(1, SHORT_S) as late, self._open(1) as store:
            await store.step(Call("a"), "ta", join=True)
            before = await late.step(Call("b"), "tb", join=True)
            await asyncio.sleep(2 * SHORT_S)
            assert at(await store.step(Call("c"), "tc", join=True)) == ("waiting", 1)
            again = await store.step(Call("b"), "tb", since=before.joined_at)
            assert at(again) == ("waiting", 1)
            assert at(await store.step(Call("c"), "tc")) == ("waiting", 2)

    async def test_entries_list_the_seated_then_the_line(self) -> None:
        async with self._open(1) as store:
            calls = [
                Call(name, f"room-{name}", f"sip-{name}", "John Doe", "+14165550100")
                for name in "abc"
            ]
            for call in calls:
                await store.step(call, "t", join=True)
            entries = await store.entries()
        assert [e.call for e in entries] == calls
        places = [(e.state, e.position) for e in entries]
        assert places == [SEATED, ("waiting", 1), ("waiting", 2)]
        first, second, _ = entries
        assert first.seated_at and first.seated_at >= first.joined_at
        assert second.seated_at is None

    async def test_who_a_teammate_talks_to_is_noted_and_ages_out(self) -> None:
        async with self._open(1) as store:
            now = time.time()
            ringing = Person(Call("a"), "Kai", "ringing", now)
            talking = Person(Call("b", name="John Doe"), "Kai", "with_person", now - 60)
            forgotten = Person(Call("c"), "Kai", "with_person", now - PERSON_S - 1)
            for person in (ringing, talking, forgotten):
                await store.set_person(person.call.id, person)
            assert await store.people() == [talking, ringing]
            await store.set_person("a", None)
            assert await store.people() == [talking]

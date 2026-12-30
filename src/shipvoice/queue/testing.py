"""The tests the queue's stores pass, for SQLite and Postgres alike.

    class TestMyPostgres(StoreTests):
        def open(self, name, rules):
            return PostgresStore(name, rules, "postgresql://...")

``open`` gives a store, not opened yet. A test opens several on the same queue, as
several backend workers would.
"""

from __future__ import annotations

import asyncio
import secrets

from ._store import Call, Rules, Store


class StoreTests:
    def open(self, name: str, rules: Rules) -> Store:
        raise NotImplementedError

    async def _new(self, seats: int = 1, **rules: object) -> Store:
        store = self.open(f"q-{secrets.token_hex(4)}", Rules(seats=seats, **rules))  # type: ignore[arg-type]
        await store.open()
        return store

    async def test_seats_go_out_in_order_and_the_line_moves_up(self) -> None:
        store = await self._new(1)
        try:
            assert (await store.join(Call("a"), "token-a1")).action == "seat"
            b = await store.join(Call("b"), "token-b1")
            c = await store.join(Call("c"), "token-c1")
            assert (b.action, b.position, c.position) == ("say", 1, 2)
            assert await store.leave("a", "token-a1")
            # The free seat is b's, even when c asks first.
            assert (await store.beat("c", "token-c1")).position == 2
            assert (await store.beat("b", "token-b1")).action == "seat"
            assert (await store.beat("c", "token-c1")).position == 1
        finally:
            await store.aclose()

    async def test_twenty_at_once_never_take_more_than_the_seats(self) -> None:
        stores = [await self._new(3)]
        name = stores[0].name
        stores += [self.open(name, Rules(seats=3)) for _ in range(4)]
        for store in stores[1:]:
            await store.open()
        try:
            answers = await asyncio.gather(
                *(stores[n % 5].join(Call(str(n)), f"token-{n:04}") for n in range(20))
            )
            assert sum(a.action == "seat" for a in answers) == 3
            assert sorted(a.position for a in answers if a.action != "seat") == list(
                range(1, 18)
            )
        finally:
            for store in stores:
                await store.aclose()

    async def test_a_late_call_keeps_what_it_had(self) -> None:
        store = await self._new(1, lease_s=0.2)
        try:
            assert (await store.join(Call("a"), "token-a1")).action == "seat"
            await asyncio.sleep(0.3)
            # Someone else's step drops the late call...
            assert (await store.join(Call("b"), "token-b1")).action == "seat"
            # ...but a live conversation is never cut: it comes back seated.
            assert (await store.beat("a", "token-a1")).action == "seat"
        finally:
            await store.aclose()

    async def test_a_restarted_job_takes_the_call_over(self) -> None:
        store = await self._new(0)
        try:
            await store.join(Call("a"), "token-old")
            assert (await store.join(Call("a"), "token-new")).position == 1
            assert (await store.beat("a", "token-old")).reason == "replaced"
            assert not await store.leave("a", "token-old")
        finally:
            await store.aclose()

    async def test_a_callback_keeps_its_place_and_holds_a_seat(self) -> None:
        store = await self._new(1, offer_callback_after=0)
        try:
            await store.join(Call("a"), "token-a1")
            offer = await store.join(Call("b", number="+15550000202"), "token-b1")
            assert offer.action == "offer_callback"
            booked = await store.book_callback("b", "token-b1")
            assert booked is not None
            await store.join(Call("c", number="+15550000303"), "token-c1")
            assert (await store.beat("c", "token-c1")).position == 2
            await store.leave("a", "token-a1")
            (picked,) = await store.sweep()
            assert picked.call.number == "+15550000202"
            assert (await store.beat("c", "token-c1")).action != "seat"
            assert (
                await store.join(Call("job-2"), "token-j1", callback_id=booked)
            ).action == "seat"
            assert (await store.entries())[0].call.number == "+15550000202"
        finally:
            await store.aclose()

    async def test_a_missed_callback_is_tried_again_then_given_up(self) -> None:
        store = await self._new(1, offer_callback_after=0, callback_tries=2)
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", number="+15550000202"), "token-b1")
            assert await store.book_callback("b", "token-b1") is not None
            await store.leave("a", "token-a1")
            for _ in range(2):
                (picked,) = await store.sweep()
                await store.missed(picked, "no answer")
            assert await store.sweep() == []
            events = [e.event for e in await store.outbox(100)]
            assert events.count("call.callback_missed") == 2
        finally:
            await store.aclose()

    async def test_each_event_goes_to_one_worker(self) -> None:
        store = await self._new(5)
        other = self.open(store.name, Rules(seats=5))
        await other.open()
        try:
            for n in range(6):
                await store.join(Call(str(n)), f"token-{n:04}")
            first, second = await asyncio.gather(store.outbox(100), other.outbox(100))
            ids = [e.id for e in first + second]
            assert len(ids) == len(set(ids)) == 6  # 5 seated, 1 waiting
        finally:
            await store.aclose()
            await other.aclose()

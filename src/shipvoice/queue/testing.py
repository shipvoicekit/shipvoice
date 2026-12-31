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
import time

from ._hours import Hours
from ._store import Call, Rules, Store


def opens_soon(now: float | None = None) -> Hours:
    """Closed now, and opening in three hours for one minute, every day (UTC)."""
    t = time.gmtime((now or time.time()) + 3 * 3600)
    end = t.tm_hour * 60 + t.tm_min + 1
    closes = "24:00" if end >= 24 * 60 else f"{end // 60:02}:{end % 60:02}"
    window = [(f"{t.tm_hour:02}:{t.tm_min:02}", closes)]
    return Hours(
        dict.fromkeys(("mon", "tue", "wed", "thu", "fri", "sat", "sun"), window)
    )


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
            booked = (await store.book_callback("b", "token-b1")).callback_id
            await store.leave("b", "token-b1")  # off the line: it may ring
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
        store = await self._new(
            1, offer_callback_after=0, callback_tries=2, callback_retry_s=0
        )
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", number="+15550000202"), "token-b1")
            assert await store.book_callback("b", "token-b1") is not None
            await store.leave("b", "token-b1")  # off the line: it may ring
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

    async def test_closed_a_caller_books_for_opening_and_it_rings_once_open(
        self,
    ) -> None:
        store = await self._new(1, hours=opens_soon())
        try:
            offer = await store.join(Call("a", number="+15550000101"), "token-a1")
            assert (offer.action, offer.reason) == ("offer_callback", "closed")
            assert offer.text.startswith("We are closed right now.")
            # Still choosing: it waits, it is not turned away.
            assert (await store.beat("a", "token-a1")).action == "wait"
            booked = await store.book_callback("a", "token-a1")
            await store.leave("a", "token-a1")  # off the line: it may ring
            assert booked.callback_id is not None
            assert await store.sweep() == []
            await store.change_rules(hours=None)
            (picked,) = await store.sweep()
            assert picked.call.number == "+15550000101"
        finally:
            await store.aclose()

    async def test_closed_with_no_callbacks_it_says_so_and_ends(self) -> None:
        store = await self._new(1, hours=Hours({}))
        try:
            answer = await store.join(Call("a"), "token-a1", offer=False)
            assert (answer.action, answer.reason) == ("end", "closed")
            assert answer.text == "We are closed right now."
            assert await store.entries() == []
        finally:
            await store.aclose()

    async def test_letting_the_closed_offer_go_ends_the_call(self) -> None:
        store = await self._new(1, hours=opens_soon())
        try:
            await store.join(Call("a", number="+15550000101"), "token-a1")
            await store.decline("a", "token-a1")
            answer = await store.beat("a", "token-a1")
            assert (answer.action, answer.reason) == ("end", "closed")
        finally:
            await store.aclose()

    async def test_callers_waiting_at_closing_time_are_still_served(self) -> None:
        store = await self._new(1)
        try:
            await store.join(Call("a"), "token-a1")
            assert (await store.join(Call("b"), "token-b1")).action == "say"
            await store.change_rules(hours=Hours({}))
            await store.leave("a", "token-a1")
            assert (await store.beat("b", "token-b1")).action == "seat"
        finally:
            await store.aclose()

    async def test_a_keyed_number_is_rung_and_a_blocked_one_is_refused(self) -> None:
        store = await self._new(
            0, offer_callback_after=0, blocked_numbers=("+18253603702",)
        )
        try:
            await store.join(Call("a", number="+15550000101"), "token-a1")
            refused = await store.book_callback("a", "token-a1", "8253603702")
            assert (refused.callback_id, refused.reason) == (None, "blocked")
            bad = await store.book_callback("a", "token-a1", "123")
            assert bad.reason == "invalid"
            made = await store.book_callback("a", "token-a1", "6475550199")
            assert made.callback_id is not None and made.number == "+16475550199"
            (booked,) = await store.callbacks()
            assert booked.call.number == "+16475550199"
        finally:
            await store.aclose()

    async def test_hours_and_blocked_numbers_change_while_it_runs(self) -> None:
        store = await self._new(1)
        try:
            hours = Hours.weekdays("09:00", "17:00", timezone="America/Toronto")
            rules = await store.change_rules(hours=hours, blocked_numbers=("+1900*",))
            assert rules.hours == hours
            assert rules.blocked_numbers == ("+1900*",)
            assert (await store.change_rules(hours=None)).hours is None
        finally:
            await store.aclose()

    # ---- what the Dec 31 review asked for ----

    async def _count(self, store: Store, table: str) -> int:
        async with store.tx() as tx:
            (row,) = await tx.rows(
                f"SELECT count(*) AS n FROM shipvoice_queue_{table} WHERE queue = ?",
                store.name,
            )
        return int(row["n"])

    async def test_closed_a_callback_for_opening_does_not_hold_back_a_live_caller(
        self,
    ) -> None:
        store = await self._new(1, offer_callback_after=0)
        try:
            await store.join(Call("a"), "token-a1")  # has the seat
            await store.join(Call("c", number="+14165550101"), "token-c1")
            assert (await store.book_callback("c", "token-c1")).callback_id
            await store.join(Call("b"), "token-b1")  # behind c's callback
            await store.change_rules(hours=opens_soon())  # closes; b is still served
            await store.leave("a", "token-a1")
            assert (await store.beat("b", "token-b1")).action == "seat"
        finally:
            await store.aclose()

    async def test_a_missed_callback_rests_before_it_rings_again(self) -> None:
        store = await self._new(1, offer_callback_after=0, callback_retry_s=600)
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", number="+14165550102"), "token-b1")
            await store.book_callback("b", "token-b1")
            await store.leave("b", "token-b1")  # off the line: it may ring
            await store.join(Call("c"), "token-c1")
            await store.leave("a", "token-a1")
            (picked,) = await store.sweep()
            await store.missed(picked, "busy")
            assert await store.sweep() == []  # not straight back to a busy line
            # Resting, it does not keep the next live caller from a free seat.
            assert (await store.beat("c", "token-c1")).action == "seat"
        finally:
            await store.aclose()

    async def test_a_number_from_another_country_is_refused(self) -> None:
        store = await self._new(0, offer_callback_after=0)
        try:
            await store.join(Call("a", number="+14165550103"), "token-a1")
            for keyed in ("00882123456789", "+442071234567"):
                refused = await store.book_callback("a", "token-a1", keyed)
                assert (refused.callback_id, refused.reason) == (None, "blocked")
            await store.change_rules(callback_countries=("1", "44"))
            assert (
                await store.book_callback("a", "token-a1", "+442071234567")
            ).callback_id
        finally:
            await store.aclose()

    async def test_pressing_again_changes_the_number_once(self) -> None:
        store = await self._new(0, offer_callback_after=0)
        try:
            await store.join(Call("a", number="+14165550104"), "token-a1")
            first = await store.book_callback(
                "a", "token-a1"
            )  # the caller ID, on the 1
            changed = await store.book_callback("a", "token-a1", "6475550199")
            assert (changed.callback_id, changed.reason) == (
                first.callback_id,
                "changed",
            )
            again = await store.book_callback("a", "token-a1", "6475550199")
            assert (again.callback_id, again.reason) == (first.callback_id, "")
            (booked,) = await store.callbacks()
            assert booked.call.number == "+16475550199"
            events = [e.event for e in await store.outbox(100)]
            assert events.count("call.callback_changed") == 1
            assert (
                await store.book_callback("a", "wrong-token", "6475550100")
            ).reason == "gone"
        finally:
            await store.aclose()

    async def test_one_callback_a_number(self) -> None:
        store = await self._new(0, offer_callback_after=0)
        try:
            for name in ("a", "b"):
                await store.join(Call(name, number="+14165550105"), f"token-{name}1")
            first = await store.book_callback("a", "token-a1")
            second = await store.book_callback("b", "token-b1")
            assert (second.callback_id, second.reason) == (first.callback_id, "already")
            assert len(await store.callbacks()) == 1
            assert await store.entries() == []  # b left the line all the same
        finally:
            await store.aclose()

    async def test_a_number_blocked_after_booking_is_not_rung(self) -> None:
        store = await self._new(0, offer_callback_after=0)
        try:
            await store.join(Call("a", number="+14165550106"), "token-a1")
            await store.book_callback("a", "token-a1")
            await store.leave("a", "token-a1")  # off the line: it may ring
            await store.change_rules(seats=1, blocked_numbers=("+1416555*",))
            assert await store.sweep() == []
            assert await store.callbacks() == []
            missed = [
                e for e in await store.outbox(100) if e.event == "call.callback_missed"
            ]
            assert missed[0].payload["reason"] == "blocked"
        finally:
            await store.aclose()

    async def test_a_key_gives_a_closed_caller_more_time(self) -> None:
        store = await self._new(1, hours=opens_soon())
        try:
            await store.join(Call("a", number="+14165550109"), "token-a1")
            async with store.tx() as tx:  # the offer was made 59 s ago
                await tx.run(
                    "UPDATE shipvoice_queue_calls SET offered_at = ? WHERE queue = ?",
                    tx.now - 59, store.name,
                )  # fmt: skip
            assert (await store.beat("a", "token-a1", keyed=True)).action == "wait"
            async with store.tx() as tx:
                (row,) = await tx.rows(
                    "SELECT offered_at FROM shipvoice_queue_calls WHERE queue = ?",
                    store.name,
                )
                assert tx.now - row["offered_at"] < 5
        finally:
            await store.aclose()

    async def test_closed_for_weeks_no_callback_is_promised(self) -> None:
        store = await self._new(1, hours=Hours({}))  # no opening in sight
        try:
            answer = await store.join(Call("a", number="+14165550107"), "token-a1")
            assert (answer.action, answer.reason) == ("end", "closed")
        finally:
            await store.aclose()

    async def test_a_worker_that_cannot_dial_leaves_callbacks_alone(self) -> None:
        store = await self._new(0, offer_callback_after=0)
        try:
            await store.join(Call("a", number="+14165550108"), "token-a1")
            await store.book_callback("a", "token-a1")
            await store.change_rules(seats=1)
            assert await store.sweep(pick=False) == []
            (booked,) = await store.callbacks()
            assert (booked.state, booked.tries) == ("pending", 0)
        finally:
            await store.aclose()

    async def test_what_is_over_is_deleted_after_the_rules_keep_it(self) -> None:
        store = await self._new(1, offer_callback_after=0, keep_s=0)
        try:
            await store.join(Call("a"), "token-a1")
            await store.leave("a", "token-a1")
            for event in await store.outbox(100):
                await store.sent(event, True)
            await store.join(Call("b"), "token-b1")  # still on the line: kept
            await asyncio.sleep(0.05)
            store._purged = 0.0  # due now, not in a minute
            await store.sweep()
            assert [e.call.id for e in await store.entries()] == ["b"]
            assert await self._count(store, "calls") == 1
            sent = await self._count(store, "outbox")
            assert sent == len(await store.outbox(100)) + 0  # only b's, not yet sent
        finally:
            await store.aclose()

    async def test_a_worker_claims_a_few_events_at_a_time(self) -> None:
        store = await self._new(20)
        other = self.open(store.name, Rules(seats=20))
        await other.open()
        try:
            for n in range(12):
                await store.join(Call(str(n)), f"token-{n:04}")
            first = await store.outbox()
            second = await other.outbox()
            assert len(first) == 5 and len(second) == 5
            assert not {e.id for e in first} & {e.id for e in second}
        finally:
            await store.aclose()
            await other.aclose()

    async def test_a_callback_waits_until_its_call_hangs_up(self) -> None:
        store = await self._new(1, offer_callback_after=0)
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", number="+14165550113"), "token-b1")
            await store.book_callback(
                "b", "token-b1"
            )  # the 1: the read-back still plays
            await store.leave("a", "token-a1")  # a seat is free
            assert await store.sweep() == []  # not while b is still on the line
            assert (await store.beat("b", "token-b1")).action == "end"  # still holds it
            assert await store.sweep() == []
            await store.leave("b", "token-b1")
            (picked,) = await store.sweep()
            assert picked.call.number == "+14165550113"
        finally:
            await store.aclose()

    async def test_a_callback_whose_agent_died_rings_once_the_lease_is_gone(
        self,
    ) -> None:
        store = await self._new(1, offer_callback_after=0, lease_s=0.2)
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", number="+14165550114"), "token-b1")
            await store.book_callback("b", "token-b1")
            await store.leave("a", "token-a1")
            assert await store.sweep() == []
            await asyncio.sleep(0.3)  # no beat, no hang-up: the agent is gone
            (picked,) = await store.sweep()
            assert picked.call.number == "+14165550114"
        finally:
            await store.aclose()

    async def test_a_room_that_closes_lets_its_callback_ring(self) -> None:
        store = await self._new(1, offer_callback_after=0)
        try:
            await store.join(Call("a"), "token-a1")
            await store.join(Call("b", "room-b", number="+14165550115"), "token-b1")
            await store.book_callback("b", "token-b1")
            await store.leave("a", "token-a1")
            await store.room_closed("room-b")
            (picked,) = await store.sweep()
            assert picked.call.number == "+14165550115"
        finally:
            await store.aclose()

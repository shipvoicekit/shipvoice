"""The two stores the package brings, and what ``open_store`` makes of an address.

The Postgres half runs when SHIPVOICE_TEST_POSTGRES is set, as in CI.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from shipvoice.queue import Call, Rules, Store
from shipvoice.queue._store import PostgresStore, SQLiteStore, open_store
from shipvoice.queue.testing import StoreTests

POSTGRES = os.environ.get("SHIPVOICE_TEST_POSTGRES", "")


class TestSQLite(StoreTests):
    @pytest.fixture(autouse=True)
    def a_new_file(self, tmp_path: Path) -> None:
        self.path = tmp_path / "queue.db"

    def open(self, name: str, rules: Rules) -> Store:
        return SQLiteStore(name, rules, self.path)


@pytest.mark.skipif(not POSTGRES, reason="set SHIPVOICE_TEST_POSTGRES")
class TestPostgres(StoreTests):
    def open(self, name: str, rules: Rules) -> Store:
        return PostgresStore(name, rules, POSTGRES)


def test_an_address_picks_the_store(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIPVOICE_QUEUE_DB", raising=False)
    rules = Rules(seats=1)
    assert isinstance(
        open_store("q", rules, f"sqlite:///{tmp_path / 'a.db'}"), SQLiteStore
    )
    assert isinstance(open_store("q", rules), SQLiteStore)
    monkeypatch.setenv("SHIPVOICE_QUEUE_DB", "postgresql://u@127.0.0.1:1/db")
    assert isinstance(open_store("q", rules), PostgresStore)
    with pytest.raises(ValueError, match="postgresql://"):
        open_store("q", rules, "redis://127.0.0.1")


async def test_a_restart_keeps_the_rules_patch_changed(tmp_path):
    path = tmp_path / "q.db"
    first = SQLiteStore("q", Rules(seats=1), path)
    await first.open()
    await first.change_rules(seats=4, blocked_numbers=("+1900*",))
    again = SQLiteStore("q", Rules(seats=2), path)  # a new worker, or a restart
    await again.open()
    rules = await again.current_rules()
    assert (rules.seats, rules.blocked_numbers) == (4, ("+1900*",))


async def test_a_full_line_turns_the_next_caller_away(tmp_path):
    store = SQLiteStore("q", Rules(seats=0, max_waiting=1), tmp_path / "q.db")
    await store.open()
    assert (await store.join(Call("a"), "token-a1")).position == 1
    assert (await store.join(Call("b"), "token-b1")).reason == "full"
    assert [e.call.id for e in await store.entries()] == ["a"]


async def test_a_long_wait_ends(tmp_path):
    store = SQLiteStore("q", Rules(seats=0, max_wait=0), tmp_path / "q.db")
    await store.open()
    await store.join(Call("a"), "token-a1")
    assert (await store.beat("a", "token-a1")).reason == "timed_out"


async def test_no_number_no_offer(tmp_path):
    store = SQLiteStore("q", Rules(seats=0, offer_callback_after=0), tmp_path / "q.db")
    await store.open()
    # A web caller has no number to ring back.
    assert (await store.join(Call("a", identity="web"), "token-a1")).action == "say"
    assert (await store.join(Call("b", number="+15550000202"), "token-b1")).action == (
        "offer_callback"
    )
    # Offered once only: then the place in line, then nothing new.
    assert (await store.beat("b", "token-b1")).action == "say"
    assert (await store.beat("b", "token-b1")).action == "wait"


async def test_the_place_in_line_is_said_when_it_changes(tmp_path):
    store = SQLiteStore("q", Rules(seats=1, announce_every=0), tmp_path / "q.db")
    await store.open()
    await store.join(Call("a"), "token-a1")
    await store.join(Call("b"), "token-b1")
    said = await store.join(Call("c"), "token-c1")
    assert (said.action, said.text) == ("say", "You are number 2 in line.")
    assert (await store.beat("c", "token-c1")).action == "wait"
    await store.leave("b", "token-b1")
    assert (await store.beat("c", "token-c1")).text == "You are number 1 in line."

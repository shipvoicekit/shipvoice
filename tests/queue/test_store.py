"""The stores the package brings, and what ``open_store`` makes of an address.

The Redis half runs when SHIPVOICE_TEST_REDIS is set, as in CI.
"""

from __future__ import annotations

import asyncio
import os
import secrets
from pathlib import Path

import pytest

from shipvoice.queue import Call, Store
from shipvoice.queue._store import RedisStore, SQLiteStore, open_store
from shipvoice.queue.testing import SEATED, StoreTests, at

REDIS = os.environ.get("SHIPVOICE_TEST_REDIS", "")


class TestSQLite(StoreTests):
    @pytest.fixture(autouse=True)
    def a_new_file(self, tmp_path: Path) -> None:
        self.path = tmp_path / "queue.db"

    def open(self, seats: int, lease_s: float) -> Store:
        return SQLiteStore("q", seats, self.path, lease_s)


@pytest.mark.skipif(not REDIS, reason="SHIPVOICE_TEST_REDIS is not set")
class TestRedis(StoreTests):
    @pytest.fixture(autouse=True)
    def a_new_queue(self) -> None:
        self.name = secrets.token_hex(4)

    def open(self, seats: int, lease_s: float) -> Store:
        return RedisStore(self.name, seats, REDIS, lease_s)


async def test_calls_that_open_a_new_file_together_wait_for_each_other(tmp_path):
    for n in range(20):
        stores = [SQLiteStore("q", 3, tmp_path / f"{n}.db") for _ in range(20)]
        await asyncio.gather(
            *(s.step(Call(str(i)), "t", join=True) for i, s in enumerate(stores))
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

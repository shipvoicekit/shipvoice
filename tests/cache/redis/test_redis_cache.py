"""RedisCache on its real client (redis-py). The settings test runs everywhere.
The others need a Redis or Valkey: set SHIPVOICE_TEST_REDIS to its URL, for
example redis://127.0.0.1:6379; without it they are skipped."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from shipvoice.cache.redis import RedisCache

SERVER = os.environ.get("SHIPVOICE_TEST_REDIS", "")
needs_server = pytest.mark.skipif(not SERVER, reason="set SHIPVOICE_TEST_REDIS=url")


def run(work):
    async def go():
        cache = RedisCache(SERVER, prefix=f"test:{uuid.uuid4().hex}:")
        try:
            await work(cache)
        finally:
            await cache.close()

    asyncio.run(go())


@needs_server
def test_a_value_is_kept_then_forgotten():
    async def work(cache):
        assert await cache.get("hours") is None
        await cache.set("hours", b"9 to 5", seconds=60)
        assert await cache.get("hours") == b"9 to 5"
        await cache.delete("hours")
        assert await cache.get("hours") is None

    run(work)


@needs_server
def test_a_value_is_gone_once_its_time_is_up():
    async def work(cache):
        await cache.set("hours", b"9 to 5", seconds=0.05)
        await asyncio.sleep(0.2)
        assert await cache.get("hours") is None
        # No time at all is kept as briefly as the server allows, not refused.
        await cache.set("hours", b"9 to 5", seconds=0)

    run(work)


@needs_server
def test_two_prefixes_never_see_each_others_keys():
    async def work(cache):
        other = RedisCache(SERVER, prefix=cache.prefix + "other:")
        await cache.set("hours", b"9 to 5", seconds=60)
        assert await other.get("hours") is None
        await cache.delete("hours")
        await other.close()

    run(work)


@needs_server
def test_check_passes_and_the_server_says_its_version():
    async def work(cache):
        await cache.check()
        assert (await cache.info())["redis_version"]

    run(work)


def test_check_raises_when_nothing_answers():
    pytest.importorskip("redis")
    with pytest.raises(Exception, match="onnect"):
        asyncio.run(RedisCache("redis://127.0.0.1:1").check())


def test_a_url_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_CACHE_URL", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_CACHE_URL"):
        RedisCache()
    monkeypatch.setenv("SHIPVOICE_CACHE_URL", "redis://cache:6379")
    assert RedisCache()._url == "redis://cache:6379"

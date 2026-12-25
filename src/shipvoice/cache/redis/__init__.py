"""Redis or Valkey as a Cache: your own server or any hosted one.

from shipvoice.cache.redis import RedisCache

cache = RedisCache()     # SHIPVOICE_CACHE_URL, such as redis://localhost:6379
cache = RedisCache("rediss://default:password@host:port", prefix="clinic:")
"""

from __future__ import annotations

import os
from typing import Any

from shipvoice.cache import Cache
from shipvoice.sdk.extras import require

#: What every key starts with, so a cache can share a server with other work.
PREFIX = "shipvoice:cache:"


class RedisCache(Cache):
    def __init__(
        self, url: str | None = None, *, prefix: str = PREFIX, client: Any = None
    ) -> None:
        """`client` is a redis.asyncio client of yours, used in place of `url`."""
        self._url = url or os.environ.get("SHIPVOICE_CACHE_URL", "")
        if not self._url and client is None:
            raise ValueError(
                "RedisCache needs its server's URL: pass url=, or set "
                "SHIPVOICE_CACHE_URL."
            )
        self.prefix = prefix
        self._made = client

    @property
    def _client(self) -> Any:
        """One client per cache, made on first use."""
        if self._made is None:
            require("cache", "RedisCache", "redis")
            from redis.asyncio import Redis

            self._made = Redis.from_url(self._url)
        return self._made

    async def get(self, key: str) -> bytes | None:
        found = await self._client.get(self.prefix + key)
        return None if found is None else bytes(found)

    async def set(self, key: str, value: bytes, *, seconds: float) -> None:
        # Redis refuses a life of nothing, so the shortest is a millisecond.
        await self._client.set(self.prefix + key, value, px=max(int(seconds * 1000), 1))

    async def delete(self, key: str) -> None:
        await self._client.delete(self.prefix + key)

    async def check(self) -> None:
        await self._client.ping()

    async def info(self) -> dict[str, Any]:
        """What the server says about itself: its version, memory and settings."""
        return dict(await self._client.info())

    async def close(self) -> None:
        """Close the connections this cache opened."""
        if self._made is not None:
            await self._made.aclose()


__all__ = ["PREFIX", "RedisCache"]

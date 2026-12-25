"""Cache: keep an answer for a while, shared by every worker.

    from shipvoice.cache.redis import RedisCache

    cache = RedisCache()                 # Redis or Valkey
    await cache.set("hours", b"9 to 5", seconds=60)
    await cache.get("hours")             # b"9 to 5", then None after a minute

Everything kept here may be gone at any time, so keep only what can be made
again.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class Cache(ABC):
    @abstractmethod
    async def get(self, key: str) -> bytes | None:
        """What was kept under this key, or None once its time is up."""

    @abstractmethod
    async def set(self, key: str, value: bytes, *, seconds: float) -> None:
        """Keep a value for this long, in place of any with the same key."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Forget a key. One that is not there is no error."""

    @abstractmethod
    async def check(self) -> None:
        """Raise if the cache does not answer."""


__all__ = ["Cache"]

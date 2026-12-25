"""What workers and ``DispatchAPI`` share: the Redis keys, and messages with replies.

Every worker listens on a pub/sub channel of its own, its inbox. PUBLISH answers with how
many listeners got the message, so a worker that is gone is known at once. A message that
wants an answer carries an id and the asker's own inbox; replies carry that id back.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from shipvoice.sdk.extras import require

logger = logging.getLogger("shipvoice.anysfu.dispatch")

ENV = "SHIPVOICE_DISPATCH_URL"
VERSION = 1  # of the messages: a worker ignores one it does not speak
ALIVE_S = 6.0  # a worker that says nothing for this long is no longer offered calls
TAKE_S = 1.5  # how long a worker may take to say yes or no to a new call
REPLY_S = 30.0  # how long the work itself may take: a call is set up over HTTP
TIMEOUT_S = 3.0  # one Redis command


class Keys:
    """The Redis keys of one group: the workers that run the same agent."""

    def __init__(self, agent_name: str) -> None:
        self.prefix = f"shipvoice:dispatch:{agent_name or 'default'}:"
        self.workers = self.prefix + "workers"  # set of worker ids

    def worker(self, wid: str) -> str:  # JSON row, expires unless refreshed
        return f"{self.prefix}worker:{wid}"

    def inbox(self, name: str) -> str:  # pub/sub channel
        return f"{self.prefix}inbox:{name}"

    def owner(self, key: str) -> str:  # call id -> worker id
        return f"{self.prefix}owner:{key}"

    def calls(self, wid: str) -> str:  # hash: call id -> JSON, for one worker
        return f"{self.prefix}calls:{wid}"

    def claim(self, ask: str) -> str:  # who settled one offer of a new call
        return f"{self.prefix}claim:{ask}"


class Gone(Exception):
    """The worker is not listening any more."""


class Link:
    """One Redis connection pool, one inbox, and the replies being waited for."""

    def __init__(self, url: str, agent_name: str = "", *, name: str = "") -> None:
        require("dispatch", "The dispatcher", "redis")
        from redis.asyncio import Redis

        self.keys = Keys(agent_name)
        self.name = name or secrets.token_hex(6)
        self.redis: Any = Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=TIMEOUT_S,
            socket_timeout=TIMEOUT_S,
        )
        # listening waits for as long as nothing arrives, so it has no read timeout
        self._listener: Any = Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=TIMEOUT_S
        )
        self.on_message: Callable[[dict[str, Any]], None] | None = None
        self.heard = time.monotonic()  # when a message last arrived
        self._waiting: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        self._task: asyncio.Task[None] | None = None
        self._subscribed = asyncio.Event()

    @staticmethod
    def url(url: str | None = None) -> str:
        found = url or os.environ.get(ENV, "")
        if not found:
            raise ValueError(f"set {ENV} to your Redis, such as redis://localhost:6379")
        return found

    async def start(self) -> None:
        self.listen()
        await asyncio.wait_for(self._subscribed.wait(), TIMEOUT_S * 2)

    def listen(self) -> None:
        """Listen on the inbox, on a new connection if there was one already."""
        if self._task is not None:
            self._task.cancel()
        self.heard = time.monotonic()
        self._task = asyncio.create_task(self._listen())

    async def aclose(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self.redis.aclose()
        await self._listener.aclose()

    async def _listen(self) -> None:
        while True:
            pubsub = self._listener.pubsub()
            try:
                await pubsub.subscribe(self.keys.inbox(self.name))
                async for m in pubsub.listen():
                    self.heard = time.monotonic()
                    if m["type"] == "subscribe":
                        self._subscribed.set()
                    elif m["type"] == "message":
                        self._receive(m["data"])
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("dispatch: lost the inbox, listening again: %s", e)
                await asyncio.sleep(0.5)
            finally:
                with contextlib.suppress(Exception):
                    await pubsub.aclose()

    def _receive(self, data: str) -> None:
        try:
            msg = json.loads(data)
            if msg["v"] != VERSION:
                return
        except (ValueError, KeyError, TypeError):
            return
        if "re" in msg:
            waiting = self._waiting.get(msg["re"])
            if waiting is not None:
                waiting.put_nowait(msg)
        elif self.on_message is not None:
            self.on_message(msg)

    async def send(self, to: str, msg: dict[str, Any]) -> None:
        """Send to worker (or asker) ``to``. Raises ``Gone`` if nobody is listening."""
        if not await self.redis.publish(
            self.keys.inbox(to), json.dumps({"v": VERSION, **msg})
        ):
            raise Gone(to)

    @contextlib.asynccontextmanager
    async def ask(
        self, to: str, msg: dict[str, Any]
    ) -> AsyncIterator[tuple[str, asyncio.Queue[dict[str, Any]]]]:
        """Send ``msg`` and give its id and a queue of the replies, in order."""
        ask = secrets.token_hex(8)
        replies = self._waiting[ask] = asyncio.Queue()
        try:
            await self.send(to, {"id": ask, "back": self.name, **msg})
            yield ask, replies
        finally:
            self._waiting.pop(ask, None)

    async def request(
        self, to: str, msg: dict[str, Any], timeout_s: float = REPLY_S
    ) -> dict[str, Any]:
        """Send and wait for the one reply."""
        async with self.ask(to, msg) as (_, replies):
            return await asyncio.wait_for(replies.get(), timeout_s)

    # -- new calls -----------------------------------------------------------------------

    async def workers(self) -> dict[str, dict[str, Any]]:
        """Every worker that is up, by id."""
        ids = sorted(await self.redis.smembers(self.keys.workers))
        if not ids:
            return {}
        rows = await self.redis.mget([self.keys.worker(i) for i in ids])
        return {i: json.loads(row) for i, row in zip(ids, rows, strict=True) if row}

    async def offer(self, to: str, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Offer a new call to one worker. Its answer once the call is set up, or None if
        it did not take the call, and never will: then the next worker can be asked.

        The worker settles the offer with SET NX before it starts. If it is slow to say so,
        we try to settle the same offer as withdrawn. Exactly one of us succeeds, so two
        workers can never both set up one call.
        """
        try:
            async with self.ask(to, {"k": "take", **msg}) as (ask, replies):
                try:
                    first = await asyncio.wait_for(replies.get(), TAKE_S)
                except TimeoutError:
                    withdrawn = await self.redis.set(
                        self.keys.claim(ask), "-", nx=True, ex=120
                    )
                    if withdrawn:
                        logger.warning("dispatch: worker %s did not answer", to)
                        return None
                    first = await asyncio.wait_for(replies.get(), REPLY_S)
                if not first.get("ok"):
                    return None
                return await asyncio.wait_for(replies.get(), REPLY_S)
        except Gone:
            return None


def by_room(workers: dict[str, dict[str, Any]], me: str = "") -> list[str]:
    """Ids of the workers with room, least busy first. ``me`` wins a tie: no extra hop."""
    import random

    def share(row: dict[str, Any]) -> float:
        return float(row["live"]) / (row["max"] or 100)

    free = [w for w, row in workers.items() if not row["full"]]
    return sorted(free, key=lambda w: (share(workers[w]), w != me, random.random()))

"""One worker's half of the dispatcher: say how busy it is, pass requests on, take calls.

A transport gives it three things: which requests start or belong to a call (``classify``),
its own HTTP app to run them on, and how to end a call. This module knows no SFU.

The app is served twice. The public port has the ``middleware``, which passes a request to
the right worker. A second listener on 127.0.0.1 has the same routes without it, and a
worker replays what others pass to it there, so handlers never know a request travelled:
same path, same headers, same bytes, and signatures verify as usual.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import socket
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import aiohttp
from aiohttp import web
from yarl import URL

from shipvoice.anysfu._core.capacity import RETRY_AFTER_S, Capacity

from ._link import ALIVE_S, REPLY_S, TIMEOUT_S, Gone, Link, by_room, logger

BEAT_S = 2.0
OWNER_TTL_S = 24 * 3600
# not passed on: they describe one connection, or are the proxy's business
_DROP = {
    "accept-encoding",
    "authorization",
    "connection",
    "content-length",
    "cookie",
    "host",
    "keep-alive",
    "transfer-encoding",
    "upgrade",
}


@dataclass
class New:
    """This request starts a call. ``key`` is the call's id if it has one already, so the
    same request sent twice finds the worker that took it. ``alone``: when Redis is down,
    this worker may still take it (nothing later depends on finding it)."""

    kind: str
    key: str = ""
    alone: bool = False


@dataclass
class Part:
    """This request belongs to call ``key``."""

    key: str


Classify = Callable[[web.Request], Awaitable[New | Part | None]]


class Pipes:
    """WebSockets that cross workers: one end here, the other on another worker."""

    def __init__(self) -> None:
        self.open: dict[str, tuple[str, asyncio.Queue[str | None]]] = {}

    def add(self, pid: str, other: str) -> asyncio.Queue[str | None]:
        q: asyncio.Queue[str | None] = asyncio.Queue()
        self.open[pid] = (other, q)
        return q

    def feed(self, pid: str, data: str | None) -> None:
        found = self.open.get(pid)
        if found is not None:
            found[1].put_nowait(data)

    def drop_worker(self, wid: str) -> None:
        for other, q in list(self.open.values()):
            if other == wid:
                q.put_nowait(None)


class Dispatcher:
    def __init__(
        self,
        url: str,
        *,
        agent_name: str,
        capacity: Capacity,
        classify: Classify,
        end: Callable[[str], Awaitable[bool]],
        reap: Callable[[str, dict[str, Any]], Awaitable[None]],
        dial: Callable[[str, Any], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self.link = Link(url, agent_name)
        self.id = self.link.name
        self.capacity = capacity
        self.classify = classify
        self.end = end
        self.reap = reap
        self.dial = dial
        self.mine: dict[str, dict[str, Any]] = {}  # call id -> what Redis says of it
        self.aliases: dict[str, str] = {}  # another id of a call -> its call id
        self.up = False  # Redis answered last time
        self.seen = 0  # workers up at the last beat
        self.passed: Counter[str] = Counter()
        self.refused: Counter[str] = Counter()
        self.pass_seconds = 0.0
        self._deaf = 0  # beats in a row that found the inbox silent
        self._missing: dict[str, float] = {}  # worker id -> since when it is silent
        self._pipes = Pipes()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._changed = asyncio.Event()
        self._beat: asyncio.Task[None] | None = None
        self._http: aiohttp.ClientSession | None = None
        self._runner: web.AppRunner | None = None
        self._base = ""

    # -- start and stop --------------------------------------------------------------------

    async def start(self, private: web.Application) -> None:
        """``private``: the app's routes without the middleware."""
        self._runner = web.AppRunner(
            private, access_log=None, handle_signals=False, shutdown_timeout=1
        )
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = self._runner.addresses[0][1]
        self._base = f"http://127.0.0.1:{port}"
        self._http = aiohttp.ClientSession(
            auto_decompress=False, timeout=aiohttp.ClientTimeout(total=REPLY_S)
        )
        self.link.on_message = self._on_message
        try:
            await self.link.start()
            await self._say()
        except Exception as e:
            await self.aclose()
            raise RuntimeError(f"the dispatcher cannot reach its Redis: {e}") from e
        self.up = True
        self.capacity.dispatcher = self
        self._beat = asyncio.create_task(self._beats())
        logger.info(
            "dispatch: worker %s is up, %d in all (agent %s)",
            self.id,
            len(await self.link.workers()),
            self.link.keys.prefix.split(":")[2],
        )

    async def aclose(self) -> None:
        self.capacity.dispatcher = None
        if self._beat is not None:
            self._beat.cancel()
        with contextlib.suppress(Exception):
            k = self.link.keys
            async with self.link.redis.pipeline(transaction=False) as p:
                p.srem(k.workers, self.id)
                p.delete(k.worker(self.id), k.calls(self.id))
                for key in [*self.mine, *self.aliases]:
                    p.delete(k.owner(key))
                await p.execute()
        for t in list(self._tasks):
            t.cancel()
        await self.link.aclose()
        if self._http is not None:
            await self._http.close()
        if self._runner is not None:
            await self._runner.cleanup()

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- who is up -------------------------------------------------------------------------

    def changed(self) -> None:
        """This worker got busier or freer: say so now, not at the next beat."""
        self._changed.set()

    async def _row(self) -> dict[str, Any]:
        c = self.capacity
        return {
            "live": c.active,
            "max": c.max_calls,
            "full": await c.reason_full(),
            "dials": self.dial is not None,
            "host": socket.gethostname(),
        }

    async def _say(self) -> None:
        k = self.link.keys
        async with self.link.redis.pipeline(transaction=False) as p:
            p.sadd(k.workers, self.id)
            p.set(
                k.worker(self.id), json.dumps(await self._row()), px=int(ALIVE_S * 1000)
            )
            new, _ = await p.execute()
        if new and self.mine:  # Redis was emptied: tell it again what is ours
            async with self.link.redis.pipeline(transaction=False) as p:
                for key, info in self.mine.items():
                    p.set(k.owner(key), self.id, ex=OWNER_TTL_S)
                    p.hset(k.calls(self.id), key, json.dumps(info))
                for key in self.aliases:
                    p.set(k.owner(key), self.id, ex=OWNER_TTL_S)
                await p.execute()

    async def _beats(self) -> None:
        last = 0.0
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._changed.wait(), max(last + BEAT_S - time.monotonic(), 0.01)
                )
            self._changed.clear()
            try:
                await self._say()
                if time.monotonic() - last >= BEAT_S:
                    last = time.monotonic()
                    await self._look()
                if not self.up:
                    self.up = True
                    self._missing.clear()
            except Exception as e:
                if self.up:
                    logger.error(
                        "dispatch: Redis does not answer (%s). Live calls go on; new "
                        "browser and outgoing calls are refused until it is back",
                        e,
                    )
                self.up = False
                self._missing.clear()  # silence means nothing while we are deaf
                last = time.monotonic()
                await asyncio.sleep(0.5)

    async def _look(self) -> None:
        """Check that the inbox works, and end the calls of a worker that crashed."""
        # we write to our own inbox at every beat, so silence means it is broken (or that
        # this process was too busy to read it, which the next beat tells apart)
        silent = time.monotonic() - self.link.heard > BEAT_S * 2
        self._deaf = self._deaf + 1 if silent else 0
        if self._deaf > 1:
            logger.warning("dispatch: the inbox went silent, listening again")
            self.link.listen()
            self._deaf = 0
        with contextlib.suppress(Gone):
            await self.link.send(self.id, {"k": "beat"})
        ids = await self.link.redis.smembers(self.link.keys.workers)
        up = await self.link.workers()
        self.seen = len(up)
        for wid in list(self._missing):
            if wid in up or wid not in ids:
                del self._missing[wid]
        for wid in ids - set(up):
            since = self._missing.setdefault(wid, time.monotonic())
            # Silent for a while as we watched, not only since Redis or we came back.
            if time.monotonic() - since >= ALIVE_S:
                del self._missing[wid]
                self._pipes.drop_worker(wid)
                # SREM answers 1 to one worker only: that one cleans up
                if await self.link.redis.srem(self.link.keys.workers, wid):
                    self._spawn(self._clean_up(wid))

    async def _clean_up(self, wid: str) -> None:
        k = self.link.keys
        calls = await self.link.redis.hgetall(k.calls(wid))
        logger.error("dispatch: worker %s crashed with %d call(s)", wid, len(calls))
        for key, raw in calls.items():
            info = json.loads(raw)
            try:
                await self.reap(key, info)
            except Exception as e:
                logger.error("dispatch: could not end call %s: %s", key[:8], e)
            await self.link.redis.delete(
                k.owner(key), *(k.owner(a) for a in info.get("aliases", ()))
            )
        await self.link.redis.delete(k.calls(wid))

    # -- which calls are ours --------------------------------------------------------------

    async def own(self, key: str, direction: str, **info: Any) -> bool:
        """Call ``key`` is ours from here. False if another worker has it already.

        With Redis down it is ours: better two workers trying to answer one phone call (the
        SFU lets one) than none."""
        row = {"direction": direction, "at": time.time(), **info}
        k = self.link.keys
        try:
            if not await self.link.redis.set(
                k.owner(key), self.id, nx=True, ex=OWNER_TTL_S
            ):
                return False
            self.mine[key] = row
            await self.link.redis.hset(k.calls(self.id), key, json.dumps(row))
        except Exception as e:
            logger.warning("dispatch: call %s is not in Redis: %s", key[:8], e)
            self.mine[key] = row
        return True

    async def note(self, key: str, alias: str = "", **info: Any) -> None:
        """Learned later: another id the call goes by, or what it takes to end it."""
        row = self.mine.get(key)
        if row is None:
            return
        row.update(info)
        if alias:
            self.aliases[alias] = key
            row["aliases"] = [*row.get("aliases", ()), alias]
        k = self.link.keys
        with contextlib.suppress(Exception):
            async with self.link.redis.pipeline(transaction=False) as p:
                if alias:
                    p.set(k.owner(alias), self.id, ex=OWNER_TTL_S)
                p.hset(k.calls(self.id), key, json.dumps(row))
                await p.execute()

    async def disown(self, key: str, *, findable_s: int = 0) -> None:
        """The call is over. ``findable_s``: one more request about it may still come."""
        row = self.mine.pop(key, None)
        if row is None:
            return
        k = self.link.keys
        aliases = row.get("aliases", ())
        for a in aliases:
            self.aliases.pop(a, None)
        with contextlib.suppress(Exception):
            async with self.link.redis.pipeline(transaction=False) as p:
                if findable_s:
                    p.expire(k.owner(key), findable_s)
                else:
                    p.delete(k.owner(key))
                for a in aliases:
                    p.delete(k.owner(a))
                p.hdel(k.calls(self.id), key)
                await p.execute()

    # -- requests that reach this worker ---------------------------------------------------

    @web.middleware
    async def middleware(self, request: web.Request, handler: Any) -> Any:
        what = await self.classify(request)
        if what is None:
            return await handler(request)
        if isinstance(what, Part):
            return await self._part(what, request, handler)
        return await self._new(what, request, handler)

    async def _owner(self, key: str) -> str | None:
        if key in self.mine or key in self.aliases:
            return self.id
        return await self.link.redis.get(self.link.keys.owner(key)) if key else None

    async def _part(self, what: Part, request: web.Request, handler: Any) -> Any:
        try:
            owner = await self._owner(what.key)
        except Exception as e:
            return self._trouble(request, e)
        if owner is not None and owner != self.id:
            started = time.monotonic()
            try:
                if request.headers.get("Upgrade", "").lower() == "websocket":
                    return await self._pipe_here(owner, request)
                reply = await self.link.request(
                    owner, {"k": "http", **await _pack(request)}
                )
                self._count("part", started)
                return _unpack(reply)
            except Gone:  # its worker is gone: answer as for a call nobody knows
                pass
            except web.HTTPException:
                raise
            except Exception as e:
                return self._trouble(request, e)
        return await handler(request)

    async def _new(self, what: New, request: web.Request, handler: Any) -> Any:
        started = time.monotonic()
        try:
            owner = await self._owner(what.key)
            workers = await self.link.workers() if owner is None else {}
        except Exception as e:
            # one phone call can be answered here: nothing later has to find it
            return await handler(request) if what.alone else self._trouble(request, e)
        if owner is not None:  # sent twice: its worker knows what to answer
            return await self._part(Part(what.key), request, handler)
        workers[self.id] = await self._row()  # what we know of ourselves is newer
        if what.kind == "dial":
            workers = {w: r for w, r in workers.items() if r["dials"]}
        packed = await _pack(request)
        here = None
        for wid in by_room(workers, self.id):
            if wid == self.id:
                here = await handler(request)
                if here.status != 503:
                    return here
                continue
            try:
                done = await self.link.offer(wid, {"k2": "http", **packed})
            except Exception as e:  # it may have the call, so nobody else can take it
                return self._trouble(request, e)
            if done is not None and done["status"] != 503:
                self._count(what.kind, started)
                return _unpack(done)
        self.refused[what.kind] += 1
        logger.warning("dispatch: no worker has room for a %s call", what.kind)
        # This worker's own handler says no the way it always does (or takes the call
        # after all, if it has room by now).
        return here if here is not None else await handler(request)

    def _trouble(self, request: web.Request, e: Exception) -> web.Response:
        path = "/".join(request.path.split("/")[:3])  # no token
        logger.error("dispatch: could not pass on %s: %s", path, e or type(e).__name__)
        return web.json_response(
            {"error": "not taking calls: the dispatcher cannot reach the workers"},
            status=503,
            headers={"Retry-After": str(RETRY_AFTER_S)},
        )

    def _count(self, kind: str, started: float) -> None:
        self.passed[kind] += 1
        self.pass_seconds += time.monotonic() - started

    # -- messages from other workers -------------------------------------------------------

    def _on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("k")
        if kind == "data":  # in order, so not in a task of its own
            self._pipes.feed(msg["pipe"], msg["d"])
        elif kind == "take":
            self._spawn(self._take(msg))
        elif kind in ("http", "end"):
            self._spawn(self._serve(msg))
        elif kind == "ws":
            self._spawn(self._pipe_there(msg))

    async def _reply(self, msg: dict[str, Any], **body: Any) -> None:
        with contextlib.suppress(Gone):  # it stopped waiting
            await self.link.send(msg["back"], {"re": msg["id"], **body})

    async def _take(self, msg: dict[str, Any]) -> None:
        """Another worker, or ``DispatchAPI``, offers a new call."""
        reason = await self.capacity.reason_full()
        if reason is not None:
            await self._reply(msg, ok=False, full=reason)
            return
        claim = self.link.keys.claim(msg["id"])
        if not await self.link.redis.set(claim, self.id, nx=True, ex=120):
            return  # we were too slow: it was withdrawn
        await self._reply(msg, ok=True)
        if msg.get("k2") != "dial":
            await self._reply(msg, **await self._replay(msg))
        elif self.dial is None:
            await self._reply(msg, error="this worker cannot call out")
        else:
            await self._reply(msg, **await self.dial(msg["number"], msg["metadata"]))

    async def _serve(self, msg: dict[str, Any]) -> None:
        if msg["k"] == "end":
            key = self.aliases.get(msg["call"], msg["call"])
            await self._reply(msg, ok=key in self.mine and await self.end(key))
        else:
            await self._reply(msg, **await self._replay(msg))

    async def _replay(self, msg: dict[str, Any]) -> dict[str, Any]:
        """Run a request that reached another worker on our own routes."""
        assert self._http is not None
        try:
            async with self._http.request(
                msg["method"],
                URL(self._base + msg["path"], encoded=True),
                headers=msg["headers"],
                data=base64.b64decode(msg["body"]) or None,
                allow_redirects=False,
            ) as r:
                return {
                    "status": r.status,
                    "headers": _keep(r.headers),
                    "body": base64.b64encode(await r.read()).decode(),
                }
        except Exception as e:
            path = "/".join(msg["path"].split("?")[0].split("/")[:3])  # no token
            logger.error("dispatch: %s failed here: %s", path, e)
            return {"status": 502, "headers": {}, "body": ""}

    # -- WebSockets ------------------------------------------------------------------------

    async def _pipe_here(self, owner: str, request: web.Request) -> web.StreamResponse:
        """The browser's socket is here, the call is on ``owner``."""
        async with self.link.ask(
            owner,
            {"k": "ws", "path": request.path_qs},
        ) as (pid, replies):
            incoming = self._pipes.add(pid, owner)
            try:
                opened = await asyncio.wait_for(replies.get(), TIMEOUT_S)
                if not opened["ok"]:
                    raise web.HTTPNotFound()
                ws = web.WebSocketResponse(heartbeat=20, max_msg_size=64 << 10)
                await ws.prepare(request)
                self.passed["events"] += 1
                await self._pump(ws, incoming, pid, owner)
                return ws
            finally:
                self._pipes.open.pop(pid, None)

    async def _pipe_there(self, msg: dict[str, Any]) -> None:
        """The call is here, the browser's socket is on another worker."""
        assert self._http is not None
        pid, other = msg["id"], msg["back"]
        incoming = self._pipes.add(pid, other)
        try:
            url = URL(self._base + msg["path"], encoded=True)
            async with self._http.ws_connect(url) as ws:
                await self._reply(msg, ok=True)
                await self._pump(ws, incoming, pid, other)
        except aiohttp.ClientError:
            await self._reply(msg, ok=False)
        finally:
            self._pipes.open.pop(pid, None)

    async def _pump(
        self, ws: Any, incoming: asyncio.Queue[str | None], pid: str, other: str
    ) -> None:
        """Between a socket here and the other worker, until either side closes."""

        async def out() -> None:
            async for m in ws:
                if m.type == aiohttp.WSMsgType.TEXT:
                    await self.link.send(other, {"k": "data", "pipe": pid, "d": m.data})

        async def back() -> None:
            while (data := await incoming.get()) is not None:
                await ws.send_str(data)

        tasks = [asyncio.create_task(out()), asyncio.create_task(back())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            with contextlib.suppress(Exception):
                await self.link.send(other, {"k": "data", "pipe": pid, "d": None})
            with contextlib.suppress(Exception):
                await ws.close()

    # -- numbers ---------------------------------------------------------------------------

    def collect(self) -> Any:
        from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

        yield GaugeMetricFamily(
            "shipvoice_dispatch_up", "1 while the dispatcher's Redis answers", self.up
        )
        yield GaugeMetricFamily(
            "shipvoice_dispatch_workers", "Workers sharing the calls", self.seen
        )
        passed = CounterMetricFamily(
            "shipvoice_dispatch_passed",
            "Requests this worker passed to another",
            labels=["kind"],
        )
        for kind, n in self.passed.items():
            passed.add_metric([kind], n)
        yield passed
        yield CounterMetricFamily(
            "shipvoice_dispatch_pass_seconds",
            "Time those requests took on the other worker, the hop included",
            self.pass_seconds,
        )
        refused = CounterMetricFamily(
            "shipvoice_dispatch_refused",
            "New calls no worker had room for",
            labels=["kind"],
        )
        for kind, n in self.refused.items():
            refused.add_metric([kind], n)
        yield refused


def _keep(headers: Any) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _DROP}


async def _pack(request: web.Request) -> dict[str, Any]:
    return {
        "method": request.method,
        "path": request.path_qs,
        "headers": _keep(request.headers),
        "body": base64.b64encode(await request.read()).decode(),
    }


def _unpack(reply: dict[str, Any]) -> web.Response:
    return web.Response(
        status=reply["status"],
        headers=reply["headers"],
        body=base64.b64decode(reply["body"]),
    )

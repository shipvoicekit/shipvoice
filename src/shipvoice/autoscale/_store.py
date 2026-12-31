"""What the workers share in Redis: who is up, who is booting, recent calls, one lease.

Keys, all under ``shipvoice:autoscale:<fleet>:``:

- ``workers``: hash, worker id -> its last report (JSON), refreshed every beat;
- ``booting``: hash, worker id -> when it was started, until it registers;
- ``arrivals``: sorted set of calls by the time a worker took them;
- ``stop:<id>``: set when the scaler asks that worker to stop;
- ``lease``: which worker runs the scaler, renewed every beat.

Rows of workers that stopped beating, and boots that never registered, are dropped by the
lease holder. Nothing about a call is stored but its job id and the time.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ._fleet import Worker

STALE_S = 10.0  # a worker silent this long is gone
LEASE_S = 5.0

_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('pexpire', KEYS[1], ARGV[2])
end
return redis.call('set', KEYS[1], ARGV[1], 'NX', 'PX', ARGV[2]) and 1 or 0
"""


class Store:
    def __init__(self, url: str, fleet: str, *, client: Any = None) -> None:
        if client is None:
            from redis import asyncio as aioredis

            client = aioredis.from_url(url, decode_responses=True)
        self.r = client
        self.p = f"shipvoice:autoscale:{fleet}:"

    async def close(self) -> None:
        await self.r.aclose()

    # -- reports -------------------------------------------------------------------------

    async def beat(self, w: Worker, now: float | None = None) -> None:
        now = time.time() if now is None else now
        row = {
            "seats": w.seats,
            "active": w.active,
            "draining": w.draining,
            "started_at": w.started_at,
            "idle_since": w.idle_since,
            "beat": now,
        }
        await self.r.hset(self.p + "workers", w.id, json.dumps(row))
        await self.r.hdel(self.p + "booting", w.id)

    async def gone(self, worker_id: str) -> None:
        await self.r.hdel(self.p + "workers", worker_id)
        await self.r.hdel(self.p + "booting", worker_id)
        await self.r.delete(self.p + f"stop:{worker_id}")

    async def booting(self, worker_id: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        await self.r.hset(self.p + "booting", worker_id, json.dumps({"at": now}))

    async def arrived(self, key: str, at: float) -> None:
        await self.r.zadd(self.p + "arrivals", {key: at})

    # -- the scaler's view ---------------------------------------------------------------

    async def fleet(
        self, seats: int, boot_timeout_s: float, now: float | None = None
    ) -> list[Worker]:
        """Every worker up or booting; drops the silent and the boots that timed out."""
        now = time.time() if now is None else now
        out: list[Worker] = []
        for wid, raw in (await self.r.hgetall(self.p + "workers")).items():
            row = json.loads(raw)
            if now - row["beat"] > STALE_S:
                await self.r.hdel(self.p + "workers", wid)
                continue
            out.append(
                Worker(
                    id=wid,
                    seats=int(row["seats"]),
                    active=int(row["active"]),
                    draining=bool(row["draining"]),
                    started_at=float(row["started_at"]),
                    idle_since=row["idle_since"],
                )
            )
        up = {w.id for w in out}
        for wid, raw in (await self.r.hgetall(self.p + "booting")).items():
            at = json.loads(raw)["at"]
            if wid in up:
                continue
            if now - at > boot_timeout_s:
                await self.r.hdel(self.p + "booting", wid)
                continue
            out.append(Worker(id=wid, seats=seats, booting=True, started_at=at))
        return out

    async def arrivals(self, window_s: float, now: float | None = None) -> list[float]:
        now = time.time() if now is None else now
        key = self.p + "arrivals"
        await self.r.zremrangebyscore(key, "-inf", now - 2 * window_s)
        pairs = await self.r.zrangebyscore(key, now - window_s, now, withscores=True)
        return [float(score) for _, score in pairs]

    # -- stop requests and the lease -----------------------------------------------------

    async def ask_stop(self, worker_id: str) -> None:
        await self.r.set(self.p + f"stop:{worker_id}", "1", ex=300)

    async def stop_asked(self, worker_id: str) -> bool:
        return bool(await self.r.exists(self.p + f"stop:{worker_id}"))

    async def lease(self, holder: str, ttl_s: float = LEASE_S) -> bool:
        """Take or renew the scaler lease. True while ``holder`` has it."""
        got = await self.r.eval(_RENEW, 1, self.p + "lease", holder, int(ttl_s * 1000))
        return bool(got)

    async def release(self, holder: str) -> None:
        if await self.r.get(self.p + "lease") == holder:
            await self.r.delete(self.p + "lease")

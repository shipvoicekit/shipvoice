"""Many workers sharing one Redis (SHIPVOICE_DISPATCH_URL) behind a balancer that knows
nothing: three real workers, a real Redis, and every request sent to a random one, the way
Railway does it. The fakes play Cloudflare and Twilio.

Set SHIPVOICE_TEST_REDIS to a server's URL, or have ``redis-server`` installed; without
either these are skipped."""

import asyncio
import collections
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import time

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

pytest.importorskip("redis")

from redis.asyncio import Redis

from shipvoice.anysfu._core.serve import CAPACITY
from shipvoice.anysfu.dispatch import DispatchAPI, DispatchError, _link, _worker
from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import phone as cf_phone
from shipvoice.anysfu.transports.cloudflare.phone import WEBHOOK_PATH
from shipvoice.anysfu.transports.cloudflare.server import _STATE
from shipvoice.autoscale import enable
from tests.anysfu.test_cloudflare_dial import AUTH_TOKEN, CUSTOMER, TOKEN, FakeTwilio
from tests.anysfu.test_cloudflare_dial import make_config as dial_config
from tests.anysfu.test_cloudflare_phone import (
    APP,
    CONFIG,
    CONFIG_OBJ,
    PUBLIC,
    FakeCloudflare,
    headers,
)
from tests.anysfu.test_cloudflare_server import FakeSFU
from tests.anysfu.test_many_boxes import Balancer, Calls, wait_for

NAMES = ("w1", "w2", "w3")


@pytest.fixture(scope="module")
def redis_url():
    if url := os.environ.get("SHIPVOICE_TEST_REDIS"):
        yield url
        return
    if shutil.which("redis-server") is None:
        pytest.skip("set SHIPVOICE_TEST_REDIS, or install redis-server")
    with RedisServer() as server:
        yield server.url


class RedisServer:
    def __init__(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"redis://127.0.0.1:{self.port}"

    def __enter__(self) -> "RedisServer":
        self.start()
        return self

    def start(self) -> None:
        self.proc = subprocess.Popen(
            [
                "redis-server",
                "--port",
                str(self.port),
                "--save",
                "",
                "--bind",
                "127.0.0.1",
            ],
            stdout=subprocess.DEVNULL,
        )
        for _ in range(200):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.02)
        raise AssertionError("redis-server did not start")

    def stop(self) -> None:
        self.proc.kill()
        self.proc.wait()

    def __exit__(self, *_) -> None:
        self.stop()


class RandomBalancer(Balancer):
    """Railway's: any worker, whatever the path, however full it is."""

    async def _pick(self) -> str | None:
        return random.choice(sorted(self.boxes))


class Fleet:
    def __init__(self, url: str, agent: str) -> None:
        self.url, self.agent = url, agent
        self.servers: dict[str, TestServer] = {}
        self.apps: dict[str, web.Application] = {}
        self.calls = Calls()
        self.twilio = FakeTwilio()

    def st(self, name: str):
        return self.apps[name][_STATE]

    def capacity(self, name: str):
        return self.apps[name][CAPACITY]

    def dispatcher(self, name: str):
        return self.st(name).dispatch

    def running(self) -> list[int]:
        return [c[CAPACITY].running for c in self.apps.values()]

    def owner(self, call_id: str) -> str:
        """The worker running a phone call, by its Cloudflare id."""
        (name,) = [n for n in self.apps if call_id in self.st(n).phone.calls]
        return name

    def others(self, name: str) -> list[str]:
        return [n for n in self.apps if n != name]

    async def add(
        self,
        name: str,
        sfu,
        *,
        phone: bool,
        max_calls: int | None = None,
        autoscale: dict | None = None,
    ) -> None:
        """``autoscale``: the arguments of ``enable``, whose seats are then the limit."""
        server = AgentServer()
        if autoscale is not None:
            enable(server, **autoscale)

        @server.rtc_session(agent_name=self.agent)
        async def entrypoint(ctx: JobContext):
            session = AgentSession()  # no STT/LLM/TTS: no API keys
            await session.start(agent=Agent(instructions="test"), room=ctx.room)
            await ctx.connect()
            if phone:
                await ctx.wait_for_participant(
                    kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP
                )
            with self.calls.lock:
                self.calls.ctx[ctx.job.room.name] = (asyncio.get_running_loop(), ctx)

        direct = f"{self.base}/{name}"  # Cloudflare's adapters dial the worker here
        app = cloudflare.create_app(
            server,
            app_id=APP,
            public_url=PUBLIC,
            box_url=direct,
            sfu=sfu,
            phone=CONFIG_OBJ if phone else None,
            dial=dial_config() if phone else None,
            twilio=self.twilio if phone else None,
            playground=False,
            transport="ws",
            dispatch_url=self.url,
        )
        srv = TestServer(app)
        await srv.start_server()
        self.servers[name], self.apps[name] = srv, app
        if autoscale is None:
            self.capacity(name).max_calls = max_calls
            self.capacity(name)._changed()
        self.balancer.boxes[name] = str(srv.make_url("")).rstrip("/")

    async def start(
        self, sfu, *, phone: bool, max_calls: int | None = 10, names: tuple = NAMES
    ) -> None:
        self.balancer = RandomBalancer({"-": ""})
        self.balancer.boxes.clear()
        lb_app = web.Application()
        lb_app.router.add_route("*", "/{tail:.*}", self.balancer.handle)
        lb = TestServer(lb_app)
        await lb.start_server()
        self.base = str(lb.make_url("")).rstrip("/")
        self.lb = TestClient(lb)
        await self.lb.start_server()
        for name in names:
            await self.add(name, sfu, phone=phone, max_calls=max_calls)
        await asyncio.sleep(0.1)  # the new limits are in Redis

    async def crash(self, name: str) -> None:
        """As a killed process looks from outside: silent, its calls still in Redis."""
        d = self.dispatcher(name)
        self.balancer.boxes.pop(name)
        d._beat.cancel()
        d.link._task.cancel()
        await asyncio.sleep(0.05)
        await d.link.redis.aclose()
        d.link.redis = Redis(port=1)  # nothing there: it can clean nothing up

    async def stop(self) -> None:
        for name in self.apps:
            st = self.st(name)
            for _, t in list(st.calls.values()):
                await t.aclose()
            if st.phone is not None:
                for t in list(st.phone.calls.values()):
                    t.sip_ended.set()
                    await t.aclose()
        await wait_for(lambda: not any(self.running()))
        for srv in self.servers.values():
            await srv.close()
        await self.balancer.http.close()
        await self.lb.close()


@pytest.fixture
def quick(monkeypatch):
    """A worker is given up on in two seconds, not in twelve."""
    monkeypatch.setattr(_worker, "BEAT_S", 0.2)
    monkeypatch.setattr(_worker, "ALIVE_S", 1.0)
    monkeypatch.setattr(cf_phone, "LAST_RESORT_S", 0.5)


@pytest.fixture
async def browsers(redis_url, quick):
    sfu = FakeSFU()
    f = Fleet(redis_url, secrets.token_hex(4))
    await f.start(sfu, phone=False)
    yield f
    await f.stop()
    await sfu.http.close()


@pytest.fixture
async def phones(redis_url, quick):
    cf = FakeCloudflare()
    cf._pending = []
    f = Fleet(redis_url, secrets.token_hex(4))
    await f.start(cf, phone=True)
    yield f, cf
    await f.stop()
    await cf.http.close()


# -- browser calls ---------------------------------------------------------------------------


async def browser_call(f: Fleet) -> str | None:
    """What the page does, every request to a random worker. None: refused, full."""
    r = await f.lb.post("/api/call", json={"sessionId": "browser-session"})
    if r.status == 503:
        assert "not taking calls" in (await r.json())["error"]
        return None
    assert r.status == 200, await r.text()
    call_id = (await r.json())["callId"]
    r = await f.lb.post("/api/answer", json={"callId": call_id, "sdp": "v=0"})
    assert r.status == 200, await r.text()
    return call_id


async def test_calls_spread_and_every_request_finds_its_call(browsers):
    f = browsers
    ids = [await browser_call(f) for _ in range(9)]
    await wait_for(lambda: sum(f.running()) == 9)
    assert f.running() == [3, 3, 3]  # least busy first, whoever was asked
    for call_id in ids:
        for _ in range(3):
            r = await f.lb.get(f"/api/stats?callId={call_id}")
            assert r.status == 200
    r = await f.lb.get("/api/stats?callId=nobody")
    assert r.status == 404
    for call_id in ids:
        r = await f.lb.post("/api/hangup", json={"callId": call_id})
        assert r.status == 200
    await wait_for(lambda: not any(f.running()))


async def test_a_burst_fills_every_worker_and_no_more(browsers):
    f = browsers
    ids = await asyncio.gather(*(browser_call(f) for _ in range(36)))
    assert len([i for i in ids if i]) == 30
    await wait_for(lambda: f.running() == [10, 10, 10])


async def test_captions_and_chat_cross_workers(browsers):
    f = browsers
    call_id = await browser_call(f)
    (name,) = [n for n in NAMES if call_id in f.st(n).calls]
    t = f.st(name).calls[call_id][1]
    got: list[str] = []
    t.text.receive_chat = got.append
    for other in f.others(name):
        ws = await f.lb.ws_connect(f"/{other}/api/events?callId={call_id}")
        for i in range(20):
            await ws.send_json({"type": "chat", "text": f"{other} {i}"})
        await wait_for(lambda: len(got) == 20)
        assert got == [f"{other} {i}" for i in range(20)]  # in order
        got.clear()
        await ws.close()
        await wait_for(lambda: not f.dispatcher(name)._pipes.open)
    async with aiohttp.ClientSession() as http:
        with pytest.raises(aiohttp.WSServerHandshakeError) as e:
            await http.ws_connect(f.servers["w1"].make_url("/api/events?callId=nobody"))
    assert e.value.status == 404


async def test_what_the_agent_says_reaches_a_page_on_another_worker(browsers):
    f = browsers
    call_id = await browser_call(f)
    (name,) = [n for n in NAMES if call_id in f.st(n).calls]
    other = f.others(name)[0]
    ws = await f.lb.ws_connect(f"/{other}/api/events?callId={call_id}")
    t = f.st(name).calls[call_id][1]
    await wait_for(lambda: t.text._subscribers)
    for i in range(20):
        t.text.emit({"type": "test", "n": i})
    got: list[int] = []
    while len(got) < 20:  # the page may get the agent's own events in between
        event = json.loads((await ws.receive(timeout=5)).data)
        if event["type"] == "test":
            got.append(event["n"])
    assert got == list(range(20))
    await t.aclose()  # the call ends: so does the page's socket
    while (await ws.receive(timeout=5)).type == aiohttp.WSMsgType.TEXT:
        pass
    assert ws.closed


async def test_a_crash_elsewhere_leaves_a_calls_captions_alone(browsers):
    f = browsers
    call_id = await browser_call(f)
    (name,) = [n for n in NAMES if call_id in f.st(n).calls]
    healthy, dead = f.others(name)
    path = f"api/events?callId={call_id}"
    ws = await f.lb.ws_connect(f"/{healthy}/{path}")
    t = f.st(name).calls[call_id][1]
    await wait_for(lambda: t.text._subscribers)
    gone = f.dispatcher(dead).id
    await f.crash(dead)
    link = f.dispatcher(name).link

    async def cleaned() -> bool:
        return gone not in await link.redis.smembers(link.keys.workers)

    for _ in range(100):
        if await cleaned():
            break
        await asyncio.sleep(0.1)
    assert await cleaned()
    # a page whose own socket was on the crashed worker opens it again, anywhere
    again = await f.lb.ws_connect(f"/{healthy}/{path}")
    await wait_for(lambda: len(t.text._subscribers) == 2)
    t.text.emit({"type": "test", "n": 1})
    for page in (ws, again):
        while json.loads((await page.receive(timeout=5)).data)["type"] != "test":
            pass


async def test_a_stopping_worker_keeps_its_call_and_gets_no_new_one(browsers):
    f = browsers
    call_id = await browser_call(f)
    (name,) = [n for n in NAMES if call_id in f.st(n).calls]
    drained = asyncio.create_task(f.capacity(name).drain())  # a deploy: SIGTERM
    await asyncio.sleep(0.1)
    new = [await browser_call(f) for _ in range(6)]
    assert all(new) and f.capacity(name).running == 1 and not drained.done()
    r = await f.lb.post("/api/hangup", json={"callId": call_id})  # still finds it
    assert r.status == 200
    assert await asyncio.wait_for(drained, 5) is True


async def test_a_worker_that_died_is_skipped_at_once(browsers):
    f = browsers
    await browser_call(f)
    dead = "w3"
    await f.crash(dead)  # Redis still lists it with room
    assert all([await browser_call(f) for _ in range(6)])
    assert f.capacity(dead).running <= 1


async def test_a_slow_worker_never_takes_a_call_that_moved_on(browsers, monkeypatch):
    f = browsers
    monkeypatch.setattr(_link, "TAKE_S", 0.2)
    for name in ("w1", "w2"):
        f.capacity(name).max_calls = 0
        f.capacity(name)._changed()
    d = f.dispatcher("w3")
    take = d._take

    async def slow(msg):
        await asyncio.sleep(0.5)
        await take(msg)

    monkeypatch.setattr(d, "_take", slow)
    await asyncio.sleep(0.05)
    r = await f.lb.post("/w1/api/call", json={"sessionId": "browser-session"})
    assert r.status == 503
    await asyncio.sleep(0.6)
    assert not f.st("w3").calls


async def test_metrics_and_readiness(browsers):
    f = browsers
    for _ in range(6):
        await browser_call(f)
    f.capacity("w1").max_calls = 0
    r = await f.lb.get("/w1/readyz")
    assert r.status == 200  # full, but it still passes calls on
    text = "".join([await (await f.lb.get(f"/{n}/metrics")).text() for n in NAMES])
    assert "shipvoice_dispatch_up 1.0" in text
    assert "shipvoice_dispatch_workers 3.0" in text
    assert "shipvoice_dispatch_passed_total{" in text


# -- phone calls -----------------------------------------------------------------------------


async def deliver(f: Fleet, cf, kind: str, call_id: str, *, to: str = "", **extra):
    """Cloudflare posts one event to the shared address, or with ``to`` to one worker."""
    if kind == "sip.incoming_call":
        cf._pending.append(call_id)
    event = {"id": f"{kind}:{call_id}", "type": kind, "createdAtMs": 0, "appId": APP}
    event.update(sipConfigId=CONFIG, callId=call_id, **extra)
    body = json.dumps(event).encode()
    path = (f"/{to}" if to else "") + WEBHOOK_PATH
    r = await f.lb.post(path, data=body, headers=headers(event["id"], body))
    return r.status


def accepts(cf) -> list[str]:
    return [e[1] for e in cf.log if e[0] == "accept"]


async def test_phone_calls_spread_and_end_events_find_them(phones):
    f, cf = phones
    for i in range(6):
        assert await deliver(f, cf, "sip.incoming_call", f"call-{i}") == 204
        await wait_for(lambda i=i: len(f.calls.ctx) == i + 1)
    assert f.running() == [2, 2, 2]
    owner = f.owner("call-0")
    for name in f.others(owner)[:1]:
        assert await deliver(f, cf, "sip.call_ended", "call-0", to=name) == 204
    # at once: the event itself was passed on (the 3 s status check has not run)
    await wait_for(lambda: f.capacity(owner).running == 1, timeout=1)
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        calls = await api.list_calls()
        assert [c.id for c in calls] == [f"call-{i}" for i in range(1, 6)]
        assert {c.direction for c in calls} == {"in"}


async def test_the_same_call_sent_to_every_worker_is_answered_once(phones):
    f, cf = phones
    got = await asyncio.gather(
        *(deliver(f, cf, "sip.incoming_call", "call-1", to=n) for n in NAMES)
    )
    assert got == [204, 204, 204]
    await wait_for(lambda: sum(f.running()) == 1)
    assert accepts(cf) == ["call-1"] and not cf.rejected
    assert await deliver(f, cf, "sip.incoming_call", "call-1") == 204  # and again
    await asyncio.sleep(0.2)
    assert accepts(cf) == ["call-1"]


async def test_all_full_is_a_busy_line_and_a_clear_no(phones):
    f, cf = phones
    for name in NAMES:
        f.capacity(name).max_calls = 0
        f.capacity(name)._changed()
    await asyncio.sleep(0.05)
    assert await deliver(f, cf, "sip.incoming_call", "call-1") == 503
    await wait_for(lambda: cf.rejected.get("call-1") == 486)
    r = await f.lb.post(f"/sip/dial/{TOKEN}", json={"phone_number": CUSTOMER})
    assert r.status == 503 and "max_calls" in (await r.json())["error"]
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        with pytest.raises(DispatchError, match="every worker is full"):
            await api.dial(CUSTOMER)


async def test_an_unsigned_webhook_goes_nowhere(phones):
    f, _ = phones
    body = json.dumps({"type": "sip.incoming_call", "callId": "x"}).encode()
    r = await f.lb.post(WEBHOOK_PATH, data=body, headers={"Webhook-Id": "x"})
    assert r.status == 401
    r = await f.lb.post("/sip/dial/wrong", json={"phone_number": CUSTOMER})
    assert r.status == 404
    assert not any(f.dispatcher(n).passed for n in NAMES)


async def test_a_crashed_workers_calls_are_ended_by_one_other(phones):
    f, cf = phones
    for i in range(3):
        await deliver(f, cf, "sip.incoming_call", f"call-{i}")
        await wait_for(lambda i=i: len(f.calls.ctx) == i + 1)
    dead = f.owner("call-1")
    await f.crash(dead)
    await wait_for(lambda: ("terminate", "call-1", "agent_error") in cf.log)
    await asyncio.sleep(1.5)
    ended = [e for e in cf.log if e[0] == "terminate"]
    assert ended == [("terminate", "call-1", "agent_error")]  # once, and only its own
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        assert [c.id for c in await api.list_calls()] == ["call-0", "call-2"]


async def test_the_caller_is_hung_up_on_twilio_too(phones):
    """Cloudflare's own hang-up may not reach Twilio, whichever worker ends the call."""
    f, cf = phones
    legs = ["CA" + str(i) * 32 for i in range(2)]
    for i, leg in enumerate(legs):
        out = {"destination": f"15550100009.{leg}"}
        await deliver(f, cf, "sip.incoming_call", f"call-{i}", **out)
        await wait_for(lambda i=i: len(f.calls.ctx) == i + 1)
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        await api.end_call("call-0")
    assert f.twilio.updates == [(legs[0], "", "completed")]
    await f.crash(f.owner("call-1"))
    await wait_for(lambda: (legs[1], "", "completed") in f.twilio.updates)


# -- calling out -----------------------------------------------------------------------------


async def twilio_post(f: Fleet, path: str, form: dict, to: str = ""):
    from shipvoice.anysfu.transports.daily.twilio import twilio_signature

    sig = {"X-Twilio-Signature": twilio_signature(PUBLIC + path, form, AUTH_TOKEN)}
    return await f.lb.post((f"/{to}" if to else "") + path, data=form, headers=sig)


async def answer(f: Fleet, cf, dial_id: str, sid: str, call_id: str) -> str:
    """Cloudflare and Twilio, until the customer picks up. Returns the worker's name."""
    cf._pending.append(call_id)
    out = {"to": "", "destination": f"out-{dial_id}"}
    assert await deliver(f, cf, "sip.incoming_call", call_id, **out) == 204
    q = f"{TOKEN}?dial={dial_id}"
    form = {"CallSid": sid, "CallStatus": "in-progress"}
    r = await twilio_post(f, f"/sip/twiml/{q}&step=bridged", form)
    assert CUSTOMER in await r.text()
    form = {"CallStatus": "in-progress", "CallSid": "CA-c", "ParentCallSid": sid}
    r = await twilio_post(f, f"/sip/status/{q}&leg=customer", form)
    assert r.status == 204
    await wait_for(lambda: any(call_id in f.st(n).phone.calls for n in f.apps))
    return f.owner(call_id)


async def test_dispatch_api_dials_lists_and_ends(phones):
    f, cf = phones
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        for i in range(3):
            cf._pending.append(f"out-{i}")
            call = await api.dial(CUSTOMER, metadata={"name": "John Doe"})
            cf._pending.clear()
            name = await answer(f, cf, call.id, f"CA{i + 1}", f"cf-{i}")
            assert f.dispatcher(name).id == call.worker
            await wait_for(lambda i=i: len(f.calls.ctx) == i + 1)
        assert f.running() == [1, 1, 1]
        ctx = next(iter(f.calls.ctx.values()))[1]
        assert json.loads(ctx.job.metadata) == {
            "phone_number": CUSTOMER,
            "name": "John Doe",
        }
        calls = await api.list_calls()
        assert len(calls) == 3 and {c.direction for c in calls} == {"out"}
        assert await api.end_call(call.id) is True
        await wait_for(lambda: sum(f.running()) == 2)
        assert ("CA3", "", "completed") in f.twilio.updates
        await wait_for(lambda: call.id not in f.dispatcher(name).mine)
        assert await api.end_call(call.id) is False
        with pytest.raises(DispatchError, match="not a \\+<country>"):
            await api.dial("12")


async def test_no_number_or_metadata_stays_in_redis(phones):
    f, cf = phones
    async with DispatchAPI(f.url, agent_name=f.agent) as api:
        cf._pending.append("out")
        await api.dial(CUSTOMER, metadata={"name": "John Doe"})
    redis = Redis.from_url(f.url, decode_responses=True)
    found = ""
    async for key in redis.scan_iter(f"shipvoice:dispatch:{f.agent}:*"):
        kind = await redis.type(key)
        if kind == "string":
            found += key + str(await redis.get(key))
        elif kind == "hash":
            found += key + str(await redis.hgetall(key))
    await redis.aclose()
    assert "calls:" in found and CUSTOMER not in found and "John Doe" not in found


async def test_a_crash_hangs_up_the_customer(phones):
    f, cf = phones
    cf._pending.append("out")
    r = await f.lb.post(f"/sip/dial/{TOKEN}", json={"phone_number": CUSTOMER})
    assert r.status == 200, await r.text()
    cf._pending.clear()
    name = await answer(f, cf, (await r.json())["dial"], "CA1", "cf-1")
    await wait_for(lambda: len(f.calls.ctx) == 1)
    await f.crash(name)
    await wait_for(lambda: ("CA1", "", "completed") in f.twilio.updates)
    assert ("terminate", "cf-1", "agent_error") in cf.log


async def test_without_workers_the_api_says_so(redis_url):
    async with DispatchAPI(redis_url, agent_name="nobody") as api:
        with pytest.raises(DispatchError, match="no worker is running"):
            await api.dial(CUSTOMER)
        assert await api.list_calls() == []


# -- Redis goes away -------------------------------------------------------------------------


async def test_redis_down_live_calls_go_on_and_phones_are_answered(quick):
    if shutil.which("redis-server") is None:
        pytest.skip("needs redis-server")
    cf = FakeCloudflare()
    cf._pending = []
    with RedisServer() as server:
        f = Fleet(server.url, "agent")
        await f.start(cf, phone=True)
        await deliver(f, cf, "sip.incoming_call", "call-1")
        await wait_for(lambda: len(f.calls.ctx) == 1)
        owner = f.owner("call-1")
        server.stop()
        await wait_for(lambda: not any(f.dispatcher(n).up for n in NAMES))
        assert sum(f.running()) == 1
        # a phone call is answered by whichever worker hears of it
        assert await deliver(f, cf, "sip.incoming_call", "call-2") == 204
        await wait_for(lambda: len(f.calls.ctx) == 2)
        # what needs finding later is refused, and says why
        r = await f.lb.post("/api/call", json={"sessionId": "s"})
        assert r.status == 503 and "dispatcher" in (await r.json())["error"]
        r = await f.lb.post(f"/sip/dial/{TOKEN}", json={"phone_number": CUSTOMER})
        assert r.status == 503
        server.start()  # empty, as Railway's Redis would be without a volume
        await wait_for(lambda: all(f.dispatcher(n).up for n in NAMES))
        async with DispatchAPI(f.url, agent_name="agent") as api:
            calls: list = []
            for _ in range(100):
                calls = await api.list_calls()
                if len(calls) == 2:
                    break
                await asyncio.sleep(0.05)
            assert [c.id for c in calls] == ["call-1", "call-2"]
        # nobody was taken for dead, and events find their call again
        assert not [e for e in cf.log if e[0] == "terminate"]
        to = f.others(owner)[0]
        assert await deliver(f, cf, "sip.call_ended", "call-1", to=to) == 204
        await wait_for(lambda: sum(f.running()) == 1)
        await f.stop()
    await cf.http.close()


# -- settings --------------------------------------------------------------------------------


async def test_a_stopping_worker_first_finishes_answering(browsers):
    f = browsers
    held = await f.capacity("w1").reserve()  # a call being set up when SIGTERM comes
    drained = asyncio.create_task(f.capacity("w1").drain())
    await asyncio.sleep(0.3)
    assert not drained.done()
    f.capacity("w1").call_started()
    held.release()
    await asyncio.sleep(0.3)
    assert not drained.done()
    f.capacity("w1").call_ended()
    assert await asyncio.wait_for(drained, 5) is True


def test_the_default_transport_needs_an_address_per_worker():
    with pytest.raises(ValueError, match="CF_TRANSPORT=webrtc"):
        cloudflare.create_app(
            AgentServer(),
            public_url=PUBLIC,
            transport="ws",
            dispatch_url="redis://localhost",
        )


def test_two_agents_on_one_redis_do_not_mix():
    assert _link.Keys("a").inbox("x") != _link.Keys("b").inbox("x")


def test_the_least_busy_worker_with_room_comes_first():
    rows = {
        "a": {"live": 5, "max": 10, "full": None},
        "b": {"live": 6, "max": 20, "full": None},
        "c": {"live": 0, "max": 10, "full": "draining"},
    }
    assert _link.by_room(rows) == ["b", "a"]
    tie = {w: {"live": 1, "max": 10, "full": None} for w in "abc"}
    assert _link.by_room(tie, me="b")[0] == "b"
    firsts = collections.Counter(_link.by_room(tie)[0] for _ in range(300))
    assert set(firsts) == {"a", "b", "c"}

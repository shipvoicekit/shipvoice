"""Many servers behind one address: two real boxes behind a small load balancer, the way the
recipe runs them behind Caddy.

The balancer sends ``/box1/...`` and ``/box2/...`` to that box (each box's ``BOX_URL``), and
anything else to the next box whose ``/readyz`` answers 200, the way Caddy's active health
check does. WebSockets pass through it, so the fake SFU dials each call's adapters through
the balancer to the box that owns the call."""

import asyncio
import itertools
import json
import threading

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

from shipvoice.anysfu._core.capacity import Capacity
from shipvoice.anysfu._core.runner import CallRunner
from shipvoice.anysfu._core.serve import CAPACITY
from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import phone as cf_phone
from shipvoice.anysfu.transports.cloudflare.phone import WEBHOOK_PATH
from shipvoice.anysfu.transports.cloudflare.server import _STATE
from tests.anysfu.test_cloudflare_phone import (
    APP,
    CONFIG,
    CONFIG_OBJ,
    PUBLIC,
    FakeCloudflare,
    headers,
)
from tests.anysfu.test_cloudflare_server import FakeSFU

_HOP = {
    "connection",
    "keep-alive",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


class Balancer:
    """Path prefix to one box, round robin over ready boxes for the rest; WebSockets too."""

    def __init__(self, boxes: dict[str, str]) -> None:
        self.boxes = boxes  # name -> http://host:port
        self.turn = itertools.cycle(sorted(boxes))
        self.http = aiohttp.ClientSession()
        self.sent: list[tuple[str, str]] = []  # (box, path) of each request it routed

    async def _pick(self) -> str | None:
        names = sorted(self.boxes)
        start = names.index(next(self.turn))
        for name in names[start:] + names[:start]:  # each request tries every box once
            async with self.http.get(self.boxes[name] + "/readyz") as r:
                if r.status == 200:
                    return name
        return None

    async def handle(self, request: web.Request) -> web.StreamResponse:
        first, _, rest = request.path_qs.lstrip("/").partition("/")
        if first in self.boxes:
            name, path = first, "/" + rest
        else:
            name, path = await self._pick(), request.path_qs
            if name is None:
                return web.Response(status=503, text="no box is ready")
        self.sent.append((name, path.split("?")[0]))
        url = self.boxes[name] + path
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._websocket(request, url)
        hdrs = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
        async with self.http.request(
            request.method, url, headers=hdrs, data=await request.read()
        ) as r:
            body = await r.read()
            out = {k: v for k, v in r.headers.items() if k.lower() not in _HOP}
            return web.Response(status=r.status, body=body, headers=out)

    async def _websocket(self, request: web.Request, url: str) -> web.WebSocketResponse:
        down = web.WebSocketResponse()
        await down.prepare(request)
        async with self.http.ws_connect(url) as up:

            async def pipe(a, b) -> None:
                async for msg in a:
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        await b.send_bytes(msg.data)
                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        await b.send_str(msg.data)
                await b.close()

            await asyncio.gather(pipe(down, up), pipe(up, down), return_exceptions=True)
        return down


class Calls:
    """Which box ran each job, filled in from LiveKit's job threads."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ctx: dict[str, tuple[asyncio.AbstractEventLoop, JobContext]] = {}


def agent_server(calls: Calls, sip: bool) -> AgentServer:
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        session = AgentSession()  # no STT/LLM/TTS: no API keys
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        if sip:
            await ctx.wait_for_participant(
                kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP
            )
        with calls.lock:
            calls.ctx[ctx.job.room.name] = (asyncio.get_running_loop(), ctx)

    return server


async def wait_for(cond, timeout=10.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


class Fleet:
    def __init__(self) -> None:
        self.servers: dict[str, TestServer] = {}
        self.apps: dict[str, web.Application] = {}
        self.lb: TestClient | None = None
        self.balancer: Balancer | None = None
        self.calls = Calls()

    def capacity(self, name: str) -> Capacity:
        return self.apps[name][CAPACITY]

    def runner(self, name: str) -> CallRunner:
        return self.apps[name][_STATE].runner  # type: ignore[attr-defined]

    def line(self, name: str):
        return self.apps[name][_STATE].phone  # type: ignore[attr-defined]

    @property
    def base(self) -> str:
        return str(self.lb.make_url("")).rstrip("/")


async def start_fleet(sfu, *, phone: bool) -> Fleet:
    f = Fleet()
    # the balancer's address comes first: every box's BOX_URL is under it
    lb_app = web.Application()

    async def route(request: web.Request) -> web.StreamResponse:
        return await f.balancer.handle(request)

    lb_app.router.add_route("*", "/{tail:.*}", route)
    lb_server = TestServer(lb_app)
    await lb_server.start_server()
    lb_base = str(lb_server.make_url("")).rstrip("/")
    for name in ("box1", "box2"):
        app = cloudflare.create_app(
            agent_server(f.calls, sip=phone),
            app_id=APP,
            public_url=PUBLIC,
            box_url=f"{lb_base}/{name}",
            sfu=sfu,
            phone=CONFIG_OBJ if phone else None,
            playground=False,
        )
        srv = TestServer(app)
        await srv.start_server()
        f.servers[name], f.apps[name] = srv, app
    f.balancer = Balancer(
        {n: str(s.make_url("")).rstrip("/") for n, s in f.servers.items()}
    )
    f.lb = TestClient(lb_server)
    await f.lb.start_server()
    return f


async def stop_fleet(f: Fleet) -> None:
    for name in f.apps:  # end live phone calls the way a caller hanging up does
        line = f.line(name)
        for t in list(line.calls.values()) if line is not None else []:
            t.sip_ended.set()
            await t.aclose()
    await wait_for(lambda: all(f.capacity(n).running == 0 for n in f.apps))
    for (
        srv
    ) in f.servers.values():  # boxes first: their adapters close, so the balancer's
        await srv.close()  # WebSocket pipes end and it can stop at once
    await f.balancer.http.close()
    await f.lb.close()


# -- browser calls ---------------------------------------------------------------------------


@pytest.fixture
async def browser():
    sfu = FakeSFU()
    f = await start_fleet(sfu, phone=False)
    yield f, sfu
    await stop_fleet(f)
    await sfu.http.close()


async def browser_call(f: Fleet) -> tuple[str, str]:
    """A browser call through the balancer; returns (call id, the box URL it was told)."""
    r = await f.lb.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    session = (await r.json())["sessionId"]
    r = await f.lb.post("/api/call", json={"sessionId": session})
    assert r.status == 200, await r.text()
    body = await r.json()
    box = body["box"]
    async with aiohttp.ClientSession() as http:  # the page sends the rest to its box
        r = await http.post(
            f"{box}/api/answer", json={"callId": body["callId"], "sdp": "v=0"}
        )
        assert r.status == 200
    return body["callId"], box


async def test_browser_calls_spread_and_hang_up_on_their_own_box(browser):
    f, sfu = browser
    (a, box_a), (b, box_b) = await asyncio.gather(browser_call(f), browser_call(f))
    assert {box_a, box_b} == {f"{f.base}/box1", f"{f.base}/box2"}
    await wait_for(
        lambda: f.capacity("box1").running == 1 and f.capacity("box2").running == 1
    )
    # Cloudflare dialed each call's adapters through the balancer to the box that owns it
    owner = {a: box_a.rsplit("/", 1)[1], b: box_b.rsplit("/", 1)[1]}
    for call_id, name in owner.items():
        assert (name, f"/cf-adapter/{call_id}/out") in f.balancer.sent
        assert (name, f"/cf-adapter/{call_id}/in") in f.balancer.sent
    async with aiohttp.ClientSession() as http:
        r = await http.get(f"{box_a}/api/stats?callId={a}")
        assert r.status == 200
        r = await http.post(f"{box_a}/api/hangup", json={"callId": a})
        assert r.status == 200
    name_a, name_b = owner[a], owner[b]
    await wait_for(lambda: f.capacity(name_a).running == 0)
    assert f.capacity(name_b).running == 1  # the other call is untouched
    async with aiohttp.ClientSession() as http:
        await http.post(f"{box_b}/api/hangup", json={"callId": b})
    await wait_for(lambda: f.capacity(name_b).running == 0)


async def test_a_full_box_gets_no_new_calls(browser):
    f, _ = browser
    f.capacity("box1").max_calls = 0
    boxes = [
        box for _, box in await asyncio.gather(*(browser_call(f) for _ in range(3)))
    ]
    assert boxes == [f"{f.base}/box2"] * 3
    await wait_for(lambda: f.capacity("box2").running == 3)
    assert f.capacity("box1").started == 0
    for call in list(f.apps["box2"][_STATE].calls):  # type: ignore[attr-defined]
        await f.lb.post("/box2/api/hangup", json={"callId": call})
    await wait_for(lambda: f.capacity("box2").running == 0)


async def test_a_draining_box_keeps_its_call_and_new_calls_go_elsewhere(browser):
    f, _ = browser
    f.capacity("box2").max_calls = 0
    call, box = await browser_call(f)
    assert box.endswith("/box1")
    f.capacity("box2").max_calls = None
    drained = asyncio.create_task(
        f.capacity("box1").drain()
    )  # a rolling restart: SIGTERM
    await asyncio.sleep(0.1)
    assert not drained.done() and f.capacity("box1").running == 1  # the call is not cut
    call2, box = await browser_call(f)
    assert box.endswith("/box2")
    async with aiohttp.ClientSession() as http:
        await http.post(f"{f.base}/box1/api/hangup", json={"callId": call})
        assert await asyncio.wait_for(drained, 5) is True
        await http.post(f"{box}/api/hangup", json={"callId": call2})
    await wait_for(lambda: f.capacity("box2").running == 0)


async def test_one_box_tells_the_browser_no_box_url():
    sfu = FakeSFU()
    client = TestClient(
        TestServer(
            cloudflare.create_app(
                agent_server(Calls(), sip=False), public_url=PUBLIC, sfu=sfu
            )
        )
    )
    await client.start_server()
    sfu.base = str(client.make_url("")).rstrip("/").replace("http://", "ws://")
    try:
        r = await client.post("/api/call", json={"sessionId": "browser-session"})
        body = await r.json()
        assert body["box"] == ""  # the page keeps using relative paths
        await client.post("/api/hangup", json={"callId": body["callId"]})
    finally:
        await client.close()
        await sfu.http.close()


# -- phone calls -----------------------------------------------------------------------------


@pytest.fixture
async def phones(monkeypatch):
    monkeypatch.setattr(cf_phone, "LAST_RESORT_S", 0.5)
    monkeypatch.setattr(cf_phone, "WATCH_S", 0.1)
    cf = FakeCloudflare()
    cf._pending = []
    f = await start_fleet(cf, phone=True)
    yield f, cf
    await stop_fleet(f)
    await cf.http.close()


async def deliver(
    f: Fleet, cf, kind: str, call_id: str, *, to: str = "", **extra
) -> int:
    """Cloudflare posts one event to the shared address (or, with ``to``, straight to a box,
    as the balancer might in a race), retrying a 5xx the way Cloudflare does."""
    if kind == "sip.incoming_call" and call_id not in cf._pending:
        cf._pending.append(call_id)
    event = {"id": f"{kind}:{call_id}", "type": kind, "createdAtMs": 0, "appId": APP}
    event.update(sipConfigId=CONFIG, callId=call_id, **extra)
    body = json.dumps(event).encode()
    path = (f"/{to}" if to else "") + WEBHOOK_PATH
    status = 0
    for _ in range(3):  # up to three attempts
        r = await f.lb.post(path, data=body, headers=headers(event["id"], body))
        status = r.status
        if status < 500:
            break
        path = WEBHOOK_PATH  # a retry goes through the balancer
    return status


async def test_phone_calls_spread_and_end_on_their_own_box(phones):
    f, cf = phones
    assert await deliver(f, cf, "sip.incoming_call", "call-1") == 204
    await wait_for(lambda: len(f.calls.ctx) == 1)
    assert await deliver(f, cf, "sip.incoming_call", "call-2") == 204
    await wait_for(lambda: len(f.calls.ctx) == 2)
    owners = {c: n for n in ("box1", "box2") for c in f.line(n).calls}
    assert sorted(owners) == ["call-1", "call-2"] and sorted(owners.values()) == [
        "box1",
        "box2",
    ]
    # the webhook stays on the shared address; adapters dial the owner's own address
    assert ("update_webhook", CONFIG, PUBLIC + WEBHOOK_PATH) in cf.log
    for call, name in owners.items():
        assert (
            name,
            f"/cf-adapter/{f.line(name).calls[call].id}/out",
        ) in f.balancer.sent
    # call-1 ends; its webhook reaches the box that does not own it
    owner = owners["call-1"]
    other = "box2" if owner == "box1" else "box1"
    cf.status["call-1"] = "SIP_CALL_STATUS_TERMINATED"
    assert (
        await deliver(f, cf, "sip.call_ended", "call-1", to=other, reason="caller_bye")
        == 204
    )
    await wait_for(lambda: "call-1" not in f.line(owner).calls)  # the owner noticed
    assert f.capacity(owner).running == 0
    assert "call-2" in f.line(other).calls
    assert not cf.rejected


async def test_a_full_box_leaves_the_call_for_another(phones):
    f, cf = phones
    f.capacity("box1").max_calls = 0
    # the balancer raced and handed the webhook to the full box: it answers 503, Cloudflare
    # retries, and the retry reaches the box with room
    assert await deliver(f, cf, "sip.incoming_call", "call-1", to="box1") == 204
    await wait_for(lambda: "call-1" in f.line("box2").calls and len(f.calls.ctx) == 1)
    assert f.capacity("box1").refused["max_calls"] == 1
    await asyncio.sleep(
        0.8
    )  # past box1's last-resort check: the call was taken, no reject
    assert not cf.rejected


async def test_when_every_box_is_full_the_caller_hears_busy(phones):
    f, cf = phones
    for name in ("box1", "box2"):
        f.capacity(name).max_calls = 0
    status = await deliver(f, cf, "sip.incoming_call", "call-1", to="box1")
    assert status == 503  # no box took it
    await wait_for(lambda: cf.rejected.get("call-1") == 486)
    assert not any(e[0] == "accept" for e in cf.log)


async def test_a_retry_after_another_box_answered_is_left_alone(phones):
    f, cf = phones
    assert await deliver(f, cf, "sip.incoming_call", "call-1", to="box1") == 204
    await wait_for(lambda: len(f.calls.ctx) == 1)
    accepts = [e for e in cf.log if e[0] == "accept"]
    # the same event again (its first delivery timed out at Cloudflare), now on box2
    cf._pending.append("call-1")
    assert await deliver(f, cf, "sip.incoming_call", "call-1", to="box2") == 204
    await asyncio.sleep(0.3)
    assert [e for e in cf.log if e[0] == "accept"] == accepts  # no second answer
    assert not cf.rejected and "call-1" not in f.line("box2").calls
    assert f.capacity("box2").active == 0


async def test_a_full_box_still_hands_twilio_the_sip_address(phones):
    # Twilio's voice URL reaches whichever box the balancer picks; the SIP webhook that
    # follows chooses the box with room, so a full box must not answer this one with 503
    f, _ = phones
    f.capacity("box1").max_calls = 0
    r = await f.lb.post(
        "/box1/sip/twiml/tok-123", data={"To": "+15550001111", "CallSid": "CA1"}
    )
    assert r.status == 200 and "<Dial" in await r.text()

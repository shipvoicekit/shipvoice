"""Serve a LiveKit ``AgentServer`` on Cloudflare Realtime SFU.

```python
from livekit.agents import AgentServer, JobContext, ...
from shipvoice.anysfu.transports import cloudflare

server = AgentServer()

@server.rtc_session()
async def my_agent(ctx: JobContext):
    ...
    await session.start(agent=Assistant(), room=ctx.room)

if __name__ == "__main__":
    cloudflare.run_app(server)  # in place of cli.run_app(server)
```

Each browser call runs the entrypoint once (see ``shipvoice.anysfu._core.runner``). The app here
serves a test page at ``/``, the HTTP API a browser uses to publish its mic and hear the
agent, and the WebSocket endpoints Cloudflare's adapters dial.

Phone calls: ``python agent.py phone-setup`` creates a Cloudflare SIP dial-in address and
saves it to .env. From then on the same server answers calls to it too, each running the
entrypoint once, with the caller as a SIP participant (see ``phone``).

HTTP API (JSON):

- ``POST /api/publish {sdp, mid}`` -> ``{sessionId, answer}``: publish the browser's mic
  (one sendonly audio transceiver) as track ``mic``.
- ``POST /api/call {sessionId}`` -> ``{callId, offer}``: create the agent's track; answer it.
- ``POST /api/answer {callId, sdp}``: send that answer; the entrypoint runs now.
- ``POST /api/video {callId, sdp, mid}`` -> ``{answer}``: publish the browser's camera or
  screen (one sendonly video transceiver, added mid-call) as track ``video``; the agent
  gets it as JPEG frames (``session.input.video``, ``latest_frame``). Swap camera and
  screen with ``replaceTrack`` on the same sender: no second call needed.
- ``GET /api/events?callId=`` (WebSocket) -> captions and agent state as JSON, and chat
  in: send ``{"type": "chat", "text": ...}`` (see ``shipvoice.anysfu._core.text``).
- ``GET /api/stats?callId=`` -> live call stats.
- ``POST /api/hangup {callId}``: end the call.

With phone calls on: ``POST /sip/webhook`` (Cloudflare's signed SIP events),
``/sip/twiml/<token>`` (optional Twilio voice URL) and ``GET /api/phone`` (live call stats).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
from livekit.agents import AgentServer

from shipvoice.anysfu._core.capacity import RESERVE_TTL_S, Full, Reservation
from shipvoice.anysfu._core.runner import CallRunner
from shipvoice.anysfu._core.serve import CAPACITY, serve

from . import phone as _phone
from .api import CloudflareError, RealtimeSFU
from .fleet import make_dispatcher
from .mode import check_options, hint, pick_mode
from .phone import DialConfig, PhoneConfig, PhoneLine
from .transport import CloudflareAdapters, CloudflareTransport

logger = logging.getLogger("shipvoice.anysfu.cloudflare")

MIC_TRACK = "mic"
VIDEO_TRACK = "video"


def run_app(
    server: AgentServer,
    *,
    app_id: str | None = None,
    app_secret: str | None = None,
    public_url: str | None = None,
    box_url: str | None = None,
    host: str | None = None,
    port: int | None = None,
    tunnel: bool | None = None,
    playground: bool | None = None,
    mode: str | None = None,
    engine: str | None = None,
    rtk_app_id: str | None = None,
    meeting_id: str | None = None,
    agent_name: str | None = None,
) -> None:
    """Serve ``server``'s entrypoint on Cloudflare (blocking).

    ``mode="call"``, the default, answers browser and phone calls on Realtime SFU.
    ``mode="meeting"`` (experimental) joins one RealtimeKit meeting instead: see
    ``realtimekit``. ``mode`` falls back to CF_MODE. ``engine``, ``rtk_app_id``,
    ``meeting_id`` and ``agent_name`` (the name people see) belong to meetings, everything
    else here to calls, and neither mode takes the other's options.

    Arguments fall back to the environment: ``app_id`` CF_APP_ID, ``app_secret``
    CF_APP_SECRET, ``public_url`` PUBLIC_URL, ``box_url`` BOX_URL, ``port`` PORT (8080).
    Cloudflare dials this server, so it needs a public https URL; without one, a cloudflared
    quick tunnel is used if cloudflared is installed.

    With many servers behind one address, ``public_url`` is that shared address (the phone
    webhook and the Twilio voice URL point at it) and ``box_url`` is this server's own: the
    adapters dial it, and the browser sends the rest of its call there.

    Commands: ``start`` or ``dev`` (or none) serve; ``phone-setup`` creates the SIP dial-in
    address for phone calls and saves it to .env. With ``CF_SIP_CONFIG_ID`` and
    ``CF_SIP_SIGNING_SECRET`` set, the server answers phone calls as well as browser calls.

    With ``SHIPVOICE_DISPATCH_URL`` (a Redis) on every server, they share their calls between
    them and any load balancer will do: see ``shipvoice.anysfu.dispatch``.
    """
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    mode = pick_mode(mode, os.environ)
    check_options(
        mode,
        {
            "app_id": app_id,
            "app_secret": app_secret,
            "public_url": public_url,
            "box_url": box_url,
            "host": host,
            "port": port,
            "tunnel": tunnel,
            "playground": playground,
            "engine": engine,
            "rtk_app_id": rtk_app_id,
            "meeting_id": meeting_id,
            "agent_name": agent_name,
        },
        command,
    )
    if mode == "meeting":
        from . import realtimekit  # only here: calls never load it

        realtimekit.run_app(
            server,
            engine=engine,
            rtk_app_id=rtk_app_id,
            meeting_id=meeting_id,
            agent_name=agent_name,
        )
        return
    host = "0.0.0.0" if host is None else host
    tunnel = True if tunnel is None else tunnel
    playground = True if playground is None else playground
    app_id = app_id or os.environ.get("CF_APP_ID", "")
    app_secret = app_secret or os.environ.get("CF_APP_SECRET", "")
    port = port or int(os.environ.get("PORT", "8080"))
    public_url = public_url or os.environ.get("PUBLIC_URL", "")
    box_url = (box_url or os.environ.get("BOX_URL", "")).rstrip("/")
    if command not in ("-h", "--help", "help"):
        missing = [
            n
            for n, v in (("CF_APP_ID", app_id), ("CF_APP_SECRET", app_secret))
            if not v
        ]
        if missing:
            raise SystemExit(
                f"missing {', '.join(missing)} (Cloudflare Realtime SFU app)"
                + hint(
                    "call",
                    {
                        **os.environ,
                        "CF_APP_ID": app_id,
                        "CF_APP_SECRET": app_secret,
                    },
                )
            )
    if command == "phone-setup":
        if not logging.getLogger().handlers:
            logging.basicConfig(level=logging.WARNING)
        asyncio.run(
            _phone_setup(
                app_id, app_secret, public_url, rotate="--rotate" in sys.argv[2:]
            )
        )
        return
    if command == "dial":
        raise SystemExit(_dial(sys.argv[2:], port))
    phone = PhoneConfig.from_env()
    dial = DialConfig.from_env() if phone is not None else None
    if os.environ.get("CF_TRANSPORT") == "webrtc":
        # the agent dials Cloudflare itself, so browser calls need no public URL; phone calls
        # still do, for the webhook that announces each call
        if phone is None:
            tunnel, public_url = False, public_url or f"http://localhost:{port}"
    if box_url and not public_url:
        raise SystemExit(
            "BOX_URL is set but PUBLIC_URL is not: set PUBLIC_URL to the address in front of "
            "all the servers (the load balancer), and BOX_URL to this one's own."
        )

    try:
        _check_dispatch(
            os.environ.get("SHIPVOICE_DISPATCH_URL", ""),
            os.environ.get("CF_TRANSPORT", "ws"),
            box_url,
        )
    except ValueError as e:
        raise SystemExit(str(e)) from None

    async def make_app(url: str) -> web.Application:
        return create_app(
            server,
            app_id=app_id,
            app_secret=app_secret,
            public_url=url,
            box_url=box_url or None,
            playground=playground,
            phone=phone,
            dial=dial,
        )

    serve(
        make_app,
        public_url=public_url,
        host=host,
        port=port,
        tunnel=tunnel,
        help_text=_HELP,
    )


def _check_dispatch(url: str, transport: str, box_url: str) -> None:
    if url and transport != "webrtc" and not box_url:
        raise ValueError(
            "SHIPVOICE_DISPATCH_URL needs CF_TRANSPORT=webrtc: in the default ws mode "
            "Cloudflare dials the one server that has the call, and cannot tell it from "
            "the others. (Or give every server an address of its own in BOX_URL.)"
        )


def _dial(args: list[str], port: int) -> int:
    """``dial +1... [--metadata JSON]``: ask the running server (``start`` or ``dev``) to
    place a call, as on Daily. Returns the exit code."""
    import urllib.error
    import urllib.request

    token = os.environ.get("CF_SIP_TWIML_TOKEN", "")
    meta_raw = None
    if "--metadata" in args:
        i = args.index("--metadata")
        meta_raw = args[i + 1] if i + 1 < len(args) else ""
        args = args[:i] + args[i + 2 :]
    numbers = [a for a in args if not a.startswith("--")]
    if not token or not numbers:
        print(
            "usage: dial +15551234567 [--metadata '{...}'] (needs CF_SIP_TWIML_TOKEN)"
        )
        return 2
    body: dict = {"phone_number": numbers[0]}
    if meta_raw:
        try:
            body["metadata"] = json.loads(meta_raw)
        except ValueError:
            body["metadata"] = meta_raw
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{_phone.DIAL_PATH}/{token}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            out = json.load(resp)
    except urllib.error.HTTPError as e:
        print(f"not placed: {json.loads(e.read() or b'{}').get('error', e.reason)}")
        return 1
    except OSError as e:
        print(f"no agent server on port {port} (run start or dev first): {e}")
        return 1
    print(f"ringing {out['to']}: call {out['call_sid']}")
    return 0


async def _phone_setup(
    app_id: str, app_secret: str, public_url: str, *, rotate: bool
) -> None:
    async with aiohttp.ClientSession() as http:
        await _phone.phone_setup(
            RealtimeSFU(app_id, app_secret, http),
            env_path=Path.cwd() / ".env",
            public_url=public_url,
            rotate=rotate,
            settle_s=_phone.NEW_ADDRESS_WAIT_S,
        )


_STATE = web.AppKey("cloudflare_state", object)


class _State:
    def __init__(
        self,
        server: AgentServer,
        sfu: RealtimeSFU | None,
        public_url: str,
        box_url: str,
        dispatching: bool,
    ) -> None:
        self.runner = CallRunner(server)
        self.sfu = sfu
        self.public_url = public_url
        self.box_url = box_url
        self.own_url = box_url != public_url  # this server has an address of its own
        self.shared = self.own_url or dispatching  # many servers behind public_url
        self.dispatch: Any = (
            None  # shipvoice.anysfu.dispatch, with SHIPVOICE_DISPATCH_URL
        )
        self.adapters: CloudflareAdapters | None = None
        self.http: aiohttp.ClientSession | None = None
        self.calls: dict[
            str, tuple[str, CloudflareTransport]
        ] = {}  # id -> (browser, t)
        self.started: set[str] = set()
        self.held: dict[str, Reservation] = {}  # call id -> its place, until it starts
        self.phone: PhoneLine | None = None


def create_app(
    server: AgentServer,
    *,
    app_id: str = "",
    app_secret: str = "",
    public_url: str,
    box_url: str | None = None,
    playground: bool = True,
    sfu: RealtimeSFU | None = None,
    phone: PhoneConfig | None = None,
    sync_webhook: bool = True,
    transport: str | None = None,
    dial: DialConfig | None = None,
    twilio: Any = None,
    dispatch_url: str | None = None,
) -> web.Application:
    """The aiohttp app ``run_app`` serves. Use it to mount the agent in your own app, or to
    test with a stand-in ``sfu``. With ``phone``, it also answers that SIP address's calls
    and, if ``sync_webhook``, points the address's webhook at ``public_url`` on startup.
    ``box_url`` (default ``public_url``) is this server's own address when many servers sit
    behind ``public_url``: the adapters dial it and ``/api/call`` hands it to the browser.
    ``dispatch_url`` (default ``SHIPVOICE_DISPATCH_URL``) is the Redis through which many
    servers share their calls."""
    transport = transport or os.environ.get("CF_TRANSPORT", "ws")
    if transport not in ("ws", "webrtc"):
        raise ValueError(f"CF_TRANSPORT must be ws or webrtc, not {transport!r}")
    if dispatch_url is None:
        dispatch_url = os.environ.get("SHIPVOICE_DISPATCH_URL", "")
    _check_dispatch(dispatch_url, transport, box_url or "")
    st = _State(
        server,
        sfu,
        public_url.rstrip("/"),
        (box_url or public_url).rstrip("/"),
        bool(dispatch_url),
    )
    middlewares: list[Any] = [_errors]
    if dispatch_url:
        st.dispatch = make_dispatcher(dispatch_url, st, phone, dial)
        middlewares.append(st.dispatch.middleware)
    app = web.Application(middlewares=middlewares)
    app[_STATE] = st
    app[CAPACITY] = st.runner.capacity

    async def startup(_: web.Application) -> None:
        if st.sfu is None:
            st.http = aiohttp.ClientSession()
            st.sfu = RealtimeSFU(app_id, app_secret, st.http)
        if transport == "webrtc":
            from .webrtc import CloudflareWebRTC

            st.adapters = CloudflareWebRTC(st.sfu)  # type: ignore[assignment]
            logger.info(
                "transport: the agent is a WebRTC peer of the SFU (experimental)"
            )
        else:
            st.adapters = CloudflareAdapters(st.sfu, st.box_url)
        await st.runner.start()
        if st.own_url:
            logger.info(
                "one of many servers: this one is %s, all are at %s",
                st.box_url,
                st.public_url,
            )
        if phone is not None:
            st.phone = PhoneLine(
                runner=st.runner,
                sfu=st.sfu,
                adapters=st.adapters,
                app_id=app_id,
                config=phone,
                shared=st.shared,
                dial_config=dial,
                twilio=twilio,
                public_url=st.public_url,
            )
            if twilio is None:
                st.phone.twilio = (
                    dial.twilio_rest() if dial is not None else _phone.twilio_from_env()
                )
            if dial is not None:
                logger.info(
                    "phone: calling out from %s (python %s dial +1...)",
                    dial.from_number,
                    os.path.basename(sys.argv[0]),
                )
            if sync_webhook:
                await _phone.sync_webhook(st.sfu, phone, st.public_url)
            logger.info(
                "phone: answering calls to %s", phone.sip_uri or phone.config_id
            )
            if phone.twiml_token and phone.password:
                logger.info(
                    "phone: Twilio voice URL is %s%s/<CF_SIP_TWIML_TOKEN>",
                    st.public_url,
                    _phone.TWIML_PATH,
                )
        if st.dispatch is not None:
            # the same routes again, where what other workers pass on is run
            private = web.Application(middlewares=[_errors])
            private[_STATE] = st
            add_routes(private)
            await st.dispatch.start(private)
            if st.phone is not None:
                st.phone.dispatch = st.dispatch

    async def shutdown(_: web.Application) -> None:
        if st.phone is not None:
            await st.phone.aclose()
            if st.phone.twilio is not None and twilio is None:
                await st.phone.twilio.aclose()
        await st.runner.aclose()
        if st.dispatch is not None:
            await st.dispatch.aclose()
        if st.adapters is not None:
            await st.adapters.close_all()
        if st.http is not None:
            await st.http.close()

    async def stopping(_: web.Application) -> None:
        if st.phone is not None:
            await st.phone.drop_dials()

    app.on_startup.append(startup)
    app.on_shutdown.append(stopping)  # before aiohttp waits for open sockets
    app.on_cleanup.append(shutdown)

    def add_routes(app: web.Application) -> None:
        if playground:
            app.router.add_get("/", _index)
        app.router.add_post("/api/publish", _publish)
        app.router.add_post("/api/call", _call)
        app.router.add_post("/api/answer", _answer)
        app.router.add_post("/api/hangup", _hangup)
        app.router.add_post("/api/video", _video)
        app.router.add_get("/api/events", _events)
        app.router.add_get("/api/stats", _stats)
        app.router.add_get("/cf-adapter/{call_id}/{direction}", _adapter_ws)
        app.add_routes(st.runner.capacity.routes())
        if phone is not None:
            app.router.add_post(_phone.WEBHOOK_PATH, _sip_webhook)
            app.router.add_get("/api/phone", _phone_stats)

            async def twiml(request: web.Request) -> web.Response:
                # With one server, a full one says so here: Twilio then tries the number's
                # fallback URL. With many, this answer does not pick the server (the SIP webhook
                # that follows does), so any server answers it, full or not.
                # An outbound call (?dial=) took its place before ringing.
                if not request.query.get("dial"):
                    reason = (
                        None if st.shared else await st.runner.capacity.reason_full()
                    )
                    if reason is not None:
                        st.runner.capacity.refused[reason] += 1
                        return st.runner.capacity.full_response(reason)
                return await _phone.twiml(request, phone, st.phone)

            async def status(request: web.Request) -> web.Response:
                return await _phone.twilio_status(request, phone, st.phone)

            async def dial_call(request: web.Request) -> web.Response:
                if st.phone is None:
                    raise web.HTTPServiceUnavailable()
                return await st.phone.dial_request(request)

            app.router.add_route("*", _phone.TWIML_PATH + "/{token}", twiml)
            app.router.add_post(_phone.STATUS_PATH + "/{token}", status)
            app.router.add_post(_phone.DIAL_PATH + "/{token}", dial_call)

    add_routes(app)
    return app


async def _sip_webhook(request: web.Request) -> web.Response:
    line = _state(request).phone
    if line is None:
        raise web.HTTPServiceUnavailable()
    return await line.webhook(request)


async def _phone_stats(request: web.Request) -> web.Response:
    line = _state(request).phone
    return web.json_response(line.stats() if line is not None else {})


def _state(request: web.Request) -> _State:
    return request.app[_STATE]  # type: ignore[return-value]


async def _index(_: web.Request) -> web.Response:
    page = resources.files(__package__).joinpath("static/index.html").read_text()
    return web.Response(text=page, content_type="text/html")


async def _publish(request: web.Request) -> web.Response:
    st = _state(request)
    full = await st.runner.capacity.reason_full()
    if full is not None:
        return st.runner.capacity.full_response(full)
    body = await request.json()
    session_id = await st.sfu.new_session()
    answer = await st.sfu.publish_tracks(
        session_id,
        body["sdp"],
        [{"location": "local", "mid": body["mid"], "trackName": MIC_TRACK}],
    )
    return web.json_response({"sessionId": session_id, "answer": answer})


async def _call(request: web.Request) -> web.Response:
    st = _state(request)
    browser_session = (await request.json())["sessionId"]
    try:
        held = await st.runner.capacity.reserve()
    except Full as e:
        return st.runner.capacity.full_response(e.reason)
    try:
        t = await st.adapters.connect(browser_session, MIC_TRACK)
        try:
            pulled = await st.sfu.pull_tracks(browser_session, [t.agent_track])
        except CloudflareError:
            await t.aclose()
            raise
    except BaseException:
        held.release()
        raise
    st.calls[t.id] = (browser_session, t)
    st.held[t.id] = held
    _keep_task(_close_if_unanswered(st, t.id))
    # with many servers, the rest of this call (answer, stats, hang-up) must reach this one
    box = st.box_url if st.own_url else ""
    if st.dispatch is not None:
        await st.dispatch.own(t.id, "browser")
        _keep_task(_disown_when_over(st, t))
    return web.json_response(
        {"callId": t.id, "offer": pulled["sessionDescription"], "box": box}
    )


async def _answer(request: web.Request) -> web.Response:
    st = _state(request)
    body = await request.json()
    call_id = body.get("callId", "")
    entry = st.calls.get(call_id)
    if entry is None:
        raise web.HTTPNotFound()
    browser_session, t = entry
    if call_id not in st.started:
        held = st.held.get(call_id)
        if held is None or not held.live:
            await _forget(st, call_id)
            capacity = st.runner.capacity
            return capacity.full_response(
                "draining" if capacity.draining else "expired"
            )
    await st.sfu.renegotiate(browser_session, body["sdp"])
    if call_id not in st.started:
        st.started.add(call_id)
        _release(st, call_id)
        task = st.runner.spawn_call(call_id, t)
        task.add_done_callback(lambda _: _ended(st, call_id))
    return web.json_response({"ok": True})


async def _forget(st: _State, call_id: str) -> None:
    """Close and drop a call that never started."""
    entry = st.calls.pop(call_id, None)
    _release(st, call_id)
    if entry is not None:
        await entry[1].aclose()


async def _close_if_unanswered(st: _State, call_id: str) -> None:
    """A call not answered while its place is held is closed, freeing its adapters."""
    await asyncio.sleep(RESERVE_TTL_S)
    if call_id in st.calls and call_id not in st.started:
        logger.info("call %s: not answered in %g s, closed", call_id, RESERVE_TTL_S)
        await _forget(st, call_id)


def _release(st: _State, call_id: str) -> None:
    held = st.held.pop(call_id, None)
    if held is not None:
        held.release()


def _ended(st: _State, call_id: str) -> None:
    _release(st, call_id)
    entry = st.calls.pop(call_id, None)
    st.started.discard(call_id)
    if entry is not None:
        logger.info(
            "call %s: ended, stats %s", call_id, json.dumps(entry[1].stats.as_dict())
        )


async def _hangup(request: web.Request) -> web.Response:
    st = _state(request)
    call_id = (await request.json()).get("callId", "")
    entry = st.calls.get(call_id)
    if entry is not None:
        await entry[1].aclose()
        if call_id not in st.started:
            st.calls.pop(call_id, None)
            _release(st, call_id)
    return web.json_response({"ok": True})


async def _video(request: web.Request) -> web.Response:
    st = _state(request)
    body = await request.json()
    entry = st.calls.get(body.get("callId", ""))
    if entry is None:
        raise web.HTTPNotFound()
    browser_session, t = entry
    if not isinstance(st.adapters, CloudflareAdapters):
        return web.json_response(
            {"error": "video needs CF_TRANSPORT=ws (the default)"}, status=501
        )
    answer = await st.sfu.publish_tracks(
        browser_session,
        body["sdp"],
        [{"location": "local", "mid": body["mid"], "trackName": VIDEO_TRACK}],
    )
    # The browser starts sending only once it has this answer, so the adapter is made after
    # we reply: connect_video waits for the track's first frames at the SFU.
    _keep_task(_connect_video(st, t, browser_session))
    return web.json_response({"answer": answer})


_background: set[asyncio.Task[None]] = set()


def _keep_task(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _disown_when_over(st: _State, t: CloudflareTransport) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(t.closed.wait(), RESERVE_TTL_S)
    if t.id in st.started:  # else the browser never answered
        await t.closed.wait()
    await st.dispatch.disown(t.id)


async def _connect_video(
    st: _State, t: CloudflareTransport, browser_session: str
) -> None:
    try:
        await st.adapters.connect_video(t, browser_session, VIDEO_TRACK)
    except CloudflareError as e:
        logger.warning("call %s: video adapter failed: %s", t.id, e)


async def _events(request: web.Request) -> web.StreamResponse:
    """The page's text channel: captions and state out, chat in."""
    entry = _state(request).calls.get(request.query.get("callId", ""))
    if entry is None:
        raise web.HTTPNotFound()
    t = entry[1]
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=64 << 10)
    await ws.prepare(request)

    async def send() -> None:
        async for event in t.text.events():
            await ws.send_json(event)
        await ws.close()

    sender = asyncio.create_task(send())
    try:
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("type") == "chat":
                t.text.receive_chat(str(data.get("text", ""))[:4000])
    finally:
        sender.cancel()
    return ws


async def _stats(request: web.Request) -> web.Response:
    entry = _state(request).calls.get(request.query.get("callId", ""))
    if entry is None:
        raise web.HTTPNotFound()
    return web.json_response(entry[1].stats.as_dict())


async def _adapter_ws(request: web.Request) -> web.StreamResponse:
    return await _state(request).adapters.handle(request)


@web.middleware
async def _errors(request: web.Request, handler):  # type: ignore[no-untyped-def]
    try:
        return await handler(request)
    except CloudflareError as e:
        logger.error("%s", e)
        return web.json_response({"error": str(e)}, status=502)


_HELP = """usage: python {prog} [start | dev | phone-setup [--rotate] | dial +1...]

Serves your LiveKit Agents entrypoint on Cloudflare Realtime SFU.
Open the printed URL in a browser and press Start call.

  start, dev    serve browser calls, and phone calls once phone-setup has run
  phone-setup   create a Cloudflare SIP dial-in address for phone calls (beta) and save
                it to .env; prints the SIP URI to send a number's calls to
  dial +1...    ask the running agent to call this number (--metadata JSON sets the
                job's metadata); needs TWILIO_* and a stable PUBLIC_URL

environment:
  CF_APP_ID, CF_APP_SECRET   Cloudflare Realtime SFU app (dashboard > Realtime > Serverless SFU)
  PUBLIC_URL                 https URL that reaches this server; if unset and cloudflared is
                             installed, a quick tunnel is started for you
  PORT                       port to listen on (default 8080)
  CF_TRANSPORT               ws (default) or webrtc
  BOX_URL                    with many servers behind PUBLIC_URL: this server's own https URL
  SHIPVOICE_DISPATCH_URL     many servers behind any load balancer: the Redis they share
                             (experimental; needs CF_TRANSPORT=webrtc)
  CF_SIP_*                   phone calls: written by phone-setup
  TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER
                             calling out (dial): Twilio places calls from that number. The
                             first two also hang up a Twilio caller when the agent ends
                             the call
  CF_PHONE_ALLOW             number prefixes calls and transfers may go to (+1,+44); unset
                             allows any
  CF_PHONE_MAX_CALL_S        the longest outbound call, in seconds (default 3600)
  MAX_CALLS                  most live calls on this box (default: no limit)
  LOAD_THRESHOLD             refuse calls above this load_fnc value (default: off)
  DRAIN_TIMEOUT              seconds a stopping box waits for live calls (default 3600)

  /healthz, /readyz and /metrics report health, readiness and load. The first SIGTERM or
  Ctrl-C stops new calls and waits for live ones; a second stops at once.

To join a RealtimeKit meeting instead, pass mode="meeting" to run_app or set
CF_MODE=meeting, then run this again for that mode's help.
"""

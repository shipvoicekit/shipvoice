"""Cloudflare Realtime SFU transport, through its WebSocket adapters.

The SFU is the WebSocket client: we give it two ``wss://`` endpoints on our server and it
dials them.

- egress adapter: an existing publication (the caller's mic) -> our endpoint, as PCM
- ingest adapter: our endpoint -> a new SFU track (the agent's voice), as PCM

Wire format both ways: 48 kHz stereo s16le PCM wrapped in the adapter's protobuf ``Packet``.
Clients then pull the agent track like any other (``CloudflareTransport.agent_track``).

Usage::

    adapters = CloudflareAdapters(sfu, public_url="https://bot.example.com")
    adapters.add_routes(app)                    # aiohttp app reachable at public_url
    transport = await adapters.connect(session_id, "mic")
    # pull transport.agent_track into the caller's session, then:
    await run_agent(session, agent, transport)
"""

from __future__ import annotations

import asyncio
import logging
import secrets

import aiohttp
from aiohttp import web

from shipvoice.anysfu._core.audio import PcmAudioInput, PcmAudioOutput, PcmFormat
from shipvoice.anysfu._core.stats import CallStats

from . import packet
from .api import CloudflareError, RealtimeSFU

logger = logging.getLogger("shipvoice.anysfu.cloudflare")

WIRE_FORMAT = PcmFormat(
    sample_rate=48000, channels=2, frame_ms=20
)  # 3840 B, under 32 KB cap


class CloudflareTransport:
    """One call: caller audio in through egress, agent audio out through ingest."""

    def __init__(self, sfu: RealtimeSFU, *, keepalive: bool = True) -> None:
        self.id = secrets.token_hex(8)
        self.token = secrets.token_urlsafe(24)
        self.sfu = sfu
        self.stats = CallStats()
        self.closed = asyncio.Event()
        self.adapters: list[str] = []
        self.agent_track: dict[str, str] | None = None
        self._ingest_ws: web.WebSocketResponse | None = None
        self._egress_ws: web.WebSocketResponse | None = None
        self._ingest_ready = asyncio.Event()
        self._seq = 0
        self._watch: asyncio.Task[None] | None = None
        # the loop that owns the sockets; the agent may run on another (a job thread)
        self._loop = asyncio.get_running_loop()
        self.audio_input = PcmAudioInput(
            WIRE_FORMAT, stats=self.stats.inbound, label="CloudflareSFU"
        )
        self.audio_output = PcmAudioOutput(
            self._send,
            WIRE_FORMAT,
            stats=self.stats.outbound,
            keepalive=keepalive,
            label="CloudflareSFU",
            on_disconnected=self._lost,
        )

    async def _send(self, pcm: bytes) -> None:
        if asyncio.get_running_loop() is not self._loop:
            fut = asyncio.run_coroutine_threadsafe(self._send(pcm), self._loop)
            await asyncio.wrap_future(fut)
            return
        await self._ingest_ready.wait()
        ws = self._ingest_ws
        if ws is None or ws.closed:
            raise ConnectionError("ingest socket closed")
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        try:
            await ws.send_bytes(
                packet.encode(packet.Packet(payload=pcm, sequence_number=self._seq))
            )
        except (ConnectionResetError, RuntimeError) as e:
            raise ConnectionError(str(e)) from e

    def _lost(self) -> None:
        try:
            same_loop = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            same_loop = False
        if not same_loop:
            self._loop.call_soon_threadsafe(self._lost)
            return
        if not self.closed.is_set():
            logger.warning("call %s: SFU audio socket closed, ending call", self.id)
            self.closed.set()

    async def aclose(self) -> None:
        self.closed.set()
        adapters, self.adapters = self.adapters, []
        await self.sfu.close_adapters(adapters)
        for ws in (self._ingest_ws, self._egress_ws):
            if ws is not None and not ws.closed:
                await ws.close()
        self.audio_input.close()
        await self.audio_output.aclose()


class CloudflareAdapters:
    """Creates transports and serves the WebSocket endpoints their adapters dial."""

    def __init__(
        self,
        sfu: RealtimeSFU,
        public_url: str,
        *,
        path: str = "/cf-adapter",
        keepalive: bool = True,
    ) -> None:
        self.sfu = sfu
        self.public_ws = public_url.rstrip("/").replace("https://", "wss://", 1)
        self.path = path.rstrip("/")
        self.keepalive = keepalive
        self.transports: dict[str, CloudflareTransport] = {}

    def add_routes(self, app: web.Application) -> None:
        app.router.add_get(f"{self.path}/{{call_id}}/{{direction}}", self.handle)

    async def connect(
        self, session_id: str, track_name: str, *, agent_track_name: str | None = None
    ) -> CloudflareTransport:
        """Hear ``track_name`` of ``session_id`` and publish a new agent track.

        Returns once both adapters exist; ``transport.agent_track`` is the track to pull.
        """
        t = self.track(CloudflareTransport(self.sfu, keepalive=self.keepalive))
        name = agent_track_name or f"agent-{t.id}"
        try:
            # agent speech -> SFU. The SFU dials our endpoint during this request.
            ingest_id, agent_session = await self.sfu.adapter_ingest(
                name, self.endpoint(t, "out")
            )
            t.adapters.append(ingest_id)
            # caller audio -> agent
            egress_id = await self.sfu.adapter_egress(
                session_id, track_name, self.endpoint(t, "in")
            )
            t.adapters.append(egress_id)
        except CloudflareError:
            await t.aclose()
            raise
        t.agent_track = {
            "location": "remote",
            "sessionId": agent_session,
            "trackName": name,
        }
        return t

    def track(self, t: CloudflareTransport) -> CloudflareTransport:
        """Serve ``t``'s adapter endpoints until it closes (``connect`` does this itself)."""
        self.transports[t.id] = t
        t._watch = asyncio.create_task(self._forget_when_closed(t))
        return t

    def endpoint(self, t: CloudflareTransport, direction: str) -> str:
        """The ``wss://`` URL an adapter dials: ``"in"`` caller audio, ``"out"`` agent audio.

        It holds the call's token, a secret: never log it (keep aiohttp's access log off).
        """
        return f"{self.public_ws}{self.path}/{t.id}/{direction}?t={t.token}"

    async def close_all(self) -> None:
        for t in list(self.transports.values()):
            await t.aclose()

    # -- internals ---------------------------------------------------------------------

    async def _forget_when_closed(self, t: CloudflareTransport) -> None:
        await t.closed.wait()
        self.transports.pop(t.id, None)

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        """aiohttp handler for ``{path}/{call_id}/{direction}``; the SFU's adapters dial it."""
        t = self.transports.get(request.match_info["call_id"])
        direction = request.match_info["direction"]
        if (
            t is None
            or direction not in ("in", "out")
            or not secrets.compare_digest(request.query.get("t", ""), t.token)
        ):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(max_msg_size=64 * 1024)
        await ws.prepare(request)
        if direction == "out":
            t._ingest_ws = ws
            t._ingest_ready.set()
            logger.info("call %s: agent audio connected", t.id)
            async for _ in ws:  # the SFU sends nothing on ingest; wait for close
                pass
            logger.info("call %s: agent audio disconnected", t.id)
        else:
            t._egress_ws = ws
            logger.info("call %s: caller audio connected", t.id)
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.BINARY:
                    p = packet.decode(msg.data)
                    t.audio_input.push_pcm(p.payload, p.sequence_number)
            logger.info("call %s: caller audio disconnected", t.id)
        if not t.closed.is_set():
            t._lost()
        return ws

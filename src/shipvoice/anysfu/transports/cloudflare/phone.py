"""Phone calls through Cloudflare Realtime SFU SIP dial-in (beta).

A phone number at a provider (Twilio, Telnyx, ...) sends its calls to a Cloudflare SIP
address. Cloudflare tells us about each call with a signed webhook; we answer it and the
caller becomes a track in the SFU, which the WebSocket adapters connect to the agent like
any other call (with ``CF_TRANSPORT=webrtc`` the agent's own WebRTC peer publishes its voice
and pulls the caller's track instead):

    phone -> provider -> Cloudflare SIP -> caller's track -> egress adapter -> AgentSession
    AgentSession -> ingest adapter -> agent's track -> mixed back to the caller

Per ``sip.incoming_call`` webhook, in this order:

1. ingest adapter: publish the agent's track, so the caller hears it from the first frame
2. accept the call with ``initialMixConfig`` set to that track
3. once connected: egress adapter on ``callsIngress``, the caller's track
4. run the entrypoint for the call, with the caller as a SIP participant
5. when the agent ends, terminate the call; when the caller hangs up, end the job

The egress adapter does not decode a G.711 publication to 48 kHz PCM as it does for Opus:
it forwards the raw 8 kHz G.711 bytes (160 per 20 ms) and does not say which law.
``G711AudioInput`` decodes them and tells A-law from mu-law by which decode is smoother.

Limits of the beta: inbound calls only, no DTMF (SIP INFO returns 405), no transfer (REFER
returns 405), no dial-out, and an SFU update can drop a live call.

Docs: https://developers.cloudflare.com/realtime/sfu/features/sip/
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import numpy as np
from aiohttp import web
from livekit import rtc

from shipvoice.anysfu._core.audio import PcmAudioInput, PcmFormat
from shipvoice.anysfu._core.capacity import RETRY_AFTER_S, Full, Reservation
from shipvoice.anysfu._core.runner import Caller, CallRunner
from shipvoice.anysfu._core.serve import update_env_file

from .api import CloudflareError, RealtimeSFU
from .transport import CloudflareAdapters, CloudflareTransport
from .webrtc import CloudflareWebRTC, WebRTCTransport

logger = logging.getLogger("shipvoice.anysfu.cloudflare.phone")

WEBHOOK_PATH = "/sip/webhook"
TWIML_PATH = "/sip/twiml"
PHONE_FORMAT = PcmFormat(sample_rate=8000, channels=1, frame_ms=20)
CONNECT_TIMEOUT = 35.0  # Cloudflare ends a call the provider never ACKs after 32 s
# Cloudflare retries a webhook that gets 5xx: up to three attempts in 20 s. A call nobody
# took by then still rings until the 30 s decision window closes, so a full box rejects it
# (busy) after the window for retries, unless another box has answered it.
LAST_RESORT_S = 25.0
# with many boxes, a call's other webhooks can reach another box: the box that owns a call
# checks its state this often to hear that it ended
WATCH_S = 3.0
_DECIDED = (
    "SIP_CALL_STATUS_ACCEPTED",
    "SIP_CALL_STATUS_CONNECTED",
    "SIP_CALL_STATUS_TERMINATED",
)


class _Taken(Exception):
    """Another box already answered (or the caller hung up): leave the call alone."""


CONFIG_NAME = "shipvoice"

# the .env keys phone calls use
ENV_KEYS = (
    "CF_SIP_CONFIG_ID",
    "CF_SIP_SIGNING_SECRET",
    "CF_SIP_URI",
    "CF_SIP_USERNAME",
    "CF_SIP_PASSWORD",
    "CF_SIP_TWIML_TOKEN",
)


# -- G.711 -----------------------------------------------------------------------------------


def _alaw_table() -> np.ndarray:
    a = np.arange(256, dtype=np.int32) ^ 0x55
    exp, mant = (a >> 4) & 7, a & 0x0F
    mag = np.where(
        exp == 0, (mant << 4) + 8, ((mant << 4) + 0x108) << np.maximum(exp - 1, 0)
    )
    return np.where(a & 0x80, mag, -mag).astype("<i2")


def _ulaw_table() -> np.ndarray:
    u = ~np.arange(256, dtype=np.int32) & 0xFF
    exp, mant = (u >> 4) & 7, u & 0x0F
    mag = (((mant << 3) + 0x84) << exp) - 0x84
    return np.where(u & 0x80, -mag, mag).astype("<i2")


ALAW = _alaw_table()
ULAW = _ulaw_table()


def _roughness(x: np.ndarray) -> float:
    x = x.astype(np.float64)
    return float(np.abs(np.diff(x)).mean() / (np.abs(x).mean() + 1.0))


class G711AudioInput(PcmAudioInput):
    """Caller audio as raw 8 kHz G.711 bytes, decoded to s16 for the agent.

    ``law`` is ``"alaw"``, ``"ulaw"`` or ``"auto"``. Auto starts with A-law (Cloudflare picks
    PCMA when the provider offers both) and settles on whichever decode is smoother over the
    first half second of non-silent audio. The wrong law decodes to noise.
    """

    def __init__(self, *, law: str = "auto", **kwargs: Any) -> None:
        if law not in ("auto", "alaw", "ulaw"):
            raise ValueError(f"law must be auto, alaw or ulaw, not {law!r}")
        super().__init__(PHONE_FORMAT, **kwargs)
        self.law = "alaw" if law == "auto" else law
        self._deciding = law == "auto"
        self._votes: list[bool] = []  # True = A-law looked smoother

    def push_pcm(self, pcm: bytes, seq: int = 0) -> None:
        if not pcm:
            return
        raw = np.frombuffer(pcm, dtype=np.uint8)
        if self._deciding:
            a, u = ALAW[raw], ULAW[raw]
            if max(np.abs(a).mean(), np.abs(u).mean()) > 64:  # skip silence
                self._votes.append(_roughness(a) <= _roughness(u))
            if len(self._votes) >= 25:
                self.law = (
                    "alaw" if sum(self._votes) * 2 >= len(self._votes) else "ulaw"
                )
                self._deciding = False
                logger.info("caller audio is G.711 %s", self.law)
        table = ALAW if self.law == "alaw" else ULAW
        super().push_pcm(table[raw].tobytes(), seq)


class _PhoneCall:
    """What a phone call adds to a transport: the SIP call id and when each setup step ended."""

    sip_call_id: str
    marks: dict[str, float]
    sip_ended: asyncio.Event

    def _phone_init(self, sip_call_id: str) -> None:
        self.sip_call_id = sip_call_id
        self.marks = {"webhook": time.monotonic()}
        self.sip_ended = asyncio.Event()

    def mark(self, name: str) -> None:
        self.marks.setdefault(name, time.monotonic())

    def setup_ms(self) -> dict[str, int]:
        t0 = self.marks["webhook"]
        return {
            k: round((v - t0) * 1000) for k, v in self.marks.items() if k != "webhook"
        }


class PhoneTransport(_PhoneCall, CloudflareTransport):
    """A Cloudflare transport whose caller audio is a SIP call's G.711 track."""

    def __init__(
        self, sfu: RealtimeSFU, sip_call_id: str, *, law: str = "auto"
    ) -> None:
        super().__init__(sfu)
        self._phone_init(sip_call_id)
        self.audio_input = G711AudioInput(
            law=law, stats=self.stats.inbound, label="CloudflareSIP"
        )

    @property
    def law(self) -> str:
        return self.audio_input.law


class WebRTCPhoneTransport(_PhoneCall, WebRTCTransport):
    """A phone call on the WebRTC path: the agent's peer pulls the SIP caller's track.

    aiortc decodes whatever codec Cloudflare offers for it (G.711 or Opus), and
    ``webrtc.WireResampler`` turns it into the agent's wire format, so no ``G711AudioInput``.
    """

    def __init__(self, sfu: RealtimeSFU, sip_call_id: str) -> None:
        super().__init__(sfu)
        self._phone_init(sip_call_id)

    @property
    def law(self) -> str:
        return self.caller_audio or "unknown"


# -- webhook signature -----------------------------------------------------------------------


def verify_signature(
    headers: Any,
    body: bytes,
    secret: str,
    *,
    now: float | None = None,
    tolerance: int = 300,
) -> bool:
    """Cloudflare's SIP webhook signature.

    HMAC-SHA256 over ``<Webhook-Id>.<Webhook-Timestamp>.<raw body>``, keyed with the UTF-8
    text of the 64-character signing secret, sent as ``Webhook-Signature: v1=<hex>``.
    Timestamps more than ``tolerance`` seconds away are rejected.
    """
    event_id = headers.get("Webhook-Id", "")
    ts = headers.get("Webhook-Timestamp", "")
    sig = headers.get("Webhook-Signature", "")
    if (
        not event_id
        or not ts.isdigit()
        or not sig.startswith("v1=")
        or len(secret) != 64
    ):
        return False
    if abs((now if now is not None else time.time()) - int(ts)) > tolerance:
        return False
    return hmac.compare_digest(sign(event_id, int(ts), body, secret)[3:], sig[3:])


def sign(event_id: str, ts: int, body: bytes, secret: str) -> str:
    """The ``Webhook-Signature`` value for a body (tests use it to play Cloudflare)."""
    mac = hmac.new(secret.encode(), f"{event_id}.{ts}.".encode() + body, hashlib.sha256)
    return "v1=" + mac.hexdigest()


# -- who is calling --------------------------------------------------------------------------

_SIP_USER = re.compile(r"sips?:([^@;>]+)@")
_PHONE = re.compile(r"\+?\d{3,15}")


def sip_user(uri: str) -> str:
    """The user part of a SIP URI or header: ``"A" <sip:+1555@host>;tag=x`` -> ``+1555``."""
    m = _SIP_USER.search(uri or "")
    return m.group(1) if m else ""


def caller_from_state(call_id: str, state: dict[str, Any]) -> Caller:
    """The caller as LiveKit SIP shows one: kind SIP, identity ``sip_<number>``, and
    ``sip.phoneNumber``, ``sip.callID``, ``sip.callStatus`` attributes.

    ``sip.phoneNumber`` comes from the call's ``sipFrom``. Cloudflare's ``sipTo`` is the SIP
    address's own username, not the number dialed, so ``sip.trunkPhoneNumber`` is set only
    when the dialed address carries a phone number as its ``destination`` (the TwiML route
    here adds one).
    """
    attrs = {"sip.callID": call_id, "sip.callStatus": "active"}
    number = sip_user(state.get("sipFrom", ""))
    if number:
        attrs["sip.phoneNumber"] = number
    destination = state.get("destination") or ""
    if _PHONE.fullmatch(destination):
        attrs["sip.trunkPhoneNumber"] = (
            destination if destination.startswith("+") else "+" + destination
        )
    who = number or call_id[:8]
    return Caller(
        identity=f"sip_{who}",
        name=f"Phone {who}",
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
        attributes=attrs,
    )


# -- configuration ---------------------------------------------------------------------------


@dataclass
class PhoneConfig:
    """One Cloudflare SIP dial-in address. ``from_env`` reads it from ``CF_SIP_*``."""

    config_id: str
    signing_secret: str
    sip_uri: str = ""
    username: str = ""
    password: str = ""
    twiml_token: str = ""
    law: str = "auto"

    @classmethod
    def from_env(cls, environ: Any = None) -> PhoneConfig | None:
        env = os.environ if environ is None else environ
        config_id, secret = (
            env.get("CF_SIP_CONFIG_ID", ""),
            env.get("CF_SIP_SIGNING_SECRET", ""),
        )
        if not (config_id and secret):
            return None
        return cls(
            config_id=config_id,
            signing_secret=secret,
            sip_uri=env.get("CF_SIP_URI", ""),
            username=env.get("CF_SIP_USERNAME", ""),
            password=env.get("CF_SIP_PASSWORD", ""),
            twiml_token=env.get("CF_SIP_TWIML_TOKEN", ""),
            law=env.get("CF_SIP_G711_LAW", "auto"),
        )


# -- the phone line --------------------------------------------------------------------------


class PhoneLine:
    """Answers the calls to one Cloudflare SIP address and runs the entrypoint for each."""

    def __init__(
        self,
        *,
        runner: CallRunner,
        sfu: RealtimeSFU,
        adapters: CloudflareAdapters | CloudflareWebRTC,
        app_id: str,
        config: PhoneConfig,
        shared: bool = False,
    ) -> None:
        """``shared``: the webhook reaches many boxes through one address (``BOX_URL`` differs
        from ``PUBLIC_URL``). A full box then answers the webhook 503, so Cloudflare retries
        it and another box can take the call, and each box watches its own calls end."""
        self.runner = runner
        self.shared = shared
        self.sfu = sfu
        self.adapters = adapters
        self.app_id = app_id
        self.config = config
        self.calls: dict[
            str, PhoneTransport | WebRTCPhoneTransport
        ] = {}  # Cloudflare callId -> transport
        self._seen: collections.OrderedDict[str, None] = collections.OrderedDict()
        self._connected: dict[str, asyncio.Event] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    # webhook -------------------------------------------------------------------------------

    async def webhook(self, request: web.Request) -> web.Response:
        body = await request.read()  # verify the raw bytes, never a re-serialized copy
        if not verify_signature(request.headers, body, self.config.signing_secret):
            logger.warning("sip webhook: bad or stale signature, rejected")
            raise web.HTTPUnauthorized()
        try:
            event = json.loads(body)
        except ValueError as e:
            raise web.HTTPBadRequest() from e
        if (
            not isinstance(event, dict)
            or event.get("id") != request.headers.get("Webhook-Id")
            or event.get("appId") != self.app_id
            or event.get("sipConfigId") != self.config.config_id
            or not event.get("callId")
        ):
            raise web.HTTPBadRequest()
        if event["id"] in self._seen:  # Cloudflare retries with the same id
            return web.Response(status=204)
        self._seen[event["id"]] = None
        while len(self._seen) > 1000:
            self._seen.popitem(last=False)
        call_id, kind = event["callId"], event.get("type")
        logger.info("sip %s: %s", call_id[:8], kind)
        if kind == "sip.incoming_call":
            try:
                held = await self.runner.capacity.reserve()
            except Full as e:
                if self.shared:
                    # not taken here: Cloudflare retries a 503, and the load balancer sends
                    # the retry to a box with room
                    logger.warning(
                        "sip %s: full (%s), left for another box", call_id[:8], e.reason
                    )
                    self._seen.pop(
                        event["id"], None
                    )  # a retry may find room here later
                    self._spawn(self._reject_if_unanswered(call_id))
                    return web.Response(
                        status=503, headers={"Retry-After": str(RETRY_AFTER_S)}
                    )
                # one box: turn the call away now, so the provider can try elsewhere
                self._spawn(self._turn_away(call_id, e.reason))
            else:
                self._spawn(self._answer(call_id, held))
        elif kind == "sip.call_connected":
            self._connected.setdefault(call_id, asyncio.Event()).set()
        elif kind == "sip.call_ended":
            t = self.calls.get(call_id)
            if t is not None:
                t.sip_ended.set()
                self._spawn(t.aclose())
        return web.Response(status=204)  # acknowledges the event; it does not answer

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # one call ------------------------------------------------------------------------------

    async def _reject_if_unanswered(self, call_id: str) -> None:
        """Every box was full: say busy rather than ring until the window closes."""
        await asyncio.sleep(LAST_RESORT_S)
        with contextlib.suppress(CloudflareError):  # 409: another box decided first
            state = await self.sfu.sip_call(call_id)
            if state.get("status") not in _DECIDED:
                logger.warning("sip %s: no box had room, rejected as busy", call_id[:8])
                await self.sfu.sip_reject(call_id, 486, "Busy Here")

    async def _watch(self, call_id: str, t: Any) -> None:
        """Hear that a call ended when its ``sip.call_ended`` went to another box."""
        while not t.sip_ended.is_set():
            await asyncio.sleep(WATCH_S)
            with contextlib.suppress(CloudflareError):
                state = await self.sfu.sip_call(call_id)
                if state.get("status") == "SIP_CALL_STATUS_TERMINATED":
                    logger.info(
                        "sip %s: ended (%s)", call_id[:8], state.get("terminatedReason")
                    )
                    t.sip_ended.set()
                    await t.aclose()

    async def _turn_away(self, call_id: str, reason: str) -> None:
        logger.warning("sip %s: turned away, %s", call_id[:8], reason)
        with contextlib.suppress(CloudflareError):
            await self.sfu.sip_reject(call_id, 503, "Service Unavailable")

    async def _answer(self, call_id: str, held: Reservation | None = None) -> None:
        t: Any = (
            WebRTCPhoneTransport(self.sfu, call_id)
            if isinstance(self.adapters, CloudflareWebRTC)
            else PhoneTransport(self.sfu, call_id, law=self.config.law)
        )
        self.adapters.track(t)
        self.calls[call_id] = t
        try:
            # 1. the agent's track, and who is calling, at the same time
            if isinstance(t, WebRTCPhoneTransport):
                agent, state = await asyncio.gather(
                    t.publish(), self.sfu.sip_call(call_id)
                )
                agent_session, track = agent["sessionId"], agent["trackName"]
            else:
                track = f"agent-{t.id}"
                (ingest_id, agent_session), state = await asyncio.gather(
                    self.sfu.adapter_ingest(track, self.adapters.endpoint(t, "out")),
                    self.sfu.sip_call(call_id),
                )
                t.adapters.append(ingest_id)
            t.mark("ingest")
            if state.get("status") in _DECIDED:
                raise _Taken(state.get("status"))
            caller = caller_from_state(call_id, state)
            # 2. answer, mixing the agent's track to the caller
            state = await self.sfu.sip_accept(
                call_id, [{"sessionId": agent_session, "trackName": track}]
            )
            t.mark("accept")
            # 3. hear the caller
            state = await self._wait_connected(call_id, state)
            t.mark("connected")
            ingress = state["callsIngress"]
            if isinstance(t, WebRTCPhoneTransport):
                await t.pull(ingress["sessionId"], ingress["trackName"])
            else:
                egress_id = await self.sfu.adapter_egress(
                    ingress["sessionId"],
                    ingress["trackName"],
                    self.adapters.endpoint(t, "in"),
                )
                t.adapters.append(egress_id)
            t.mark("egress")
        except (
            _Taken
        ) as e:  # a webhook retry reached this box after another one answered
            logger.info("sip %s: already %s, not answering here", call_id[:8], e)
            await t.aclose()
            self._forget(call_id)
            if held is not None:
                held.release()
            return
        except Exception as e:
            logger.error("sip %s: could not answer: %s", call_id[:8], e)
            with contextlib.suppress(CloudflareError):
                if "accept" in t.marks:
                    await self.sfu.sip_terminate(call_id, "agent_error")
                else:
                    await self.sfu.sip_reject(call_id, 480, "Temporarily Unavailable")
            await t.aclose()
            self._forget(call_id)
            if held is not None:
                held.release()
            return
        logger.info(
            "sip %s: answered %s (to %s), setup_ms=%s",
            call_id[:8],
            caller.attributes.get("sip.phoneNumber", "unknown caller"),
            caller.attributes.get("sip.trunkPhoneNumber", "?"),
            t.setup_ms(),
        )
        # 4. the entrypoint; 5. hang up when it ends
        if held is not None:
            held.release()  # run_call counts the call from here
        watch = asyncio.create_task(self._watch(call_id, t)) if self.shared else None
        try:
            await self.runner.run_call(f"sip-{t.id}", t, caller=caller)
        finally:
            if watch is not None:
                watch.cancel()
            if not t.sip_ended.is_set():
                with contextlib.suppress(CloudflareError):
                    await self.sfu.sip_terminate(call_id, "agent_hangup")
            self._forget(call_id)
            logger.info(
                "sip %s: ended, law=%s setup_ms=%s stats=%s",
                call_id[:8],
                t.law,
                t.setup_ms(),
                json.dumps(t.stats.as_dict()),
            )

    def _forget(self, call_id: str) -> None:
        self.calls.pop(call_id, None)
        self._connected.pop(call_id, None)

    async def _wait_connected(self, call_id: str, state: dict) -> dict:
        """Accept can return ACCEPTED before CONNECTED: wait for the webhook, or poll."""
        ev = self._connected.setdefault(call_id, asyncio.Event())
        deadline = time.monotonic() + CONNECT_TIMEOUT
        while True:
            status = state.get("status", "")
            if status == "SIP_CALL_STATUS_CONNECTED" and state.get("callsIngress"):
                return state
            if status == "SIP_CALL_STATUS_TERMINATED":
                raise CloudflareError(
                    f"call ended before connecting: {state.get('terminatedReason')}"
                )
            if time.monotonic() > deadline:
                raise CloudflareError("call did not connect in time")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ev.wait(), 0.5)
            state = await self.sfu.sip_call(call_id)

    def stats(self) -> dict[str, Any]:
        return {
            cid: {"setup_ms": t.setup_ms(), "law": t.law, **t.stats.as_dict()}
            for cid, t in self.calls.items()
        }

    async def aclose(self) -> None:
        for t in list(self.calls.values()):
            await t.aclose()
        for task in list(self._tasks):
            task.cancel()


async def sync_webhook(sfu: RealtimeSFU, config: PhoneConfig, public_url: str) -> str:
    """Point the SIP address's webhook at this server, if it points elsewhere.

    A quick tunnel gets a new URL on every start, so this runs on every start. Returns the
    webhook URL.
    """
    url = public_url.rstrip("/") + WEBHOOK_PATH
    current = await sfu.sip_get_config(config.config_id)
    if (current.get("webhook") or {}).get("url") != url:
        await sfu.sip_update_webhook(config.config_id, url, config.signing_secret)
        logger.info("phone: SIP webhook now points at %s", url)
    return url


# -- Twilio: send a number's calls to the SIP address ----------------------------------------


def dial_sip_twiml(
    sip_uri: str, username: str, password: str, destination: str = ""
) -> str:
    """TwiML that bridges a Twilio call to Cloudflare SIP (TLS signaling, digest auth).

    ``destination`` (letters, digits, ``._~-``) reaches the webhook and call state; the TwiML
    route passes the dialed number in it, without the ``+``.
    """
    uri = sip_uri.replace("sips:", "sip:", 1)
    if "transport=tls" not in uri:
        uri += ";transport=tls"
    if destination:
        uri += f";destination={destination}"
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response><Dial answerOnBridge="true">'
        f"<Sip username={quoteattr(username)} password={quoteattr(password)}>"
        f"{escape(uri)}</Sip></Dial></Response>"
    )


async def twiml(request: web.Request, config: PhoneConfig) -> web.Response:
    """Twilio's voice URL for a number: answer with ``<Dial><Sip>`` to the SIP address.

    Served at ``/sip/twiml/<CF_SIP_TWIML_TOKEN>``; the token keeps the SIP password in the
    response away from anyone who doesn't know it.
    """
    token = request.match_info.get("token", "")
    if not (config.twiml_token and config.password) or not hmac.compare_digest(
        token, config.twiml_token
    ):
        raise web.HTTPNotFound()
    params = await request.post() if request.method == "POST" else request.query
    to = re.sub(r"\D", "", str(params.get("To", "")))
    logger.info(
        "twilio: call %s -> Cloudflare SIP", str(params.get("CallSid", ""))[:12]
    )
    body = dial_sip_twiml(config.sip_uri, config.username, config.password, to)
    return web.Response(text=body, content_type="text/xml")


# -- phone-setup -----------------------------------------------------------------------------


async def phone_setup(
    sfu: RealtimeSFU,
    *,
    env_path: Path,
    public_url: str = "",
    environ: Any = None,
    name: str = CONFIG_NAME,
    rotate: bool = False,
    out: Any = print,
) -> dict[str, str]:
    """Create (or reuse) the Cloudflare SIP dial-in address and save it to ``env_path``.

    Prints the SIP URI and where the secrets went; never prints a secret. Returns what it
    wrote to the .env file.
    """
    env = os.environ if environ is None else environ
    webhook = (public_url or "https://placeholder.invalid").rstrip("/") + WEBHOOK_PATH
    saved: dict[str, str] = {}
    known = env.get("CF_SIP_CONFIG_ID", "")
    cfg: dict[str, Any] | None = None
    if known:
        try:
            cfg = await sfu.sip_get_config(known)
        except CloudflareError as e:
            if getattr(e, "status", 0) != 404:
                raise
            out(
                f"Cloudflare SIP dial-in: {known} no longer exists; creating a new address"
            )
    if cfg is None:
        signing = secrets.token_hex(32)
        cfg = await sfu.sip_create_config(name, webhook, signing)
        saved |= {"CF_SIP_SIGNING_SECRET": signing, "CF_SIP_PASSWORD": cfg["password"]}
        out(f"Cloudflare SIP dial-in: created {cfg['id']}")
    else:
        out(f"Cloudflare SIP dial-in: reusing {cfg['id']}")
        if not env.get("CF_SIP_SIGNING_SECRET"):
            signing = secrets.token_hex(32)  # Cloudflare never returns the old one
            await sfu.sip_update_webhook(cfg["id"], webhook, signing)
            saved["CF_SIP_SIGNING_SECRET"] = signing
        if rotate or not env.get("CF_SIP_PASSWORD"):
            saved["CF_SIP_PASSWORD"] = (await sfu.sip_rotate_credentials(cfg["id"]))[
                "password"
            ]
            out("Cloudflare SIP dial-in: new SIP password (the old one stops working)")
    if not env.get("CF_SIP_TWIML_TOKEN"):
        saved["CF_SIP_TWIML_TOKEN"] = secrets.token_urlsafe(24)
    saved |= {
        "CF_SIP_CONFIG_ID": cfg["id"],
        "CF_SIP_URI": cfg["sipUri"],
        "CF_SIP_USERNAME": cfg["username"],
    }
    update_env_file(env_path, saved)
    if not public_url:
        out(
            "The webhook is set when the server starts (PUBLIC_URL or the quick tunnel)."
        )
    else:
        out(f"Webhook: {webhook}")
    dial_uri = cfg["sipUri"].replace("sips:", "sip:", 1) + ";transport=tls"
    out(
        _SETUP_DONE.format(
            sip_uri=cfg["sipUri"],
            username=cfg["username"],
            dial_uri=dial_uri,
            env=env_path,
            keys=", ".join(sorted(saved)),
        )
    )
    return saved


_SETUP_DONE = """
SIP URI: {sip_uri}

Saved to {env}: {keys}
(The SIP password and webhook signing secret are only in that file.)

Send a phone number's calls to this SIP URI. The provider must sign in with
CF_SIP_USERNAME and CF_SIP_PASSWORD (SIP digest auth) over TLS:

  Twilio, a TwiML Bin on the number (Voice > A call comes in > TwiML Bin), with the
  password copied from CF_SIP_PASSWORD:
    <Response><Dial answerOnBridge="true">
      <Sip username="{username}" password="...">{dial_uri}</Sip>
    </Dial></Response>
  or, with a stable PUBLIC_URL, the number's voice URL (Webhook, HTTP POST):
    <PUBLIC_URL>/sip/twiml/<CF_SIP_TWIML_TOKEN>
    (this one also passes the dialed number to the agent as sip.trunkPhoneNumber)

  Telnyx or another provider: send calls to the SIP URI with those credentials.

Then run the agent as usual (start or dev); it answers browser and phone calls.
"""

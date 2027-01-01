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

Calling out (``dial``): Cloudflare SIP only receives calls, so Twilio places them, agent
first. Twilio calls this SIP address with ``destination=out-<dial id>``; the webhook answers
it with the agent's track, and that leg's TwiML then dials the customer. The agent starts
when Twilio says the customer answered, so it can speak at once. Hang-up and transfer go
through Twilio. Cloudflare's webhook must reach the server that dialed: with many servers,
the dispatcher (``SHIPVOICE_DISPATCH_URL``) sees to that.

Limits of the beta: no DTMF (SIP INFO returns 405), no SIP transfer (REFER returns 405),
no dial-out from Cloudflare itself, and an SFU update can drop a live call.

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
from dataclasses import dataclass, field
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

from ..daily.twilio import (
    E164,
    TwilioREST,
    transfer_target,
    transfer_twiml,
    twilio_signature,
)
from .api import CloudflareError, RealtimeSFU
from .transport import CloudflareAdapters, CloudflareTransport
from .webrtc import CloudflareWebRTC, WebRTCTransport

logger = logging.getLogger("shipvoice.anysfu.cloudflare.phone")

WEBHOOK_PATH = "/sip/webhook"
TWIML_PATH = "/sip/twiml"
TRANSFER_RING_S = 20  # how long a transfer rings before the customer hears nobody came
STATUS_PATH = "/sip/status"  # Twilio status callbacks of outbound calls
DIAL_PATH = "/sip/dial"  # POST here, with the TwiML token, to place a call
# after the ring timeout, how long a picked-up call may take to reach the webhook
ANSWER_GRACE_S = 20.0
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
        """Each step's time in ms after the webhook, or for an outbound call after the
        customer picked up (Twilio asking for the call's TwiML)."""
        base = next(
            (k for k in ("answered", "webhook") if k in self.marks), min(self.marks)
        )
        t0 = self.marks[base]
        return {
            k: round((v - t0) * 1000)
            for k, v in sorted(self.marks.items(), key=lambda kv: kv[1])
            if k != base
        }

    def mark_first_audio(self) -> None:
        """Mark ``first_audio`` when the agent's first sound goes out (after any leading
        silence ``trim_lead_silence`` dropped)."""
        out = self.audio_output  # type: ignore[attr-defined]
        capture = out.capture_frame

        async def capture_frame(frame: Any) -> None:
            await capture(frame)
            if not getattr(out, "_trimming", False):
                self.mark("first_audio")

        out.capture_frame = capture_frame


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
_CALL_SID = re.compile(r"CA[0-9a-f]{32}")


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
    here adds one, with Twilio's CallSid after a dot: see ``twilio_leg``).
    """
    attrs = {"sip.callID": call_id, "sip.callStatus": "active"}
    number = sip_user(state.get("sipFrom", ""))
    if number:
        attrs["sip.phoneNumber"] = number
    destination = (state.get("destination") or "").partition(".")[0]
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


def twilio_leg(destination: str) -> str:
    """The caller's Twilio CallSid, if the TwiML route sent it along (``<number>.CA...``).

    It rides in the SIP address, so any server that gets the webhook can hang up Twilio."""
    sid = destination.partition(".")[2]
    return sid if _CALL_SID.fullmatch(sid) else ""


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


# -- outbound calls --------------------------------------------------------------------------

OUT_PREFIX = "out-"
BRIDGE_TIMEOUT_S = 15  # Twilio -> Cloudflare SIP; Cloudflare answers in about 2 s
RING_S = 30  # how long the customer's phone rings, as on Daily
MAX_CALL_S = 3600  # the longest call, unless CF_PHONE_MAX_CALL_S says otherwise
# a new SIP address can turn calls away for a while (Twilio error 32011): phone-setup waits
NEW_ADDRESS_WAIT_S = 90
_TERMINAL = frozenset({"completed", "busy", "no-answer", "failed", "canceled"})


@dataclass
class DialConfig:
    """Outbound calls through Twilio, the same settings as Daily's. ``from_env`` reads
    ``TWILIO_ACCOUNT_SID`` and ``TWILIO_AUTH_TOKEN`` (the token also checks every Twilio
    request's signature), ``TWILIO_PHONE_NUMBER`` (calls go out from it),
    ``CF_PHONE_ALLOW`` (comma-separated number prefixes, ``+1,+44``, that calls and
    transfers may go to; unset allows any) and ``CF_PHONE_MAX_CALL_S`` (the longest call,
    default 3600)."""

    account_sid: str
    auth_token: str
    from_number: str
    allow: tuple[str, ...] = ()
    max_call_s: int = MAX_CALL_S

    @classmethod
    def from_env(cls, environ: Any = None) -> DialConfig | None:
        env = os.environ if environ is None else environ
        sid, token = env.get("TWILIO_ACCOUNT_SID", ""), env.get("TWILIO_AUTH_TOKEN", "")
        from_number = env.get("TWILIO_PHONE_NUMBER", "").strip()
        if not (sid and token and E164.match(from_number)):
            return None
        allow = tuple(
            a.strip() for a in env.get("CF_PHONE_ALLOW", "").split(",") if a.strip()
        )
        return cls(
            account_sid=sid,
            auth_token=token,
            from_number=from_number,
            allow=allow,
            max_call_s=int(env.get("CF_PHONE_MAX_CALL_S", "") or MAX_CALL_S),
        )

    def allows(self, number: str) -> bool:
        return not self.allow or any(number.startswith(p) for p in self.allow)

    def twilio_rest(self) -> TwilioREST:
        return TwilioREST(self.account_sid, auth_token=self.auth_token)


def twilio_from_env(environ: Any = None) -> TwilioREST | None:
    """Twilio for hanging up incoming calls: no ``TWILIO_PHONE_NUMBER`` needed."""
    env = os.environ if environ is None else environ
    sid, token = env.get("TWILIO_ACCOUNT_SID", ""), env.get("TWILIO_AUTH_TOKEN", "")
    return TwilioREST(sid, auth_token=token) if sid and token else None


class DialRefused(Exception):
    """An outbound call was not placed; ``status`` is the HTTP status to answer with."""

    def __init__(self, reason: str, status: int = 403) -> None:
        super().__init__(reason)
        self.status = status


@dataclass
class _Dial:
    id: str
    number: str
    metadata: str
    t: Any
    held: Reservation | None
    track: dict[str, str] = field(default_factory=dict)
    sid: str = ""  # Twilio CallSid of the call we created: the leg to Cloudflare
    customer_sid: str = ""  # the customer's leg, the <Dial> child, once it answers
    call_id: str = ""  # Cloudflare callId, once bridged
    # bridging -> taken -> calling -> talking -> done
    state: str = "bridging"
    timer: asyncio.Task[None] | None = None
    twilio_done: bool = False
    transferred: bool = False
    picked_up: asyncio.Event = field(default_factory=asyncio.Event)
    gone: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def waiting(self) -> bool:
        """Not talking yet: no answer, a hang-up or a timeout lets it go."""
        return self.state in ("bridging", "taken", "calling")


class DialControl:
    """An outbound call's controls (``runner.CallControl``): Twilio holds the customer's leg."""

    def __init__(self, line: PhoneLine, d: _Dial) -> None:
        self.line, self.d = line, d

    async def transfer(self, to: str) -> None:
        """New TwiML on the customer's leg: it leaves the <Dial> (whose action then hangs
        up the Cloudflare leg, so the agent's call ends) and Twilio dials ``to``."""
        target = transfer_target(to)
        cfg = self.line.dial_config
        if not target.startswith("sip:") and (cfg is None or not cfg.allows(target)):
            raise PermissionError(f"{target} is not in CF_PHONE_ALLOW")
        if not self.d.customer_sid:
            raise RuntimeError("the customer has not answered yet")
        self.d.transferred = True
        self.line.transfers[self.d.id] = self.d.customer_sid
        await self.line.twilio.update_call(
            self.d.customer_sid,
            twiml=transfer_twiml(
                target,
                self.line._url(TWIML_PATH, self.d, step="transferred"),
                timeout_s=TRANSFER_RING_S,
            ),
        )

    async def hangup(self) -> None:
        await self.line.hangup_dial(self.d)

    async def send_dtmf(self, digits: str) -> None:
        raise NotImplementedError("Cloudflare SIP does not carry keypad digits")

    async def sip_participant(self, call_to: str) -> str:
        to = call_to.strip().removeprefix("tel:")
        if to != self.d.number:
            raise ValueError(
                "on the Cloudflare transport a phone call has one phone participant: place "
                "calls with `dial` (or POST " + DIAL_PATH + "), and the job gets the "
                "answered call"
            )
        return self.d.call_id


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
        dial_config: DialConfig | None = None,
        twilio: Any = None,
        public_url: str = "",
    ) -> None:
        """``shared``: the webhook reaches many boxes through one address (``BOX_URL`` differs
        from ``PUBLIC_URL``). A full box then answers the webhook 503, so Cloudflare retries
        it and another box can take the call, and each box watches its own calls end."""
        self.runner = runner
        self.shared = shared
        self.dispatch: Any = None  # shipvoice.anysfu.dispatch, set once it runs
        self.sfu = sfu
        self.adapters = adapters
        self.app_id = app_id
        self.config = config
        self.calls: dict[
            str, PhoneTransport | WebRTCPhoneTransport
        ] = {}  # Cloudflare callId -> transport
        self._seen: collections.OrderedDict[str, None] = collections.OrderedDict()
        self._connected: dict[str, asyncio.Event] = {}
        # Cloudflare callId -> the caller's Twilio CallSid, for calls the agent may end
        self._legs: dict[str, str] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        # outbound calls (see ``dial``)
        self.dial_config = dial_config
        self.twilio = twilio
        self.public_url = public_url.rstrip("/")
        self.dials: dict[str, _Dial] = {}  # dial id -> call, from dial() until it ends
        # dial id -> the customer's CallSid, from a transfer until Twilio says how it went
        self.transfers: dict[str, str] = {}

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
        destination = str(event.get("destination") or "")
        if kind == "sip.incoming_call" and destination.startswith(OUT_PREFIX):
            d = self.dials.get(destination[len(OUT_PREFIX) :])
            if d is None or d.state != "bridging":
                logger.warning(
                    "sip %s: outbound id %s is %s, rejected",
                    call_id[:8],
                    destination[len(OUT_PREFIX) :][:8],
                    "unknown" if d is None else f"already {d.state}",
                )
                self._spawn(self._reject(call_id, 404, "Not Found"))
            else:
                d.state = "taken"
                d.t.mark("webhook")
                self._spawn(self._answer(call_id, d.held, dial=d))
        elif kind == "sip.incoming_call":
            try:
                held = await self.runner.capacity.reserve(call_id)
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
                leg = twilio_leg(destination)
                if self.dispatch is not None and not await self.dispatch.own(
                    call_id, "in", **({"sid": leg} if leg else {})
                ):
                    held.release()  # the same event, sent twice: another worker has it
                    return web.Response(status=204)
                if leg:
                    self._legs[call_id] = leg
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

    async def _reject(self, call_id: str, code: int, reason: str) -> None:
        with contextlib.suppress(CloudflareError):
            await self.sfu.sip_reject(call_id, code, reason)

    async def _turn_away(self, call_id: str, reason: str) -> None:
        logger.warning("sip %s: turned away, %s", call_id[:8], reason)
        with contextlib.suppress(CloudflareError):
            await self.sfu.sip_reject(call_id, 503, "Service Unavailable")

    async def _answer(
        self, call_id: str, held: Reservation | None = None, dial: _Dial | None = None
    ) -> None:
        t: Any
        if dial is not None:
            t = dial.t
            t.sip_call_id = call_id
            dial.call_id = call_id
            dial.held = None  # this call's place is ours now
            if self.dispatch is not None:
                await self.dispatch.note(dial.id, alias=call_id)
        else:
            t = (
                WebRTCPhoneTransport(self.sfu, call_id)
                if isinstance(self.adapters, CloudflareWebRTC)
                else PhoneTransport(self.sfu, call_id, law=self.config.law)
            )
            self.adapters.track(t)
        self.calls[call_id] = t
        try:
            # 1. the agent's track, and who is calling, at the same time (an outbound call
            # made its track before ringing, and knows whom it called)
            if dial is not None:
                agent_session = dial.track["sessionId"]
                track = dial.track["trackName"]
                caller = self._dial_caller(call_id, dial)
            elif isinstance(t, WebRTCPhoneTransport):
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
            if dial is None:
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
                    await self._hang_up(call_id, "agent_error")
                else:
                    await self.sfu.sip_reject(call_id, 480, "Temporarily Unavailable")
            await t.aclose()
            self._forget(call_id)
            if held is not None:
                held.release()
            if dial is not None:
                await self._finish_dial(dial, "could not answer")
            return
        logger.info(
            "sip %s: answered %s (to %s), setup_ms=%s",
            call_id[:8],
            # an outbound call logs its dial id, not the number it rang
            f"dial {dial.id[:8]}"
            if dial is not None
            else caller.attributes.get("sip.phoneNumber", "unknown caller"),
            caller.attributes.get("sip.trunkPhoneNumber", "?"),
            t.setup_ms(),
        )
        if dial is not None:
            # The audio path is open both ways, but the agent does not run (so hears and
            # says nothing: no ringback reaches it) until the customer picks up.
            if not await self._wait_pickup(dial, t):
                with contextlib.suppress(CloudflareError):
                    if not t.sip_ended.is_set():
                        await self.sfu.sip_terminate(call_id, "agent_hangup")
                await t.aclose()
                self._forget(call_id)
                if held is not None:
                    held.release()
                await self._finish_dial(dial, "not picked up")
                return
        # 4. the entrypoint; 5. hang up when it ends
        if held is not None:
            held.release()  # run_call counts the call from here
        watch = asyncio.create_task(self._watch(call_id, t)) if self.shared else None
        try:
            if dial is not None:
                await self.runner.run_call(
                    f"sip-{t.id}",
                    t,
                    caller=caller,
                    metadata=dial.metadata,
                    control=DialControl(self, dial),
                )
            else:
                await self.runner.run_call(f"sip-{t.id}", t, caller=caller)
        finally:
            if watch is not None:
                watch.cancel()
            if not t.sip_ended.is_set():
                await self._hang_up(call_id)
            self._forget(call_id)
            if dial is not None:
                await self._finish_dial(dial, "ended")
            logger.info(
                "sip %s: ended, law=%s setup_ms=%s stats=%s",
                call_id[:8],
                t.law,
                t.setup_ms(),
                json.dumps(t.stats.as_dict()),
            )

    async def _hang_up(self, call_id: str, reason: str = "agent_hangup") -> None:
        """End a call on Cloudflare, and an incoming one on Twilio too. Cloudflare's hang-up
        may not reach the provider (a known issue in its beta), which leaves the caller on a
        silent line for about a minute."""
        leg = self._legs.pop(call_id, "")
        with contextlib.suppress(CloudflareError):
            await self.sfu.sip_terminate(call_id, reason)
        if leg and self.twilio is not None:
            try:
                await self.twilio.update_call(leg, status="completed")
            except Exception as e:  # already over: fine
                logger.info("sip %s: Twilio completed: %s", call_id[:8], e)

    async def end_call(self, call_id: str) -> None:
        """End an incoming call now, then its job: the caller does not wait for the job."""
        t = self.calls[call_id]
        if not t.sip_ended.is_set():
            t.sip_ended.set()
            await self._hang_up(call_id)
        await t.aclose()

    # outbound calls -------------------------------------------------------------------------
    #
    # Cloudflare SIP only receives calls, so Twilio places them, agent first: dial() makes
    # the agent's track and asks Twilio to call this SIP address with
    # ``destination=out-<dial id>``. The webhook matches that id to the waiting dial and
    # answers with the track. Twilio then asks for the leg's TwiML (step=bridged), which
    # dials the customer; when Twilio reports the customer's leg in progress, the agent
    # starts. Every Twilio request is signed: one with a bad signature changes nothing.

    async def dial(self, number: str, metadata: Any = None) -> _Dial:
        """Ring ``number`` from ``TWILIO_PHONE_NUMBER``; the job starts when they answer.

        ``metadata`` becomes the job's metadata: a dict is merged into
        ``{"phone_number": number}``, a string is used as it is (as on Daily). Raises
        ``DialRefused`` or ``Full``."""
        cfg = self.dial_config
        if cfg is None or self.twilio is None:
            raise DialRefused(
                "calling out needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and "
                "TWILIO_PHONE_NUMBER",
                503,
            )
        if self.shared and self.dispatch is None:
            raise DialRefused(
                "calling out works on one server only: Cloudflare's webhook must reach the "
                "server that dialed (unset BOX_URL, or set SHIPVOICE_DISPATCH_URL)",
                503,
            )
        if not (self.config.twiml_token and self.config.password and self.public_url):
            raise DialRefused(
                "calling out needs CF_SIP_TWIML_TOKEN, CF_SIP_PASSWORD and a public URL",
                503,
            )
        number = number.strip().removeprefix("tel:")
        if not E164.match(number):
            raise DialRefused(f"not a +<country><number> phone number: {number!r}", 400)
        if not cfg.allows(number):
            raise DialRefused(f"{number} is not in CF_PHONE_ALLOW", 403)
        if isinstance(metadata, str) and metadata:
            meta = metadata
        else:
            meta = json.dumps({"phone_number": number, **(metadata or {})})
        held = await self.runner.capacity.reserve(
            outgoing=True
        )  # Full goes to the caller
        t: Any = (
            WebRTCPhoneTransport(self.sfu, "")
            if isinstance(self.adapters, CloudflareWebRTC)
            else PhoneTransport(self.sfu, "", law=self.config.law)
        )
        t.marks = {"dial": time.monotonic()}
        t.mark_first_audio()
        # the customer has picked up and is waiting: no dead air before the first word
        t.audio_output.trim_lead_silence()
        self.adapters.track(t)
        # 128 random bits, and only good while this call waits for its next step
        d = _Dial(
            id=secrets.token_hex(16), number=number, metadata=meta, t=t, held=held
        )
        self.dials[d.id] = d
        if self.dispatch is not None:
            await self.dispatch.own(d.id, "out")
        try:
            # the agent's track first, so the customer hears it from the first frame
            if isinstance(t, WebRTCPhoneTransport):
                agent = await t.publish()
                d.track = {
                    "sessionId": agent["sessionId"],
                    "trackName": agent["trackName"],
                }
            else:
                track = f"agent-{t.id}"
                ingest_id, session = await self.sfu.adapter_ingest(
                    track, self.adapters.endpoint(t, "out")
                )
                t.adapters.append(ingest_id)
                d.track = {"sessionId": session, "trackName": track}
            t.mark("prepared")
            # Twilio calls the SIP address first; its TwiML then dials the customer
            d.sid = await self.twilio.create_call(
                to=self._sip_target(d),
                from_=cfg.from_number,
                url=self._url(TWIML_PATH, d, step="bridged"),
                timeout_s=BRIDGE_TIMEOUT_S,
                time_limit_s=cfg.max_call_s + RING_S + BRIDGE_TIMEOUT_S,
                status_callback=self._url(STATUS_PATH, d, leg="bridge"),
                sip_auth_username=self.config.username,
                sip_auth_password=self.config.password,
            )
        except BaseException as e:
            logger.error("dial %s: could not start: %s", d.id[:8], e)
            await self._finish_dial(d, "could not start")
            raise
        t.mark("bridging")
        if self.dispatch is not None:
            await self.dispatch.note(d.id, sid=d.sid)
        d.timer = asyncio.create_task(
            self._dial_timeout(d, BRIDGE_TIMEOUT_S + RING_S + ANSWER_GRACE_S)
        )
        logger.info("dial %s: call %s, bridging, then ringing", d.id[:8], d.sid[:12])
        return d

    async def dial_request(self, request: web.Request) -> web.Response:
        """``POST /sip/dial/<CF_SIP_TWIML_TOKEN>`` with ``{"phone_number": "+1...",
        "metadata": ...}``: place a call (Daily's ``dial`` request, same body and answer)."""
        token = request.match_info.get("token", "")
        if not (
            self.config.twiml_token
            and hmac.compare_digest(token, self.config.twiml_token)
        ):
            raise web.HTTPNotFound()
        try:
            body = await request.json()
            number = str(body["phone_number"])
        except Exception:
            return web.json_response(
                {"error": 'send {"phone_number": "+1..."}'}, status=400
            )
        try:
            d = await self.dial(number, body.get("metadata"))
        except Full as e:
            return self.runner.capacity.full_response(e.reason)
        except DialRefused as e:
            return web.json_response({"error": str(e)}, status=e.status)
        except Exception as e:
            logger.error("dial: could not place the call: %s", e)
            return web.json_response(
                {"error": f"could not place the call: {e}"}, status=502
            )
        return web.json_response({"call_sid": d.sid, "dial": d.id, "to": d.number})

    def _url(self, path: str, d: _Dial, **query: str) -> str:
        q = "".join(f"&{k}={v}" for k, v in query.items())
        return f"{self.public_url}{path}/{self.config.twiml_token}?dial={d.id}{q}"

    def _sip_target(self, d: _Dial) -> str:
        uri = self.config.sip_uri.replace("sips:", "sip:", 1)
        if "transport=tls" not in uri:
            uri += ";transport=tls"
        return f"{uri};destination={OUT_PREFIX}{d.id}"

    def check_twilio(self, request: web.Request, params: dict[str, str]) -> bool:
        """Twilio's ``X-Twilio-Signature`` on a request about an outbound call: it signs
        the URL it was given, which ``dial`` built on the public URL."""
        cfg = self.dial_config
        if cfg is None or request.method != "POST":
            return False
        want = twilio_signature(
            self.public_url + request.path_qs, params, cfg.auth_token
        )
        return hmac.compare_digest(want, request.headers.get("X-Twilio-Signature", ""))

    async def _wait_pickup(self, d: _Dial, t: Any) -> bool:
        """Wait, bridged, until the customer answers. False if they never do (no answer,
        busy, failed, a hang-up on either side, or the timeout)."""
        waits = [
            asyncio.create_task(e.wait()) for e in (d.picked_up, d.gone, t.sip_ended)
        ]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waits:
                w.cancel()
        return d.picked_up.is_set() and not d.gone.is_set() and not t.sip_ended.is_set()

    def _customer_twiml(self, d: _Dial) -> str:
        """The bridged Cloudflare leg dials the customer."""
        cfg = self.dial_config
        assert cfg is not None
        action = self._url(TWIML_PATH, d, step="result")
        status = self._url(STATUS_PATH, d, leg="customer")
        return (
            '<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Dial answerOnBridge="true" callerId={quoteattr(cfg.from_number)}'
            f' timeout="{RING_S}" timeLimit="{cfg.max_call_s}"'
            f' action={quoteattr(action)} method="POST">'
            '<Number statusCallbackEvent="answered completed"'
            f' statusCallback={quoteattr(status)} statusCallbackMethod="POST">'
            f"{escape(d.number)}</Number></Dial></Response>"
        )

    def twiml_for_dial(
        self, dial_id: str, step: str, form: dict[str, str]
    ) -> str | None:
        """The TwiML for an outbound call's leg to Cloudflare, or None (hang up).

        ``step=bridged``: Cloudflare answered, dial the customer (once). ``step=result``:
        that <Dial> ended, with ``DialCallStatus``."""
        if step == "transferred":
            return self._transfer_result(dial_id, form)
        d = self.dials.get(dial_id)
        if d is None or form.get("CallSid") != d.sid:
            logger.warning("dial %s: TwiML for an unknown call", dial_id[:8])
            return None
        if step == "bridged":
            if d.state != "taken":
                logger.warning("dial %s: bridged TwiML while %s", d.id[:8], d.state)
                return None
            d.state = "calling"
            d.t.mark("bridged")
            logger.info("dial %s: bridged, ringing the customer", d.id[:8])
            return self._customer_twiml(d)
        if step == "result":
            status = form.get("DialCallStatus", "") or "ended"
            logger.info("dial %s: customer leg %s", d.id[:8], status)
            self._spawn(self._dial_over(d, status))
        return None  # hang up the Cloudflare leg

    def _transfer_result(self, dial_id: str, form: dict[str, str]) -> str | None:
        """The transfer's ``<Dial action>``, on the customer's leg: answered, it ends
        quietly; no answer, busy or failed, the customer hears why before it hangs up."""
        sid = self.transfers.get(dial_id)
        if not sid or form.get("CallSid") != sid:
            logger.warning("dial %s: transfer result for an unknown call", dial_id[:8])
            return None
        del self.transfers[dial_id]
        status = form.get("DialCallStatus", "")
        logger.info("dial %s: transfer %s", dial_id[:8], status or "ended")
        return None if status == "completed" else _NOBODY

    async def dial_status(self, dial_id: str, leg: str, form: dict[str, str]) -> None:
        """Twilio's status callbacks. The customer's leg reports answered (the agent
        starts, once) and completed; the leg to Cloudflare reports its final status: let
        go of a call that never connected, and end the Cloudflare side of one that did."""
        d = self.dials.get(dial_id)
        status, sid = form.get("CallStatus", ""), form.get("CallSid", "")
        if d is None:
            return
        if leg == "customer":
            if form.get("ParentCallSid") != d.sid:
                return
            if status == "in-progress" and d.state == "calling":
                d.customer_sid = sid
                d.state = "talking"
                d.t.mark("answered")
                logger.info("dial %s: picked up", d.id[:8])
                d.picked_up.set()
            return  # its end comes as the <Dial> action
        if leg != "bridge" or sid != d.sid or status not in _TERMINAL:
            return
        d.twilio_done = True
        logger.info("dial %s: Twilio says %s (%s)", d.id[:8], status, d.state)
        if d.waiting:
            await self._finish_dial(d, status)
        elif d.call_id and not d.t.sip_ended.is_set():
            with contextlib.suppress(CloudflareError):
                await self.sfu.sip_terminate(d.call_id, "agent_hangup")

    async def _dial_over(self, d: _Dial, status: str) -> None:
        """The customer's leg ended (never answered, hung up, or moved by a transfer). The
        <Dial> action hangs up the Cloudflare leg on Twilio; end it on Cloudflare too, so
        the agent stops."""
        if d.waiting:
            await self._finish_dial(d, status)
        if d.call_id and not d.t.sip_ended.is_set():
            with contextlib.suppress(CloudflareError):
                await self.sfu.sip_terminate(d.call_id, "agent_hangup")

    async def _dial_timeout(self, d: _Dial, after: float) -> None:
        await asyncio.sleep(after)
        if d.waiting:
            logger.warning("dial %s: no answer in %.0f s, giving up", d.id[:8], after)
            await self._finish_dial(d, "timeout")

    async def hangup_dial(self, d: _Dial) -> None:
        """End an outbound call on both sides: Cloudflare and Twilio."""
        if d.call_id and not d.t.sip_ended.is_set():
            with contextlib.suppress(CloudflareError):
                await self.sfu.sip_terminate(d.call_id, "agent_hangup")
        await self._end_twilio(d)
        if d.waiting:
            await self._finish_dial(d, "hung up")
        await d.t.aclose()

    async def _end_twilio(self, d: _Dial) -> None:
        """Hang up the leg we created. Twilio cancels it if it is still ringing Cloudflare
        ("canceled") and ends it if it is up ("completed"); the customer's <Dial> ends with
        it. After a transfer the customer's leg is theirs: leave it."""
        if not d.sid or d.twilio_done or d.transferred or self.twilio is None:
            return
        d.twilio_done = True
        for status in ("canceled", "completed") if d.waiting else ("completed",):
            try:
                await self.twilio.update_call(d.sid, status=status)
            except Exception as e:  # already over, or not in that state: fine
                logger.info("dial %s: Twilio %s: %s", d.id[:8], status, e)

    async def _finish_dial(self, d: _Dial, why: str) -> None:
        if d.state == "done":
            return
        d.gone.set()
        if d.timer is not None and d.timer is not asyncio.current_task():
            d.timer.cancel()
        await self._end_twilio(d)
        d.state = "done"
        self.dials.pop(d.id, None)
        if d.held is not None:
            d.held.release()
            d.held = None
        if self.dispatch is not None:
            # after a transfer, Twilio still comes back to say how it went
            moved = d.id in self.transfers and self.dial_config is not None
            keep = self.dial_config.max_call_s if moved else 0
            await self.dispatch.disown(d.id, findable_s=keep)
        if not d.call_id:  # never bridged: its transport never ran
            await d.t.aclose()
        logger.info(
            "dial %s: done (%s), setup_ms=%s", d.id[:8], why, json.dumps(d.t.setup_ms())
        )

    def _dial_caller(self, call_id: str, d: _Dial) -> Caller:
        """The customer as Daily's outbound calls show one."""
        attrs = {
            "sip.callID": call_id,
            "sip.callStatus": "active",
            "sip.phoneNumber": d.number,
        }
        if self.dial_config is not None:
            attrs["sip.trunkPhoneNumber"] = self.dial_config.from_number
        return Caller(
            identity=f"sip_{d.number}",
            name=f"Phone {d.number}",
            kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
            attributes=attrs,
        )

    def _forget(self, call_id: str) -> None:
        self.calls.pop(call_id, None)
        self._legs.pop(call_id, None)
        self._connected.pop(call_id, None)
        if self.dispatch is not None:
            self._spawn(self.dispatch.disown(call_id))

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
        """Live numbers for each call. Never what was said: the text of each turn is left out."""
        out: dict[str, Any] = {}
        for cid, t in self.calls.items():
            data = t.stats.as_dict()
            turns = data.get("turns", {})
            turns["turns"] = [
                {k: v for k, v in turn.items() if k != "text"}
                for turn in turns.get("turns", [])
            ]
            out[cid] = {"setup_ms": t.setup_ms(), "law": t.law, **data}
        return out

    async def drop_dials(self) -> None:
        """Hang up every outbound call (the server is stopping): on Twilio, so no phone
        keeps ringing or stays connected to nobody, and on Cloudflare."""
        for d in list(self.dials.values()):
            await self.hangup_dial(d)

    async def aclose(self) -> None:
        await self.drop_dials()
        await asyncio.gather(*(self.end_call(c) for c in list(self.calls)))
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


def _check_token(request: web.Request, config: PhoneConfig) -> None:
    token = request.match_info.get("token", "")
    if not (config.twiml_token and config.password) or not hmac.compare_digest(
        token, config.twiml_token
    ):
        raise web.HTTPNotFound()


_HANGUP = '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'
_NOBODY = (
    '<?xml version="1.0" encoding="UTF-8"?><Response>'
    "<Say>Sorry, nobody is available right now.</Say><Hangup/></Response>"
)


async def twiml(
    request: web.Request, config: PhoneConfig, line: PhoneLine | None = None
) -> web.Response:
    """Twilio's voice URL for a number: answer with ``<Dial><Sip>`` to the SIP address.

    Served at ``/sip/twiml/<CF_SIP_TWIML_TOKEN>``; the token keeps the SIP password in the
    response away from anyone who doesn't know it. With ``?dial=<id>`` it is a step of an
    outbound call (see ``PhoneLine.dial``): Twilio must sign it, and an unknown, used or
    unsigned one hangs up.
    """
    _check_token(request, config)
    params = {
        k: str(v)
        for k, v in (
            await request.post() if request.method == "POST" else request.query
        ).items()
    }
    dial_id = request.query.get("dial", "")
    if dial_id:
        body = None
        if line is not None and line.check_twilio(request, params):
            body = line.twiml_for_dial(dial_id, request.query.get("step", ""), params)
        elif line is not None:
            logger.warning("twilio: bad signature on dial %s, hung up", dial_id[:8])
        return web.Response(text=body or _HANGUP, content_type="text/xml")
    to, sid = re.sub(r"\D", "", params.get("To", "")), params.get("CallSid", "")
    logger.info("twilio: call %s -> Cloudflare SIP", sid[:12])
    if line is not None and line.twilio is not None and _CALL_SID.fullmatch(sid):
        to += "." + sid  # comes back in the webhook: see twilio_leg
    body = dial_sip_twiml(config.sip_uri, config.username, config.password, to)
    return web.Response(text=body, content_type="text/xml")


async def twilio_status(
    request: web.Request, config: PhoneConfig, line: PhoneLine | None
) -> web.Response:
    """Twilio's status callbacks of an outbound call: ``/sip/status/<token>?dial=``."""
    _check_token(request, config)
    params = {k: str(v) for k, v in (await request.post()).items()}
    if line is None or not line.check_twilio(request, params):
        logger.warning("twilio: bad signature on a status callback, rejected")
        raise web.HTTPForbidden()
    await line.dial_status(
        request.query.get("dial", ""), request.query.get("leg", ""), params
    )
    return web.Response(status=204)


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
    settle_s: float = 0.0,
) -> dict[str, str]:
    """Create (or reuse) the Cloudflare SIP dial-in address and save it to ``env_path``.

    Prints the SIP URI and where the secrets went; never prints a secret. Returns what it
    wrote to the .env file. With ``settle_s``, waits that long after creating a new address
    (it is saved first), since a new address can turn calls away for a while.
    """
    env = os.environ if environ is None else environ
    webhook = (public_url or "https://placeholder.invalid").rstrip("/") + WEBHOOK_PATH
    saved: dict[str, str] = {}
    created = False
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
        created = True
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
    if created and settle_s:
        out(
            f"A new SIP address can turn calls away for a while: waiting {settle_s:.0f} s "
            "so the first call gets through (it is saved, so Ctrl-C is safe)."
        )
        await asyncio.sleep(settle_s)
        out("The SIP address should take calls now.")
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
    (this one also passes the dialed number to the agent as sip.trunkPhoneNumber and, with
    TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN set, hangs up the caller when the agent does)

  Telnyx or another provider: send calls to the SIP URI with those credentials.

Then run the agent as usual (start or dev); it answers browser and phone calls.
"""

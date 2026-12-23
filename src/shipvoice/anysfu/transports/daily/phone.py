"""Phone calls on the Daily transport: a Twilio number's calls through Daily SIP dial-in.

The number's voice URL points at this server. Per call, before Twilio connects it:

1. create a private Daily room with SIP dial-in on Daily's own SIP provider
2. join it as the agent and wait for ``dialin-ready``: the room's SIP address can take a call
3. answer Twilio with ``<Dial><Sip>`` to that address; the caller joins the room
4. run the entrypoint once, with the caller as a SIP participant (``sip.phoneNumber`` from
   Twilio's From, ``sip.trunkPhoneNumber`` from its To)
5. when the call ends, leave the room and delete it

Each call gets its own room and its own seat for the agent, so calls run side by side.
Keypad digits reach the job as ``sip_dtmf_received`` on ``ctx.room``, as with LiveKit SIP.

    phone -> Twilio number -> voice URL (this server) -> Daily room per call (SIP dial-in)
          -> caller is a participant -> DailyTransport -> AgentSession

The job's phone controls work on the call (see ``runner.CallControl``):

- transfer (``ctx.transfer_sip_participant``): Daily sends a SIP REFER back to Twilio, whose
  ``<Dial referUrl>`` asks this server what to do; it answers ``<Dial>`` to the target and
  Daily leaves the call. If the REFER can't be sent, Twilio's REST API moves the call.
- hang up (``ctx.delete_room``): the agent leaves and the room is deleted, which ends it.
- keypad digits out (``publish_dtmf``): Daily's ``send_dtmf`` on the caller's session.

Calling out (``dial``, with Twilio REST credentials): the room is made and the agent waits in
it first, then Twilio rings the number from ``TWILIO_PHONE_NUMBER``; when they answer, the
same ``<Dial><Sip>`` brings them into the room and the job starts, with
``ctx.job.metadata`` ``{"phone_number": ...}`` as a LiveKit dispatch would set it. An agent
that calls ``ctx.add_sip_participant`` / ``create_sip_participant`` for that number gets the
answered call. ``DAILY_PHONE_ALLOW`` limits the numbers called and transferred to.

Docs: https://docs.daily.co/docs/guides/features/dial-in-dial-out/sip,
https://docs.daily.co/docs/guides/features/dial-in-dial-out/transfers,
https://www.twilio.com/docs/voice/api/refer-to-twilio
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from aiohttp import web
from livekit import rtc

from shipvoice.anysfu._core.capacity import RETRY_AFTER_S, Full, Reservation
from shipvoice.anysfu._core.runner import Caller, CallRunner
from shipvoice.anysfu._core.serve import update_env_file

from .api import DailyREST
from .transport import DailyBot, DailyTransport
from .twilio import TwilioREST

logger = logging.getLogger("shipvoice.anysfu.daily.phone")

VOICE_PATH = "/daily/twilio/voice"
REFER_PATH = "/daily/twilio/refer"
DIAL_PATH = "/daily/twilio/dial"
TRANSFER_DONE_PATH = "/daily/twilio/transfer-done"
READY_TIMEOUT_S = 8.0  # Twilio waits 15 s for a voice URL to answer
NO_SHOW_S = 60.0  # a room nobody dialed into is deleted after this
ROOM_TTL_S = (
    3600  # the longest phone call, unless DAILY_PHONE_MAX_CALL_S says otherwise
)
RING_S = 30  # how long an outgoing call rings
E164 = re.compile(r"^\+[1-9]\d{6,14}$")

_SORRY = (
    '<?xml version="1.0" encoding="UTF-8"?><Response>'
    "<Say>Sorry, the agent is not available right now.</Say><Hangup/></Response>"
)


@dataclass
class PhoneConfig:
    """``from_env`` reads:

    - ``DAILY_PHONE_TOKEN``: turns phone calls on; part of every URL Twilio and ``dial`` use
    - ``TWILIO_AUTH_TOKEN``: if set, Twilio's ``X-Twilio-Signature`` is checked
    - ``TWILIO_ACCOUNT_SID`` (with the auth token, or ``TWILIO_API_KEY`` and
      ``TWILIO_API_SECRET``) and ``TWILIO_PHONE_NUMBER``: calling out, and moving a call
      when a transfer can't go by SIP REFER
    - ``DAILY_PHONE_ALLOW``: comma-separated number prefixes (``+1,+44``) that calls and
      transfers may go to; unset allows any
    - ``DAILY_PHONE_MAX_CALL_S``: the longest call, in seconds (default 3600)
    """

    token: str
    twilio_auth_token: str = ""
    twilio_account_sid: str = ""
    twilio_api_key: str = ""
    twilio_api_secret: str = ""
    twilio_phone_number: str = ""
    allow: tuple[str, ...] = ()
    max_call_s: int = ROOM_TTL_S

    @classmethod
    def from_env(cls, environ: Any = None) -> PhoneConfig | None:
        env = os.environ if environ is None else environ
        token = env.get("DAILY_PHONE_TOKEN", "")
        if not token:
            return None
        allow = tuple(
            a.strip() for a in env.get("DAILY_PHONE_ALLOW", "").split(",") if a.strip()
        )
        return cls(
            token=token,
            twilio_auth_token=env.get("TWILIO_AUTH_TOKEN", ""),
            twilio_account_sid=env.get("TWILIO_ACCOUNT_SID", ""),
            twilio_api_key=env.get("TWILIO_API_KEY", ""),
            twilio_api_secret=env.get("TWILIO_API_SECRET", ""),
            twilio_phone_number=env.get("TWILIO_PHONE_NUMBER", ""),
            allow=allow,
            max_call_s=int(env.get("DAILY_PHONE_MAX_CALL_S", "") or ROOM_TTL_S),
        )

    def twilio_rest(self) -> TwilioREST | None:
        """A REST client when the credentials are set, else None."""
        has_secret = self.twilio_auth_token or (
            self.twilio_api_key and self.twilio_api_secret
        )
        if not (self.twilio_account_sid and has_secret):
            return None
        return TwilioREST(
            self.twilio_account_sid,
            auth_token=self.twilio_auth_token,
            api_key=self.twilio_api_key,
            api_secret=self.twilio_api_secret,
        )

    def allows(self, number: str) -> bool:
        return not self.allow or any(number.startswith(p) for p in self.allow)


# -- Twilio ------------------------------------------------------------------------------------


def twilio_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Twilio's ``X-Twilio-Signature`` for a form POST: HMAC-SHA1 over the full URL followed
    by each parameter name and value, sorted by name, base64-encoded."""
    data = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def caller_from_twilio(params: dict[str, str]) -> Caller:
    """The caller as LiveKit SIP shows one: kind SIP, identity ``sip_<number>``, with
    ``sip.phoneNumber``, ``sip.trunkPhoneNumber`` and ``sip.callID`` attributes.

    On a call the agent placed (``Direction`` ``outbound-api``) the other party is ``To``."""
    number, to, sid = (
        params.get("From", ""),
        params.get("To", ""),
        params.get("CallSid", ""),
    )
    if params.get("Direction", "").startswith("outbound"):
        number, to = to, number
    attrs = {"sip.callStatus": "active"}
    if sid:
        attrs["sip.callID"] = sid
    if number:
        attrs["sip.phoneNumber"] = number
    if to:
        attrs["sip.trunkPhoneNumber"] = to
    who = number or sid[:8] or "unknown"
    return Caller(
        identity=f"sip_{who}",
        name=f"Phone {who}",
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
        attributes=attrs,
    )


def dial_twiml(sip_endpoint: str, refer_url: str = "") -> str:
    """TwiML that sends the call to a Daily room's SIP address. With ``refer_url``, Twilio
    asks that URL what to do when Daily transfers the call (SIP REFER)."""
    uri = sip_endpoint if sip_endpoint.startswith("sip:") else f"sip:{sip_endpoint}"
    refer = f' referUrl="{escape(refer_url)}"' if refer_url else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Response><Dial answerOnBridge="true"{refer}>'
        f"<Sip>{escape(uri)}</Sip></Dial></Response>"
    )


def transfer_target(to: str) -> str:
    """``+1...``, ``tel:+1...`` or ``sip:...`` as a phone number or a SIP URI; raises
    ValueError for anything else."""
    to = to.strip()
    if to.startswith("tel:"):
        to = to[4:]
    if E164.match(to) or to.startswith("sip:"):
        return to
    raise ValueError(
        f"transfer target must be +<country><number>, tel: or sip:, not {to!r}"
    )


def transfer_twiml(target: str, action_url: str = "") -> str:
    """TwiML that connects the call to ``target`` (a number or a SIP URI). With
    ``action_url``, Twilio reports how the transfer went there when it ends."""
    noun = "Sip" if target.startswith("sip:") else "Number"
    action = f' action="{escape(action_url)}"' if action_url else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Response><Dial{action}>'
        f"<{noun}>{escape(target)}</{noun}></Dial></Response>"
    )


_NOT_ANSWERED = (
    '<?xml version="1.0" encoding="UTF-8"?><Response>'
    "<Say>Sorry, they didn't answer. Please call again later.</Say><Hangup/></Response>"
)
_DONE = '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


def refer_target(refer_to: str) -> str:
    """The target in Twilio's ``ReferTransferTarget`` (``<sip:+1555...@host;...>``): the
    number when the user part is one, else the SIP URI."""
    m = re.search(r"sip:([^@;>?\s]+)@([^;>?\s]+)", refer_to)
    if not m:
        return refer_to.strip("<> ")
    user, host = m.groups()
    return user if E164.match(user) else f"sip:{user}@{host}"


# -- the phone line ----------------------------------------------------------------------------


@dataclass
class PhoneCall:
    sid: str  # Twilio's CallSid of the phone leg ("" until Twilio has it, for an outgoing call)
    room: str
    sip_endpoint: str
    bot: DailyBot
    caller: Caller
    started: float
    done: asyncio.Event
    job: asyncio.Task[None] | None = None
    number: str = ""  # the other party's number
    outbound: bool = False
    session_id: str = ""  # the caller's participant id in the Daily room
    transfer_to: str = ""
    hangup: asyncio.Event = field(default_factory=asyncio.Event)
    held: Reservation | None = None  # its place on this box, until its job starts


class _Control:
    """What a call's job can do to it (``runner.CallControl``), on the line's loop."""

    def __init__(self, line: PhoneLine, call: PhoneCall) -> None:
        self.line, self.call = line, call

    async def transfer(self, to: str) -> None:
        await self.line.transfer(self.call, to)

    async def hangup(self) -> None:
        await self.line.hang_up(self.call)

    async def send_dtmf(self, digits: str) -> None:
        await self.line.send_dtmf(self.call, digits)

    async def sip_participant(self, call_to: str) -> str:
        to = call_to.strip().removeprefix("tel:")
        if not (self.call.outbound and to == self.call.number):
            raise ValueError(
                "on the Daily transport a phone call has one phone participant: place calls "
                "with `dial` (or POST "
                + DIAL_PATH
                + "), and the job gets the answered call"
            )
        return self.call.sid


class PhoneLine:
    """Answers a Twilio number's calls, each in a new Daily room, and runs the entrypoint."""

    def __init__(
        self,
        *,
        runner: CallRunner,
        rest: DailyREST,
        config: PhoneConfig,
        public_url: str,
        box_url: str = "",
        bot_factory: Callable[..., DailyBot] = DailyBot,
        ready_timeout_s: float = READY_TIMEOUT_S,
        no_show_s: float = NO_SHOW_S,
        twilio: TwilioREST | None = None,
    ) -> None:
        self.runner = runner
        self.rest = rest
        self.config = config
        self.public_url = public_url.rstrip("/")
        # with many servers behind public_url, this one's own address: Twilio's requests about
        # a call this server holds (its REFER, its transfer, an answered call it placed) come here
        self.box_url = (box_url or public_url).rstrip("/")
        self.bot_factory = bot_factory
        self.ready_timeout_s = ready_timeout_s
        self.no_show_s = no_show_s
        self.twilio = twilio
        self.calls: dict[str, PhoneCall] = {}  # Twilio CallSid -> call
        self.dialing: dict[
            str, PhoneCall
        ] = {}  # dial id -> outgoing call not yet answered
        self._tasks: set[asyncio.Task[None]] = set()

    def routes(self) -> list[web.RouteDef]:
        return [
            web.post(VOICE_PATH + "/{token}", self.voice),
            web.post(REFER_PATH + "/{token}", self.refer),
            web.post(DIAL_PATH + "/{token}", self.dial_request),
            web.post(TRANSFER_DONE_PATH + "/{token}", self.transfer_done),
        ]

    @property
    def refer_url(self) -> str:
        return f"{self.box_url}{REFER_PATH}/{self.config.token}"

    @property
    def transfer_done_url(self) -> str:
        return f"{self.box_url}{TRANSFER_DONE_PATH}/{self.config.token}"

    async def _twilio_params(self, request: web.Request) -> dict[str, str]:
        """Twilio's form, after checking the token and (with an auth token) the signature."""
        if not hmac.compare_digest(
            request.match_info.get("token", ""), self.config.token
        ):
            raise web.HTTPNotFound()
        params = {k: str(v) for k, v in (await request.post()).items()}
        if self.config.twilio_auth_token:
            # Twilio signs the URL it called: the shared address, or this server's own
            got = request.headers.get("X-Twilio-Signature", "")
            if not any(
                hmac.compare_digest(
                    twilio_signature(
                        base + request.path_qs, params, self.config.twilio_auth_token
                    ),
                    got,
                )
                for base in {self.public_url, self.box_url}
            ):
                logger.warning("twilio: bad signature, rejected")
                raise web.HTTPForbidden()
        return params

    async def voice(self, request: web.Request) -> web.Response:
        """Twilio's voice URL: set up a room for the call and send the call there."""
        params = await self._twilio_params(request)
        sid = params.get("CallSid", "")
        if not sid:
            raise web.HTTPBadRequest()
        waiting = self.dialing.pop(request.query.get("dial", ""), None)
        if waiting is not None:  # a call we placed was answered; its room is ready
            self._bind_sid(waiting, sid)
            logger.info("phone %s: %s answered", sid[:12], waiting.number)
            body = dial_twiml(waiting.sip_endpoint, self.refer_url)
            return web.Response(text=body, content_type="text/xml")
        if sid in self.calls:  # Twilio retried; the room is already waiting
            body = dial_twiml(self.calls[sid].sip_endpoint, self.refer_url)
            return web.Response(text=body, content_type="text/xml")
        try:
            body = await self.answer(params)
        except Full as e:  # Twilio tries the number's fallback URL on a 503
            return web.Response(
                status=503,
                text=f"not taking calls: {e.reason}",
                headers={"Retry-After": str(RETRY_AFTER_S)},
            )
        except Exception:
            logger.exception("phone: could not set up call %s", sid[:12])
            body = _SORRY
        return web.Response(text=body, content_type="text/xml")

    async def answer(self, params: dict[str, str]) -> str:
        """Create the call's room, put the agent in it, and return the TwiML to dial it."""
        sid = params["CallSid"]
        caller = caller_from_twilio(params)
        call = await self._prepare(
            caller, sid=sid, held=await self.runner.capacity.reserve()
        )
        return dial_twiml(call.sip_endpoint, self.refer_url)

    async def _prepare(
        self,
        caller: Caller,
        *,
        sid: str = "",
        metadata: str = "",
        outbound: bool = False,
        held: Reservation | None = None,
    ) -> PhoneCall:
        """Create a room for a call, put the agent in it and wait until it can take the call.
        The job starts when the caller joins. ``held`` is the call's place on this box."""
        t0 = time.monotonic()
        room = await self.rest.create_room(
            ttl_s=self.config.max_call_s, sip_dial_in=caller.name
        )
        name = f"phone-{room.name[-12:]}"
        number = caller.attributes.get("sip.phoneNumber", "")
        call: PhoneCall | None = None
        try:
            token = await self.rest.meeting_token(
                room.name, user_name="agent", owner=True
            )
            done = asyncio.Event()

            def on_caller(pid: str, p: dict, transport: DailyTransport) -> None:
                assert call is not None
                logger.info(
                    "phone %s: caller in the room %.0f ms after %s",
                    call.sid[:12],
                    (time.monotonic() - t0) * 1000,
                    "dialing" if outbound else "Twilio's request",
                )
                call.session_id = pid
                if call.held is not None:
                    call.held.release()  # run_call counts the call from here
                job = self.runner.spawn_call(
                    name,
                    transport,
                    caller=caller,
                    metadata=metadata,
                    control=_Control(self, call),
                )
                job.add_done_callback(lambda _: done.set())
                call.job = job

            bot = self.bot_factory(room.url, token, on_caller, name="agent")
            call = PhoneCall(sid, room.name, room.sip_endpoint, bot, caller, t0, done)
            call.number, call.outbound, call.held = number, outbound, held
            bot.on_dtmf = lambda digit: self._dtmf(name, call, digit)
            if sid:
                self.calls[sid] = call
            await bot.join()
            try:
                await asyncio.wait_for(bot.dialin_ready.wait(), self.ready_timeout_s)
            except TimeoutError:
                logger.warning(
                    "phone %s: no dial-in ready event; dialing anyway", room.name
                )
        except BaseException:
            if held is not None:
                held.release()
            await self._end(call, room.name)
            raise
        logger.info(
            "phone %s: room ready for %s in %.0f ms",
            sid[:12] or room.name,
            number or "?",
            (time.monotonic() - t0) * 1000,
        )
        task = asyncio.create_task(self._watch(call))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return call

    def _bind_sid(self, call: PhoneCall, sid: str) -> None:
        if sid and not call.sid:
            call.sid = sid
            call.caller.attributes["sip.callID"] = sid
            self.calls[sid] = call

    def _dtmf(self, name: str, call: PhoneCall, digit: str) -> None:
        logger.info("phone %s: keypad %s", call.sid[:12], digit)
        self.runner.send_dtmf(name, digit)

    # -- calling out ---------------------------------------------------------------

    async def dial(self, number: str, metadata: Any = None) -> PhoneCall:
        """Ring ``number`` from ``TWILIO_PHONE_NUMBER``; the job starts when they answer.

        ``metadata`` becomes the job's metadata: a dict is merged into
        ``{"phone_number": number}``, a string is used as it is."""
        number = number.strip().removeprefix("tel:")
        if self.twilio is None or not self.config.twilio_phone_number:
            raise ValueError(
                "calling out needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN (or TWILIO_API_KEY and "
                "TWILIO_API_SECRET) and TWILIO_PHONE_NUMBER"
            )
        if not E164.match(number):
            raise ValueError(f"not a +<country><number> phone number: {number!r}")
        if not self.config.allows(number):
            raise PermissionError(f"{number} is not in DAILY_PHONE_ALLOW")
        if isinstance(metadata, str) and metadata:
            meta = metadata
        else:
            meta = json.dumps({"phone_number": number, **(metadata or {})})
        frm = self.config.twilio_phone_number
        caller = caller_from_twilio({"From": number, "To": frm})
        held = await self.runner.capacity.reserve()
        call = await self._prepare(caller, metadata=meta, outbound=True, held=held)
        dial_id = secrets.token_urlsafe(9)
        self.dialing[dial_id] = call
        url = f"{self.box_url}{VOICE_PATH}/{self.config.token}?dial={dial_id}"
        try:
            sid = await self.twilio.create_call(
                to=number,
                from_=frm,
                url=url,
                timeout_s=RING_S,
                time_limit_s=self.config.max_call_s,
            )
        except BaseException:
            self.dialing.pop(dial_id, None)
            call.hangup.set()
            raise
        self._bind_sid(call, sid)
        logger.info("phone %s: ringing %s from %s", sid[:12], number, frm)
        return call

    async def dial_request(self, request: web.Request) -> web.Response:
        """``POST /daily/twilio/dial/<token>`` with ``{"phone_number": "+1...", "metadata":
        ...}``: place a call. Answers with the CallSid and the room once it is ringing."""
        if not hmac.compare_digest(
            request.match_info.get("token", ""), self.config.token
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
            call = await self.dial(number, body.get("metadata"))
        except Full as e:
            return self.runner.capacity.full_response(e.reason)
        except PermissionError as e:
            return web.json_response({"error": str(e)}, status=403)
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        except Exception as e:
            logger.exception("phone: could not call %s", number)
            return web.json_response(
                {"error": f"could not place the call: {e}"}, status=502
            )
        return web.json_response(
            {"call_sid": call.sid, "room": call.room, "to": call.number}
        )

    # -- transfer, hang up, digits ---------------------------------------------------

    async def transfer(self, call: PhoneCall, to: str) -> None:
        """Hand the caller to ``to`` and take the agent off the call."""
        target = transfer_target(to)
        if not target.startswith("sip:") and not self.config.allows(target):
            raise PermissionError(f"{target} is not in DAILY_PHONE_ALLOW")
        call.transfer_to = target
        refer_to = target if target.startswith("sip:") else f"sip:{target}@{self._host}"
        error = None
        if call.session_id:
            try:
                (error,) = await call.bot._call(
                    lambda done: call.bot.client.sip_refer(
                        {"sessionId": call.session_id, "toEndPoint": refer_to},
                        completion=done,
                    ),
                    10,
                )
            except TimeoutError:
                error = "no answer from Daily"
        else:
            error = "the caller is not in the room"
        if not error:
            logger.info(
                "phone %s: transferring to %s (SIP REFER)", call.sid[:12], target
            )
            return
        if self.twilio is None or not call.sid:
            raise RuntimeError(f"transfer failed: {error}")
        logger.warning(
            "phone %s: SIP REFER failed (%s); moving the call", call.sid[:12], error
        )
        await self.twilio.update_call(
            call.sid, twiml=transfer_twiml(target, self.transfer_done_url)
        )
        call.hangup.set()

    @property
    def _host(self) -> str:
        return (
            self.public_url.split("://", 1)[-1].split("/", 1)[0] or "transfer.invalid"
        )

    async def refer(self, request: web.Request) -> web.Response:
        """Twilio's ``referUrl``: Daily sent a SIP REFER; connect the call to the target."""
        params = await self._twilio_params(request)
        call = self.calls.get(params.get("CallSid", ""))
        target = (call.transfer_to if call else "") or refer_target(
            params.get("ReferTransferTarget", "")
        )
        try:
            target = transfer_target(target)
        except ValueError:
            target = ""
        # a REFER only comes from Daily for a transfer a job asked for; for any other call,
        # an allow list also rules out SIP addresses
        allowed = (
            bool(call and target == call.transfer_to)
            or (target.startswith("sip:") and not self.config.allow)
            or (not target.startswith("sip:") and self.config.allows(target))
        )
        if not target or not allowed:
            logger.warning("phone: refused a transfer to %r", target)
            return web.Response(text=_SORRY, content_type="text/xml")
        logger.info(
            "phone %s: Twilio connects the caller to %s",
            params.get("CallSid", "")[:12],
            target,
        )
        body = transfer_twiml(target, self.transfer_done_url)
        return web.Response(text=body, content_type="text/xml")

    async def transfer_done(self, request: web.Request) -> web.Response:
        """Twilio's ``<Dial action>`` after a transfer: if the target didn't pick up, tell
        the caller before hanging up."""
        params = await self._twilio_params(request)
        status = params.get("DialCallStatus", "")
        logger.info(
            "phone %s: transfer ended: %s (%ss)",
            params.get("CallSid", "")[:12],
            status or "?",
            params.get("DialCallDuration", "0"),
        )
        body = _DONE if status == "completed" else _NOT_ANSWERED
        return web.Response(text=body, content_type="text/xml")

    async def hang_up(self, call: PhoneCall) -> None:
        """End the call: the agent leaves and the room goes, which ends the phone leg."""
        call.hangup.set()
        if self.twilio is not None and call.sid:
            with contextlib.suppress(Exception):
                await self.twilio.update_call(call.sid, status="completed")

    async def send_dtmf(self, call: PhoneCall, digits: str) -> None:
        if not call.session_id:
            raise RuntimeError("the caller is not in the room")
        (error,) = await call.bot._call(
            lambda done: call.bot.client.send_dtmf(
                {"sessionId": call.session_id, "tones": digits}, completion=done
            ),
            10,
        )
        if error:
            raise RuntimeError(f"could not send keypad digits: {error}")

    async def _watch(self, call: PhoneCall) -> None:
        """End the call's room when the job ends, the job hangs up, Daily removes the agent,
        or nobody came."""
        waits = [
            asyncio.create_task(call.done.wait()),
            asyncio.create_task(call.bot.gone.wait()),
            asyncio.create_task(call.hangup.wait()),
        ]
        no_show = self.no_show_s + (RING_S if call.outbound else 0)
        try:
            done, _ = await asyncio.wait(
                waits, timeout=no_show, return_when=asyncio.FIRST_COMPLETED
            )
            if not done and call.job is None:
                logger.warning(
                    "phone %s: the caller never reached the room", call.sid[:12]
                )
            elif not done:
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waits:
                w.cancel()
            await self._end(call, call.room)

    async def _end(self, call: PhoneCall | None, room: str) -> None:
        if call is not None:
            if call.held is not None:
                call.held.release()
            self.calls.pop(call.sid, None)
            for k, v in list(self.dialing.items()):
                if v is call:
                    del self.dialing[k]
            await call.bot.leave()
            if call.job is not None and not call.job.done():
                with contextlib.suppress(asyncio.TimeoutError, Exception):
                    await asyncio.wait_for(asyncio.shield(call.job), 15)
            logger.info(
                "phone %s: over after %.0fs",
                call.sid[:12],
                time.monotonic() - call.started,
            )
        with contextlib.suppress(Exception):
            await self.rest.delete_room(room)

    async def aclose(self) -> None:
        for call in list(self.calls.values()):
            call.bot.gone.set()  # wakes its watcher, which leaves and deletes the room
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=20)
        if self.twilio is not None:
            await self.twilio.aclose()


# -- phone-setup ---------------------------------------------------------------------------


def phone_setup(
    *, env_path: Path, public_url: str = "", environ: Any = None, out: Any = print
) -> dict[str, str]:
    """Save a ``DAILY_PHONE_TOKEN`` to ``env_path`` (unless one is set) and print the Twilio
    voice URL to use. Changes nothing at Daily or Twilio and buys nothing."""
    env = os.environ if environ is None else environ
    saved: dict[str, str] = {}
    if not env.get("DAILY_PHONE_TOKEN"):
        saved["DAILY_PHONE_TOKEN"] = secrets.token_urlsafe(24)
        update_env_file(env_path, saved)
        out(f"Saved DAILY_PHONE_TOKEN to {env_path}.")
    else:
        out("DAILY_PHONE_TOKEN is already set; keeping it.")
    base = public_url.rstrip("/") or "<PUBLIC_URL>"
    out(
        _SETUP_DONE.format(
            url=f"{base}{VOICE_PATH}/<DAILY_PHONE_TOKEN>",
            signed="on"
            if env.get("TWILIO_AUTH_TOKEN")
            else "off (set TWILIO_AUTH_TOKEN)",
        )
    )
    return saved


_SETUP_DONE = """
Point your Twilio number at this server. In the Twilio console: Phone Numbers > your
number > Voice > A call comes in > Webhook, HTTP POST:

  {url}

The token is the value of DAILY_PHONE_TOKEN in your .env. With no PUBLIC_URL, the quick
tunnel's URL changes on every start, so use a stable PUBLIC_URL for a real number.
Twilio signature check: {signed}.

Then run the agent as usual (start or dev). Each call gets its own Daily room with SIP
dial-in (Daily SIP minutes apply), and the agent answers it with your entrypoint.
"""

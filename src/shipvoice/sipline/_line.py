"""Keep a login-only SIP line registered from Python, with nothing but asyncio.

A provider that gives you a username and password (no trunk) only sends calls to wherever
the line is registered. This module sends the REGISTER for such a line and can point the
binding (the Contact) somewhere else, such as a LiveKit SIP address. Whether the provider
then sends the INVITE to that Contact (mode A) or back to the address the REGISTER came from
(mode B or C) depends on the provider; any SIP request that arrives on our own socket is
logged as "inbound_request", which is the sign of mode B or C.

    from fastapi import FastAPI
    from shipvoice.sipline import router

    app = FastAPI()
    app.include_router(router(), prefix="/lines")   # reads SIPLINE_* from the environment

What it does:
- REGISTER over UDP with digest auth (401 and 407, qop=auth or no qop, MD5 or SHA-256).
- One Call-ID for the life of the registration, CSeq rising by one per request.
- 423 Interval Too Brief: retries with the server's Min-Expires.
- Renews at half the granted expiry. On failure retries after 30 s, doubling to 5 min.
  403 is treated as temporary (providers send it for rate limits too).
- Each copy of the app marks its Contact with a key for this line and an instance id
  (;sl=<key>;sli=<instance>). Bindings with our key belong to another copy of this app (an old
  container, or one killed without SIGTERM): the newest copy removes older ones and an older copy
  that sees a newer one steps back ("superseded"), so a redeploy hands the line over in seconds.
  It keeps looking, and signs in again once no newer copy holds the line (a deploy that failed).
- A binding without our key (a person's phone) is never removed. If the provider lists one, the
  line reports "conflict" and keeps checking with backoff, unless takeover=True (register
  alongside). Some providers list no other devices at all, so other_contacts is what the provider
  reports, and an empty list is not proof that no other phone is signed in.
- On a clean stop, un-registers only its own Contact (Expires: 0 on that Contact), never
  "Contact: *", so other devices on the same line keep working. With the relay, it then keeps
  relaying calls in progress until they end (drain, default 300 s), so their hang-ups arrive.
- Optional: keeps a named LiveKit inbound trunk's allowed addresses in step with the public
  address the provider reports (see trunk.py). If LiveKit cannot be reached the line still
  registers, with a warning.
- Never logs the password or the digest response.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import re
import secrets
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ._relay import ALLOW  # the methods this app accepts
from ._sip import Raw as Message
from ._sip import digest, parse, parse_challenge

if TYPE_CHECKING:
    from fastapi import APIRouter

    from ._trunk import TrunkAllowList

log = logging.getLogger("shipvoice.sipline")

T1 = 0.5  # RFC 3261 retransmit timer
TIMEOUT = 32.0  # Timer F: a non-INVITE transaction with no final reply by then is lost
RETRY_FIRST, RETRY_MAX = 30.0, 300.0
PORT_RETRY_FIRST, PORT_RETRY_MAX = 2.0, 30.0  # our UDP port is in use
STOP_QUERY = 2.0  # on stop, wait this long at most to learn who holds the line
RECHECK = (
    60.0  # a copy that stepped back looks this often whether the line is still held
)


# -- SIP messages ---------------------------------------------------------------------------


def split_contacts(value: str) -> list[str]:
    """Split a Contact header value on commas that are not inside <> or quotes."""
    out, depth, quote, cur = [], 0, False, ""
    for ch in value:
        if ch == '"':
            quote = not quote
        elif not quote and ch == "<":
            depth += 1
        elif not quote and ch == ">":
            depth -= 1
        if ch == "," and not depth and not quote:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def contact_uri(contact: str) -> str:
    m = re.search(r"<([^>]*)>", contact)
    return (m.group(1) if m else contact.split(";", 1)[0]).strip()


def contact_expires(contact: str) -> int | None:
    tail = contact.split(">", 1)[1] if ">" in contact else contact
    m = re.search(r";\s*expires\s*=\s*(\d+)", tail, re.IGNORECASE)
    return int(m.group(1)) if m else None


def marker(uri: str) -> tuple[str, str]:
    """Our line key and instance id from a Contact URI's ;sl= and ;sli= parameters, if any."""
    params = dict(
        p.partition("=")[::2] for p in uri.strip("<> ").split("?", 1)[0].split(";")[1:]
    )
    return params.get("sl", ""), params.get("sli", "")


def _inst_order(inst: str) -> tuple[int, str]:
    start, _, rand = inst.partition(".")
    try:
        return int(start, 16), rand
    except ValueError:
        return 0, inst


def same_uri(a: str, b: str) -> bool:
    """Compare two SIP URIs on user, host and port, ignoring parameters and case of host."""

    def key(u: str) -> tuple[str, str, str]:
        u = u.strip("<> ").split(";", 1)[0].split("?", 1)[0]
        u = re.sub(r"^sips?:", "", u, flags=re.IGNORECASE)
        user, _, hostport = u.rpartition("@")
        host, _, port = hostport.partition(":")
        return user, host.lower(), port or "5060"

    return key(a) == key(b)


def redact(text: str) -> str:
    """A message safe to log: no Authorization or Proxy-Authorization values."""
    return re.sub(r"(?im)^((?:proxy-)?authorization\s*:).*$", r"\1 <redacted>", text)


# -- configuration --------------------------------------------------------------------------


def _hostport(value: str, default_port: int = 5060) -> tuple[str, int]:
    value = re.sub(r"^sips?:", "", value.strip())
    host, _, port = value.partition(":")
    return host, int(port) if port else default_port


@dataclass
class LineConfig:
    registrar: (
        str  # host[:port], the domain the line belongs to (Request-URI sip:<registrar>)
    )
    user: str
    password: str = field(repr=False)
    contact: str = (
        ""  # where calls should go; default: our own address (a normal phone)
    )
    proxy: str = ""  # host[:port] to send to, if not the registrar itself
    domain: str = ""  # From/To domain, if not the registrar host
    auth_user: str = ""  # digest username, if not the line's user
    expires: int = 600
    takeover: bool = False
    keepalive: int = (
        25  # seconds between OPTIONS pings to the registrar (keeps NAT open); 0 = off
    )
    local_host: str = "0.0.0.0"
    local_port: int = 0
    name: str = ""
    relay_to: str = ""  # pass calls the provider sends to our socket on to this SIP host (LiveKit's)
    relay_providers: list[str] = field(
        default_factory=list
    )  # CIDRs allowed to start calls, besides the registrar's own addresses
    line_key: str = ""  # marks our own Contacts; default derived from user@registrar
    livekit_trunk: str = (
        ""  # the inbound trunk whose allowed addresses we keep current; default: the one
        # the automatic setup finds or makes
    )
    trunk_stale_after: float = 1800.0  # drop an address we added once unseen this long
    drain: float = 300.0  # on stop, keep relaying calls in progress up to this long (after signing out)
    # Outgoing calls: LiveKit's outbound trunk points at this app.
    out_user: str = ""  # the login LiveKit's outbound trunk uses; empty: outgoing off
    out_password: str = field(default="", repr=False)
    out_caller: str = ""  # From user toward the provider; default: the line's user
    out_number_format: str = "digits"  # digits | plus | as-is
    out_tcp_port: int = 0  # also listen for LiveKit over TCP
    agent: str = (
        ""  # with LiveKit keys: make the inbound trunk and a rule to this agent
    )
    out_address: str = (
        ""  # host:port LiveKit dials for outgoing (Railway: from its TCP proxy)
    )
    out_transport: str = "tcp"
    auto_livekit: bool = True  # find or make what LiveKit needs, when its keys are set

    @classmethod
    def from_env(cls, prefix: str = "SIPLINE_") -> LineConfig:
        def e(k: str, d: str = "") -> str:
            return os.environ.get(prefix + k, d)

        from ._provision import reachable_address

        out_address, out_transport, _ = reachable_address()
        local_port = int(e("LOCAL_PORT", "0"))
        # LiveKit's outbound trunk reaches us over TCP: listen on the port the platform forwards
        # to (Railway), or else on the line's own port number.
        tcp_default = os.environ.get("RAILWAY_TCP_APPLICATION_PORT", "") or (
            str(local_port) if out_address and out_transport == "tcp" else "0"
        )
        return cls(
            registrar=e("REGISTRAR") or e("DOMAIN"),
            user=e("USER"),
            password=e("PASSWORD"),
            contact=e("CONTACT"),
            proxy=e("PROXY"),
            domain=e("DOMAIN"),
            auth_user=e("AUTH_USER"),
            expires=int(e("EXPIRES", "600")),
            takeover=e("TAKEOVER", "").lower() in ("1", "true", "yes"),
            local_port=local_port,
            name=e("NAME"),
            relay_to=e("RELAY_TO"),
            relay_providers=[p.strip() for p in e("PROVIDERS").split(",") if p.strip()],
            keepalive=int(e("KEEPALIVE", "25")),
            line_key=e("LINE_KEY"),
            livekit_trunk=e("LIVEKIT_TRUNK"),
            trunk_stale_after=float(e("TRUNK_STALE_AFTER", "1800")),
            drain=float(e("DRAIN", "300")),
            out_user=e("OUT_USER"),
            out_password=e("OUT_PASSWORD"),
            out_caller=e("OUT_CALLER"),
            out_number_format=e("OUT_NUMBER_FORMAT", "digits"),
            out_tcp_port=int(e("OUT_TCP_PORT", tcp_default)),
            agent=e("AGENT"),
            out_address=out_address,
            out_transport=out_transport or "tcp",
            auto_livekit=e("AUTO_LIVEKIT", "1").lower() not in ("0", "false", "no"),
        )


# -- the registration -----------------------------------------------------------------------


class _Proto(asyncio.DatagramProtocol):
    def __init__(self, owner: Registration) -> None:
        self.owner = owner

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.owner._received(data, addr)

    def error_received(self, exc: Exception) -> None:  # e.g. ICMP port unreachable
        self.owner.state["last_socket_error"] = repr(exc)


class Registration:
    """One line. start() returns at once; the work runs in a background task."""

    def __init__(
        self,
        config: LineConfig,
        *,
        leader: Callable[[], Awaitable[bool]] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        trunk: TrunkAllowList | None = None,
    ) -> None:
        self.c = config
        self.instance = f"{int(time.time() * 1000):x}.{secrets.token_hex(2)}"
        self.key = (
            config.line_key
            or hashlib.sha1(f"{config.user}@{config.registrar}".encode()).hexdigest()[
                :8
            ]
        )
        self.trunk = trunk
        if self.trunk is None and config.livekit_trunk:
            from ._trunk import LiveKitTrunks, TrunkAllowList

            self.trunk = TrunkAllowList(
                config.livekit_trunk,
                LiveKitTrunks(),
                stale_after=config.trunk_stale_after,
            )
        self._trunk_ip: str | None = None
        self._trunk_task: asyncio.Task[None] | None = None
        self.leader = leader
        self.on_event = on_event
        self.call_id = f"{secrets.token_hex(12)}@sipline"
        self.tag = secrets.token_hex(6)
        self.cseq = 0
        self._registrar_ips: set[str] = set()
        self._tcp_task: asyncio.Task[None] | None = None
        self._query_ok = True  # the registrar answers a REGISTER without Contact
        self._seen_me = False  # our own Contact was recognisable in its last reply
        self.nc = 0
        self._nonce: str | None = None
        self.expires = config.expires
        self.transport: asyncio.DatagramTransport | None = None
        self.local: tuple[str, int] = ("", 0)
        self.task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[Message]] = {}
        self._stopping = False
        self._addr: tuple[str, int] | None = None  # registrar or proxy, resolved
        self.relay = None
        if config.relay_to:
            from ._relay import TWILIO_SIGNALLING, Relay, RelayConfig

            host, port = _hostport(config.relay_to)
            registrar = _hostport(config.registrar)[0].lower()
            rc = RelayConfig(
                target_host=host,
                target_port=port,
                user=config.user,
                providers=list(config.relay_providers)
                or (TWILIO_SIGNALLING if registrar.endswith(".twilio.com") else []),
            )
            self.relay = Relay(
                rc,
                send=self._sendto,
                public=self._public,
                local=lambda: (self._local_ip(), self.local[1]),
                on_event=lambda e: self._event(
                    "relay_" + e.pop("kind"), **{k: v for k, v in e.items() if k != "t"}
                ),
            )
        self.setup = None  # LiveKit objects found or made at start
        self.outgoing_off = ""  # why outgoing calls are off, for the log and GET /lines
        domain = config.domain or _hostport(config.registrar)[0]
        self.line_name = f"{config.user}@{domain}"
        secret = os.environ.get("LIVEKIT_API_SECRET", "")
        keys = all(
            os.environ.get(k)
            for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        )
        if config.auto_livekit and keys:
            from ._provision import LiveKitSip, Provisioner, Want, derived_login

            if not config.out_user and config.out_address:
                config.out_user, config.out_password = derived_login(
                    secret, self.line_name
                )
            self.setup = Provisioner(
                LiveKitSip(),
                Want(
                    line_key=self.line_name,
                    user=config.user,
                    agent="" if config.livekit_trunk else config.agent,
                    out_address=config.out_address,
                    out_transport=config.out_transport,
                    out_username=config.out_user if config.out_address else "",
                    out_password=config.out_password if config.out_address else "",
                ),
            )
        if not config.out_user:
            if not keys:
                self.outgoing_off = "outgoing calls are off: LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET are not all set"
            else:
                from ._provision import reachable_address

                self.outgoing_off = "outgoing calls are off: " + reachable_address()[2]
            log.warning(
                "sipline %s: %s (incoming calls are not affected)",
                config.user,
                self.outgoing_off,
            )
        self.outbound = None
        if config.out_user:
            from ._outbound import Outbound, OutboundConfig

            self.outbound = Outbound(
                OutboundConfig(
                    username=config.out_user,
                    password=config.out_password,
                    caller=config.out_caller,
                    number_format=config.out_number_format,
                    tcp_port=config.out_tcp_port,
                    tcp_public=config.out_address,  # what LiveKit dials; also our Record-Route
                ),
                line_user=config.user,
                auth_user=config.auth_user,
                line_password=config.password,
                domain=config.domain or _hostport(config.registrar)[0],
                send_udp=self._sendto,
                provider=lambda: self._addr,
                is_provider=self._from_provider,
                public=self._public,
                on_event=lambda e: self._event("out_" + e.pop("kind"), **e),
            )
            if config.drain > 0:  # a request's resends end within the drain time
                self.outbound.tx_max = min(self.outbound.tx_max, config.drain)
        self.state: dict[str, Any] = {
            "outgoing": self.outgoing_off or None,
            "name": config.name or config.user,
            "user": config.user,
            "registrar": config.registrar,
            "contact": None,
            "state": "idle",
            "last_ok": None,
            "expires_in": None,
            "granted": None,
            "contacts": [],
            "other_contacts": [],  # as reported by the provider; some report none
            "received": None,
            "rport": None,
            "last_error": None,
            "inbound_requests": [],
            "events": [],
            "trunk": None,
        }

    # events -----------------------------------------------------------------------------
    def _event(self, kind: str, **data: Any) -> None:
        e = {"t": round(time.time(), 3), "kind": kind, **data}
        self.state["events"] = (self.state["events"] + [e])[-50:]
        log.info(
            "line %s: %s %s", self.state["name"], kind, {k: v for k, v in data.items()}
        )
        if self.on_event:
            self.on_event(e)

    def _set(self, state: str, **data: Any) -> None:
        self.state["state"] = state
        self.state.update(data)
        self._event("state", state=state, **data)

    # lifecycle --------------------------------------------------------------------------
    async def start(self) -> None:
        with contextlib.suppress(OSError):  # the task tries again and reports it
            await self._open()
        self.task = asyncio.create_task(self._run(), name=f"sipline:{self.c.user}")

    async def _open(self) -> None:
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _Proto(self),
            local_addr=(self.c.local_host, self.c.local_port),
            family=socket.AF_INET,
        )
        self.local = self.transport.get_extra_info("sockname")[:2]
        self.state["contact"] = self.our_contact()
        if self.outbound and self.outbound.c.tcp_port and not self.outbound.tcp_server:
            self._tcp_task = asyncio.create_task(self._tcp_retrying())

    async def _tcp_retrying(self) -> None:
        """LiveKit reaches outgoing calls over TCP. A busy port is retried, and said."""
        assert self.outbound
        wait = PORT_RETRY_FIRST
        while not self.outbound.tcp_server:
            try:
                await self.outbound.start_tcp(self.c.local_host)
                self.state["outgoing"] = self.outgoing_off or None
            except OSError as e:
                self.state["outgoing"] = (
                    f"off: cannot open TCP port {self.outbound.c.tcp_port} for LiveKit "
                    f"({e.strerror or e}); retrying"
                )
                log.warning("sipline %s: %s", self.c.user, self.state["outgoing"])
                await asyncio.sleep(wait)
                wait = min(wait * 2, PORT_RETRY_MAX)

    async def _open_retrying(self) -> None:
        """The UDP port can be busy for a moment, for example while an old process still drains."""
        wait = PORT_RETRY_FIRST
        while not self.transport:
            try:
                await self._open()
            except OSError as e:
                self._set(
                    "retrying",
                    last_error=f"cannot open UDP port {self.c.local_port}: {e.strerror or e}",
                    retry_in=wait,
                )
                await asyncio.sleep(wait)
                wait = min(wait * 2, PORT_RETRY_MAX)

    async def stop(self) -> None:
        """Un-register our own Contact (best effort, a few seconds at most), then close."""
        self._stopping = True
        for task in (self._trunk_task, self._tcp_task):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.task
        # Also mid-renewal or while retrying: the last sign-in may still stand.
        signed_in = self.state["last_ok"] and self.state["state"] != "superseded"
        if signed_in and self._addr:
            held: list[str] = []
            if (
                self._query_ok and self._seen_me
            ):  # one phone per login: is it still ours?
                with contextlib.suppress(Exception):
                    q = await asyncio.wait_for(
                        self._register(expires=None, contact=None), STOP_QUERY
                    )
                    if q is not None and q.status == 200:
                        held = self._contacts(q)
            if held and not any(self._is_me(c) for c in held):
                self._event(
                    "unregister_skipped", reason="another device holds the line"
                )
            else:
                with contextlib.suppress(Exception):
                    r = await asyncio.wait_for(self._register(expires=0), 5)
                    self._event("unregistered", status=r.status if r else None)
        await self._drain()
        self._set("stopped")
        if self.outbound:
            await self.outbound.stop_tcp()
        if self.transport:
            self.transport.close()

    def _from_provider(self, addr: tuple[str, int]) -> bool:
        """The registrar (every address its name resolves to) or a provider range."""
        if self.relay:  # the relay knows the provider's ranges (SIPLINE_PROVIDERS)
            return self.relay.from_provider(addr[0])
        port = self._addr[1] if self._addr else 0
        return addr == self._addr or (
            addr[0] in self._registrar_ips and addr[1] == port
        )

    def _sendto(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.transport:
            self.transport.sendto(data, addr)

    # addresses ----------------------------------------------------------------------------
    def _local_ip(self) -> str:
        if self.local[0] not in ("0.0.0.0", ""):
            return self.local[0]
        if self._addr:  # the address the OS would send from, to the resolved registrar
            with (
                contextlib.suppress(OSError),
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s,
            ):
                s.connect(self._addr)
                return str(s.getsockname()[0])
        return "127.0.0.1"

    async def _resolve(self) -> None:
        """Look up the registrar (or proxy) without blocking the event loop."""
        host, port = _hostport(self.c.proxy or self.c.registrar)
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM
            )
        except OSError as e:
            raise _Retry(f"the registrar does not resolve ({e.strerror or e})") from e
        self._addr = (str(infos[0][4][0]), int(infos[0][4][1]))
        self._registrar_ips = {str(i[4][0]) for i in infos}
        if self.relay:
            self.relay.registrar_ips = {str(i[4][0]) for i in infos}
        self.state["contact"] = self.our_contact()

    def our_contact(self) -> str:
        if self.c.contact:  # a fixed Contact is used as given, without our marker
            return self.c.contact
        return f"sip:{self.c.user}@{self._local_ip()}:{self.local[1]};sl={self.key};sli={self.instance}"

    def _is_me(self, contact: str) -> bool:
        uri = contact_uri(contact)
        if self.c.contact:
            return same_uri(uri, self.our_contact())
        k, inst = marker(uri)
        if k or inst:  # our marker decides, also when the provider rewrote the address
            return k == self.key and inst == self.instance
        return same_uri(uri, self.our_contact())  # a provider that drops the parameters

    def _sibling(self, contact: str) -> int:
        """Another copy of this app on this line: -1 if it started before us, 1 after, 0 if not ours."""
        k, inst = marker(contact_uri(contact))
        if self.c.contact or k != self.key or not inst or self._is_me(contact):
            return 0
        return -1 if _inst_order(inst) < _inst_order(self.instance) else 1

    def _public(self) -> tuple[str, int]:
        """The address the provider sees for us (from the REGISTER reply), else our local one."""
        if self.state.get("received") and self.state.get("rport"):
            return self.state["received"], int(self.state["rport"])
        return self._local_ip(), self.local[1]

    def _target(self) -> tuple[str, int]:
        assert self._addr, "resolve first"
        return self._addr

    # transactions -------------------------------------------------------------------------
    def _received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not data.strip():
            return  # a keep-alive (CRLF; LiveKit sends one every 10 s on a call's flow)
        m = parse(data)
        if m is None:
            return
        if self.outbound and self.outbound.handle(data, addr):
            return  # an outgoing call's message
        if m.is_response:
            branch = re.search(r"branch=([^;,\s]+)", m.get("via"))
            fut = self._pending.get(branch.group(1)) if branch else None
            if fut:
                if not fut.done() and m.status >= 200:
                    fut.set_result(m)
                return
            if self.relay:
                self.relay.handle(data, addr)
            return
        if (
            self.relay
        ):  # mode B: pass the call setup on to LiveKit (logs method and Call-ID only)
            self.relay.handle(data, addr)
            return
        # A request on our own socket: the provider sent the call (or a ping) to us.
        info = {
            "method": m.method,
            "request_uri": m.start.split(" ")[1] if " " in m.start else "",
            "from": m.get("from"),
            "to": m.get("to"),
            "call_id": m.get("call-id"),
            "source": f"{addr[0]}:{addr[1]}",
        }
        self.state["inbound_requests"] = (self.state["inbound_requests"] + [info])[-20:]
        self._event("inbound_request", **info)
        if m.method != "ACK" and self.transport:
            code = (
                "200 OK"
                if m.method in ("OPTIONS", "NOTIFY")
                else "480 Temporarily Unavailable"
            )
            reply = (
                f"SIP/2.0 {code}\r\n"
                + "".join(
                    f"{k}: {v}\r\n"
                    for k, v in m.headers
                    if k.lower() in ("via", "v", "from", "f", "call-id", "i", "cseq")
                )
                + (f"Allow: {ALLOW}\r\n" if m.method == "OPTIONS" else "")
                + f"To: {m.get('to')};tag={self.tag}\r\nContent-Length: 0\r\n\r\n"
            )
            self.transport.sendto(reply.encode(), addr)

    def _request(
        self, expires: int | None, contact: str | None, auth: list[str]
    ) -> tuple[bytes, str]:
        self.cseq += 1
        branch = "z9hG4bK" + secrets.token_hex(8)
        domain = self.c.domain or _hostport(self.c.registrar)[0]
        ruri = f"sip:{domain}"
        aor = f"sip:{self.c.user}@{domain}"
        lines_ = [
            f"REGISTER {ruri} SIP/2.0",
            f"Via: SIP/2.0/UDP {self._local_ip()}:{self.local[1]};rport;branch={branch}",
            "Max-Forwards: 70",
            f"From: <{aor}>;tag={self.tag}",
            f"To: <{aor}>",
            f"Call-ID: {self.call_id}",
            f"CSeq: {self.cseq} REGISTER",
            "User-Agent: shipvoice-sipline",
            f"Allow: {ALLOW}",
        ]
        if contact is not None:
            lines_.append(f"Contact: <{contact}>")
        if expires is not None:
            lines_.append(f"Expires: {expires}")
        lines_ += auth
        lines_.append("Content-Length: 0")
        return ("\r\n".join(lines_) + "\r\n\r\n").encode(), branch

    async def _send(self, data: bytes, branch: str) -> Message | None:
        """One transaction: retransmit at T1, 2*T1, ... capped at 4 s, give up at 32 s."""
        assert self.transport
        fut = asyncio.get_running_loop().create_future()
        self._pending[branch] = fut
        target = self._target()
        try:
            wait, start = T1, time.monotonic()
            while time.monotonic() - start < TIMEOUT:
                self.transport.sendto(data, target)
                try:
                    return await asyncio.wait_for(
                        asyncio.shield(fut),
                        min(wait, TIMEOUT - (time.monotonic() - start)),
                    )
                except TimeoutError:
                    wait = min(wait * 2, 4.0)
            return None
        finally:
            self._pending.pop(branch, None)

    async def _register(
        self, expires: int | None, contact: str | None = ""
    ) -> Message | None:
        """REGISTER, answering up to two digest challenges. contact="" means ours, None means no
        Contact header (a query of the current bindings)."""
        contact = self.our_contact() if contact == "" else contact
        auth: list[str] = []
        last_nonce = None
        for _ in range(3):
            data, branch = self._request(expires, contact, auth)
            r = await self._send(data, branch)
            if r is None or r.status not in (401, 407):
                return r
            header = "WWW-Authenticate" if r.status == 401 else "Proxy-Authenticate"
            ch = parse_challenge(r.get(header))
            stale = ch.get("stale", "").lower() == "true"
            if ch.get("nonce") == last_nonce and not stale:
                return r  # same challenge again: wrong password
            last_nonce = ch.get("nonce")
            if last_nonce != self._nonce:  # a new nonce starts its count at 1
                self._nonce, self.nc = last_nonce, 0
            self.nc += 1
            uri = f"sip:{self.c.domain or _hostport(self.c.registrar)[0]}"
            try:
                value = digest(
                    "REGISTER",
                    uri,
                    self.c.auth_user or self.c.user,
                    self.c.password,
                    ch,
                    self.nc,
                    secrets.token_hex(8),
                )
            except ValueError:  # a challenge we cannot answer (MD5-sess, auth-int only)
                return r
            auth = [
                f"{'Authorization' if r.status == 401 else 'Proxy-Authorization'}: {value}"
            ]
        return r

    # main loop -------------------------------------------------------------------------------
    async def _run(self) -> None:
        await self._open_retrying()
        backoff = RETRY_FIRST
        checked = False
        while True:
            try:
                if self.leader and not await self.leader():
                    self._set("standby", last_error="another worker holds this line")
                    await asyncio.sleep(10)
                    continue
                await self._resolve()
                if self.relay:  # every renewal: LiveKit's address can change
                    try:
                        await self.relay.resolve()
                    except OSError as e:
                        if not self.relay.target:
                            raise _Retry(
                                f"SIPLINE_RELAY_TO does not resolve ({e.strerror or e}). "
                                "The line stays signed out until it does, so callers never "
                                "reach a line that cannot pass their call on; retrying"
                            ) from e
                if not checked:
                    self._set("checking")
                    q = await self._register(expires=None, contact=None)
                    if q is None:
                        raise _Retry("no reply from registrar")
                    if q.status in (401, 403, 407):
                        raise _Retry(f"{q.status} on the bindings check")
                    if (
                        q.status != 200
                    ):  # some registrars refuse a query; register anyway
                        self._event("bindings_check_unsupported", status=q.status)
                        self._query_ok = False
                    if q.status == 200:
                        others = [c for c in self._contacts(q) if not self._is_me(c)]
                        foreign = [c for c in others if not self._sibling(c)]
                        self.state["other_contacts"] = others
                        if foreign and not self.c.takeover:
                            self._set(
                                "conflict",
                                retry_in=backoff,
                                last_error=f"{len(foreign)} other device(s) already registered; checking "
                                "again later. Set takeover=True to register alongside them (they stay registered)",
                            )
                            await asyncio.sleep(backoff)
                            backoff = min(backoff * 2, RETRY_MAX)
                            continue
                elif self._query_ok and self._seen_me:
                    step = await self._renewal_check()
                    if step == "superseded":
                        await self._until_line_is_free()
                        checked = False
                        continue
                    if step == "taken":
                        checked = (
                            False  # the check above decides: conflict unless takeover
                        )
                        continue
                checked = True
                self._set("registering")
                r = await self._register(expires=self.expires)
                if r is None:
                    raise _Retry("no reply from registrar")
                if r.status == 423:
                    me = int(r.get("min-expires", "0") or 0)
                    if me <= self.expires:
                        raise _Retry("423 without a larger Min-Expires")
                    self._event("min_expires", asked=self.expires, min=me)
                    self.expires = me
                    continue
                if r.status != 200:
                    raise _Retry(
                        f"{r.status} {r.start.split(' ', 2)[2] if r.start.count(' ') >= 2 else ''}".strip()
                    )
                granted = self._granted(r)
                contacts = self._contacts(r)
                if any(self._sibling(c) > 0 for c in contacts):
                    # A newer copy of this app holds the line: step back, keep the socket for calls in progress.
                    u = await self._register(expires=0)
                    self._set(
                        "superseded",
                        last_error="a newer copy of this app registered the line; "
                        "this one finishes its calls and signs in again only if that copy is gone",
                        unregister_status=u.status if u else None,
                    )
                    await self._until_line_is_free()
                    checked = False  # look again for other devices before signing in
                    continue
                for c in [c for c in contacts if self._sibling(c) < 0]:
                    u = await self._register(expires=0, contact=contact_uri(c))
                    self._event(
                        "removed_stale_copy",
                        contact=contact_uri(c),
                        status=u.status if u else None,
                    )
                    if u is not None and u.status == 200:
                        contacts = self._contacts(u)
                self._seen_me = any(self._is_me(c) for c in contacts)
                via = r.get("via")
                rec = re.search(r"received=([^;,\s]+)", via)
                rp = re.search(r"rport=(\d+)", via)
                self._set(
                    "registered",
                    last_ok=time.time(),
                    granted=granted,
                    contacts=contacts,
                    other_contacts=[c for c in contacts if not self._is_me(c)],
                    received=rec.group(1) if rec else None,
                    rport=int(rp.group(1)) if rp else None,
                    last_error=None,
                )
                backoff = RETRY_FIRST
                if (self.trunk or self.setup) and self.state["received"]:
                    self._trunk_kick(self.state["received"])
                await self._sleep_until(granted / 2)
            except asyncio.CancelledError:
                raise
            except _Retry as e:
                self._set("retrying", last_error=str(e), retry_in=backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RETRY_MAX)
            except Exception as e:
                self._set("retrying", last_error=repr(e), retry_in=backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RETRY_MAX)

    async def _renewal_check(self) -> str:
        """Before a renewal, ask who holds the line (a REGISTER without Contact changes nothing).
        A provider that allows one phone per login lists only the newest one, so without this a
        renewal would take the line back from a newer copy of this app, or from a person's phone.
        "renew": go ahead (also when the provider refuses or ignores the question).
        "superseded": a newer copy of this app holds the line. "taken": another device does."""
        q = await self._register(expires=None, contact=None)
        if q is None or q.status != 200:
            self._query_ok = (
                False  # refused or ignored: renew as before, and stop asking
            )
            self._event("bindings_check_unsupported", status=q.status if q else None)
            return "renew"
        held = self._contacts(q)
        if not held or any(self._is_me(c) for c in held):
            return "renew"
        if any(self._sibling(c) > 0 for c in held):
            self._set(
                "superseded",
                last_error="a newer copy of this app holds the line; this one finishes its "
                "calls and signs in again only if that copy is gone",
            )
            return "superseded"
        if any(not self._sibling(c) for c in held):
            self._event("line_taken_by_another_device", devices=len(held))
            return "taken"
        return "renew"  # only an older copy of this app: the newest copy takes the line

    async def _until_line_is_free(self) -> None:
        """Stepped back for a newer copy. Return only once the registrar says that no newer copy is
        signed in any more, for example after a deploy that failed. An unanswered or refused
        question changes nothing."""
        while True:
            await self._sleep_until(RECHECK, expiring=False)
            q = await self._register(expires=None, contact=None)
            if q is None or q.status != 200:
                continue
            if not any(self._sibling(c) > 0 for c in self._contacts(q)):
                self._event("line_is_free")
                return

    async def _drain(self) -> None:
        """Signed out already: new calls go elsewhere. Keep the socket (and the NAT mapping, with
        OPTIONS) so calls in progress still get their re-INVITEs and hang-ups, until they end or
        drain seconds pass. Set the platform's shutdown grace (RAILWAY_DEPLOYMENT_DRAINING_SECONDS)
        at least this long, or it kills us first."""

        def active() -> list[str]:
            return (self.relay.active() if self.relay else []) + (
                self.outbound.active() if self.outbound else []
            )

        if not (self.c.drain > 0 and self.transport and active()):
            return
        self._set("draining", calls=len(active()))
        end = time.monotonic() + self.c.drain
        ping = time.monotonic() + self.c.keepalive if self.c.keepalive else None
        while active() and time.monotonic() < end:
            if ping and time.monotonic() >= ping:
                self._options()
                ping = time.monotonic() + self.c.keepalive
            await asyncio.sleep(0.2)
        self._event("drained", calls_left=len(active()))

    # LiveKit trunk ------------------------------------------------------------------------------
    def _trunk_kick(self, ip: str) -> None:
        self._trunk_ip = ip
        if self._trunk_task and not self._trunk_task.done():
            return  # the running sync picks up the latest address
        self._trunk_task = asyncio.create_task(
            self._trunk_loop(), name=f"sipline-trunk:{self.c.user}"
        )

    async def _trunk_loop(self) -> None:
        """Sync until the latest address is done. Failures never touch the registration."""
        backoff = RETRY_FIRST
        while True:
            ip = self._trunk_ip
            assert ip is not None
            try:
                if self.setup and not self.state.get("livekit_setup", {}).get("done"):
                    res = await self.setup.ensure(ip)
                    self.state["livekit_setup"] = {**res, "done": bool(res.get("ok"))}
                    self._event(
                        "livekit_setup",
                        actions=res["actions"],
                        problems=res["problems"],
                    )
                    for p in res["problems"]:
                        log.warning("sipline %s: LiveKit setup: %s", self.c.user, p)
                    if res.get("inbound_trunk_id") and self.trunk is None:
                        from ._trunk import LiveKitTrunks, TrunkAllowList

                        self.trunk = TrunkAllowList(
                            res["inbound_trunk_id"],
                            LiveKitTrunks(),
                            stale_after=self.c.trunk_stale_after,
                        )
                trunk = self.trunk
                if trunk is None:
                    return
                done = await trunk.sync(ip)
                self.state["trunk"] = {"ok": True, "ip": ip, **done}
                if done.get("updated"):
                    self._event(
                        "trunk_updated",
                        ip=ip,
                        added=done.get("added"),
                        dropped=done.get("dropped"),
                    )
                if done.get("was_open"):
                    log.warning(
                        "sipline: LiveKit trunk %s allowed any address; it now allows only %s",
                        trunk.trunk_id,
                        done["allowed"],
                    )
                if ip == self._trunk_ip:
                    return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.state["trunk"] = {
                    "ok": False,
                    "ip": ip,
                    "error": repr(e),
                    "retry_in": backoff,
                }
                log.warning(
                    "sipline: could not update LiveKit trunk %s for address %s: %r. The line stays "
                    "registered, but LiveKit may refuse calls relayed from this address. Retrying in %ss",
                    self.trunk.trunk_id if self.trunk else "(setup)",
                    ip,
                    e,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RETRY_MAX)

    async def _sleep_until(self, seconds: float, expiring: bool = True) -> None:
        end = time.time() + seconds
        ping = time.time() + self.c.keepalive if self.c.keepalive else None
        while (left := end - time.time()) > 0:
            self.state["expires_in"] = round(left + seconds, 1) if expiring else None
            if ping and time.time() >= ping:
                self._options()
                ping = time.time() + self.c.keepalive
            await asyncio.sleep(min(left, 1.0))

    def _options(self) -> None:
        """Fire-and-forget OPTIONS to the registrar: keeps a NAT binding open for mode B/C."""
        if not self.transport or not self._addr:
            return
        self.cseq += 1
        domain = self.c.domain or _hostport(self.c.registrar)[0]
        msg = (
            f"OPTIONS sip:{domain} SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP {self._local_ip()}:{self.local[1]};rport;branch=z9hG4bK{secrets.token_hex(8)}\r\n"
            f"Max-Forwards: 70\r\nFrom: <sip:{self.c.user}@{domain}>;tag={self.tag}\r\nTo: <sip:{domain}>\r\n"
            f"Call-ID: {self.call_id}\r\nCSeq: {self.cseq} OPTIONS\r\nContent-Length: 0\r\n\r\n"
        )
        self.transport.sendto(msg.encode(), self._target())

    @staticmethod
    def _contacts(r: Message) -> list[str]:
        out = []
        for value in r.all("contact"):
            out += split_contacts(value)
        return out

    def _granted(self, r: Message) -> int:
        for c in self._contacts(r):
            if self._is_me(c) and (e := contact_expires(c)) is not None:
                return e
        header = r.get("expires")
        return int(header) if header.isdigit() else self.expires


class _Retry(Exception):
    pass


# -- one line per machine: a file lock for several workers -------------------------------


def file_leader(path: str) -> Callable[[], Awaitable[bool]]:
    """leader= for Registration: only the process holding an exclusive lock on path registers.
    Good for several workers on one machine; across machines use a row lock in your database
    (for example SELECT ... FOR UPDATE SKIP LOCKED, or a Postgres advisory lock)."""
    import fcntl

    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)

    async def held() -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    return held


# -- FastAPI ----------------------------------------------------------------------------------

NOT_STARTED = (
    "line registration is not running: this router's lifespan did not run. Include it "
    "with app.include_router(router()) on the app itself (not in a sub-app added with "
    "app.mount()), on FastAPI {min} or newer."
)
MIN_FASTAPI = "0.112.2"  # first release that runs an APIRouter's own lifespan (tested)


def router(
    *configs: LineConfig, leader: Callable[[], Awaitable[bool]] | None = None
) -> APIRouter:
    """An APIRouter whose own lifespan keeps the lines registered, inside the app's lifespan.
    With no configs, one line from SIPLINE_* environment variables. Startup never waits for the
    provider: the socket opens and the work goes to a background task."""
    import fastapi
    from fastapi import APIRouter, HTTPException

    have = tuple(int(x) for x in re.findall(r"\d+", fastapi.__version__)[:3])
    if have < (0, 112, 2):
        log.error(
            "sipline: FastAPI %s ignores a router's lifespan; lines will not register. Need %s+",
            fastapi.__version__,
            MIN_FASTAPI,
        )

    regs: list[Registration] = []
    started = {"yes": False}

    @contextlib.asynccontextmanager
    async def lifespan(_app: Any) -> AsyncIterator[None]:
        started["yes"] = True
        for c in configs or (LineConfig.from_env(),):
            if not (c.registrar and c.user):
                log.warning("sipline: no registrar or user configured; not registering")
                continue
            reg = Registration(c, leader=leader)
            await reg.start()
            regs.append(reg)
        try:
            yield
        finally:
            await asyncio.gather(*(r.stop() for r in regs), return_exceptions=True)
            regs.clear()
            started["yes"] = False

    r = APIRouter(lifespan=lifespan)
    r.lines = regs  # type: ignore[attr-defined]  # handy in tests

    @r.get("")
    async def show() -> dict[str, Any]:
        if not started["yes"]:
            raise HTTPException(503, NOT_STARTED.format(min=MIN_FASTAPI))
        return {"lines": [_public(x.state) for x in regs]}

    return r


def _public(s: dict[str, Any]) -> dict[str, Any]:
    """What GET shows. The route may be open to anyone, so it leaves out the login and every
    address: the line's user, the registrar, the devices signed in, and our own IP."""
    trunk = s["trunk"]
    return {
        "name": s["name"] if s["name"] != s["user"] else "line",
        "state": s["state"],
        "last_ok": s["last_ok"],
        "expires_in": s["expires_in"],
        "last_error": s["last_error"],
        "trunk_ok": trunk["ok"] if trunk else None,
        "outgoing": s.get("outgoing")
        or (
            "on"
            if s["state"] == "registered"
            else f"waiting: the line is not signed in ({s['state']})"
        ),
        # Problem details name the line and LiveKit objects: they go to the log only.
        "livekit_setup": (
            None
            if "livekit_setup" not in s
            else "ok"
            if not s["livekit_setup"].get("problems")
            else f"{len(s['livekit_setup']['problems'])} problem(s), see the log"
        ),
    }

"""Outgoing calls through the signed-in line.

LiveKit's outbound trunk points at this app instead of at the provider. The app:

1. challenges LiveKit (digest, 407) with a login of its own, so nobody else can place calls;
2. rewrites the call for the provider: Request-URI and To = sip:<number>@<domain>, number in the
   configured format; From = sip:<the line's user>@<domain> (no "+"); P-Asserted-Identity and
   Remote-Party-ID removed;
3. sends it from the same UDP socket that keeps the line registered;
4. answers the provider's 401/407 with the line's login (one try: a second challenge is a wrong
   login and ends the call with 403), so the line's password never goes to LiveKit;
5. passes everything else through: provisional and final responses, ACK, CANCEL, BYE and
   re-INVITE in both directions. Requests toward the provider go to the address the INVITE went
   to, like a phone behind an outbound proxy: a provider's Contact can name an address only its
   own network reaches (Twilio's does). The SDP is never read or changed: audio goes directly
   between LiveKit and the provider.

State. Answering the provider's challenge means resending the INVITE with CSeq + 1, so the two
sides of the call count CSeq differently, and the From/To URIs differ on each side. Everything a
confirmed call needs is carried in the messages themselves, sealed with an HMAC:
- the Record-Route we insert holds the dialog's offset and both sides' URIs, so every in-dialog
  request (ACK, BYE, re-INVITE, in either direction) is rewritten from its own Route header;
- our Via on each forwarded request holds what its responses need.
A restart (same UDP port) therefore keeps answered calls working. Only a call still being set up
(between LiveKit's INVITE and the final answer) is kept in memory, for retransmissions, CANCEL and
the ACK of a failure; a restart in that window loses that call's setup. A provider that challenges
an in-dialog request (rare) is answered too; the extra CSeq step is kept in memory only.

Transports: UDP on the line's socket; optionally TCP for the LiveKit side (tcp_port), with a
double Record-Route (RFC 3261 16.6 step 4) so each side routes back over its own transport.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from ._relay import split_commas, uri_hostport, uri_user, via_target
from ._sip import Raw, check_digest, digest, parse_challenge

log = logging.getLogger("shipvoice.sipline.outbound")

# The most a TCP peer may send for one message, as aiosipua allows (64 KB, 1 MB). This port is
# public: without a limit, one connection could grow our buffer without end.
MAX_HEADER_BYTES = 64 * 1024
MAX_BODY_BYTES = 1024 * 1024

BRANCH = "z9hG4bKso"
TOKEN = "slo"  # Record-Route parameter carrying the dialog
VTOKEN = "slv"  # Via parameter carrying what a transaction's responses need
NONCE_TTL = 300.0
# Our requests in a call toward the provider go over UDP. When LiveKit sent one over TCP it does
# not resend it (RFC 3261 17.1.2.1: only an unreliable transport retransmits), so this app does,
# on the normal timers, until a final answer or TX_MAX.
T1 = 0.5
T2 = 4.0
TX_MAX = 32.0  # 64 * T1, the RFC's limit for a request with no answer (Timer F)
SETUP_TTL = 64.0  # 64*T1: how long a call is remembered after its final answer
RING_MAX = 600.0  # a call that never gets a final answer is forgotten after this
TCP_MAX = 256  # TCP connections at once; more are closed at once
TCP_LOGIN = 20.0  # a TCP connection that has not logged in (an INVITE with LiveKit's login, or a
# request of a call it set up) within this long is closed
TCP_IDLE = 180.0  # a connection with no live call and nothing on it this long is closed. LiveKit
# (livekit/sip, sipgo) sends no keep-alives over TCP, so a quiet call's connection stays open.
CALL_MAX = (
    4 * 3600.0
)  # a call is live at most this long: then its connection may idle-close,
# its Route no longer opens it, and its in-dialog challenges are no longer signed
ENDED_KEEP = (
    32.0  # after a BYE, its retransmissions (and the ACK of a refused re-INVITE) pass
)
IN_DIALOG = {
    "ACK",
    "BYE",
    "INVITE",
    "UPDATE",
    "INFO",
    "PRACK",
    "OPTIONS",
    "NOTIFY",
    "REFER",
}


def mask(text: str) -> str:
    """For logs: numbers cut to their last 3 digits, sealed tokens dropped."""
    text = re.sub(rf";\s*(?:{TOKEN}|{VTOKEN})=[^;>,\s]+", "", text)
    return re.sub(r"\+?\d{4,}(\d{3})", r"...\1", text)


@dataclass
class OutboundConfig:
    username: str  # the login LiveKit's outbound trunk uses (auth_username)
    password: str = field(repr=False)
    caller: str = ""  # From user toward the provider; default: the line's user
    number_format: str = (
        "digits"  # "digits" (1XXXXXXXXXX), "plus" (+1XXXXXXXXXX), "as-is"
    )
    realm: str = "sipline"
    tcp_port: int = 0  # also accept LiveKit over TCP on this port (0: UDP only)
    tcp_public: str = (
        ""  # host:port LiveKit reaches the TCP port at, if not public ip:tcp_port
    )


def format_number(user: str, fmt: str) -> str:
    if fmt == "as-is":
        return user
    digits = re.sub(r"\D", "", user)
    if not digits:  # a name, not a number: send it as it is
        return user
    return "+" + digits if fmt == "plus" else digits


def set_uri(value: str, uri: str) -> str:
    """Replace the URI of a From/To value, keep its parameters (tag), drop the display name."""
    m = re.match(r'\s*(?:"[^"]*"\s*|[^<"]*?)?<([^>]*)>(.*)$', value)
    if m:
        return f"<{uri}>{m.group(2)}"
    _, _, params = value.partition(";")
    return f"<{uri}>" + (";" + params if params else "")


def get_uri(value: str) -> str:
    m = re.search(r"<([^>]*)>", value)
    return m.group(1) if m else value.split(";", 1)[0].strip()


def with_received(via: str, addr: tuple[str, int]) -> str:
    """The sender's Via with received/rport set to where it really came from."""
    v = re.sub(r";\s*rport(?==|;|$)(=\d*)?", "", via)
    return re.sub(r";\s*received=[^;]+", "", v) + f";received={addr[0]};rport={addr[1]}"


def set_cseq(m: Raw, n: int, method: str) -> None:
    i = next(i for i, h in enumerate(m.headers) if h[0].lower() == "cseq")
    m.headers[i][1] = f"{n} {method}"


def tag_of(value: str) -> str:
    m = re.search(r";\s*tag=([^;>\s]+)", value)
    return m.group(1) if m else ""


class Outbound:
    def __init__(
        self,
        cfg: OutboundConfig,
        *,
        line_user: str,
        auth_user: str,
        line_password: str,
        domain: str,
        send_udp: Callable[[bytes, tuple[str, int]], None],
        provider: Callable[[], tuple[str, int] | None],
        is_provider: Callable[[tuple[str, int]], bool],
        public: Callable[[], tuple[str, int]],
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.c = cfg
        self.line_user = line_user
        self.caller = cfg.caller or line_user
        self.auth_user = auth_user or line_user
        self._pw = line_password
        self.domain = domain
        self.send_udp = send_udp
        self.provider = provider
        self.is_provider = is_provider
        self.public = public
        self.on_event = on_event
        # Stable across restarts (sealed tokens of calls in progress stay valid), never logged.
        self._key = hashlib.sha256(
            f"sipline-out|{cfg.username}|{cfg.password}|{line_user}".encode()
        ).digest()
        self.setup: dict[
            str, dict[str, Any]
        ] = {}  # LiveKit branch -> call being set up
        self.by_branch: dict[
            str, str
        ] = {}  # our branch toward provider -> LiveKit branch
        self.extra: dict[
            str, int
        ] = {}  # Call-ID -> CSeq steps added after setup (memory only)
        self.answered: dict[
            str, float
        ] = {}  # Call-ID -> answered at; for the drain on shutdown
        self.recent: dict[
            str, dict[str, Any]
        ] = {}  # in-dialog requests we sent, for a challenge
        # in-dialog requests to the provider still waiting for a final answer (Call-ID + CSeq);
        # a copy that drains waits for these too
        self.pending: dict[str, dict[str, Any]] = {}
        self.tx_max = TX_MAX
        self.tcp: dict[tuple[str, int], asyncio.StreamWriter] = {}
        # Call-ID -> (LiveKit's connection, since): where to send its requests, and what keeps
        # that connection from idle-closing
        self.tcp_by_call: dict[str, tuple[tuple[str, int], float]] = {}
        self.tcp_ok: set[tuple[str, int]] = set()  # connections that have logged in
        self.tcp_own: set[tuple[str, int]] = set()  # connections we opened (to LiveKit)
        self.ended: dict[
            str, float
        ] = {}  # Call-ID -> hung up at (this copy saw the BYE)
        self.used: dict[str, float] = {}  # nonce|nc already accepted -> when
        self.tcp_server: asyncio.AbstractServer | None = None
        self.counts: dict[str, int] = {}

    def active(self, max_age: float = 4 * 3600) -> list[str]:
        """Answered outgoing calls this copy has not seen a hang-up for, and requests in a call
        still waiting for the provider's final answer (a hang-up just passed on, for one)."""
        now = time.time()
        self.answered = {c: t for c, t in self.answered.items() if now - t < max_age}
        mono = time.monotonic()
        self.pending = {
            k: v for k, v in self.pending.items() if mono - v["t0"] < self.tx_max
        }
        return list(dict.fromkeys([*self.answered, *self.pending]))

    # -- our in-dialog requests toward the provider -------------------------------------------
    def _track(
        self, key: str, data: bytes, addr: tuple[str, int], resend: bool
    ) -> None:
        """Wait for this request's final answer; resend it on the RFC 3261 timers if LiveKit
        will not (it sent it over TCP)."""
        tx = self.pending.get(key)
        if tx is not None:  # LiveKit's own retransmission over UDP
            return
        while len(self.pending) >= 500:  # the oldest goes; never a whole table at once
            self._forget_tx(next(iter(self.pending)))
        tx = {
            "data": data,
            "addr": addr,
            "method": data.split(b" ", 1)[0].decode("latin-1"),
            "t0": time.monotonic(),
            "every": T1,
            "tries": 1,
        }
        self.pending[key] = tx
        if resend:
            self._arm(key)

    def _forget_tx(self, key: str) -> None:
        tx = self.pending.pop(key, None)
        if tx and tx.get("timer"):
            tx["timer"].cancel()

    def stop_resends(self) -> None:
        """On stop: the socket is about to close, so no more resends."""
        for key in list(self.pending):
            self._forget_tx(key)

    def _arm(self, key: str) -> None:
        tx = self.pending.get(key)
        if tx is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        tx["timer"] = loop.call_later(tx["every"], self._resend, key)

    def _resend(self, key: str) -> None:
        tx = self.pending.get(key)
        if tx is None:
            return
        if time.monotonic() - tx["t0"] + tx["every"] > self.tx_max + 1e-6:
            self.pending.pop(key, None)
            self._event("no_final_answer", method=tx["method"], tries=tx["tries"])
            return
        if not (tx.get("provisional") and tx["method"] == "INVITE"):
            self.send_udp(tx["data"], tx["addr"])
            tx["tries"] += 1
        tx["every"] = T2 if tx.get("provisional") else min(tx["every"] * 2, T2)
        self._arm(key)

    def _answered(self, m: Raw) -> None:
        key = m.get("call-id") + m.get("cseq")
        tx = self.pending.get(key)
        if tx is None:
            return
        if m.status < 200:
            tx["provisional"] = True
            return
        self._forget_tx(key)

    def _tidy(self) -> None:
        now = time.time()
        self.tcp_by_call = {
            c: v for c, v in self.tcp_by_call.items() if now - v[1] < CALL_MAX
        }
        self.ended = {c: t for c, t in self.ended.items() if now - t < CALL_MAX}

    def _ended(self, cid: str) -> None:
        self.ended.setdefault(cid, time.time())
        self.tcp_by_call.pop(cid, None)
        self.answered.pop(cid, None)

    def _live_on(self, peer: tuple[str, int]) -> bool:
        """A call this copy knows of, not hung up and younger than CALL_MAX, uses this connection."""
        self._tidy()
        return any(p == peer for p, _ in self.tcp_by_call.values())

    # -- sealing ------------------------------------------------------------------------------
    def _k(self, purpose: str) -> bytes:
        return hmac.new(self._key, purpose.encode(), hashlib.sha256).digest()

    def _seal(self, d: dict[str, Any], purpose: str) -> str:
        """purpose: "nonce", "via" or "route". A token made for one is refused as another."""
        raw = (
            base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode())
            .decode()
            .rstrip("=")
        )
        sig = hmac.new(self._k(purpose), raw.encode(), hashlib.sha256).hexdigest()[:16]
        return f"{raw}.{sig}"

    def _open(self, tok: str, purpose: str) -> dict[str, Any] | None:
        raw, _, sig = tok.partition(".")
        want = hmac.new(self._k(purpose), raw.encode(), hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, want):
            return None
        try:
            got = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
            return got if isinstance(got, dict) else None
        except ValueError:
            return None

    def _event(self, kind: str, **data: Any) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        log.info("outbound %s %s", kind, data)
        if self.on_event:
            self.on_event({"kind": kind, **data})

    # -- transports ---------------------------------------------------------------------------
    async def start_tcp(self, host: str = "0.0.0.0") -> None:
        if self.c.tcp_port:
            self.tcp_server = await asyncio.start_server(
                self._tcp_conn, host, self.c.tcp_port
            )
            self.c.tcp_port = self.tcp_server.sockets[0].getsockname()[1]

    async def stop_tcp(self) -> None:
        self.stop_resends()
        for w in list(self.tcp.values()):
            w.close()
        if self.tcp_server:
            self.tcp_server.close()

    async def _tcp_conn(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")[:2]
        if len(self.tcp) >= TCP_MAX:
            self._event(
                "tcp_refused", reason="too many connections", count=len(self.tcp)
            )
            writer.close()
            return
        self.tcp[peer] = writer
        self._event("tcp_connected", peer=f"{peer[0]}:{peer[1]}")
        await self._tcp_read(reader, peer)

    async def _tcp_read(
        self, reader: asyncio.StreamReader, peer: tuple[str, int]
    ) -> None:
        buf = b""
        opened = time.monotonic()
        try:
            while True:
                ok = peer in self.tcp_ok or peer in self.tcp_own
                wait = (
                    TCP_IDLE
                    if ok
                    else max(TCP_LOGIN - (time.monotonic() - opened), 0.01)
                )
                try:
                    data = await asyncio.wait_for(reader.read(65536), wait)
                except TimeoutError:
                    if not ok and peer not in self.tcp_ok and peer not in self.tcp_own:
                        self._event("tcp_no_login", peer=f"{peer[0]}:{peer[1]}")
                        return
                    if self._live_on(peer):
                        continue  # a quiet call: its connection stays (until CALL_MAX)
                    self._event("tcp_idle_closed", peer=f"{peer[0]}:{peer[1]}")
                    return
                if not data:
                    return
                if (
                    peer not in self.tcp_ok
                    and peer not in self.tcp_own
                    and time.monotonic() - opened > TCP_LOGIN
                ):
                    self._event("tcp_no_login", peer=f"{peer[0]}:{peer[1]}")
                    return  # keep-alives alone do not keep a connection that never logged in
                buf += data
                if b"\r\n\r\n" not in buf and len(buf) > MAX_HEADER_BYTES:
                    self._tcp_drop(peer, "headers", len(buf))
                    return
                while True:
                    buf = buf.lstrip(
                        b"\r\n"
                    )  # keep-alives (one CRLF or two) between messages
                    if b"\r\n\r\n" not in buf:
                        break
                    head, _, rest = buf.partition(b"\r\n\r\n")
                    if len(head) > MAX_HEADER_BYTES:
                        self._tcp_drop(peer, "headers", len(head))
                        return
                    cl = re.search(rb"(?im)^(?:content-length|l)\s*:\s*(\d+)", head)
                    n = int(cl.group(1)) if cl else 0
                    if n > MAX_BODY_BYTES:
                        self._tcp_drop(peer, "body", n)
                        return
                    if len(rest) < n:
                        break
                    msg, buf = head + b"\r\n\r\n" + rest[:n], rest[n:]
                    if not self.handle(msg, peer, "tcp"):
                        first = msg.split(b"\r\n", 1)[0].decode(errors="replace")
                        self._event("tcp_unmatched", start=first[:80])
        finally:
            self.tcp_ok.discard(peer)
            self.tcp_own.discard(peer)
            w = self.tcp.pop(peer, None)
            if w is not None:
                w.close()

    def _tcp_drop(self, peer: tuple[str, int], part: str, size: int) -> None:
        """A TCP peer sent more than a SIP message can need: close its connection."""
        self._event("tcp_too_large", peer=f"{peer[0]}:{peer[1]}", part=part, size=size)
        w = self.tcp.get(peer)
        if w is not None:
            w.close()

    def _send(
        self,
        data: bytes,
        addr: tuple[str, int],
        transport: str,
        conn: tuple[str, int] | None = None,
        for_call: str = "",
    ) -> None:
        """Over TCP: on the connection conn (the one LiveKit used for this call), or on one to
        addr itself; never on another peer's connection, which behind a proxy can share an IP.
        A new connection is opened only for a request of a call (for_call), and only to an
        address sealed in that call's route; a response never opens one."""
        if transport != "tcp":
            self.send_udp(data, addr)
            return
        w = self.tcp.get(conn) if conn else None
        w = w or self.tcp.get(addr)
        if w is not None and not w.is_closing():
            w.write(data)
            return
        if not for_call:
            self._event("tcp_no_connection", peer=f"{addr[0]}:{addr[1]}")
            return

        async def connect() -> (
            None
        ):  # LiveKit's connection is gone: open one to its address
            try:
                reader, writer = await asyncio.open_connection(*addr)
            except OSError as e:
                self._event("tcp_connect_failed", error=repr(e))
                return
            self.tcp[addr] = writer
            self.tcp_own.add(addr)  # counts as logged in for its own call only
            if (
                for_call not in self.ended
            ):  # a hang-up: nothing may keep this connection open
                self.tcp_by_call[for_call] = (addr, time.time())
            writer.write(data)
            await self._tcp_read(reader, addr)

        asyncio.get_running_loop().create_task(connect())

    def _our_udp(self) -> str:
        h, p = self.public()
        return f"{h}:{p}"

    def _our_tcp(self) -> str:
        if self.c.tcp_public:
            return self.c.tcp_public
        return f"{self.public()[0]}:{self.c.tcp_port}"

    # -- entry --------------------------------------------------------------------------------
    def handle(
        self, data: bytes, addr: tuple[str, int], transport: str = "udp"
    ) -> bool:
        """True if this message belongs to outgoing calls (and was handled)."""
        if not data.strip():  # a CRLF keep-alive (RFC 5626), on UDP or TCP
            return True
        m = Raw.parse(data)
        if m is None:
            return False
        try:
            if m.is_response:
                vias = split_commas(m.get("via"))
                if not vias or f"branch={BRANCH}" not in vias[0]:
                    return False
                self._response(m, addr)
                return True
            ri = m.first("route")
            if ri >= 0 and f";{TOKEN}=" in split_commas(m.headers[ri][1])[0]:
                self._in_dialog(m, addr, transport)
                return True
            # A call to the line's own user is an incoming call (the relay's); one to any other
            # number is an outgoing call from LiveKit, and must pass our digest challenge.
            to_us = self.line_user in (uri_user(m.uri), uri_user(m.get("to")))
            if m.method in ("INVITE", "CANCEL", "ACK") and not to_us:
                if m.method == "INVITE" and tag_of(m.get("to")):
                    return False  # a re-INVITE without our Route: not ours
                # The provider's own requests (any of its addresses) are the relay's. LiveKit
                # reaches us over TCP, which the provider never uses toward us.
                if transport == "udp" and self._from_provider(addr):
                    return False
                if m.method != "INVITE" and self._lk_branch(m) not in self.setup:
                    # Not one of our calls (an incoming call's ACK or CANCEL, for one): leave it
                    # to the relay. Only LiveKit's ACK for our own 407 is ours, and needs nothing.
                    return m.method == "ACK" and tag_of(m.get("to")) == self._our_tag(m)
                self._new(m, addr, transport)
                return True
        except (ValueError, IndexError, KeyError):
            self._event("malformed", source=addr[0])
            return True
        return False

    # -- replies we make ourselves ------------------------------------------------------------
    @staticmethod
    def _our_tag(m: Raw) -> str:
        """The To tag of our own replies to LiveKit (the same for every reply in a call)."""
        return "so" + hashlib.sha1(m.get("call-id").encode()).hexdigest()[:8]

    def _reply(
        self,
        m: Raw,
        addr: tuple[str, int],
        transport: str,
        code: str,
        extra: Sequence[list[str]] = (),
    ) -> None:
        if m.method == "ACK":
            return
        vias = [h for h in m.headers if m._is(h[0], "via")]
        to = m.get("to")
        if ";tag=" not in to and not code.startswith("100"):
            to += ";tag=" + self._our_tag(m)
        top = vias[0][1] if vias else ""
        if top and "received=" not in split_commas(top)[0]:
            first, *rest = split_commas(top)
            first = with_received(first, addr)
            vias = [["Via", ", ".join([first, *rest])], *vias[1:]]
        h = [
            *vias,
            ["From", m.get("from")],
            ["To", to],
            ["Call-ID", m.get("call-id")],
            ["CSeq", m.get("cseq")],
            *extra,
            ["Content-Length", "0"],
        ]
        self._send(
            Raw(f"SIP/2.0 {code}", [list(x) for x in h], b"").bytes(), addr, transport
        )

    def _challenge(self, m: Raw, addr: tuple[str, int], transport: str) -> None:
        nonce = self._seal(
            {"t": round(time.time(), 1), "n": secrets.token_hex(4)}, "nonce"
        )
        self._reply(
            m,
            addr,
            transport,
            "407 Proxy Authentication Required",
            [
                [
                    "Proxy-Authenticate",
                    f'Digest realm="{self.c.realm}", nonce="{nonce}", algorithm=MD5, qop="auth"',
                ]
            ],
        )

    def _authorized(self, m: Raw) -> bool | None:
        """True: a valid login. None: no credentials (challenge). False: wrong ones."""
        header = m.get("proxy-authorization")
        if not header:
            return None
        p = parse_challenge(header)
        if p.get("username") != self.c.username or p.get("realm") != self.c.realm:
            return False
        nonce = self._open(p.get("nonce", ""), "nonce")
        if not nonce or time.time() - float(nonce.get("t", 0)) > NONCE_TTL:
            return None  # stale: challenge again

        if p.get("uri", "") != m.uri:
            return False  # a login for another number
        used = f"{p.get('nonce', '')}|{p.get('nc', '')}"
        if used in self.used:
            return None  # seen before: challenge again (a fresh nonce for a redial)
        ok = check_digest(
            header, m.method, self.c.username, self.c.realm, self.c.password
        )
        if ok:
            now = time.time()
            self.used = {k: v for k, v in self.used.items() if now - v < NONCE_TTL}
            self.used[used] = now
        return ok

    # -- a new call from LiveKit --------------------------------------------------------------
    def _new(self, m: Raw, addr: tuple[str, int], transport: str) -> None:
        key = self._lk_branch(m)
        call = self.setup.get(key)
        if (
            m.method == "ACK"
        ):  # for a failure we relayed: pass to the provider; else ours (407)
            if call and call.get("final", 0) >= 300 and not call.get("acked"):
                self._send_provider(self._derived(call, "ACK"))
            return
        if m.method == "CANCEL" and call:
            self._reply(m, addr, transport, "200 OK")  # hop by hop, as a proxy does
            if "final" not in call:
                self._send_provider(self._derived(call, "CANCEL"))
                self._event("cancel", call_id=m.get("call-id"), direction="to provider")
            return
        # INVITE
        if call:  # LiveKit retransmitted: send our current version again
            self._send_provider(call["sent"])
            return
        ok = self._authorized(m)
        if ok is None:
            self._challenge(m, addr, transport)
            return
        if ok is False:
            self._event(
                "refused", reason="wrong login from the LiveKit side", source=addr[0]
            )
            self._reply(m, addr, transport, "403 Forbidden")
            return
        self._reply(m, addr, transport, "100 Trying")
        self._forget_old()
        number = format_number(uri_user(m.uri), self.c.number_format)
        call = {
            "lk": m,
            "lk_addr": addr,
            "transport": transport,
            "number": number,
            "attempt": 0,
            "auth": None,
            "created": time.time(),
            "call_id": m.get("call-id"),
        }
        self.setup[key] = call
        if transport == "tcp":
            self.tcp_ok.add(addr)
            self.tcp_by_call[call["call_id"]] = (addr, time.time())
        self._send_invite(key, call)
        self._event(
            "invite",
            call_id=call["call_id"],
            number_tail=number[-3:],
            transport=transport,
        )

    @staticmethod
    def _lk_next_hop(lk: Raw) -> str:
        rr = [v for k, v in lk.headers if lk._is(k, "record-route")]
        if rr:
            return get_uri(split_commas(rr[0])[0])
        return get_uri(lk.get("contact")) or lk.uri

    def _lk_branch(self, m: Raw) -> str:
        b = re.search(r"branch=([^;,\s]+)", split_commas(m.get("via"))[0])
        return b.group(1) if b else m.get("call-id") + m.get("cseq").split()[0]

    def _forget_old(self) -> None:
        now = time.time()
        for k in [
            k
            for k, c in self.setup.items()
            if now - c.get("final_at", now) > SETUP_TTL or now - c["created"] > RING_MAX
        ]:
            c = self.setup.pop(k)
            self.by_branch.pop(c.get("branch", ""), None)
            if c.get("final", 999) >= 300:  # never answered: nothing of it may stay
                self.tcp_by_call.pop(c["call_id"], None)

    def _send_provider(self, data: bytes) -> None:
        p = self.provider()
        if p:
            self.send_udp(data, p)

    def _from_provider(self, addr: tuple[str, int]) -> bool:
        return self.is_provider(addr) or addr == self.provider()

    def _is_call_provider(self, addr: tuple[str, int], pa: str) -> bool:
        """The provider, or the address this call was set up with (the registrar's name may point
        elsewhere since)."""
        return self._from_provider(addr) or (bool(pa) and f"{addr[0]}:{addr[1]}" == pa)

    def _send_invite(self, key: str, call: dict[str, Any]) -> None:
        """Build (again) the INVITE toward the provider for this attempt, from LiveKit's original."""
        lk: Raw = call["lk"]
        m = Raw(lk.start, [list(h) for h in lk.headers], lk.body)
        o = call["attempt"]
        lf, lt = get_uri(lk.get("from")), get_uri(lk.get("to"))
        pf = f"sip:{self.caller}@{self.domain}"
        pt = f"sip:{call['number']}@{self.domain}"
        ruri = pt
        m.start = f"INVITE {ruri} SIP/2.0"
        drop = {
            "proxy-authorization",
            "route",
            "p-asserted-identity",
            "remote-party-id",
            "p-preferred-identity",
        }
        m.headers = [h for h in m.headers if h[0].lower() not in drop]
        m.headers[m.first("from")][1] = set_uri(m.get("from"), pf)
        m.headers[m.first("to")][1] = set_uri(m.get("to"), pt)
        n = int(lk.get("cseq").split()[0])
        set_cseq(m, n + o, "INVITE")
        mf = m.first("max-forwards")
        if mf >= 0:
            m.headers[mf][1] = str(max(int(m.headers[mf][1] or 70) - 1, 0))
        # LiveKit's Via gets received/rport; ours goes on top
        vi = m.first("via")
        vias = split_commas(m.headers[vi][1])
        a = call["lk_addr"]
        m.headers[vi][1] = ", ".join([with_received(vias[0], a), *vias[1:]])
        branch = BRANCH + hashlib.sha1(f"{key}|{o}".encode()).hexdigest()[:16]
        pa = "{}:{}".format(
            *(self.provider() or ("", 0))
        )  # where this call's INVITE goes
        vtok = self._seal({"o": o, "f": lf, "t": lt, "d": "p", "pa": pa}, "via")
        m.headers.insert(
            vi,
            [
                "Via",
                f"SIP/2.0/UDP {self._our_udp()};branch={branch};rport;{VTOKEN}={vtok}",
            ],
        )
        # Record-Route: the dialog, sealed. Over TCP, a second entry for LiveKit's side.
        dtok = self._seal(
            {
                "o": o,
                "lf": lf,
                "lt": lt,
                "pf": pf,
                "pt": pt,
                "lk": tag_of(lk.get("from")),
                "tr": call["transport"],
                "c": lk.get("call-id"),
                "pa": pa,
                "li": call["lk_addr"][0],  # LiveKit's address for this call
                # where the provider's requests in this call go: LiveKit's proxy if it put a
                # Record-Route on the INVITE (which passed the login), else LiveKit's Contact
                "lc": "{}:{}".format(*uri_hostport(self._lk_next_hop(lk))),
                "ts": int(time.time()),
            },
            "route",
        )
        rr = [["Record-Route", f"<sip:{self._our_udp()};lr;{TOKEN}={dtok}>"]]
        if call["transport"] == "tcp":
            rr.append(
                [
                    "Record-Route",
                    f"<sip:{self._our_tcp()};transport=tcp;lr;{TOKEN}={dtok}>",
                ]
            )
        m.headers[0:0] = rr
        if call["auth"]:
            m.headers.insert(m.first("call-id") + 1, call["auth"])
        data = m.bytes()
        self.by_branch.pop(call.get("branch", ""), None)
        call.update(branch=branch, sent=data, cseq=n + o, ruri=ruri, pf=pf, pt=pt)
        self.by_branch[branch] = key
        self._send_provider(data)

    def _derived(self, call: dict[str, Any], method: str, to: str = "") -> bytes:
        """CANCEL, or the ACK for a failure, matching the INVITE we sent."""
        sent = Raw.parse(call["sent"])
        assert sent
        keep = []
        for k, v in sent.headers:
            if sent._is(k, "via"):
                keep.append([k, split_commas(v)[0]])  # only our own Via (hop by hop)
                break
        h = [
            *keep,
            ["Max-Forwards", "70"],
            ["From", sent.get("from")],
            ["To", to or call.get("to_final") or sent.get("to")],
            ["Call-ID", sent.get("call-id")],
            ["CSeq", f"{call['cseq']} {method}"],
        ]
        if call["auth"] and method == "ACK":
            h.append(list(call["auth"]))
        h.append(["Content-Length", "0"])
        return Raw(f"{method} {call['ruri']} SIP/2.0", h, b"").bytes()

    # -- responses ----------------------------------------------------------------------------
    def _response(self, m: Raw, addr: tuple[str, int]) -> None:
        vi = m.first("via")
        vias = split_commas(m.headers[vi][1])
        ours = vias[0]
        bm = re.search(r"branch=([^;,\s]+)", ours)
        if bm is None:
            return
        branch = bm.group(1)
        tk = re.search(rf";\s*{VTOKEN}=([^;,\s]+)", ours)
        vt = self._open(tk.group(1), "via") if tk else None
        if vt is None:
            self._event(
                "refused", reason="reply with a Via we did not seal", source=addr[0]
            )
            return
        if vt.get("d") == "p" and not self._is_call_provider(addr, vt.get("pa", "")):
            self._event(
                "refused", reason="provider reply from another address", source=addr[0]
            )
            return
        if vt.get("d") == "p":
            self._answered(m)  # a final answer stops our resends
        key = self.by_branch.get(branch) or ""
        call = self.setup.get(key) if key else None
        cseq_method = m.cseq_method()
        if call and cseq_method == "INVITE" and m.status in (401, 407):
            self._send_provider(
                self._derived(call, "ACK", to=m.get("to"))
            )  # hop-by-hop ACK
            if call["attempt"] >= 1:  # a second challenge: the line's login is wrong
                call["final"] = 403
                call["acked"] = True
                self._event("provider_refused_login", call_id=call["call_id"])
                self._to_lk_failure(call, "403 Forbidden")
                return
            ch = parse_challenge(
                m.get("www-authenticate") or m.get("proxy-authenticate")
            )
            name = "Authorization" if m.status == 401 else "Proxy-Authorization"
            try:
                value = digest(
                    "INVITE",
                    call["ruri"],
                    self.auth_user,
                    self._pw,
                    ch,
                    1,
                    secrets.token_hex(8),
                )
            except ValueError:  # a challenge we cannot answer (MD5-sess, auth-int only)
                call["final"] = 403
                call["acked"] = True
                self._event("provider_refused_login", call_id=call["call_id"])
                self._to_lk_failure(call, "403 Forbidden")
                return
            call["attempt"] = 1
            call["auth"] = [name, value]
            self._send_invite(key, call)
            self._event("answered_challenge", call_id=call["call_id"], status=m.status)
            return
        if cseq_method == "INVITE" and m.status == 100 and call:
            return  # we already sent LiveKit our own 100
        if m.status in (401, 407) and (cseq_method != "INVITE" or not call):
            sent = self.recent.get(m.get("call-id") + m.get("cseq"))
            if sent and sent.get("tried"):
                # A late repeat of the challenge we already answered (the signed request has the
                # next CSeq, so a real refusal of it still passes). Not for LiveKit, which would
                # take it as a failure; a re-INVITE's challenge still needs its ACK.
                if cseq_method == "INVITE":
                    self._send(self._ack_for(sent["data"], m), sent["addr"], "udp")
                self._event("repeat_challenge_dropped", call_id=m.get("call-id"))
                return
            if self._answer_in_dialog_challenge(m):
                return
        # restore LiveKit's view (or, for a request from the provider, the provider's view)
        o = int(vt.get("o", 0))
        n, meth = m.get("cseq").split()
        set_cseq(m, int(n) - o, meth)
        m.headers[m.first("from")][1] = set_uri(m.get("from"), vt["f"])
        m.headers[m.first("to")][1] = set_uri(m.get("to"), vt["t"])
        rest = vias[1:]
        if rest:
            m.headers[vi][1] = ", ".join(rest)
        else:
            del m.headers[vi]
            vi = m.first("via")
            if vi < 0:
                return
            rest = split_commas(m.headers[vi][1])
        transport = (
            "tcp" if re.match(r"SIP/2\.0/TCP", rest[0], re.IGNORECASE) else "udp"
        )
        self._send(m.bytes(), via_target(rest[0]), transport)
        if call and cseq_method == "INVITE" and 200 <= m.status < 300:
            if call["call_id"] not in self.answered:
                rrs = [v for k, v in m.headers if m._is(k, "record-route")]
                self._event(
                    "provider_answered",
                    contact=mask(get_uri(m.get("contact"))[:80]),
                    record_routes=len(split_commas(", ".join(rrs))) if rrs else 0,
                    source=f"{addr[0]}:{addr[1]}",
                )
            self.answered.setdefault(call["call_id"], time.time())
        if call and cseq_method == "INVITE" and m.status >= 200:
            call["final"] = m.status
            call.setdefault("final_at", time.time())
            if m.status >= 300:
                self.tcp_by_call.pop(call["call_id"], None)
            call["to_final"] = m.get("to") and set_uri(m.get("to"), call["pt"])
        self._event(
            "response", status=m.status, cseq=cseq_method, call_id=m.get("call-id")
        )

    def _to_lk_failure(self, call: dict[str, Any], code: str) -> None:
        self.tcp_by_call.pop(call["call_id"], None)
        lk: Raw = call["lk"]
        self._reply(lk, call["lk_addr"], call["transport"], code)

    def _answer_in_dialog_challenge(self, m: Raw) -> bool:
        """A provider that challenges BYE or a re-INVITE: resend once with the line's login."""
        sent = self.recent.get(m.get("call-id") + m.get("cseq"))
        if not sent or sent.get("tried"):
            return False
        now = time.time()
        ended = self.ended.get(m.get("call-id"))
        if ended is not None and now - ended > ENDED_KEEP:
            return False  # the line's login signs only for calls still live (or just hung up)
        if now - sent["ts"] > CALL_MAX and not sent["data"].startswith(b"BYE "):
            return False  # nor, past the longest call, anything but its hang-up
        sent["tried"] = True
        req = Raw.parse(sent["data"])
        assert req
        ch = parse_challenge(m.get("www-authenticate") or m.get("proxy-authenticate"))
        name = "Authorization" if m.status == 401 else "Proxy-Authorization"
        n, meth = req.get("cseq").split()
        cid = req.get("call-id")
        self.extra[cid] = self.extra.get(cid, 0) + 1
        set_cseq(req, int(n) + 1, meth)
        vi = req.first("via")
        vias = split_commas(req.headers[vi][1])
        vias[0] = re.sub(
            r"branch=[^;,\s]+", "branch=" + BRANCH + secrets.token_hex(8), vias[0]
        )
        vias[0] = re.sub(
            rf"{VTOKEN}=[^;,\s]+",
            f"{VTOKEN}=" + self._seal({**sent["vt"], "o": sent["vt"]["o"] + 1}, "via"),
            vias[0],
        )
        if (
            meth == "INVITE"
        ):  # a refused re-INVITE needs its ACK (hop by hop, same branch)
            self._send(self._ack_for(sent["data"], m), sent["addr"], "udp")
        req.headers[vi][1] = ", ".join(vias)
        try:
            value = digest(
                req.method,
                req.uri,
                self.auth_user,
                self._pw,
                ch,
                1,
                secrets.token_hex(8),
            )
        except ValueError:
            return False
        req.headers.insert(req.first("call-id") + 1, [name, value])
        data = req.bytes()
        self._track(
            cid + req.get("cseq"), data, sent["addr"], sent.get("resend", False)
        )
        self._send(data, sent["addr"], "udp")
        self._event("answered_in_dialog_challenge", call_id=cid, method=meth)
        return True

    @staticmethod
    def _ack_for(sent: bytes, resp: Raw) -> bytes:
        """The ACK for a non-2xx answer to the INVITE we sent (RFC 3261 17.1.1.3)."""
        req = Raw.parse(sent)
        assert req
        h = [["Via", split_commas(req.get("via"))[0]]]
        h += [[k, v] for k, v in req.headers if req._is(k, "route")]
        n = req.get("cseq").split()[0]
        h += [
            ["Max-Forwards", "70"],
            ["From", req.get("from")],
            ["To", resp.get("to")],
            ["Call-ID", req.get("call-id")],
            ["CSeq", f"{n} ACK"],
            ["Content-Length", "0"],
        ]
        return Raw(f"ACK {req.uri} SIP/2.0", h, b"").bytes()

    # -- in-dialog requests -------------------------------------------------------------------
    def _in_dialog(self, m: Raw, addr: tuple[str, int], transport: str) -> None:
        ri = m.first("route")
        routes = split_commas(m.headers[ri][1])
        d = None
        # remove our own entries (one, or two over TCP), reading the sealed dialog
        while routes and f";{TOKEN}=" in routes[0]:
            tk = re.search(rf";\s*{TOKEN}=([^;>\s]+)", routes[0])
            d = d or (self._open(tk.group(1), "route") if tk else None)
            routes = routes[1:]
        why = ""
        now = time.time()
        cid = m.get("call-id")
        ended = self.ended.get(cid)
        # A hang-up whose sealed Route, Call-ID and tags all match is taken from any address and
        # at any age: LiveKit may send it on a new connection (a reconnect, or to a copy started
        # since), and it treats any refusal as final, which would leave the provider's leg up.
        tags = {tag_of(m.get("from")), tag_of(m.get("to"))}
        lk_side = d is not None and tag_of(m.get("from")) == d["lk"]
        bye = (
            m.method == "BYE"
            and d is not None
            and d.get("c") == cid
            and d["lk"] in tags
            and "" not in tags
            and (lk_side or self._is_call_provider(addr, d.get("pa", "")))
        )
        if d is None:
            why = "in-dialog request with a Route we did not seal"
        elif d.get("c") and d["c"] != cid:
            why = "a Route sealed for another call"
        elif m.method not in IN_DIALOG or not tag_of(m.get("to")):
            why = "not an in-dialog request"
        elif m.cseq_method() != m.method:
            why = "a CSeq for another method"
        elif bye:
            pass
        elif now - float(d.get("ts", now)) > CALL_MAX:
            why = "a Route older than the longest call"
        elif ended is not None and (
            m.method not in ("ACK", "BYE") or now - ended > ENDED_KEEP
        ):
            why = "a call that has ended"
        elif tag_of(m.get("from")) == d["lk"]:
            # LiveKit's side: from the address the call came from (a copy that restarted since
            # knows nothing else of the call), or on a connection that logged in
            own = (
                self.tcp_by_call.get(cid, (None, 0))[0] == addr
            )  # the connection we opened
            if (
                d.get("li")
                and addr[0] != d["li"]
                and addr not in self.tcp_ok
                and not own
            ):
                why = "a LiveKit-side request from another address"
        elif not self._is_call_provider(addr, d.get("pa", "")):
            why = "a provider-side request from another address"
        if why or d is None:
            self._event("refused", reason=why, method=m.method, source=addr[0])
            self._reply(m, addr, transport, "403 Forbidden")
            return
        if routes:
            m.headers[ri][1] = ", ".join(routes)
        else:
            del m.headers[ri]
            while (j := m.first("route")) >= 0 and f";{TOKEN}=" in m.headers[j][1]:
                del m.headers[j]
        from_lk = tag_of(m.get("from")) == d["lk"]
        if from_lk and transport == "tcp" and ended is None and not bye:
            self.tcp_ok.add(addr)
            since = self.tcp_by_call.get(cid, (addr, float(d.get("ts", now))))[1]
            self.tcp_by_call[cid] = (addr, since)
        mf = m.first("max-forwards")
        if mf >= 0:
            m.headers[mf][1] = str(max(int(m.headers[mf][1] or 70) - 1, 0))
        vi = m.first("via")
        vias = split_commas(m.headers[vi][1])
        vias[0] = with_received(vias[0], addr)
        m.headers[vi][1] = ", ".join(vias)
        bkey = re.search(r"branch=([^;,\s]+)", vias[0])
        branch = (
            BRANCH
            + hashlib.sha1(
                f"{bkey.group(1) if bkey else cid}|{m.method}|d".encode()
            ).hexdigest()[:16]
        )
        if from_lk:
            o = int(d["o"]) + self.extra.get(cid, 0)
            n, meth = m.get("cseq").split()
            set_cseq(m, int(n) + o, meth)
            m.headers[m.first("from")][1] = set_uri(m.get("from"), d["pf"])
            m.headers[m.first("to")][1] = set_uri(m.get("to"), d["pt"])
            vt = {"o": o, "f": d["lf"], "t": d["lt"], "d": "p", "pa": d.get("pa", "")}
            m.headers.insert(
                vi,
                [
                    "Via",
                    f"SIP/2.0/UDP {self._our_udp()};branch={branch};rport;{VTOKEN}={self._seal(vt, 'via')}",
                ],
            )
            # LiveKit's login is for us, not the provider
            m.headers = [
                h
                for h in m.headers
                if h[0].lower() not in ("proxy-authorization", "authorization")
            ]
            # Like a phone behind an outbound proxy: every request of the dialog goes to the provider
            # address the INVITE went to (its edge knows the dialog); Request-URI and Route stay as
            # they are. A Contact can name an address only the provider's own network reaches.
            host, port = uri_hostport(routes[0]) if routes else uri_hostport(m.uri)
            pa = d.get(
                "pa", ""
            )  # the address this call's INVITE went to, kept for the call
            ph, _, pp = pa.rpartition(":")
            dest = (ph, int(pp)) if ph else (self.provider() or (host, port))
            if m.method == "ACK":
                self._event(
                    "ack_to_provider",
                    ruri=mask(m.uri[:80]),
                    routes=len(routes),
                    sent_to=f"{dest[0]}:{dest[1]}",
                )
            data = m.bytes()
            while (
                len(self.recent) >= 500
            ):  # the oldest goes; never a whole table at once
                self.recent.pop(next(iter(self.recent)))
            resend = transport == "tcp"  # LiveKit does not resend over TCP: we do
            self.recent[cid + m.get("cseq")] = {
                "data": data,
                "addr": dest,
                "vt": vt,
                "ts": float(d.get("ts", now)),
                "resend": resend,
            }
            # A call already hung up: pass a late BYE on, but neither resend it nor let it hold
            # a drain (a captured Route could send any number of them)
            if m.method != "ACK" and not (m.method == "BYE" and ended is not None):
                self._track(cid + m.get("cseq"), data, dest, resend)
            self._send(data, dest, "udp")
            direction = "to provider"
        else:
            m.headers[m.first("from")][1] = set_uri(m.get("from"), d["lt"])
            m.headers[m.first("to")][1] = set_uri(m.get("to"), d["lf"])
            vt = {"o": 0, "f": d["pt"], "t": d["pf"]}
            lk_tr = d.get("tr", "udp")
            sent_by = self._our_tcp() if lk_tr == "tcp" else self._our_udp()
            m.headers.insert(
                vi,
                [
                    "Via",
                    f"SIP/2.0/{lk_tr.upper()} {sent_by};branch={branch};rport;{VTOKEN}={self._seal(vt, 'via')}",
                ],
            )
            # To LiveKit's address sealed at setup, never one this request names: a request
            # must not choose where we send (or open a connection to).
            lc = d.get("lc", "")
            lh, _, lp = lc.rpartition(":")
            host, port = (lh, int(lp)) if lh else uri_hostport(m.uri)
            conn = self.tcp_by_call.get(cid)
            self._send(
                m.bytes(), (host, port), lk_tr, conn[0] if conn else None, for_call=cid
            )
            direction = "to livekit"
        if m.method == "BYE":
            self._ended(cid)
        self._event("request", method=m.method, call_id=cid, direction=direction)

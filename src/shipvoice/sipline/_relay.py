"""A minimal stateless SIP proxy on the line's own REGISTER socket (mode B).

Some providers (Twilio SIP domains, observed Dec 29) send a registered user's calls back to the
address the REGISTER came from, whatever the Contact says. This relay sits on that socket and
passes the call setup on to LiveKit's SIP host. It forwards SIP signalling only: the SDP is never
read or changed and no RTP port is opened, so audio flows directly between the provider's media
servers and LiveKit's.

It follows RFC 3261 section 16 for a stateless proxy:
- Requests: Max-Forwards decremented (483 at zero), received/rport added to the sender's Via,
  our own Via added with a branch derived from the incoming one (so retransmissions, CANCEL and
  the ACK for a failure response map to the same downstream transaction), Route entries that
  name us removed.
- New INVITEs (no Route naming us): accepted only from the provider's addresses and only for our
  user. The Request-URI is rewritten to sip:<user>@<LiveKit SIP host>, and we add
  Record-Route <sip:<public address>;lr>, so every later request in the call (ACK, BYE, re-INVITE,
  CANCEL) comes back through us in both directions.
- In-dialog requests (Route names us): forwarded to the next Route entry or the Request-URI,
  only from the provider's addresses, LiveKit's addresses, or a call we have relayed.
- Responses: our Via removed, then sent to the next Via's received/rport or sent-by.

Being stateless, it keeps nothing a call depends on: if the process restarts with the same UDP
port (and the NAT keeps the same mapping), calls in progress keep working.
Logs carry methods, status codes and Call-IDs only, never headers or bodies.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import re
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("shipvoice.sipline.relay")

# Twilio's published SIP signalling addresses (legacy edges and the 168.86.128.0/18 block).
TWILIO_SIGNALLING = [
    "54.172.60.0/30",
    "54.244.51.0/30",
    "54.171.127.192/30",
    "35.156.191.128/30",
    "54.65.63.192/30",
    "54.169.127.128/30",
    "54.252.254.64/30",
    "177.71.206.192/30",
    "168.86.128.0/18",
]
BRANCH_PREFIX = "z9hG4bKsl"
COMPACT = {
    "v": "via",
    "m": "contact",
    "f": "from",
    "t": "to",
    "i": "call-id",
    "l": "content-length",
}


@dataclass
class Raw:
    """A SIP message with its header lines kept in order and its body kept as bytes."""

    start: str
    headers: list[list[str]]  # [name, value], names as received
    body: bytes

    @classmethod
    def parse(cls, data: bytes) -> Raw | None:
        head, sep, body = data.partition(b"\r\n\r\n")
        if not sep:
            return None
        lines = head.decode("utf-8", errors="replace").split("\r\n")
        headers: list[list[str]] = []
        for line in lines[1:]:
            if line[:1] in (" ", "\t") and headers:
                headers[-1][1] += " " + line.strip()
            elif ":" in line:
                k, _, v = line.partition(":")
                headers.append([k.strip(), v.strip()])
        return cls(lines[0].strip(), headers, body)

    def bytes(self) -> bytes:
        head = (
            self.start
            + "\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in self.headers)
            + "\r\n"
        )
        return head.encode() + self.body

    @property
    def is_response(self) -> bool:
        return self.start.startswith("SIP/2.0 ")

    @property
    def method(self) -> str:
        return "" if self.is_response else self.start.split(" ", 1)[0]

    @property
    def status(self) -> int:
        return int(self.start.split(" ", 2)[1]) if self.is_response else 0

    @property
    def uri(self) -> str:
        return self.start.split(" ")[1]

    def _is(self, k: str, name: str) -> bool:
        k = k.lower()
        return COMPACT.get(k, k) == name

    def first(self, name: str) -> int:
        """Index of the first header line with this name (compact forms count), or -1."""
        return next(
            (i for i, (k, _) in enumerate(self.headers) if self._is(k, name)), -1
        )

    def get(self, name: str) -> str:
        i = self.first(name)
        return self.headers[i][1] if i >= 0 else ""

    def cseq_method(self) -> str:
        return self.get("cseq").split()[-1] if self.get("cseq") else ""


def split_commas(value: str) -> list[str]:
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
    return out + ([cur.strip()] if cur.strip() else [])


def uri_hostport(uri: str) -> tuple[str, int]:
    """host and port of a SIP URI, also for <...> forms and maddr-free URIs."""
    m = re.search(r"<([^>]*)>", uri)
    u = (m.group(1) if m else uri).strip()
    u = re.sub(r"^sips?:", "", u, flags=re.IGNORECASE).split(";", 1)[0].split("?", 1)[0]
    hostport = u.rpartition("@")[2]
    if hostport.startswith("["):
        host, _, rest = hostport[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") else 5060
    host, _, port = hostport.partition(":")
    return host, int(port) if port else 5060


def uri_user(uri: str) -> str:
    m = re.search(r"<([^>]*)>", uri)
    u = re.sub(r"^sips?:", "", (m.group(1) if m else uri).strip(), flags=re.IGNORECASE)
    return u.split("@", 1)[0] if "@" in u else ""


def via_target(via: str) -> tuple[str, int]:
    """Where a response for this Via goes: received/rport if present, else the sent-by."""
    sent = via.split(None, 1)[1] if " " in via else via
    sent_by, _, params = sent.partition(";")
    host, _, port = sent_by.strip().partition(":")
    rec = re.search(r"(?:^|;)\s*received=([^;]+)", params)
    rp = re.search(r"(?:^|;)\s*rport=(\d+)", params)
    return (rec.group(1) if rec else host), int(rp.group(1)) if rp else (
        int(port) if port else 5060
    )


def sdp_addr(body: bytes) -> str | None:
    """Only the media address and port of an SDP (where audio goes), for the record."""
    if not body:
        return None
    t = body.decode(errors="replace")
    c = re.search(r"^c=IN IP4 (\S+)", t, re.MULTILINE)
    m = re.search(r"^m=audio (\d+)", t, re.MULTILINE)
    return f"{c.group(1) if c else '?'}:{m.group(1) if m else '?'}"


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


@dataclass
class RelayConfig:
    target_host: str  # LiveKit SIP host, e.g. xxxx.sip.livekit.cloud
    user: str  # the line's user; only calls for it are relayed
    target_port: int = 5060
    providers: list[str] = field(
        default_factory=lambda: list(TWILIO_SIGNALLING)
    )  # CIDRs allowed to start calls


class Relay:
    """Stateless proxy. send(data, addr) is the socket's sendto; public() gives the address the
    provider sees for us (received/rport from the REGISTER reply, else the local address)."""

    def __init__(
        self,
        cfg: RelayConfig,
        send: Callable[[bytes, tuple[str, int]], None],
        public: Callable[[], tuple[str, int]],
        local: Callable[[], tuple[str, int]] = lambda: ("", 0),
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.c = cfg
        self.send = send
        self.public = public
        self.local = local
        self.on_event = on_event
        self.providers = [ipaddress.ip_network(n, strict=False) for n in cfg.providers]
        self.target: tuple[str, int] | None = None
        self.target_ips: set[str] = set()
        self.registrar_ips: set[str] = set()  # always allowed to start calls
        self.calls: dict[
            str, dict[str, Any]
        ] = {}  # Call-ID -> summary, for status only
        self.counts: dict[str, int] = {}

    async def resolve(self) -> None:
        infos = await asyncio.get_running_loop().getaddrinfo(
            self.c.target_host,
            self.c.target_port,
            family=socket.AF_INET,
            type=socket.SOCK_DGRAM,
        )
        self.target_ips = {str(i[4][0]) for i in infos}
        if self.target is None or self.target[0] not in self.target_ips:
            self.target = (str(infos[0][4][0]), self.c.target_port)

    # -- helpers -----------------------------------------------------------------------------
    def _event(self, kind: str, **data: Any) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        e = {"t": round(time.time(), 3), "kind": kind, **data}
        log.info("relay %s %s", kind, data)
        if self.on_event:
            self.on_event(e)

    def from_provider(self, ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return ip in self.registrar_ips or any(a in n for n in self.providers)

    def _ours(self, host: str, port: int) -> bool:
        return (host, port) in (tuple(self.public()), tuple(self.local()))

    def _reply(self, m: Raw, addr: tuple[str, int], code: str) -> None:
        if m.method == "ACK":
            return
        keep = [
            h
            for h in m.headers
            if m._is(h[0], "via")
            or m._is(h[0], "from")
            or m._is(h[0], "call-id")
            or h[0].lower() == "cseq"
        ]
        to = m.get("to")
        if ";tag=" not in to:
            to += ";tag=sl" + hashlib.sha1(m.get("call-id").encode()).hexdigest()[:8]
        r = Raw(f"SIP/2.0 {code}", [*keep, ["To", to], ["Content-Length", "0"]], b"")
        self.send(r.bytes(), addr)

    def _send_to(self, data: bytes, host: str, port: int) -> None:
        if is_ip(host):
            self.send(data, (host, port))
            return

        async def later() -> None:
            try:
                infos = await asyncio.get_running_loop().getaddrinfo(
                    host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM
                )
                self.send(data, (str(infos[0][4][0]), int(infos[0][4][1])))
            except OSError as e:
                self._event("resolve_failed", host=host, error=repr(e))

        asyncio.get_running_loop().create_task(later())

    # -- entry point ---------------------------------------------------------------------------
    def handle(self, data: bytes, addr: tuple[str, int]) -> bool:
        """Handle one datagram that is not a reply to our own REGISTER. Returns True if used."""
        m = Raw.parse(data)
        if m is None:
            return False
        try:
            if m.is_response:
                return self._response(m, addr)
            return self._request(m, addr)
        except (ValueError, IndexError, OverflowError):  # a malformed message: drop it
            self._event("malformed", source=addr[0])
            return False

    def _response(self, m: Raw, addr: tuple[str, int]) -> bool:
        i = m.first("via")
        if i < 0:
            return False
        vias = split_commas(m.headers[i][1])
        if f"branch={BRANCH_PREFIX}" not in vias[0]:
            return False  # not ours: drop
        ip, cid = addr[0], m.get("call-id")
        if not (self.from_provider(ip) or ip in self.target_ips or cid in self.calls):
            self._event("refused", reason="reply from unknown address", source=ip)
            return True
        rest = vias[1:]
        if rest:
            m.headers[i][1] = ", ".join(rest)
        else:
            del m.headers[i]
            j = m.first("via")
            if j < 0:
                return True  # nowhere to send it
            rest = split_commas(m.headers[j][1])
        host, port = via_target(rest[0])
        self._send_to(m.bytes(), host, port)
        call = self.calls.get(cid)
        # A refused re-INVITE does not end an answered call.
        if (
            call
            and m.cseq_method() == "INVITE"
            and m.status >= 200
            and "answered_at" not in call
        ):
            call["final"] = m.status
            call["answered_at" if m.status < 300 else "ended_at"] = time.time()
        self._event(
            "response",
            status=m.status,
            cseq=m.cseq_method(),
            call_id=cid,
            sdp_media=sdp_addr(m.body),
            toward="livekit"
            if (host, port) == self.target or host in self.target_ips
            else "provider",
        )
        return True

    def _request(self, m: Raw, addr: tuple[str, int]) -> bool:
        ip, port = addr
        cid = m.get("call-id")
        if m.first("via") < 0 or not m.get("cseq"):
            return False
        # Max-Forwards
        mf = m.first("max-forwards")
        if mf >= 0:
            n = int(m.headers[mf][1] or 0)
            if n <= 0:
                self._reply(m, addr, "483 Too Many Hops")
                return True
            m.headers[mf][1] = str(n - 1)
        else:
            m.headers.append(["Max-Forwards", "69"])
        # Our Route entries
        routed = False
        while (ri := m.first("route")) >= 0:
            routes = split_commas(m.headers[ri][1])
            if routes and self._ours(*uri_hostport(routes[0])):
                routed = True
                routes = routes[1:]
                if routes:
                    m.headers[ri][1] = ", ".join(routes)
                else:
                    del m.headers[ri]
                continue
            break
        if routed:
            known = cid in self.calls
            if not (self.from_provider(ip) or ip in self.target_ips or known):
                self._event(
                    "refused",
                    reason="in-dialog request from unknown address",
                    method=m.method,
                    source=ip,
                )
                self._reply(m, addr, "403 Forbidden")
                return True
            ri = m.first("route")
            if ri >= 0:
                host, tport = uri_hostport(split_commas(m.headers[ri][1])[0])
            else:
                host, tport = uri_hostport(m.uri)
            direction = (
                "to livekit"
                if (ip not in self.target_ips and self.from_provider(ip))
                else "to provider"
            )
        else:
            if not self.from_provider(ip):
                self._event(
                    "refused",
                    reason="not from the provider",
                    method=m.method,
                    source=ip,
                )
                self._reply(m, addr, "403 Forbidden")
                return True
            if m.method == "OPTIONS":
                self._reply(m, addr, "200 OK")
                return True
            if m.method not in ("INVITE", "CANCEL", "ACK"):
                self._reply(m, addr, "405 Method Not Allowed")
                return True
            if uri_user(m.uri) != self.c.user and uri_user(m.get("to")) != self.c.user:
                self._event(
                    "refused", reason="not our user", method=m.method, source=ip
                )
                self._reply(m, addr, "404 Not Found")
                return True
            if not self.target:
                self._reply(m, addr, "503 Service Unavailable")
                return True
            parts = m.start.split(" ")
            parts[1] = (
                f"sip:{self.c.user}@{self.c.target_host}:{self.c.target_port};transport=udp"
            )
            m.start = " ".join(parts)
            if m.method == "INVITE":
                pub = self.public()
                m.headers.insert(0, ["Record-Route", f"<sip:{pub[0]}:{pub[1]};lr>"])
                if cid not in self.calls:
                    self._forget_ended()
                    self.calls[cid] = {
                        "started": time.time(),
                        "from": ip,
                        "to": self.target,
                    }
            # CANCEL and ACK follow their INVITE, also when LiveKit's address has changed since.
            host, tport = self.calls.get(cid, {}).get("to", self.target)
            direction = "to livekit"
        # received/rport on the sender's Via, then our own Via on top
        vi = m.first("via")
        vias = split_commas(m.headers[vi][1])
        top = re.sub(r";\s*rport(=\d*)?", "", vias[0])
        top = re.sub(r";\s*received=[^;]+", "", top) + f";received={ip};rport={port}"
        b = re.search(r"branch=([^;,\s]+)", vias[0])
        incoming_branch = b.group(1) if b else cid + m.get("cseq")
        vias[0] = top
        m.headers[vi][1] = ", ".join(vias)
        key = (
            incoming_branch
            if m.method != "ACK" or not routed
            else incoming_branch + "ack"
        )
        branch = (
            BRANCH_PREFIX
            + hashlib.sha1(f"{key}|{self.public()}".encode()).hexdigest()[:16]
        )
        pub = self.public()
        m.headers.insert(
            vi, ["Via", f"SIP/2.0/UDP {pub[0]}:{pub[1]};branch={branch};rport"]
        )
        self._send_to(m.bytes(), host, tport)
        if cid in self.calls and m.method in ("BYE", "CANCEL"):
            self.calls[cid]["ended_by"] = (
                "provider side" if self.from_provider(ip) else "livekit side"
            )
            self.calls[cid]["ended_at"] = time.time()
        self._event(
            "request",
            method=m.method,
            call_id=cid,
            direction=direction,
            sdp_media=sdp_addr(m.body),
        )
        return True

    def _forget_ended(self, keep: float = 300.0, max_age: float = 4 * 3600) -> None:
        now = time.time()
        self.calls = {
            cid: c
            for cid, c in self.calls.items()
            if now - c.get("ended_at", now) < keep and now - c["started"] < max_age
        }

    def active(self, max_age: float = 4 * 3600) -> list[str]:
        """Calls set up through us that have not ended (no BYE or CANCEL seen, not refused)."""
        now = time.time()
        return [
            cid
            for cid, c in self.calls.items()
            if "ended_by" not in c
            and c.get("final", 200) < 300
            and now - c["started"] < max_age
        ]

    def status(self) -> dict[str, Any]:
        return {
            "target": self.c.target_host,
            "counts": dict(self.counts),
            "calls": {
                k: {kk: vv for kk, vv in v.items()}
                for k, v in list(self.calls.items())[-20:]
            },
        }

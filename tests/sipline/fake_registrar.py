"""A small fake SIP registrar for local tests, with knobs for the cases we care about.

route="contact": an incoming call goes to the registered Contact (mode A).
route="source":  it goes to the address the REGISTER came from (mode B/C), whatever the
                 Contact says, as many hosted PBXs and carriers do for NAT.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import time
from dataclasses import dataclass, field

from shipvoice.sipline._line import (
    _hostport,
    contact_uri,
    parse,
    parse_challenge,
    split_contacts,
)


@dataclass
class Binding:
    uri: str
    expires_at: float
    source: tuple[str, int]


@dataclass
class FakeRegistrar:
    users: dict[str, str]
    realm: str = "fake.test"
    challenge: int = 401  # or 407
    qop: bool = True
    min_expires: int = 0  # >0: reply 423 below this
    max_expires: int = 3600
    route: str = "contact"
    forbid: int = 0  # reply 403 to the next N authorized REGISTERs
    drop: int = 0  # drop the next N requests without a reply
    received: str = (
        ""  # report this as our public address (as a provider behind NAT would)
    )
    one_phone: bool = False  # one phone per login: a new sign-in replaces the old one
    drop_params: bool = False  # list Contacts without their URI parameters
    bindings: dict[str, list[Binding]] = field(default_factory=dict)
    seen: list = field(default_factory=list)
    transport: asyncio.DatagramTransport | None = None
    addr: tuple[str, int] = ("127.0.0.1", 0)

    async def start(self, port: int = 0) -> FakeRegistrar:
        loop = asyncio.get_running_loop()
        outer = self

        class P(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                outer._handle(data, addr)

        self.transport, _ = await loop.create_datagram_endpoint(
            P, local_addr=("127.0.0.1", port)
        )
        self.addr = self.transport.get_extra_info("sockname")[:2]
        return self

    def close(self) -> None:
        if self.transport:
            self.transport.close()

    def contacts(self, user: str) -> list[str]:
        now = time.time()
        return [b.uri for b in self.bindings.get(user, []) if b.expires_at > now]

    # -- handling ---------------------------------------------------------------------------
    def _reply(self, m, addr, code: str, extra: list[str] = ()) -> None:
        via = m.get("via")
        via = (
            re.sub(r";rport(?=;|$)", f";rport={addr[1]}", via)
            + f";received={self.received or addr[0]}"
        )
        lines_ = [
            f"SIP/2.0 {code}",
            f"Via: {via}",
            f"From: {m.get('from')}",
            f"To: {m.get('to')};tag=reg{secrets.token_hex(3)}",
            f"Call-ID: {m.get('call-id')}",
            f"CSeq: {m.get('cseq')}",
            *extra,
            "Content-Length: 0",
        ]
        self.transport.sendto(("\r\n".join(lines_) + "\r\n\r\n").encode(), addr)

    def _check_auth(self, m, user: str) -> bool:
        header = m.get("authorization") or m.get("proxy-authorization")
        if not header:
            return False
        p = parse_challenge(header)
        pw = self.users.get(p.get("username", ""))
        if pw is None:
            return False

        def h(s: str) -> str:
            return hashlib.md5(s.encode()).hexdigest()

        ha1, ha2 = h(f"{p['username']}:{self.realm}:{pw}"), h(f"REGISTER:{p['uri']}")
        if p.get("qop") == "auth":
            want = h(f"{ha1}:{p['nonce']}:{p['nc']}:{p['cnonce']}:auth:{ha2}")
        else:
            want = h(f"{ha1}:{p['nonce']}:{ha2}")
        return p.get("response") == want

    def _handle(self, data: bytes, addr) -> None:
        m = parse(data)
        if m is None or m.is_response or m.method != "REGISTER":
            return
        self.seen.append((m, addr))
        if self.drop:
            self.drop -= 1
            return
        user = re.search(r"sip:([^@>]+)@", m.get("to")).group(1)
        if not self._check_auth(m, user):
            name = "WWW-Authenticate" if self.challenge == 401 else "Proxy-Authenticate"
            qop = ', qop="auth"' if self.qop else ""
            code = (
                "401 Unauthorized"
                if self.challenge == 401
                else "407 Proxy Authentication Required"
            )
            self._reply(
                m,
                addr,
                code,
                [
                    f'{name}: Digest realm="{self.realm}", nonce="{secrets.token_hex(8)}", '
                    f"algorithm=MD5{qop}"
                ],
            )
            return
        if self.forbid:
            self.forbid -= 1
            self._reply(m, addr, "403 Forbidden")
            return
        contacts = [c for v in m.all("contact") for c in split_contacts(v)]
        exp = int(m.get("expires") or 3600)
        if contacts and 0 < exp < self.min_expires:
            self._reply(
                m, addr, "423 Interval Too Brief", [f"Min-Expires: {self.min_expires}"]
            )
            return
        exp = min(exp, self.max_expires)
        b = self.bindings.setdefault(user, [])
        for c in contacts:
            uri = contact_uri(c)
            b[:] = [x for x in b if x.uri != uri]
            if exp > 0:
                if self.one_phone:
                    b.clear()
                b.append(Binding(uri, time.time() + exp, addr))
        now = time.time()
        extra = [
            f"Contact: <{x.uri.split(';', 1)[0] if self.drop_params else x.uri}>;"
            f"expires={round(x.expires_at - now)}"
            for x in b
            if x.expires_at > now
        ]
        self._reply(m, addr, "200 OK", extra)

    # -- an incoming call -----------------------------------------------------------------
    def call(self, user: str) -> list[tuple[str, int]]:
        """Send an INVITE for user per self.route; returns where it went."""
        sent = []
        for b in self.bindings.get(user, []):
            if b.expires_at < time.time():
                continue
            if self.route == "contact":
                host, port = _hostport(b.uri.split("@", 1)[1].split(";", 1)[0])
                target, ruri = (host, port), b.uri
            else:
                target, ruri = b.source, f"sip:{user}@{b.source[0]}:{b.source[1]}"
            invite = (
                f"INVITE {ruri} SIP/2.0\r\nVia: SIP/2.0/UDP {self.addr[0]}:{self.addr[1]};branch=z9hG4bK{secrets.token_hex(6)}\r\n"
                f"From: <sip:caller@{self.realm}>;tag=c1\r\nTo: <sip:{user}@{self.realm}>\r\n"
                f"Call-ID: call-{secrets.token_hex(6)}\r\nCSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n"
            )
            self.transport.sendto(invite.encode(), target)
            sent.append(target)
        return sent


class Listener:
    """A UDP socket that records SIP requests: stands in for LiveKit's SIP address."""

    def __init__(self) -> None:
        self.got: list = []
        self.addr = ("127.0.0.1", 0)

    async def start(self) -> Listener:
        outer = self

        class P(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                m = parse(data)
                if m and not m.is_response:
                    outer.got.append(m)

        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            P, local_addr=("127.0.0.1", 0)
        )
        self.addr = self.transport.get_extra_info("sockname")[:2]
        return self

    def close(self) -> None:
        self.transport.close()

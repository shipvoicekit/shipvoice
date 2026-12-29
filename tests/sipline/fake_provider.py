"""A strict fake provider (registrar plus call server) and a fake LiveKit caller, for outgoing calls.

FakeProvider strict mode answers an INVITE only when
- it carries a valid digest login of a known user (challenge first),
- it comes from the address that user's REGISTER came from,
- the caller (From user) is exactly that user, at the provider's own domain,
- the number dialled is 11 digits with no plus.
Anything else gets 403, as a strict hosted PBX does.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from typing import Any

from shipvoice.sipline._line import digest, parse, parse_challenge
from shipvoice.sipline._relay import (
    Raw,
    split_commas,
    uri_hostport,
    uri_user,
    via_target,
)
from tests.sipline.fake_registrar import FakeRegistrar

SDP_PROV = b"v=0\r\no=- 7 7 IN IP4 127.0.0.1\r\ns=-\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio 30000 RTP/AVP 0\r\n"
SDP_LK = b"v=0\r\no=- 8 8 IN IP4 127.0.0.1\r\ns=-\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio 40000 RTP/AVP 0\r\n"


def _h(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()


@dataclass
class FakeProvider(FakeRegistrar):
    strict: bool = True
    answer: str = "answer"  # answer | busy | ring
    invite_users: dict[str, str] | None = None  # passwords for INVITE (default: users)
    invite_challenge: int = 407
    invites: list = field(default_factory=list)  # (Raw, addr) of every INVITE
    requests: list = field(default_factory=list)  # (Raw, addr) of every other request
    refused: list = field(default_factory=list)  # reasons for each 403
    dialogs: dict[str, dict[str, Any]] = field(default_factory=dict)
    seq: int = 100
    challenge_bye: bool = False  # ask for the login on BYE too, as some PBXs do
    challenge_reinvite: bool = False  # and on a re-INVITE
    acks: list = field(default_factory=list)  # every ACK

    def _handle(self, data: bytes, addr) -> None:  # type: ignore[override]
        m = parse(data)
        if m is None or m.is_response:
            return
        if m.method == "REGISTER":
            super()._handle(data, addr)
            return
        r = Raw.parse(data)
        assert r
        if r.method == "INVITE":
            self._invite(r, addr)
        else:
            self.requests.append((r, addr))
            self._in_dialog(r, addr)

    def _send_reply(self, r: Raw, addr, code: str, extra=(), body=b"", tag="") -> None:
        vias = [h for h in r.headers if r._is(h[0], "via")]
        to = r.get("to")
        if tag and ";tag=" not in to:
            to += f";tag={tag}"
        h = [
            *[list(v) for v in vias],
            ["From", r.get("from")],
            ["To", to],
            ["Call-ID", r.get("call-id")],
            ["CSeq", r.get("cseq")],
        ]
        h += [list(x) for x in extra]
        h.append(["Content-Length", str(len(body))])
        self.transport.sendto(
            Raw(f"SIP/2.0 {code}", h, body).bytes(),
            via_target(split_commas(vias[0][1])[0]),
        )

    def _auth_ok(self, r: Raw) -> bool:
        header = r.get("proxy-authorization") or r.get("authorization")
        if not header:
            return False
        p = parse_challenge(header)
        pw = (self.invite_users or self.users).get(p.get("username", ""))
        if pw is None:
            return False
        ha1, ha2 = _h(f"{p['username']}:{self.realm}:{pw}"), _h(f"INVITE:{p['uri']}")
        if p.get("qop") == "auth":
            want = _h(f"{ha1}:{p['nonce']}:{p['nc']}:{p['cnonce']}:auth:{ha2}")
        else:
            want = _h(f"{ha1}:{p['nonce']}:{ha2}")
        return p.get("response") == want

    def _invite(self, r: Raw, addr) -> None:
        cid = r.get("call-id")
        d = self.dialogs.get(cid)
        if d and tag_of(r.get("to")):  # re-INVITE inside a dialog
            self.requests.append((r, addr))
            if self.challenge_reinvite and not (
                r.get("proxy-authorization") or r.get("authorization")
            ):
                self._send_reply(
                    r,
                    addr,
                    "407 Proxy Authentication Required",
                    [
                        [
                            "Proxy-Authenticate",
                            f'Digest realm="{self.realm}", nonce="{secrets.token_hex(8)}", algorithm=MD5',
                        ]
                    ],
                )
                return
            self._send_reply(
                r,
                addr,
                "200 OK",
                [["Contact", f"<sip:prov@{self.addr[0]}:{self.addr[1]}>"]],
                SDP_PROV,
            )
            return
        self.invites.append((r, addr))
        if not self._auth_ok(r):
            name = (
                "Proxy-Authenticate"
                if self.invite_challenge == 407
                else "WWW-Authenticate"
            )
            code = (
                "407 Proxy Authentication Required"
                if self.invite_challenge == 407
                else "401 Unauthorized"
            )
            self._send_reply(
                r,
                addr,
                code,
                [
                    [
                        name,
                        f'Digest realm="{self.realm}", nonce="{secrets.token_hex(8)}", algorithm=MD5, qop="auth"',
                    ]
                ],
                tag="ch" + secrets.token_hex(3),
            )
            return
        if self.strict:
            user = re.sub(r"^sips?:", "", r.get("from").split("<")[-1]).split("@")[0]
            fhost = uri_hostport(r.get("from"))[0]
            sources = {b.source for bs in self.bindings.values() for b in bs}
            dialled = uri_user(r.uri)
            reason = ""
            if addr not in sources:
                reason = "not from a registered address"
            elif user not in self.users:
                reason = f"caller {user!r} is not a line"
            elif fhost != self.realm:
                reason = f"caller domain {fhost!r} is not ours"
            elif not re.fullmatch(r"1\d{10}", dialled):
                reason = "number not 11 digits without plus"
            if reason:
                self.refused.append(reason)
                self._send_reply(
                    r, addr, "403 Forbidden", tag="rf" + secrets.token_hex(3)
                )
                return
        tag = "pv" + secrets.token_hex(3)
        rr = [["Record-Route", v] for k, v in r.headers if k.lower() == "record-route"]
        contact = [["Contact", f"<sip:prov@{self.addr[0]}:{self.addr[1]}>"]]
        self.dialogs[cid] = {
            "invite": r,
            "addr": addr,
            "tag": tag,
            "rr": [v for _, v in rr],
            "state": "early",
        }
        self._send_reply(r, addr, "100 Trying")
        if self.answer == "busy":
            self._send_reply(r, addr, "486 Busy Here", tag=tag)
            self.dialogs[cid]["state"] = "failed"
            return
        self._send_reply(r, addr, "180 Ringing", [*rr, *contact], tag=tag)
        if self.answer == "answer":
            self._send_reply(
                r,
                addr,
                "200 OK",
                [*rr, *contact, ["Content-Type", "application/sdp"]],
                SDP_PROV,
                tag=tag,
            )
            self.dialogs[cid]["state"] = "confirmed"

    def _in_dialog(self, r: Raw, addr) -> None:
        cid = r.get("call-id")
        d = self.dialogs.get(cid)
        if r.method == "ACK":
            self.acks.append(r)
            return
        if r.method == "CANCEL":
            if not d or d["state"] != "early":
                self._send_reply(r, addr, "481 Call/Transaction Does Not Exist")
                return
            self._send_reply(r, addr, "200 OK", tag=d["tag"])
            d["state"] = "cancelled"
            self._send_reply(
                d["invite"], d["addr"], "487 Request Terminated", tag=d["tag"]
            )
            return
        if r.method == "BYE":
            if self.challenge_bye and not (
                r.get("proxy-authorization") or r.get("authorization")
            ):
                self._send_reply(
                    r,
                    addr,
                    "407 Proxy Authentication Required",
                    [
                        [
                            "Proxy-Authenticate",
                            f'Digest realm="{self.realm}", nonce="{secrets.token_hex(8)}", algorithm=MD5',
                        ]
                    ],
                )
                return
            if not d:
                self._send_reply(r, addr, "481 Call/Transaction Does Not Exist")
                return
            d["state"] = "ended"
            self._send_reply(r, addr, "200 OK")
            return
        self._send_reply(r, addr, "200 OK")

    def bye(self, cid: str) -> None:
        """The provider hangs up: BYE along the route set (Record-Route, top first)."""
        d = self.dialogs[cid]
        inv: Raw = d["invite"]
        self.seq += 1
        host, port = uri_hostport(d["rr"][0])
        lk_contact = re.search(r"<([^>]*)>", inv.get("contact")).group(1)
        h = [
            [
                "Via",
                f"SIP/2.0/UDP {self.addr[0]}:{self.addr[1]};branch=z9hG4bKpb{secrets.token_hex(4)};rport",
            ],
            ["Max-Forwards", "70"],
            ["Route", ", ".join(d["rr"])],
            ["From", inv.get("to") + f";tag={d['tag']}"],
            ["To", inv.get("from")],
            ["Call-ID", cid],
            ["CSeq", f"{self.seq} BYE"],
            ["Content-Length", "0"],
        ]
        d["state"] = "ended"
        self.transport.sendto(
            Raw(f"BYE {lk_contact} SIP/2.0", h, b"").bytes(), (host, port)
        )


def tag_of(v: str) -> str:
    m = re.search(r";\s*tag=([^;>\s]+)", v)
    return m.group(1) if m else ""


class FakeLiveKit:
    """Places a call the way LiveKit's outbound trunk does: From +number@its own host, a plus on
    the number, digest login when challenged (CSeq + 1), ACK, BYE, CANCEL; answers BYE."""

    def __init__(
        self,
        user: str,
        password: str,
        number: str = "+15551234567",
        caller: str = "+15550001111",
    ) -> None:
        self.user, self.password = user, password
        self.number, self.caller = number, caller
        self.responses: list[Raw] = []
        self.requests: list[Raw] = []
        self.cid = secrets.token_hex(6) + "@lk"
        self.tag = "lk" + secrets.token_hex(3)
        self.cseq = 1
        self.route: list[str] = []
        self.remote: str = ""
        self.to = ""
        self.final: asyncio.Future | None = None
        self.target = ("127.0.0.1", 0)
        self.tcp: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None

    async def start(self, target, tcp: bool = False) -> FakeLiveKit:
        self.target = target
        loop = asyncio.get_running_loop()
        outer = self
        if tcp:
            reader, writer = await asyncio.open_connection(*target)
            self.tcp = (reader, writer)
            self.addr = writer.get_extra_info("sockname")[:2]
            self.transport_name = "TCP"
            self._reader_task = loop.create_task(self._tcp_loop(reader))
        else:

            class P(asyncio.DatagramProtocol):
                def datagram_received(self, data, addr):
                    outer._got(data, addr)

            self.transport, _ = await loop.create_datagram_endpoint(
                P, local_addr=("127.0.0.1", 0)
            )
            self.addr = self.transport.get_extra_info("sockname")[:2]
            self.transport_name = "UDP"
        return self

    async def _tcp_loop(self, reader) -> None:
        buf = b""
        while data := await reader.read(65536):
            buf += data
            while b"\r\n\r\n" in buf:
                head, _, rest = buf.partition(b"\r\n\r\n")
                n = int(
                    (
                        re.search(rb"(?im)^content-length\s*:\s*(\d+)", head)
                        or [0, b"0"]
                    )[1]
                )
                if len(rest) < n:
                    break
                self._got(head + b"\r\n\r\n" + rest[:n], self.target)
                buf = rest[n:]

    def close(self) -> None:
        if self.tcp:
            self.tcp[1].close()
        else:
            self.transport.close()

    def _send(self, r: Raw, addr=None) -> None:
        data = r.bytes()
        if self.tcp:
            self.tcp[1].write(data)
        else:
            self.transport.sendto(data, addr or self.target)

    def _via(self, branch: str) -> list[str]:
        return [
            "Via",
            f"SIP/2.0/{self.transport_name} {self.addr[0]}:{self.addr[1]};branch={branch};rport",
        ]

    def invite(self, auth: str = "") -> None:
        if self.final is None:
            self.final = asyncio.get_running_loop().create_future()
        self.branch = "z9hG4bKlk" + secrets.token_hex(4)
        ruri = f"sip:{self.number}@{self.target[0]}:{self.target[1]};transport={self.transport_name.lower()}"
        self.ruri = ruri
        h = [
            self._via(self.branch),
            ["Max-Forwards", "70"],
            [
                "From",
                f'"{self.caller}" <sip:{self.caller}@lk.sip.example>;tag={self.tag}',
            ],
            ["To", f"<sip:{self.number}@{self.target[0]}>"],
            ["Call-ID", self.cid],
            ["CSeq", f"{self.cseq} INVITE"],
            [
                "Contact",
                f"<sip:lk@{self.addr[0]}:{self.addr[1]};transport={self.transport_name.lower()}>",
            ],
            ["P-Asserted-Identity", f"<sip:{self.caller}@lk.sip.example>"],
            ["Content-Type", "application/sdp"],
            ["Content-Length", str(len(SDP_LK))],
        ]
        if auth:
            h.append(["Proxy-Authorization", auth])
        self.invite_msg = Raw(f"INVITE {ruri} SIP/2.0", h, SDP_LK)
        self._send(self.invite_msg)

    def _got(self, data: bytes, addr) -> None:
        r = Raw.parse(data)
        if r is None:
            return
        if not r.is_response:
            self.requests.append(r)
            if r.method != "ACK":
                h = [
                    list(x)
                    for x in r.headers
                    if r._is(x[0], "via")
                    or r._is(x[0], "from")
                    or r._is(x[0], "to")
                    or r._is(x[0], "call-id")
                    or x[0].lower() == "cseq"
                ]
                self._send(
                    Raw("SIP/2.0 200 OK", [*h, ["Content-Length", "0"]], b""),
                    via_target(split_commas(r.get("via"))[0]),
                )
            return
        self.responses.append(r)
        if r.cseq_method() != "INVITE":
            return
        if r.status in (401, 407) and not getattr(self, "_tried", False):
            self._tried = True
            self._ack_failure(r)
            ch = parse_challenge(
                r.get("proxy-authenticate") or r.get("www-authenticate")
            )
            self.cseq += 1
            self.invite(
                digest(
                    "INVITE",
                    self.ruri,
                    self.user,
                    self.password,
                    ch,
                    1,
                    secrets.token_hex(4),
                )
            )
            return
        if r.status >= 300:
            self._ack_failure(r)
        if r.status >= 200:
            if r.status < 300:
                self.to = r.get("to")
                self.route = list(
                    reversed(
                        [
                            x
                            for k, v in r.headers
                            if k.lower() == "record-route"
                            for x in split_commas(v)
                        ]
                    )
                )
                self.remote = re.search(r"<([^>]*)>", r.get("contact")).group(1)
                self._in_dialog("ACK", cseq=self.cseq)
            if self.final and not self.final.done():
                self.final.set_result(r)

    def _ack_failure(self, r: Raw) -> None:
        h = [
            self._via(self.branch),
            ["Max-Forwards", "70"],
            ["From", self.invite_msg.get("from")],
            ["To", r.get("to")],
            ["Call-ID", self.cid],
            ["CSeq", f"{self.cseq} ACK"],
            ["Content-Length", "0"],
        ]
        self._send(Raw(f"ACK {self.ruri} SIP/2.0", h, b""))

    def _in_dialog(
        self, method: str, cseq: int | None = None, route: list[str] | None = None
    ) -> None:
        if cseq is None:
            self.cseq += 1
            cseq = self.cseq
        rt = self.route if route is None else route
        h = [
            self._via("z9hG4bKlk" + secrets.token_hex(4)),
            ["Max-Forwards", "70"],
            *([["Route", ", ".join(rt)]] if rt else []),
            ["From", self.invite_msg.get("from")],
            ["To", self.to],
            ["Call-ID", self.cid],
            ["CSeq", f"{cseq} {method}"],
            ["Content-Length", "0"],
        ]
        dest = uri_hostport(rt[0]) if rt else uri_hostport(self.remote)
        self._send(Raw(f"{method} {self.remote} SIP/2.0", h, b""), dest)

    def bye(self) -> None:
        self._in_dialog("BYE")

    def cancel(self) -> None:
        h = [
            self._via(self.branch),
            ["Max-Forwards", "70"],
            ["From", self.invite_msg.get("from")],
            ["To", self.invite_msg.get("to")],
            ["Call-ID", self.cid],
            ["CSeq", f"{self.cseq} CANCEL"],
            ["Content-Length", "0"],
        ]
        self._send(Raw(f"CANCEL {self.ruri} SIP/2.0", h, b""))

    def got(self, method: str = "", status: int = 0, cseq: str = "") -> list[Raw]:
        out = self.requests if method else self.responses
        return [
            r
            for r in out
            if (not method or r.method == method)
            and (not status or r.status == status)
            and (not cseq or r.cseq_method() == cseq)
        ]

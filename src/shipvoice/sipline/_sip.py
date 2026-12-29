"""SIP messages and digest logins, on aiosipua. The only file that imports it.

aiosipua (MIT, pinned in the sipline extra) parses the header section: start line, folded
lines, compact names, and comma lists split into one value per line. Around it we keep what a
relay needs that aiosipua does not give:

- Bytes survive. aiosipua decodes headers as UTF-8 with replacement, so a caller name in
  Latin-1 would be lost; we hand it the header section decoded as Latin-1 (one character per
  byte) and write it back the same way, so every header byte returns unchanged. The body
  (SDP) never passes through it: it is kept as the bytes that came in.
- Header lines are a list we edit in place (insert our Via on top, drop a Route). Lines of
  the same name keep their order; lines of different names come back grouped by name, which
  SIP allows (RFC 3261 7.3.1).

To move to our own fork, change the imports below.
"""

from __future__ import annotations

import hmac

from aiosipua.auth import SipDigestAuth, build_credentials
from aiosipua.header_codec import parse_auth, stringify_auth
from aiosipua.headers import AuthChallenge, prettify_header_name
from aiosipua.message import SipMessage, SipRequest

__all__ = ["Raw", "check_digest", "digest", "parse", "parse_challenge"]

_COMPACT = {
    "v": "via",
    "m": "contact",
    "f": "from",
    "t": "to",
    "i": "call-id",
    "l": "content-length",
}


def _name(k: str) -> str:
    k = k.lower()
    return _COMPACT.get(k, k)


class Raw:
    """A SIP message: its start line, its header lines in order, its body as bytes."""

    __slots__ = ("body", "headers", "start")

    def __init__(self, start: str, headers: list[list[str]], body: bytes = b"") -> None:
        self.start = start
        self.headers = headers  # [name, value]
        self.body = body

    @classmethod
    def parse(cls, data: bytes) -> Raw | None:
        """None for anything that is not a SIP message (a CRLF keep-alive, a stray packet)."""
        head, sep, body = data.partition(b"\r\n\r\n")
        if not sep or not head.strip():
            return None
        try:
            # The body goes along so aiosipua sees the length it was promised (else it logs
            # "Body shorter than Content-Length"); ours stays the bytes that came in.
            m = SipMessage.parse(head.decode("latin-1").encode() + b"\r\n\r\n" + body)
        except (ValueError, IndexError):
            return None
        if isinstance(m, SipRequest):
            start = f"{m.method} {m.uri} SIP/2.0"
        else:
            if not 100 <= m.status_code <= 699:
                return None
            start = f"SIP/2.0 {m.status_code} {m.reason_phrase}".rstrip()
        headers = [
            [prettify_header_name(k) if k.islower() else k, v]
            for k, values in m.headers.items()
            for v in values
        ]
        return cls(start, headers, body)

    def bytes(self) -> bytes:
        head = (
            self.start
            + "\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in self.headers)
            + "\r\n"
        )
        try:
            return head.encode("latin-1") + self.body
        except UnicodeEncodeError:  # a value we wrote ourselves with wider characters
            return head.encode("utf-8") + self.body

    @property
    def is_response(self) -> bool:
        return self.start[:4].upper() == "SIP/"

    @property
    def method(self) -> str:
        return "" if self.is_response else self.start.split(" ", 1)[0]

    @property
    def status(self) -> int:
        return int(self.start.split(" ", 2)[1]) if self.is_response else 0

    @property
    def uri(self) -> str:
        return self.start.split(" ")[1]

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def _is(self, k: str, name: str) -> bool:
        return _name(k) == name

    def first(self, name: str) -> int:
        """Index of the first header line with this name (compact forms count), or -1."""
        return next(
            (i for i, (k, _) in enumerate(self.headers) if self._is(k, name)), -1
        )

    def all(self, name: str) -> list[str]:
        name = _name(name)
        return [v for k, v in self.headers if self._is(k, name)]

    def get(self, name: str, default: str = "") -> str:
        i = self.first(_name(name))
        return self.headers[i][1] if i >= 0 else default

    def cseq_method(self) -> str:
        return self.get("cseq").split()[-1] if self.get("cseq") else ""


def parse(data: bytes) -> Raw | None:
    return Raw.parse(data)


# -- digest logins ----------------------------------------------------------------------------


def parse_challenge(value: str) -> dict[str, str]:
    """A WWW-/Proxy-Authenticate or Authorization value as a dict (keys lower case)."""
    a = parse_auth(value or "")
    return {"scheme": a.scheme, **{k.lower(): v for k, v in a.params.items()}}


def digest(
    method: str,
    uri: str,
    user: str,
    password: str,
    ch: dict[str, str],
    nc: int,
    cnonce: str,
) -> str:
    """The Authorization (or Proxy-Authorization) value answering one challenge.

    MD5 and SHA-256, with or without qop=auth. Raises ValueError for what aiosipua does not
    answer (the -sess algorithms, auth-int only): the caller treats it as a refused login.
    """
    params = {k: v for k, v in ch.items() if k != "scheme"}
    creds = build_credentials(
        SipDigestAuth(user, password),
        AuthChallenge(scheme=ch.get("scheme") or "Digest", params=params),
        method,
        uri,
        nonce_count=nc,
        cnonce=cnonce,
    )
    if creds is None:
        raise ValueError(f"cannot answer a {params.get('algorithm', 'MD5')} challenge")
    return stringify_auth(creds)


def check_digest(value: str, method: str, user: str, realm: str, password: str) -> bool:
    """True if this Authorization value is a correct MD5 login for user@realm."""
    p = parse_challenge(value)
    if p.get("username") != user or p.get("realm") != realm or not p.get("nonce"):
        return False
    qop = p.get("qop", "")
    ch = {"scheme": "Digest", "realm": realm, "nonce": p["nonce"], "algorithm": "MD5"}
    if qop:
        ch["qop"] = qop
    try:
        nc = int(p.get("nc", "1"), 16)
    except ValueError:
        return False
    want = parse_challenge(
        digest(method, p.get("uri", ""), user, password, ch, nc, p.get("cnonce", ""))
    )
    return hmac.compare_digest(p.get("response", ""), want.get("response", ""))

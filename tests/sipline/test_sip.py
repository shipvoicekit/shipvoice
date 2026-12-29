"""SIP message reading and writing on aiosipua: what a relay needs to pass through unchanged."""

from __future__ import annotations

import hashlib

from shipvoice.sipline._line import same_uri
from shipvoice.sipline._sip import Raw, check_digest, digest, parse_challenge

SDP = b"v=0\r\no=- 1 1 IN IP4 10.0.0.1\r\ns=-\r\nc=IN IP4 10.0.0.1\r\nm=audio 4000 RTP/AVP 0\r\n"


def msg(*lines: str, body: bytes = b"") -> bytes:
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body


def test_folded_header_is_joined():
    m = Raw.parse(msg("OPTIONS sip:a@b SIP/2.0", "Subject: one", "  two", "Call-ID: x"))
    assert m and m.get("subject") == "one two" and m.get("call-id") == "x"


def test_compact_names_are_read():
    m = Raw.parse(
        msg(
            "BYE sip:a@b SIP/2.0",
            "v: SIP/2.0/UDP h;branch=z9hG4bK1",
            "i: c1",
            "f: <sip:x@y>;tag=1",
            "t: <sip:a@b>",
            "l: 0",
        )
    )
    assert m and m.get("call-id") == "c1" and m.get("via").endswith("z9hG4bK1")
    assert m.get("from") == "<sip:x@y>;tag=1" and m.get("to") == "<sip:a@b>"


def test_two_record_route_lines_keep_their_order():
    m = Raw.parse(
        msg(
            "SIP/2.0 200 OK",
            "Record-Route: <sip:p1;lr>",
            "Record-Route: <sip:p2;lr>, <sip:p3;lr>",
            "Call-ID: x",
        )
    )
    assert m and m.all("record-route") == ["<sip:p1;lr>", "<sip:p2;lr>", "<sip:p3;lr>"]


def test_latin1_caller_name_and_sdp_survive_byte_for_byte():
    name = '"Ren\xe9e M\xfcller"'.encode("latin-1")  # not valid UTF-8
    raw = (
        b"INVITE sip:100@pbx SIP/2.0\r\nFrom: "
        + name
        + b" <sip:1@x>;tag=a\r\nCall-ID: c\r\n"
        b"Content-Type: application/sdp\r\nContent-Length: "
        + str(len(SDP)).encode()
        + b"\r\n\r\n"
        + SDP
    )
    m = Raw.parse(raw)
    assert m and m.body == SDP
    out = m.bytes()
    assert name in out and out.endswith(SDP)
    utf8 = raw.replace(name, '"Ren\u00e9e"'.encode())
    m2 = Raw.parse(utf8)
    assert m2 and '"Ren\u00e9e"'.encode() in m2.bytes()


def test_sip_uri_with_parameters_and_headers():
    uri = "sip:+15550000001@pbx.example:5080;transport=tcp;user=phone?X-Tag=1"
    m = Raw.parse(msg(f"INVITE {uri} SIP/2.0", f"To: <{uri}>", "Call-ID: c"))
    assert m and m.uri == uri and m.method == "INVITE"
    assert same_uri(m.get("to"), "sip:+15550000001@PBX.example:5080")


def test_response_with_no_reason_text():
    m = Raw.parse(msg("SIP/2.0 200", "Call-ID: c", "CSeq: 2 BYE"))
    assert m and m.is_response and m.status == 200 and m.cseq_method() == "BYE"


def test_uppercase_sip_scheme():
    m = Raw.parse(
        msg(
            "INVITE SIP:100@PBX.example SIP/2.0",
            "To: <SIP:100@pbx.example>",
            "Call-ID: c",
        )
    )
    assert m and m.method == "INVITE" and m.uri == "SIP:100@PBX.example"
    assert same_uri(m.get("to"), "sip:100@pbx.example:5060")


def test_crlf_keepalive_is_not_a_message():
    assert Raw.parse(b"\r\n\r\n") is None
    assert Raw.parse(b"\r\n") is None


def test_digest_matches_rfc_2617_and_checks_back():
    ch = parse_challenge(
        'Digest realm="r", nonce="n1", qop="auth,auth-int", opaque="o"'
    )
    value = digest("REGISTER", "sip:r", "u", "pw", ch, 1, "cn")
    p = parse_challenge(value)

    def h(s: str) -> str:
        return hashlib.md5(s.encode()).hexdigest()

    want = h(f"{h('u:r:pw')}:n1:00000001:cn:auth:{h('REGISTER:sip:r')}")
    assert p["response"] == want and p["qop"] == "auth" and p["opaque"] == "o"
    assert check_digest(value, "REGISTER", "u", "r", "pw")
    assert not check_digest(value, "REGISTER", "u", "r", "wrong")


def test_sess_digest_is_refused_not_guessed():
    ch = parse_challenge('Digest realm="r", nonce="n1", algorithm=MD5-sess, qop="auth"')
    try:
        digest("REGISTER", "sip:r", "u", "pw", ch, 1, "cn")
    except ValueError:
        return
    raise AssertionError("MD5-sess should be refused")

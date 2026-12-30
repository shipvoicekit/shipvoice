"""Outgoing calls: what a stranger, a stale call or a bad connection must not be able to do.

Each test is one finding of the PR 106 review (A1-A6, B7-B13) or of the rehearsal."""

import asyncio
import logging
import socket
import time

import pytest

from shipvoice.sipline import _line as lines
from shipvoice.sipline import _outbound as out
from shipvoice.sipline._outbound import BRANCH, TOKEN, VTOKEN, Outbound, OutboundConfig
from shipvoice.sipline._sip import Raw, digest, parse, parse_challenge
from tests.sipline.test_outbound import LK_PW, LK_USER, call, done, setup, until

PROV = ("192.0.2.1", 5060)
LK = ("198.51.100.7", 5080)


def outbound(**kw):
    sent: list[tuple[bytes, tuple[str, int]]] = []
    prov = kw.pop("provider", lambda: PROV)
    ev: list[dict] = []
    o = Outbound(
        OutboundConfig(username=LK_USER, password=LK_PW),
        line_user="1001",
        auth_user="1001",
        line_password="x",
        domain="example.test",
        send_udp=lambda d, a: sent.append((d, a)),
        provider=prov,
        is_provider=kw.pop("is_provider", lambda a: a == PROV),
        public=lambda: ("192.0.2.2", 5070),
        on_event=ev.append,
    )
    return o, sent, ev


def req(method, ruri, to_tag="", cid="c1", route="", branch="z9hG4bKlk1", extra=()):
    h = [["Via", f"SIP/2.0/UDP {LK[0]}:{LK[1]};branch={branch};rport"]]
    if route:
        h.append(["Route", route])
    h += [
        ["From", "<sip:+15550001111@lk.example>;tag=lkf"],
        ["To", f"<{ruri}>" + (f";tag={to_tag}" if to_tag else "")],
        ["Call-ID", cid],
        ["CSeq", f"1 {method}"],
        *[list(x) for x in extra],
        ["Content-Length", "0"],
    ]
    return Raw(f"{method} {ruri} SIP/2.0", h, b"").bytes()


def statuses(sent):
    return [m.status for d, _ in sent if (m := Raw.parse(d)) and m.is_response]


# -- A1 ---------------------------------------------------------------------------------------
def test_ack_and_cancel_of_other_calls_are_left_to_the_relay():
    """LiveKit's ACK for its own re-INVITE on an incoming call, and its CANCEL, are not ours."""
    o, sent, ev = outbound()
    ack = req("ACK", "sip:+15557654321@192.0.2.2", to_tag="theirs")
    assert o.handle(ack, LK) is False
    assert o.handle(req("CANCEL", "sip:+15557654321@192.0.2.2"), LK) is False
    assert sent == [] and ev == []


def test_ack_for_our_own_407_is_taken_quietly():
    o, sent, ev = outbound()
    inv = req("INVITE", "sip:+15557654321@192.0.2.2")
    assert o.handle(inv, LK)  # 407
    tag = o._our_tag(Raw.parse(inv))
    assert o.handle(req("ACK", "sip:+15557654321@192.0.2.2", to_tag=tag), LK) is True
    assert statuses(sent) == [407] and ev == []


# -- A2 ---------------------------------------------------------------------------------------
def _login(o, sent, ruri, uri=None, nc=1):
    o.handle(req("INVITE", ruri, branch="z9hG4bKch"), LK)
    ch = parse_challenge(Raw.parse(sent[-1][0]).get("proxy-authenticate"))
    return digest("INVITE", uri or ruri, LK_USER, LK_PW, ch, nc, "cn")


def test_a_login_works_only_for_its_own_number():
    o, sent, _ = outbound()
    a = "sip:+15557654321@192.0.2.2"
    b = "sip:+19005550000@192.0.2.2"
    auth = _login(o, sent, a, uri=a)
    o.handle(
        req("INVITE", b, branch="z9hG4bKb", extra=[["Proxy-Authorization", auth]]), LK
    )
    assert statuses(sent)[-1] == 403


def test_a_login_is_accepted_once_and_a_redial_is_challenged_again():
    o, sent, _ = outbound()
    a = "sip:+15557654321@192.0.2.2"
    auth = _login(o, sent, a)
    first = req(
        "INVITE", a, branch="z9hG4bK1", cid="c1", extra=[["Proxy-Authorization", auth]]
    )
    o.handle(first, LK)
    assert statuses(sent)[-1] == 100
    o.handle(first, LK)  # a retransmission: same call, sent on again, no new answer
    assert statuses(sent)[-1] == 100 and len(o.setup) == 1
    o.handle(
        req(
            "INVITE",
            a,
            branch="z9hG4bK2",
            cid="c2",
            extra=[["Proxy-Authorization", auth]],
        ),
        ("203.0.113.5", 5060),
    )  # the same login replayed, from anywhere
    assert statuses(sent)[-1] == 407 and len(o.setup) == 1


# -- A3 ---------------------------------------------------------------------------------------
def _route(o, cid="c1", purpose="route", **extra):
    tok = o._seal(
        {
            "o": 0,
            "lf": "a",
            "lt": "b",
            "pf": "c",
            "pt": "d",
            "lk": "lkf",
            "tr": "udp",
            "c": cid,
            **extra,
        },
        purpose,
    )
    return f"<sip:192.0.2.2:5070;lr;{TOKEN}={tok}>"


@pytest.mark.parametrize(
    "msg",
    [
        req(
            "BYE", "sip:x@192.0.2.1", to_tag="t", cid="other", route="R"
        ),  # another call
        req("REGISTER", "sip:192.0.2.1", to_tag="t", route="R"),  # a sign-in
        req("INVITE", "sip:+1900@192.0.2.1", route="R"),  # a new call (no To tag)
        req(
            "MESSAGE", "sip:x@192.0.2.1", to_tag="t", route="R"
        ),  # not a call's request
    ],
)
def test_a_route_token_opens_only_its_own_call(msg):
    o, sent, ev = outbound()
    msg = msg.replace(b"Route: R", f"Route: {_route(o)}".encode())
    assert o.handle(msg, LK) is True
    assert statuses(sent) == [403] and ev[-1]["kind"] == "refused"


def test_tokens_of_one_kind_are_refused_as_another():
    o, sent, _ = outbound()
    msg = req("BYE", "sip:x@192.0.2.1", to_tag="t", route=_route(o, purpose="via"))
    o.handle(msg, LK)
    assert statuses(sent) == [403]


def test_a_provider_side_request_from_another_address_is_refused():
    o, sent, _ = outbound()
    h = req("INVITE", "sip:x@192.0.2.1", to_tag="lkf", route=_route(o))  # a re-INVITE
    h = h.replace(b";tag=lkf\r\nTo", b";tag=pv1\r\nTo")  # From is the provider side now
    o.handle(h, ("203.0.113.9", 5060))
    assert statuses(sent) == [403]


# -- A4 ---------------------------------------------------------------------------------------
async def test_a_call_ringing_past_64_s_can_still_be_cancelled():
    prov, r = await setup({"answer": "ring"})
    lk = await call(r)
    await until(lambda: lk.got(status=180))
    for c in r.outbound.setup.values():
        c["created"] -= 120  # ringing for two minutes
    other = await call(r)  # a new call runs the clean-up
    await until(lambda: other.got(status=180))
    lk.cancel()
    await until(lambda: lk.got(cseq="CANCEL"))
    assert lk.got(cseq="CANCEL")[0].status == 200
    assert (await asyncio.wait_for(lk.final, 3)).status == 487
    other.cancel()
    await done(prov, r, lk, other)


# -- A5 ---------------------------------------------------------------------------------------
async def test_a_busy_tcp_port_is_retried_and_said(monkeypatch):
    monkeypatch.setattr(lines, "PORT_RETRY_FIRST", 0.1)
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]
    prov, r = await setup(line_kw={"out_tcp_port": port})
    pub = lines._public(r.state)
    assert pub["outgoing"].startswith(f"off: cannot open TCP port {port}")
    busy.close()
    await until(lambda: lines._public(r.state)["outgoing"] == "on")
    lk = await call(r, tcp=True)
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    await done(prov, r, lk)


# -- A6 ---------------------------------------------------------------------------------------
class _W:
    def __init__(self):
        self.data = b""

    def write(self, d):
        self.data += d

    def is_closing(self):
        return False

    def close(self):
        pass


async def test_tcp_answers_never_go_on_another_peers_connection():
    o, _, ev = outbound()
    a, b = _W(), _W()
    o.tcp = {("127.0.0.1", 1): a, ("127.0.0.1", 2): b}
    o._send(b"X", ("127.0.0.1", 9), "tcp", conn=("127.0.0.1", 3), for_call="c1")
    await until(lambda: ev and ev[-1]["kind"] == "tcp_connect_failed")
    assert a.data == b"" and b.data == b""
    o._send(b"Y", ("127.0.0.1", 9), "tcp", conn=("127.0.0.1", 2))
    assert b.data == b"Y"


# -- B7 ---------------------------------------------------------------------------------------
def test_get_lines_shows_setup_state_only():
    s = {
        "name": "1001",
        "user": "1001",
        "state": "registered",
        "last_ok": 0,
        "expires_in": 60,
        "last_error": None,
        "trunk": None,
        "livekit_setup": {
            "problems": ["outbound trunk ST_abc 'sipline 1001' is not ours"]
        },
    }
    pub = lines._public(s)
    assert pub["livekit_setup"] == "1 problem(s), see the log"
    assert "1001" not in str(pub) and "ST_abc" not in str(pub)


# -- B8 ---------------------------------------------------------------------------------------
async def test_bye_goes_to_the_address_the_call_was_set_up_with():
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    r._addr = ("127.0.0.1", 9)  # the registrar's name now points elsewhere
    lk.bye()
    await until(lambda: [q for q, _ in prov.requests if q.method == "BYE"])
    await done(prov, r, lk)


# -- B9 ---------------------------------------------------------------------------------------
async def test_a_quiet_call_keeps_its_tcp_connection_and_gets_the_hang_up(monkeypatch):
    """M1: LiveKit sends no keep-alives over TCP; the provider's BYE must still reach it."""
    from tests.sipline.test_outbound import _free_port

    monkeypatch.setattr(out, "TCP_IDLE", 0.3)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    lk = await call(r, tcp=True)
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    await asyncio.sleep(1.0)  # silence, three idle limits long
    prov.bye(lk.cid)
    await until(lambda: lk.got(method="BYE"))
    assert "tcp_idle_closed" not in r.outbound.counts
    await done(prov, r, lk)


async def test_after_the_call_its_idle_connection_is_closed(monkeypatch):
    from tests.sipline.test_outbound import _free_port

    monkeypatch.setattr(out, "TCP_IDLE", 0.3)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    lk = await call(r, tcp=True)
    await asyncio.wait_for(lk.final, 3)
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    assert r.outbound.tcp_by_call == {}  # S3: nothing kept for a call LiveKit hung up
    await until(lambda: r.outbound.counts.get("tcp_idle_closed") == 1)
    await done(prov, r, lk)


async def test_a_call_that_never_hangs_up_frees_its_connection_after_call_max(
    monkeypatch,
):
    from tests.sipline.test_outbound import _free_port

    monkeypatch.setattr(out, "TCP_IDLE", 0.2)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    lk = await call(r, tcp=True)
    await asyncio.wait_for(lk.final, 3)
    monkeypatch.setattr(out, "CALL_MAX", 0.5)
    await until(lambda: r.outbound.counts.get("tcp_idle_closed") == 1)
    await done(prov, r, lk)


async def test_a_connection_that_never_logs_in_is_closed(monkeypatch):
    """S1: one stranger cannot hold every slot."""
    from tests.sipline.test_outbound import _closed, _free_port

    monkeypatch.setattr(out, "TCP_LOGIN", 0.3)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    port = r.outbound.c.tcp_port
    quiet_r, quiet_w = await asyncio.open_connection("127.0.0.1", port)
    s = await call(
        r, lk_user="someone", lk_pw="guess", tcp=True
    )  # tries, cannot log in
    assert await _closed(quiet_r)
    await until(lambda: r.outbound.counts.get("tcp_no_login") == 2)
    quiet_w.close()
    await done(prov, r, s)


async def test_a_message_after_a_single_crlf_is_answered():
    """S4: a CRLF between messages over TCP."""
    from tests.sipline.fake_provider import FakeLiveKit
    from tests.sipline.test_outbound import _free_port

    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    lk = await FakeLiveKit(LK_USER, LK_PW).start(
        ("127.0.0.1", r.outbound.c.tcp_port), tcp=True
    )
    lk.tcp[1].write(b"\r\n")
    lk.invite()
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    await done(prov, r, lk)


async def test_tcp_connections_are_capped(monkeypatch):
    from tests.sipline.test_outbound import _closed, _free_port

    monkeypatch.setattr(out, "TCP_MAX", 1)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    port = r.outbound.c.tcp_port
    _, w1 = await asyncio.open_connection("127.0.0.1", port)
    await until(lambda: len(r.outbound.tcp) == 1)
    r2, w2 = await asyncio.open_connection("127.0.0.1", port)
    assert await _closed(r2)
    assert r.outbound.counts.get("tcp_refused") == 1
    w1.close()
    w2.close()
    await done(prov, r)


# -- B10 / B11 --------------------------------------------------------------------------------
def test_a_provider_range_address_is_the_providers_not_a_new_outgoing_call():
    o, sent, _ = outbound(is_provider=lambda a: a[0].startswith("192.0.2."))
    assert (
        o.handle(req("INVITE", "sip:+15557654321@192.0.2.2"), ("192.0.2.77", 5060))
        is False
    )
    assert sent == []


def test_a_reply_to_the_provider_side_from_another_address_is_dropped():
    o, sent, ev = outbound()
    vt = o._seal({"o": 0, "f": "<sip:a@b>", "t": "<sip:c@d>", "d": "p"}, "via")
    h = [
        ["Via", f"SIP/2.0/UDP 192.0.2.2:5070;branch={BRANCH}x;rport;{VTOKEN}={vt}"],
        ["Via", f"SIP/2.0/UDP {LK[0]}:{LK[1]};branch=z9hG4bKlk"],
        ["From", "<sip:a@b>;tag=1"],
        ["To", "<sip:c@d>;tag=2"],
        ["Call-ID", "c1"],
        ["CSeq", "2 BYE"],
        ["Content-Length", "0"],
    ]
    assert o.handle(Raw("SIP/2.0 200 OK", h, b"").bytes(), ("203.0.113.9", 5060))
    assert sent == [] and ev[-1]["reason"] == "provider reply from another address"


# -- B12 --------------------------------------------------------------------------------------
def test_logs_keep_the_last_3_digits_and_no_tokens():
    s = out.mask(f"sip:+15557654321@192.0.2.1;lr;{TOKEN}=abc.def;{VTOKEN}=x.y")
    assert "555765" not in s and s.endswith("...321@192.0.2.1;lr")
    assert TOKEN + "=" not in s and VTOKEN + "=" not in s


async def test_no_full_number_or_token_reaches_the_log(caplog):
    caplog.set_level(logging.INFO)
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    await done(prov, r, lk)
    assert "5551234567" not in caplog.text
    assert f";{TOKEN}=" not in caplog.text and f";{VTOKEN}=" not in caplog.text


# -- B13 --------------------------------------------------------------------------------------
async def test_a_provider_challenge_to_a_reinvite_is_answered():
    prov, r = await setup({"challenge_reinvite": True})
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk._in_dialog("INVITE")
    await until(lambda: len(lk.got(status=200, cseq="INVITE")) > 1)
    reinv = [q for q, _ in prov.requests if q.method == "INVITE"]
    assert len(reinv) == 2 and reinv[1].get("proxy-authorization")
    assert not lk.got(status=407, cseq="INVITE")[1:]  # only the call's own first 407
    assert any(
        a.get("cseq").split()[0] == reinv[0].get("cseq").split()[0] for a in prov.acks
    )
    await done(prov, r, lk)


# -- small ------------------------------------------------------------------------------------
def test_a_name_is_dialled_as_it_is():
    assert out.format_number("reception", "digits") == "reception"
    assert out.format_number("+1 (555) 123-4567", "digits") == "15551234567"


# -- rehearsal --------------------------------------------------------------------------------
def test_outgoing_says_waiting_until_the_line_is_signed_in():
    s = {
        "name": "line",
        "user": "1001",
        "state": "retrying",
        "last_ok": None,
        "expires_in": None,
        "last_error": "x",
        "trunk": None,
    }
    assert (
        lines._public(s)["outgoing"] == "waiting: the line is not signed in (retrying)"
    )


async def test_an_unresolvable_relay_to_says_so_without_the_address(caplog):
    from tests.sipline.fake_registrar import FakeRegistrar

    reg = await FakeRegistrar(users={"1001": "pw"}).start()
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="1001",
        password="pw",
        local_host="127.0.0.1",
        keepalive=0,
        relay_to="nowhere.invalid:5060",
    )
    r = lines.Registration(c)
    await r.start()
    await until(
        lambda: "SIPLINE_RELAY_TO does not resolve" in str(r.state.get("last_error"))
    )
    assert "nowhere.invalid" not in str(lines._public(r.state))
    await r.stop()
    reg.close()


def test_a_message_with_a_body_logs_nothing(caplog):
    """The parser once got the headers only, and logged every SDP as a short body."""
    caplog.set_level(logging.DEBUG)
    m = parse(
        b"INVITE sip:a@b SIP/2.0\r\nCall-ID: c\r\nContent-Length: 5\r\n\r\nv=0\r\n"
    )
    assert m is not None and m.body == b"v=0\r\n"
    assert "shorter" not in caplog.text.lower()


# -- second review: M2, M3 --------------------------------------------------------------------
OLD_PROV = ("192.0.2.40", 5060)  # where the registrar pointed at call setup
OLD_PA = "192.0.2.40:5060"


def _provider_reply(o, pa):
    vt = o._seal(
        {"o": 0, "f": "<sip:a@b>", "t": "<sip:c@d>", "d": "p", "pa": pa}, "via"
    )
    h = [
        ["Via", f"SIP/2.0/UDP 192.0.2.2:5070;branch={BRANCH}x;rport;{VTOKEN}={vt}"],
        ["Via", f"SIP/2.0/UDP {LK[0]}:{LK[1]};branch=z9hG4bKlk"],
        ["From", "<sip:a@b>;tag=1"],
        ["To", "<sip:c@d>;tag=2"],
        ["Call-ID", "c1"],
        ["CSeq", "1 INVITE"],
        ["Content-Length", "0"],
    ]
    return Raw("SIP/2.0 200 OK", h, b"").bytes()


def test_the_calls_own_provider_address_still_counts_after_dns_changes():
    o, sent, _ = (
        outbound()
    )  # the registrar now resolves to PROV; the call went to OLD_PROV
    o.handle(_provider_reply(o, OLD_PA), OLD_PROV)
    assert [a for _, a in sent] == [LK]  # its 200 OK goes on to LiveKit
    sent.clear()
    route = _route(o, pa=OLD_PA, li=LK[0])
    bye = req("BYE", "sip:x@192.0.2.2", to_tag="lkf", route=route)
    bye = bye.replace(
        b";tag=lkf\r\nTo", b";tag=pv1\r\nTo"
    )  # the provider's side hangs up
    o.handle(bye, OLD_PROV)
    assert 403 not in statuses(sent) and sent


def test_an_old_route_no_longer_opens_its_call():
    o, sent, ev = outbound()
    route = _route(o, ts=int(time.time() - out.CALL_MAX - 10), li=LK[0])
    o.handle(req("INVITE", "sip:x@192.0.2.1", to_tag="t", route=route), LK)
    assert (
        statuses(sent) == [403]
        and ev[-1]["reason"] == "a Route older than the longest call"
    )


def test_after_the_hang_up_a_route_carries_only_retransmissions():
    o, sent, ev = outbound()
    route = _route(o, li=LK[0], ts=int(time.time()))
    o.handle(req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route), LK)
    assert sent and 403 not in statuses(sent)
    sent.clear()
    o.handle(
        req("REFER", "sip:x@192.0.2.1", to_tag="t", route=route, branch="z9hG4bKr"), LK
    )
    assert statuses(sent) == [403] and ev[-1]["reason"] == "a call that has ended"


def test_a_copy_that_restarted_accepts_livekit_only_from_the_calls_address():
    """A redeploy: the new copy never saw the call. The token (same key on every copy) carries
    it; LiveKit's side must come from the address the call came from."""
    o1, _, _ = outbound()
    route = _route(o1, li=LK[0], ts=int(time.time()))
    o2, sent, ev = outbound()
    o2.handle(
        req("INVITE", "sip:x@192.0.2.1", to_tag="t", route=route), ("203.0.113.9", 5080)
    )
    assert (
        statuses(sent) == [403]
        and ev[-1]["reason"] == "a LiveKit-side request from another address"
    )
    sent.clear()
    o2.handle(req("INVITE", "sip:x@192.0.2.1", to_tag="t", route=route), LK)
    assert sent and 403 not in statuses(sent)


def test_the_lines_login_signs_no_challenge_for_a_call_long_over():
    o, sent, _ = outbound()
    msg = req("BYE", "sip:x@192.0.2.1", to_tag="t", cid="c9")
    o.recent["c92 BYE"] = {
        "data": msg.replace(b"CSeq: 1 BYE", b"CSeq: 2 BYE"),
        "addr": PROV,
        "vt": {"o": 0, "f": "a", "t": "b", "d": "p"},
        "ts": time.time(),
    }
    o.ended["c9"] = time.time() - out.ENDED_KEEP - 1
    ch = Raw(
        "SIP/2.0 407 Proxy Authentication Required",
        [
            ["Call-ID", "c9"],
            ["CSeq", "2 BYE"],
            ["Proxy-Authenticate", 'Digest realm="r", nonce="n", algorithm=MD5'],
        ],
        b"",
    )
    assert o._answer_in_dialog_challenge(ch) is False and sent == []


# -- third review: a hang-up from anywhere, failed ends, keep-alives without a login --------------
NEW_ADDR = (
    "203.0.113.9",
    5080,
)  # LiveKit after a reconnect, or a proxy's other address


def test_a_matching_hang_up_is_taken_from_a_new_address_and_at_any_age():
    o1, _, _ = outbound()
    fresh = _route(o1, li=LK[0], ts=int(time.time()))
    old = _route(o1, li=LK[0], ts=int(time.time() - out.CALL_MAX - 10))
    o2, sent, _ = outbound()  # a copy started since
    for route in (fresh, old):
        sent.clear()
        o2.handle(
            req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route), NEW_ADDR, "tcp"
        )
        assert sent and 403 not in statuses(sent)
    assert NEW_ADDR not in o2.tcp_ok  # a hang-up is no login
    sent.clear()
    o2.handle(
        req("REFER", "sip:x@192.0.2.1", to_tag="t", route=fresh, cid="c1"), NEW_ADDR
    )
    assert statuses(sent) == [403]


def test_a_hang_up_needs_the_calls_own_tags():
    o, sent, _ = outbound()
    route = _route(o, li=LK[0], ts=int(time.time()))
    h = req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route).replace(
        b"tag=lkf", b"tag=zz"
    )
    o.handle(h, NEW_ADDR)
    assert statuses(sent) == [403]


def test_a_provider_side_hang_up_from_a_stranger_is_refused_and_opens_nothing():
    """Only LiveKit's side may hang up from a new address: its BYE goes to the sealed provider
    address. The provider's side goes to LiveKit, so it must come from the provider."""
    o, sent, ev = outbound()
    route = _route(o, li=LK[0], tr="tcp", lc="10.0.0.5:5060", pa="192.0.2.1:5060")
    h = req("BYE", "sip:x@10.0.0.99:5060;transport=tcp", to_tag="lkf", route=route)
    h = h.replace(b";tag=lkf\r\nTo", b";tag=pv1\r\nTo")
    o.handle(h, NEW_ADDR)
    assert statuses(sent) == [403] and o.tcp == {}
    assert ev[-1]["reason"] == "a provider-side request from another address"


def test_the_provider_side_goes_to_livekits_sealed_address_only():
    o, _, _ = outbound()
    went = []
    o._send = lambda data, addr, tr, conn=None, for_call="": went.append(
        (addr, tr, for_call)
    )
    route = _route(o, li=LK[0], tr="tcp", lc="198.51.100.7:5080", pa="192.0.2.1:5060")
    h = req("BYE", "sip:x@10.0.0.99:5060;transport=tcp", to_tag="lkf", route=route)
    h = h.replace(b";tag=lkf\r\nTo", b";tag=pv1\r\nTo")  # names an internal address
    o.handle(h, PROV)
    assert went == [(("198.51.100.7", 5080), "tcp", "c1")]


def test_a_response_never_opens_a_connection():
    o, _, ev = outbound()
    o._send(b"SIP/2.0 200 OK\r\n\r\n", ("10.0.0.5", 5060), "tcp")
    assert o.tcp == {} and ev[-1]["kind"] == "tcp_no_connection"


def test_a_connection_we_opened_counts_only_for_its_own_call():
    o, sent, ev = outbound()
    mine = ("198.51.100.50", 5060)
    o.tcp_own.add(mine)
    o.tcp_by_call["c1"] = (mine, time.time())
    other = _route(o, cid="c2", li=LK[0], ts=int(time.time()))
    o.handle(
        req("REFER", "sip:x@192.0.2.1", to_tag="t", cid="c2", route=other), mine, "tcp"
    )
    assert sent == []  # not passed on; its 403 goes back on that connection
    assert ev[-2]["reason"] == "a LiveKit-side request from another address"
    sent.clear()
    own = _route(o, cid="c1", li=LK[0], ts=int(time.time()))
    o.handle(
        req("REFER", "sip:x@192.0.2.1", to_tag="t", cid="c1", route=own), mine, "tcp"
    )
    assert sent and 403 not in statuses(sent)


def test_a_new_copy_answers_the_providers_challenge_to_that_hang_up():
    o1, _, _ = outbound()
    route = _route(o1, li=LK[0], ts=int(time.time() - out.CALL_MAX - 10))
    o2, sent, ev = outbound()
    o2.handle(req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route), NEW_ADDR)
    fwd = Raw.parse(sent[-1][0])
    assert fwd.method == "BYE" and sent[-1][1] == PROV
    ch = Raw(
        "SIP/2.0 407 Proxy Authentication Required",
        [
            ["Via", fwd.get("via")],
            ["From", fwd.get("from")],
            ["To", fwd.get("to")],
            ["Call-ID", fwd.get("call-id")],
            ["CSeq", fwd.get("cseq")],
            ["Proxy-Authenticate", 'Digest realm="r", nonce="n", algorithm=MD5'],
            ["Content-Length", "0"],
        ],
        b"",
    )
    o2.handle(ch.bytes(), PROV)
    again = Raw.parse(sent[-1][0])
    assert again.method == "BYE" and again.get("proxy-authorization")
    assert ev[-1]["kind"] == "answered_in_dialog_challenge"


async def test_a_call_the_provider_refuses_keeps_nothing():
    from tests.sipline.test_outbound import _free_port

    prov, r = await setup(
        {"invite_users": {"1001": "changed"}},
        {"out_tcp_port": await _free_port()},
    )
    lk = await call(r, tcp=True)
    assert (await asyncio.wait_for(lk.final, 3)).status == 403
    assert r.outbound.tcp_by_call == {}
    await done(prov, r, lk)


async def test_keep_alives_do_not_stand_in_for_a_login(monkeypatch):
    from tests.sipline.test_outbound import _closed, _free_port

    monkeypatch.setattr(out, "TCP_LOGIN", 0.3)
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    rd, w = await asyncio.open_connection("127.0.0.1", r.outbound.c.tcp_port)
    for _ in range(8):
        if rd.at_eof():
            break
        w.write(b"\r\n\r\n")
        await asyncio.sleep(0.1)
    assert await _closed(rd)
    assert r.outbound.counts.get("tcp_no_login") == 1
    w.close()
    await done(prov, r)


def test_a_request_whose_cseq_names_another_method_is_refused():
    o, sent, ev = outbound()
    route = _route(o, li=LK[0], ts=int(time.time()))
    h = req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route).replace(
        b"1 BYE", b"1 REGISTER"
    )
    o.handle(h, LK)
    assert statuses(sent) == [403] and ev[-1]["reason"] == "a CSeq for another method"


def test_a_challenge_is_signed_for_the_requests_own_method(monkeypatch):
    o, _, _ = outbound()
    signed = []
    real = out.digest
    monkeypatch.setattr(
        out, "digest", lambda meth, *a: signed.append(meth) or real(meth, *a)
    )
    msg = req("BYE", "sip:x@192.0.2.1", to_tag="t", cid="c9").replace(
        b"1 BYE", b"2 INVITE"
    )
    o.recent["c92 INVITE"] = {
        "data": msg,
        "addr": PROV,
        "vt": {"o": 0, "f": "a", "t": "b", "d": "p"},
        "ts": time.time(),
    }
    ch = Raw(
        "SIP/2.0 407 Proxy Authentication Required",
        [
            ["Call-ID", "c9"],
            ["CSeq", "2 INVITE"],
            ["To", "<sip:x@192.0.2.1>;tag=t"],
            ["Proxy-Authenticate", 'Digest realm="r", nonce="n", algorithm=MD5'],
        ],
        b"",
    )
    o._answer_in_dialog_challenge(ch)
    assert signed == ["BYE"]


# -- last: LiveKit's proxy, a hang-up after LiveKit's connection was lost --------------------------
def test_livekits_proxy_is_where_the_providers_requests_go():
    rr = "<sip:198.51.100.80:5070;transport=tcp;lr>, <sip:198.51.100.81;lr>"
    via_proxy = Raw.parse(
        req(
            "INVITE",
            "sip:+15557654321@192.0.2.2",
            extra=[["Record-Route", rr], ["Contact", "<sip:lk@10.1.2.3:5060>"]],
        )
    )
    assert (
        out.Outbound._lk_next_hop(via_proxy)
        == "sip:198.51.100.80:5070;transport=tcp;lr"
    )
    direct = Raw.parse(
        req(
            "INVITE",
            "sip:+1@192.0.2.2",
            extra=[["Contact", "<sip:lk@198.51.100.7:5080>"]],
        )
    )
    assert out.Outbound._lk_next_hop(direct) == "sip:lk@198.51.100.7:5080"


def test_the_proxys_route_stays_on_the_providers_request():
    o, _, _ = outbound()
    went = []
    o._send = lambda data, addr, tr, conn=None, for_call="": went.append((data, addr))
    route = _route(o, li=LK[0], tr="tcp", lc="198.51.100.80:5070", pa="192.0.2.1:5060")
    h = req(
        "BYE",
        "sip:lk@10.1.2.3:5060",
        to_tag="lkf",
        route=route + ", <sip:198.51.100.80:5070;transport=tcp;lr>",
    )
    h = h.replace(b";tag=lkf\r\nTo", b";tag=pv1\r\nTo")
    o.handle(h, PROV)
    ((data, addr),) = went
    assert addr == ("198.51.100.80", 5070)
    assert Raw.parse(data).get("route") == "<sip:198.51.100.80:5070;transport=tcp;lr>"


async def test_a_connection_opened_for_a_hang_up_keeps_nothing():
    got = asyncio.Event()

    async def lk(reader, writer):
        await reader.read(100)
        got.set()

    srv = await asyncio.start_server(lk, "127.0.0.1", 0)
    addr = srv.sockets[0].getsockname()[:2]
    o, _, _ = outbound()
    o.ended["c1"] = time.time()  # the BYE that ended it is what we send
    o._send(b"BYE sip:x SIP/2.0\r\n\r\n", addr, "tcp", for_call="c1")
    await asyncio.wait_for(got.wait(), 3)
    await asyncio.sleep(0.05)
    assert o.tcp_by_call == {} and addr in o.tcp
    for w in o.tcp.values():
        w.close()
    srv.close()


# -- our requests toward the provider: resent until a final answer; a draining copy waits ------
def _lk_bye_over_tcp(o):
    route = _route(o, li=LK[0], tr="tcp", ts=int(time.time()), pa="{}:{}".format(*PROV))
    o.handle(req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route), LK, "tcp")


def _answer(data, status, *extra):
    fwd = Raw.parse(data)
    h = [[k, v] for k, v in fwd.headers if fwd._is(k, "via")]  # every Via, ours on top
    h += [[k, fwd.get(k)] for k in ("from", "to", "call-id", "cseq")]
    return Raw(
        f"SIP/2.0 {status}",
        [*h, *[list(x) for x in extra], ["Content-Length", "0"]],
        b"",
    ).bytes()


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(out, "T1", 0.02)
    monkeypatch.setattr(out, "T2", 0.08)


async def test_a_lost_hang_up_is_resent_until_its_final_answer(fast):
    o, sent, _ = outbound()
    to_lk, real_send = [], o._send

    def send(data, addr, tr, conn=None, for_call=""):
        if addr == LK:
            to_lk.append(data)
        return real_send(data, addr, tr, conn, for_call)

    o._send = send
    _lk_bye_over_tcp(o)
    byes = lambda: [d for d, a in sent if d.startswith(b"BYE ") and a == PROV]  # noqa: E731
    await until(lambda: len(byes()) >= 3)  # the first one, then resends on the timers
    assert (
        len(set(byes())) == 1 and o.active()
    )  # the same request; a draining copy waits
    o.handle(_answer(byes()[0], "200 OK"), PROV)
    n = len(byes())
    await asyncio.sleep(0.3)
    assert len(byes()) == n and o.active() == []
    assert [Raw.parse(d).status for d in to_lk] == [
        200
    ]  # the 200 reaches LiveKit, once


async def test_a_hang_up_challenged_while_draining_is_signed_and_waited_for(fast):
    o, sent, ev = outbound()
    _lk_bye_over_tcp(o)
    first = sent[-1][0]
    o.handle(
        _answer(
            first,
            "407 Proxy Authentication Required",
            ("Proxy-Authenticate", 'Digest realm="r", nonce="n", algorithm=MD5'),
        ),
        PROV,
    )
    signed = sent[-1][0]
    assert signed.startswith(b"BYE ") and b"Proxy-Authorization" in signed
    assert (
        ev[-1]["kind"] == "answered_in_dialog_challenge" and o.active()
    )  # still waiting
    await until(
        lambda: [d for d, _ in sent].count(signed) >= 2
    )  # the signed one is resent
    assert [d for d, _ in sent].count(first) == 1  # the challenged one is not
    o.handle(_answer(signed, "200 OK"), PROV)
    assert o.active() == []


async def test_a_provider_that_never_answers_gets_resends_up_to_the_limit(fast):
    o, sent, ev = outbound()
    o.tx_max = 0.4
    _lk_bye_over_tcp(o)
    await until(lambda: any(e["kind"] == "no_final_answer" for e in ev), timeout=3)
    tries = next(e for e in ev if e["kind"] == "no_final_answer")["tries"]
    n = len(sent)
    assert tries == n and 4 <= n <= 9  # 20, 40, 80, 80... ms within 0.4 s
    await asyncio.sleep(0.2)
    assert len(sent) == n and o.active() == []


def test_a_request_livekit_resends_itself_over_udp_is_not_resent_by_us():
    o, _, _ = outbound()
    route = _route(o, li=LK[0], ts=int(time.time()), pa="{}:{}".format(*PROV))
    o.handle(req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route), LK)
    (tx,) = o.pending.values()
    assert "timer" not in tx and o.active()  # still waited for on a drain


# -- late repeat challenges, hang-ups of ended calls, stop ---------------------------------------
CHALLENGE = ("Proxy-Authenticate", 'Digest realm="r", nonce="n", algorithm=MD5')


def _lk_request_over_udp(o, method):
    route = _route(o, li=LK[0], ts=int(time.time()), pa="{}:{}".format(*PROV))
    o.handle(req(method, "sip:x@192.0.2.1", to_tag="t", route=route), LK)


def test_a_late_repeat_of_an_answered_challenge_stays_with_us_and_a_real_refusal_passes():
    o, sent, ev = outbound()
    _lk_request_over_udp(o, "INVITE")  # a re-INVITE
    first = sent[-1][0]
    o.handle(_answer(first, "407 Proxy Authentication Required", CHALLENGE), PROV)
    signed = sent[-1][0]
    assert b"Proxy-Authorization" in signed
    sent.clear()
    o.handle(
        _answer(first, "407 Proxy Authentication Required", CHALLENGE), PROV
    )  # late
    assert [a for _, a in sent] == [PROV] and sent[0][0].startswith(
        b"ACK "
    )  # ACKed, not passed
    assert ev[-1]["kind"] == "repeat_challenge_dropped"
    sent.clear()
    o.handle(
        _answer(signed, "407 Proxy Authentication Required", CHALLENGE), PROV
    )  # refused
    assert any(a == LK and d.startswith(b"SIP/2.0 407") for d, a in sent)


def test_hang_ups_for_an_ended_call_are_passed_on_but_hold_nothing():
    o, sent, _ = outbound()
    o.ended["c1"] = time.time()
    route = _route(o, li=LK[0], tr="tcp", ts=int(time.time()), pa="{}:{}".format(*PROV))
    for n in range(2, 40):
        h = req("BYE", "sip:x@192.0.2.1", to_tag="t", route=route).replace(
            b"1 BYE", f"{n} BYE".encode()
        )
        o.handle(h, LK, "tcp")
    assert len([1 for d, a in sent if d.startswith(b"BYE ") and a == PROV]) == 38
    assert o.pending == {} and o.active() == []


def test_a_full_table_drops_its_oldest_entry_not_a_real_hang_up():
    o, _, _ = outbound()
    for i in range(500):
        o.pending[f"old{i}"] = {"t0": time.monotonic()}
    _lk_request_over_udp(o, "BYE")
    assert len(o.pending) == 500 and "old0" not in o.pending and "c11 BYE" in o.pending
    o, _, _ = outbound()  # the BYE ended that call; a new copy for the other table
    for i in range(500):
        o.recent[f"old{i}"] = {}
    _lk_request_over_udp(o, "INFO")
    assert len(o.recent) == 500 and "old0" not in o.recent and "old1" in o.recent
    assert "c11 INFO" in o.recent


async def test_stop_ends_all_resends(fast):
    o, sent, _ = outbound()
    _lk_bye_over_tcp(o)
    await until(lambda: len(sent) >= 2)
    await o.stop_tcp()
    n = len(sent)
    await asyncio.sleep(0.3)
    assert len(sent) == n and o.pending == {}


def test_an_ack_whose_request_uri_lost_its_transport_still_reaches_livekit():
    """A provider dropped ;transport=tcp from the Request-URI of its ACK (and the parameters of
    our Contact). The call's own Route token decides where it goes, so it still arrives."""
    o, _, _ = outbound()
    went = []
    o._send = lambda data, addr, tr, conn=None, for_call="": went.append(
        (data, addr, tr)
    )
    route = _route(
        o, li=LK[0], tr="tcp", lc="{}:{}".format(*LK), pa="{}:{}".format(*PROV)
    )
    ack = req("ACK", f"sip:lk@{LK[0]}:{LK[1]}", to_tag="lkf", route=route)
    ack = ack.replace(b";tag=lkf\r\nTo", b";tag=pv1\r\nTo")
    assert b"transport=" not in ack.split(b"\r\n", 1)[0]
    o.handle(ack, PROV)
    ((data, addr, tr),) = went
    m = Raw.parse(data)
    assert m.method == "ACK" and addr == LK and tr == "tcp"

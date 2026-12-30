"""Outgoing calls: LiveKit -> sipline (signed-in socket) -> a strict provider, all local."""

import asyncio
import socket
import time

import pytest

from shipvoice.sipline import _line as lines
from shipvoice.sipline._outbound import Outbound, OutboundConfig
from tests.sipline.fake_provider import FakeLiveKit, FakeProvider
from tests.sipline.fake_registrar import Listener

PW = "line-pw"
LK_USER, LK_PW = "livekit-out", "lk-out-pw"


async def until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def setup(prov_kw=None, line_kw=None):
    prov = await FakeProvider(
        users={"1001": PW}, route="source", **(prov_kw or {})
    ).start()
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{prov.addr[1]}",
        domain=prov.realm,
        user="1001",
        password=PW,
        local_host="127.0.0.1",
        **{
            "keepalive": 0,
            "drain": 0,
            "out_user": LK_USER,
            "out_password": LK_PW,
            **(line_kw or {}),
        },
    )
    r = lines.Registration(c)
    await r.start()
    await until(lambda: r.state["state"] == "registered")
    return prov, r


async def call(r, lk_user=LK_USER, lk_pw=LK_PW, tcp=False, **kw):
    target = ("127.0.0.1", r.outbound.c.tcp_port if tcp else r.local[1])
    lk = await FakeLiveKit(lk_user, lk_pw, **kw).start(target, tcp=tcp)
    lk.invite()
    return lk


async def done(prov, r, *lks):
    for lk in lks:
        lk.close()
    await r.stop()
    prov.close()


async def test_livekit_style_call_straight_to_the_provider_is_refused():
    """What LiveKit's own trunk does today: right login, but its own address and From."""
    prov, r = await setup()
    lk = await FakeLiveKit("1001", PW).start(
        prov.addr
    )  # LiveKit holding the line's login
    lk.invite()
    res = await asyncio.wait_for(lk.final, 3)
    assert res.status == 403
    assert prov.refused == ["not from a registered address"]
    await done(prov, r, lk)


async def test_same_call_through_sipline_is_answered_and_rewritten():
    prov, r = await setup()
    lk = await call(r)
    res = await asyncio.wait_for(lk.final, 3)
    assert res.status == 200, prov.refused
    # what the provider saw: exactly the line's caller ID, its domain, 11 digits, our socket
    ok = [inv for inv, _ in prov.invites if inv.get("proxy-authorization")][-1]
    assert ok.uri == "sip:15551234567@fake.test"
    assert ok.get("from").startswith("<sip:1001@fake.test>;tag=")
    assert "p-asserted-identity" not in [k.lower() for k, _ in ok.headers]
    assert ok.body == lk.invite_msg.body  # SDP untouched
    assert [a for _, a in prov.invites] == [r.local] * len(prov.invites)
    # LiveKit sees its own URIs back and its own CSeq numbering
    assert res.get("from").startswith("<sip:+15550001111@lk.sip.example>")
    assert res.get("to").startswith("<sip:+15551234567@127.0.0.1>;tag=pv")
    assert res.get("cseq") == f"{lk.cseq} INVITE"
    # LiveKit's login never reaches the provider, the line's login never reaches LiveKit
    for inv, _ in prov.invites:
        assert LK_USER not in inv.bytes().decode()
    for x in lk.responses:
        assert "1001" not in (x.get("proxy-authenticate") + x.get("www-authenticate"))
    await until(lambda: any(q.method == "ACK" for q, _ in prov.requests))
    await done(prov, r, lk)


@pytest.mark.parametrize("challenge", [401, 407])
async def test_provider_challenge_is_answered_once_with_the_line_login(challenge):
    prov, r = await setup({"invite_challenge": challenge})
    lk = await call(r)
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    assert len(prov.invites) == 2  # challenge, then the authorized one
    first, second = prov.invites[0][0], prov.invites[1][0]
    n1, n2 = int(first.get("cseq").split()[0]), int(second.get("cseq").split()[0])
    assert n2 == n1 + 1
    hdr = "proxy-authorization" if challenge == 407 else "authorization"
    assert 'username="1001"' in second.get(hdr)
    # the ACK for the challenge went hop by hop, with the challenge's To tag
    acks = [
        q
        for q, _ in prov.requests
        if q.method == "ACK" and q.get("cseq") == f"{n1} ACK"
    ]
    assert acks and ";tag=ch" in acks[0].get("to")
    await done(prov, r, lk)


async def test_livekit_hangs_up():
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    bye = next(q for q, _ in prov.requests if q.method == "BYE")
    inv = prov.invites[-1][0]
    # CSeq continues the provider-side numbering (one higher than LiveKit's, after the challenge)
    assert int(bye.get("cseq").split()[0]) == int(inv.get("cseq").split()[0]) + 1
    assert bye.get("from").startswith("<sip:1001@fake.test>")
    assert "route" not in [k.lower() for k, _ in bye.headers]
    assert prov.dialogs[inv.get("call-id")]["state"] == "ended"
    await done(prov, r, lk)


async def test_provider_hangs_up():
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    prov.bye(lk.cid)
    await until(lambda: lk.got(method="BYE"))
    bye = next(iter(lk.got(method="BYE")))
    assert bye.get("to").startswith("<sip:+15550001111@lk.sip.example>")
    assert bye.get("from").startswith("<sip:+15551234567@127.0.0.1>")
    await done(prov, r, lk)


async def test_cancel_while_ringing():
    prov, r = await setup({"answer": "ring"})
    lk = await call(r)
    await until(lambda: lk.got(status=180))
    lk.cancel()
    res = await asyncio.wait_for(lk.final, 3)
    assert res.status == 487
    assert lk.got(status=200, cseq="CANCEL")
    cancel = next(q for q, _ in prov.requests if q.method == "CANCEL")
    inv = prov.invites[-1][0]
    assert cancel.get("cseq").split()[0] == inv.get("cseq").split()[0]
    assert (
        cancel.get("via").split(";branch=")[1].split(";")[0]
        == inv.get("via").split(";branch=")[1].split(";")[0]
    )
    await until(lambda: [q for q, _ in prov.requests if q.method == "ACK"])
    await done(prov, r, lk)


async def test_busy():
    prov, r = await setup({"answer": "busy"})
    lk = await call(r)
    assert (await asyncio.wait_for(lk.final, 3)).status == 486
    await until(
        lambda: [
            q for q, _ in prov.requests if q.method == "ACK" and "486" not in q.start
        ]
    )
    await done(prov, r, lk)


async def test_wrong_line_password_for_calls_one_try_no_loop():
    prov, r = await setup({"invite_users": {"1001": "changed"}})
    lk = await call(r)
    assert (await asyncio.wait_for(lk.final, 3)).status == 403
    await asyncio.sleep(0.5)
    assert len(prov.invites) == 2  # the first, one authorized try, nothing more
    assert any(e["kind"] == "out_provider_refused_login" for e in r.state["events"])
    await done(prov, r, lk)


async def test_wrong_livekit_login_never_reaches_the_provider():
    prov, r = await setup()
    lk = await call(r, lk_pw="wrong")
    assert (await asyncio.wait_for(lk.final, 3)).status == 403
    assert prov.invites == []
    await done(prov, r, lk)


async def test_stranger_without_login_and_forged_route_are_refused():
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    # a stranger sends BYE with a Route that looks like ours but is not sealed by us
    s = await FakeLiveKit("x", "y").start(("127.0.0.1", r.local[1]))
    s.invite_msg, s.to, s.remote = lk.invite_msg, lk.to, lk.remote
    s.cid = lk.cid
    s._in_dialog(
        "BYE",
        route=[f"<sip:127.0.0.1:{r.local[1]};lr;slo=eyJ4IjoxfQ.0000000000000000>"],
    )
    await until(lambda: s.got(status=403, cseq="BYE"))
    assert not [q for q, _ in prov.requests if q.method == "BYE"]
    # a stranger's new call gets a challenge it cannot answer
    s2 = await call(r, lk_user="someone", lk_pw="guess")
    assert (await asyncio.wait_for(s2.final, 3)).status == 403
    assert len([inv for inv, _ in prov.invites]) == 2  # only the real call's two
    await done(prov, r, lk, s, s2)


async def test_retransmitted_invite_does_not_make_a_second_call():
    prov, r = await setup({"answer": "ring"})
    lk = await call(r)
    await until(lambda: lk.got(status=180))
    n = len(prov.invites)
    lk._send(lk.invite_msg)  # LiveKit retransmits
    await asyncio.sleep(0.3)
    assert len(prov.invites) == n + 1  # passed on once more, same branch, same CSeq
    a, b = prov.invites[-2][0], prov.invites[-1][0]
    assert a.get("via") == b.get("via") and a.get("cseq") == b.get("cseq")
    assert len(prov.dialogs) == 1
    lk.cancel()
    await asyncio.wait_for(lk.final, 3)
    await done(prov, r, lk)


async def test_reinvite_from_livekit():
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk._in_dialog("INVITE")
    await until(
        lambda: (
            lk.got(status=200, cseq="INVITE")
            and len(lk.got(status=200, cseq="INVITE")) > 1
        )
    )
    re_inv = next(q for q, _ in prov.requests if q.method == "INVITE")
    assert int(re_inv.get("cseq").split()[0]) == lk.cseq + 1
    assert lk.got(status=200, cseq="INVITE")[-1].get("cseq") == f"{lk.cseq} INVITE"
    await done(prov, r, lk)


async def test_number_format_plus_and_custom_caller():
    prov, r = await setup(
        {"strict": False}, {"out_number_format": "plus", "out_caller": "2002"}
    )
    lk = await call(r)
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    ok = prov.invites[-1][0]
    assert ok.uri == "sip:+15551234567@fake.test"
    assert ok.get("from").startswith("<sip:2002@fake.test>")
    await done(prov, r, lk)


async def test_answered_call_survives_a_restart_on_the_same_port():
    """Everything a confirmed call needs is sealed in its Route: a new copy can hang it up."""
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    port = r.local[1]
    r.transport.close()  # the old copy dies without signing out
    r.task.cancel()
    c2 = lines.LineConfig(
        registrar=f"127.0.0.1:{prov.addr[1]}",
        domain=prov.realm,
        user="1001",
        password=PW,
        local_host="127.0.0.1",
        local_port=port,
        keepalive=0,
        drain=0,
        out_user=LK_USER,
        out_password=LK_PW,
    )
    r2 = lines.Registration(c2)
    await r2.start()
    await until(lambda: r2.state["state"] == "registered")
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    assert [q for q, _ in prov.requests if q.method == "BYE"]
    prov.dialogs.clear()
    await done(prov, r2, lk)


async def test_livekit_over_tcp():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        free = so.getsockname()[1]
    prov, r = await setup(line_kw={"out_tcp_port": free})
    lk = await call(r, tcp=True)
    res = await asyncio.wait_for(lk.final, 3)
    assert res.status == 200
    rr = [v for k, v in res.headers if k.lower() == "record-route"]
    assert (
        len(rr) == 2 and "transport=tcp" in rr[1]
    )  # provider side first, LiveKit side second
    prov.bye(lk.cid)  # provider's BYE arrives over UDP, goes to LiveKit over TCP
    await until(lambda: lk.got(method="BYE"))
    await done(prov, r, lk)


async def test_incoming_call_works_at_the_same_time():
    lkin = await Listener().start()
    prov, r = await setup(
        line_kw={
            "relay_to": f"127.0.0.1:{lkin.addr[1]}",
            "relay_providers": ["127.0.0.1/32"],
            "out_tcp_port": await _free_port(),
        }
    )
    # LiveKit dials over TCP; over UDP every 127.0.0.1 peer would count as the provider
    lk = await call(r, tcp=True)
    await asyncio.wait_for(lk.final, 3)
    prov.call("1001")  # an incoming call for the line while the outgoing one is up
    await until(lambda: lkin.got)
    assert lkin.got[0].method == "INVITE"
    assert not lk.got(
        method="INVITE"
    )  # the incoming call did not leak into the outgoing dialog
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    lkin.close()
    await done(prov, r, lk)


async def test_provider_that_challenges_bye():
    prov, r = await setup({"challenge_bye": True})
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk.bye()
    await until(lambda: lk.got(status=200, cseq="BYE"))
    byes = [q for q, _ in prov.requests if q.method == "BYE"]
    assert len(byes) == 2 and byes[1].get("proxy-authorization")
    assert (
        int(byes[1].get("cseq").split()[0]) == int(byes[0].get("cseq").split()[0]) + 1
    )
    assert (
        lk.got(status=200, cseq="BYE")[0].get("cseq") == f"{lk.cseq} BYE"
    )  # LiveKit's own number
    assert not lk.got(
        status=407, cseq="BYE"
    )  # the challenge stayed between us and the provider
    await done(prov, r, lk)


async def test_stop_drains_an_answered_outgoing_call():
    prov, r = await setup(line_kw={"drain": 5})
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    assert r.outbound.active() == [lk.cid]
    stopping = asyncio.create_task(r.stop())
    await until(lambda: r.state["state"] == "draining")
    prov.bye(
        lk.cid
    )  # the provider's hang-up still reaches LiveKit through the old socket
    await until(lambda: lk.got(method="BYE"))
    await asyncio.wait_for(stopping, 3)
    assert r.outbound.active() == []
    lk.close()
    prov.close()


async def test_tcp_record_route_names_the_address_livekit_dials():
    """Behind a TCP proxy our own IP and port are not reachable: the Record-Route LiveKit uses for its
    ACK and BYE must be the public address it dialled (Railway's proxy domain and port)."""
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        free = so.getsockname()[1]
    prov, r = await setup(
        line_kw={"out_tcp_port": free, "out_address": f"proxy.example.net:{free}"}
    )
    lk = await call(r, tcp=True)
    res = await asyncio.wait_for(lk.final, 3)
    rr = [v for k, v in res.headers if k.lower() == "record-route"]
    assert f"<sip:proxy.example.net:{free};transport=tcp;lr;slo=" in rr[1]
    await done(prov, r, lk)


async def test_in_dialog_requests_go_to_the_provider_address_without_livekits_login():
    """A provider Contact can name an address only its own network reaches (seen with Twilio):
    the ACK and BYE go to the address the INVITE went to, and LiveKit's login is not passed on."""
    prov, r = await setup()
    lk = await call(r)
    await asyncio.wait_for(lk.final, 3)
    lk.bye()
    await until(lambda: any(q.method == "BYE" for q, _ in prov.requests))
    sent = [(q, a) for q, a in prov.requests if q.method in ("ACK", "BYE")]
    assert {q.method for q, _ in sent} == {"ACK", "BYE"}
    for q, _ in sent:
        assert q.get("proxy-authorization") == "" and LK_USER not in q.bytes().decode()
    ev = [e for e in r.state["events"] if "ack_to_provider" in str(e)]
    assert ev and str(prov.addr[1]) in str(ev[0])
    await done(prov, r, lk)


def test_a_crlf_keepalive_is_ignored_quietly():
    """LiveKit sends a bare CRLF CRLF every 10 s on a call's UDP flow (seen live from its
    161.115.160.0/19 range): no 'malformed' event, nothing relayed."""
    ev: list[dict] = []
    o = Outbound(
        OutboundConfig(username="u", password="p"),
        line_user="1001",
        auth_user="1001",
        line_password="x",
        domain="example.test",
        send_udp=lambda *a: None,
        provider=lambda: ("192.0.2.1", 5060),
        is_provider=lambda a: False,
        public=lambda: ("192.0.2.2", 5070),
        on_event=ev.append,
    )
    assert o.handle(b"\r\n\r\n", ("192.0.2.9", 5060)) is True
    assert ev == []


async def _free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


async def _closed(reader) -> bool:
    try:
        return await asyncio.wait_for(reader.read(), 3) == b""
    except ConnectionError:
        return True


async def test_tcp_headers_over_64_kb_close_the_connection():
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    reader, writer = await asyncio.open_connection("127.0.0.1", r.outbound.c.tcp_port)
    writer.write(b"INVITE sip:x@y SIP/2.0\r\nX-Pad: " + b"a" * (70 * 1024))
    await writer.drain()
    assert await _closed(reader)
    assert r.outbound.counts.get("tcp_too_large") == 1
    writer.close()
    await done(prov, r)


async def test_tcp_body_over_1_mb_closes_the_connection():
    prov, r = await setup(line_kw={"out_tcp_port": await _free_port()})
    reader, writer = await asyncio.open_connection("127.0.0.1", r.outbound.c.tcp_port)
    writer.write(
        b"INVITE sip:x@y SIP/2.0\r\nCall-ID: c\r\nContent-Length: 2000000\r\n\r\n"
    )
    await writer.drain()
    assert await _closed(reader)
    assert r.outbound.counts.get("tcp_too_large") == 1
    writer.close()
    await done(prov, r)

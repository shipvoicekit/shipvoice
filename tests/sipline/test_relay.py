"""The mode B relay against a fake provider (Twilio-like) and a fake LiveKit, without sockets,
plus one end-to-end run through the registration socket."""

import asyncio
import time

import pytest

from shipvoice.sipline import _line as lines
from shipvoice.sipline._relay import (
    BRANCH_PREFIX,
    Raw,
    Relay,
    RelayConfig,
    split_commas,
)
from tests.sipline.fake_registrar import FakeRegistrar, Listener

PROV = ("54.172.60.2", 5060)  # inside Twilio's signalling range
LK = ("10.0.0.9", 5060)
PUB = ("203.0.113.5", 40000)  # what the provider sees for us
STRANGER = ("198.51.100.7", 5060)
SDP = (
    b"v=0\r\no=- 1 1 IN IP4 54.172.60.99\r\ns=-\r\nc=IN IP4 54.172.60.99\r\nt=0 0\r\n"
    b"m=audio 10000 RTP/AVP 0 101\r\na=rtpmap:0 PCMU/8000\r\n\xe2\x9c\x93odd-bytes\r\n"
)
LK_SDP = b"v=0\r\no=- 2 2 IN IP4 10.0.0.77\r\ns=-\r\nc=IN IP4 10.0.0.77\r\nt=0 0\r\nm=audio 20000 RTP/AVP 0\r\n"


class Net:
    def __init__(self, public=PUB):
        self.out = []
        self.r = Relay(
            RelayConfig(target_host="lk.example", user="line-test"),
            send=self.capture,
            public=lambda: public,
            local=lambda: ("192.168.1.5", 5070),
        )
        self.r.target, self.r.target_ips = LK, {LK[0]}

    def capture(self, data, addr):
        self.out.append((Raw.parse(data), addr, data))

    def feed(self, data: bytes, src):
        self.out.clear()
        self.r.handle(data, src)
        return self.out


def msg(start, headers, body=b""):
    h = [*headers, ("Content-Length", str(len(body)))]
    return (
        start + "\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h) + "\r\n"
    ).encode() + body


def invite(cid="call-1", branch="z9hG4bKp1", user="line-test", mf="70", body=SDP):
    return msg(
        f"INVITE sip:{user}@192.168.1.5:5070 SIP/2.0",
        [
            ("Via", f"SIP/2.0/UDP {PROV[0]}:5060;branch={branch};rport"),
            ("Max-Forwards", mf),
            ("From", '"robot" <sip:robot@test.sip.twilio.com>;tag=f1'),
            ("To", f"<sip:{user}@test.sip.twilio.com>"),
            ("Call-ID", cid),
            ("CSeq", "1 INVITE"),
            ("Contact", f"<sip:robot@{PROV[0]}:5060>"),
            ("Content-Type", "application/sdp"),
        ],
        body,
    )


def answer(fwd: Raw, code="200 OK", body=LK_SDP, cseq=None):
    """LiveKit's response to a forwarded request: copies Via, From, Call-ID, CSeq, Record-Route."""
    keep = [
        (k, v)
        for k, v in fwd.headers
        if k.lower() in ("via", "from", "call-id", "cseq", "record-route")
    ]
    keep += [("To", fwd.get("to") + ";tag=lk1"), ("Contact", f"<sip:lk@{LK[0]}:5060>")]
    return msg(
        f"SIP/2.0 {code}",
        keep,
        body if code.startswith("200") and fwd.method == "INVITE" else b"",
    )


def in_dialog(
    method, src_contact, ruri, cid="call-1", branch="z9hG4bKx", cseq="2", route=PUB
):
    return msg(
        f"{method} {ruri} SIP/2.0",
        [
            (
                "Via",
                f"SIP/2.0/UDP {src_contact[0]}:{src_contact[1]};branch={branch};rport",
            ),
            ("Max-Forwards", "70"),
            ("Route", f"<sip:{route[0]}:{route[1]};lr>"),
            ("From", "<sip:robot@test.sip.twilio.com>;tag=f1"),
            ("To", "<sip:line-test@test.sip.twilio.com>;tag=lk1"),
            ("Call-ID", cid),
            ("CSeq", f"{cseq} {method}"),
        ],
    )


def test_invite_is_rewritten_and_record_routed():
    n = Net()
    ((m, addr, raw),) = n.feed(invite(), PROV)
    assert addr == LK
    assert m.uri == "sip:line-test@lk.example:5060;transport=udp"
    assert m.get("record-route") == f"<sip:{PUB[0]}:{PUB[1]};lr>"
    vias = [v for k, v in m.headers if k.lower() == "via"]
    assert vias[0].startswith(f"SIP/2.0/UDP {PUB[0]}:{PUB[1]};branch={BRANCH_PREFIX}")
    assert f"received={PROV[0]}" in vias[1] and "rport=5060" in vias[1]
    assert m.get("max-forwards") == "69"
    assert raw.endswith(SDP) and m.body == SDP  # SDP byte for byte


def test_full_call_200_ack_and_bye_from_each_side():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    ((m, addr, _),) = n.feed(answer(fwd, "100 Trying"), LK)
    assert addr == PROV and m.status == 100
    ((m, addr, _),) = n.feed(answer(fwd, "180 Ringing"), LK)
    assert addr == PROV and m.status == 180
    ((m, addr, _raw),) = n.feed(answer(fwd), LK)
    assert addr == PROV and m.status == 200 and m.body == LK_SDP
    assert all(
        BRANCH_PREFIX not in v for k, v in m.headers if k.lower() == "via"
    )  # our Via removed
    assert (
        m.get("record-route") == f"<sip:{PUB[0]}:{PUB[1]};lr>"
    )  # provider builds its route set
    # ACK for the 2xx: new transaction, loose-routed through us
    ((m, addr, _),) = n.feed(
        in_dialog("ACK", PROV, f"sip:lk@{LK[0]}:5060", branch="z9hG4bKack", cseq="1"),
        PROV,
    )
    assert addr == LK and m.method == "ACK" and not m.get("route")
    # BYE from LiveKit (agent hangs up) goes to the provider's Contact
    ((m, addr, _),) = n.feed(
        in_dialog(
            "BYE", LK, f"sip:robot@{PROV[0]}:5060", branch="z9hG4bKlkbye", cseq="5"
        ),
        LK,
    )
    assert addr == PROV and m.method == "BYE"
    ((m, addr, _),) = n.feed(answer(m), PROV)
    assert addr == LK and m.status == 200
    assert n.r.calls["call-1"]["ended_by"] == "livekit side"


def test_bye_from_the_provider_side():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    n.feed(answer(fwd), LK)
    ((m, addr, _),) = n.feed(
        in_dialog("BYE", PROV, f"sip:lk@{LK[0]}:5060", branch="z9hG4bKpbye"), PROV
    )
    assert addr == LK and m.method == "BYE"
    ((m, addr, _),) = n.feed(answer(m), LK)
    assert addr == PROV and m.status == 200
    assert n.r.calls["call-1"]["ended_by"] == "provider side"


def test_cancel_while_ringing_matches_the_invite_branch():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    n.feed(answer(fwd, "180 Ringing"), LK)
    cancel = (
        invite()
        .replace(b"INVITE sip:", b"CANCEL sip:", 1)
        .replace(b"CSeq: 1 INVITE", b"CSeq: 1 CANCEL")
    )
    ((c, addr, _),) = n.feed(cancel, PROV)
    assert addr == LK and c.method == "CANCEL"
    assert (
        c.uri == fwd.uri
        and split_commas(c.get("via"))[0] == split_commas(fwd.get("via"))[0]
    )
    ((m, addr, _),) = n.feed(answer(c), LK)  # 200 to the CANCEL
    assert addr == PROV and m.status == 200
    ((m, addr, _),) = n.feed(answer(fwd, "487 Request Terminated"), LK)
    assert addr == PROV and m.status == 487
    ack = (
        invite()
        .replace(b"INVITE sip:", b"ACK sip:", 1)
        .replace(b"CSeq: 1 INVITE", b"CSeq: 1 ACK")
    )
    ((a, addr, _),) = n.feed(ack, PROV)  # ACK for a failure: same branch as the INVITE
    assert (
        addr == LK and split_commas(a.get("via"))[0] == split_commas(fwd.get("via"))[0]
    )


def test_busy():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    ((m, addr, _),) = n.feed(answer(fwd, "486 Busy Here"), LK)
    assert addr == PROV and m.status == 486
    assert n.r.calls["call-1"]["final"] == 486


def test_retransmissions_are_forwarded_identically():
    n = Net()
    first = n.feed(invite(), PROV)[0][2]
    again = n.feed(invite(), PROV)[0][2]  # Twilio resends: the 100 Trying was lost
    assert first == again


def test_two_calls_at_once():
    n = Net()
    ((a, _, _),) = n.feed(invite("call-a", "z9hG4bKa"), PROV)
    ((b, _, _),) = n.feed(invite("call-b", "z9hG4bKb"), PROV)
    assert split_commas(a.get("via"))[0] != split_commas(b.get("via"))[0]
    ((rb, _addr, _),) = n.feed(answer(b), LK)
    ((ra, _addr2, _),) = n.feed(answer(a, "486 Busy Here"), LK)
    assert (
        rb.get("call-id") == "call-b"
        and rb.status == 200
        and ra.get("call-id") == "call-a"
        and ra.status == 486
    )
    assert set(n.r.calls) == {"call-a", "call-b"}


def test_strangers_are_refused():
    n = Net()
    ((m, addr, _),) = n.feed(invite(), STRANGER)
    assert addr == STRANGER and m.status == 403
    ((m, addr, _),) = n.feed(invite(user="someone-else"), PROV)
    assert addr == PROV and m.status == 404
    ((m, addr, _),) = n.feed(
        in_dialog("BYE", STRANGER, f"sip:lk@{LK[0]}:5060", cid="unknown"), STRANGER
    )
    assert addr == STRANGER and m.status == 403
    ((m, addr, _),) = n.feed(
        in_dialog("INVITE", STRANGER, "sip:victim@198.51.100.99", cid="x"), STRANGER
    )
    assert m.status == 403  # no open relay through a forged Route
    ((m, addr, _),) = n.feed(invite(mf="0"), PROV)
    assert m.status == 483
    assert all(a != LK for _, a, _ in n.out)


def test_options_from_the_provider_answered_locally():
    n = Net()
    opt = (
        invite()
        .replace(b"INVITE sip:", b"OPTIONS sip:", 1)
        .replace(b"CSeq: 1 INVITE", b"CSeq: 1 OPTIONS")
    )
    ((m, addr, _),) = n.feed(opt, PROV)
    assert addr == PROV and m.status == 200


def test_restart_mid_call_same_port_keeps_the_call():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    n.feed(answer(fwd), LK)
    n2 = Net()  # a new process: no memory of the call, same public address
    ((m, addr, _),) = n2.feed(
        in_dialog("BYE", PROV, f"sip:lk@{LK[0]}:5060", branch="z9hG4bKpbye"), PROV
    )
    assert addr == LK and m.method == "BYE"
    ((m, addr, _),) = n2.feed(answer(m), LK)
    assert addr == PROV and m.status == 200
    ((m, addr, _),) = n2.feed(
        in_dialog("BYE", LK, f"sip:robot@{PROV[0]}:5060", branch="z9hG4bKl2"), LK
    )
    assert addr == PROV  # LiveKit's own requests also still pass


def test_restart_on_a_new_port_breaks_in_dialog_requests():
    n = Net()
    ((fwd, _, _),) = n.feed(invite(), PROV)
    n.feed(answer(fwd), LK)
    n2 = Net(
        public=(PUB[0], 40001)
    )  # new socket, new NAT port: the Record-Route still names 40000
    ((m, _addr, _),) = n2.feed(in_dialog("BYE", PROV, f"sip:lk@{LK[0]}:5060"), PROV)
    assert m.status == 405  # and in real life the BYE would not even reach the new port


async def test_end_to_end_through_the_registration_socket():
    reg = await FakeRegistrar(users={"line-test": "pw"}, route="source").start()
    lk = await Listener().start()
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password="pw",
        local_host="127.0.0.1",
        relay_to=f"127.0.0.1:{lk.addr[1]}",
        relay_providers=["127.0.0.1/32"],
        drain=0,
    )
    r = lines.Registration(c)
    await r.start()
    end = time.monotonic() + 5
    while r.state["state"] != "registered" and time.monotonic() < end:
        await asyncio.sleep(0.02)
    reg.call("line-test")  # the fake provider sends it to our socket (mode B)
    end = time.monotonic() + 2
    while not lk.got and time.monotonic() < end:
        await asyncio.sleep(0.02)
    got = lk.got[0]
    assert got.method == "INVITE" and got.start.split(" ")[1].startswith(
        f"sip:line-test@127.0.0.1:{lk.addr[1]}"
    )
    assert any(e["kind"] == "relay_request" for e in r.state["events"])
    assert r.state["inbound_requests"] == []
    await r.stop()
    reg.close()
    lk.close()


@pytest.mark.parametrize("bad", [b"", b"garbage", b"INVITE x SIP/2.0\r\n\r\n"])
def test_junk_is_ignored(bad):
    n = Net()
    assert n.feed(bad, PROV) == []


async def _relay_line(reg, lk, drain):
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password="pw",
        local_host="127.0.0.1",
        relay_to=f"127.0.0.1:{lk.addr[1]}",
        relay_providers=["127.0.0.1/32"],
        drain=drain,
        keepalive=0,
    )
    r = lines.Registration(c)
    await r.start()
    end = time.monotonic() + 5
    while r.state["state"] != "registered" and time.monotonic() < end:
        await asyncio.sleep(0.02)
    return r


async def test_stop_keeps_relaying_until_calls_in_progress_end():
    reg = await FakeRegistrar(users={"line-test": "pw"}, route="source").start()
    lk = await Listener().start()
    r = await _relay_line(reg, lk, drain=30)
    reg.call("line-test")
    end = time.monotonic() + 2
    while not r.relay.active() and time.monotonic() < end:
        await asyncio.sleep(0.02)
    (cid,) = r.relay.active()
    stopping = asyncio.create_task(r.stop())
    await asyncio.sleep(0.5)
    assert not stopping.done() and r.state["state"] == "draining"
    assert (
        reg.contacts("line-test") == []
    )  # signed out at once: new calls go to the new copy
    assert not r.transport.is_closing()  # but the call's hang-up can still reach us
    r.relay.calls[cid]["ended_by"] = "provider side"  # the BYE passes through
    await asyncio.wait_for(stopping, 2)
    assert any(
        e["kind"] == "drained" and e["calls_left"] == 0 for e in r.state["events"]
    )
    reg.close()
    lk.close()


async def test_drain_is_capped_and_skipped_without_calls():
    reg = await FakeRegistrar(users={"line-test": "pw"}, route="source").start()
    lk = await Listener().start()
    r = await _relay_line(reg, lk, drain=0.6)
    t0 = time.monotonic()
    await r.stop()  # no calls: no wait
    assert time.monotonic() - t0 < 0.4
    r2 = await _relay_line(reg, lk, drain=0.6)
    reg.call("line-test")
    await asyncio.sleep(0.3)
    t0 = time.monotonic()
    await r2.stop()  # a call that never ends: give up after drain seconds
    assert 0.5 < time.monotonic() - t0 < 2
    reg.close()
    lk.close()


def test_a_reply_from_a_stranger_is_not_forwarded():
    n = Net()
    n.feed(invite(), PROV)
    reply = answer(n.out[0][0]).replace(b"Call-ID: call-1", b"Call-ID: made-up")
    assert n.feed(reply, STRANGER) == []
    assert len(n.feed(reply, LK)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        invite(mf="many"),
        b"SIP/2.0 200 OK\r\nVia: SIP/2.0/UDP h;branch=z9hG4bKslx\r\n"
        b"Via: SIP/2.0/UDP h:port;branch=z\r\n\r\n",
    ],
)
def test_malformed_numbers_are_dropped(bad):
    assert Net().feed(bad, PROV) == []


def test_a_refused_reinvite_does_not_end_the_call():
    n = Net()
    fwd = n.feed(invite(), PROV)[0][0]
    n.feed(answer(fwd), LK)
    n.feed(answer(fwd, "488 Not Acceptable Here"), LK)
    assert n.r.active() == ["call-1"]


def test_ended_calls_are_forgotten():
    n = Net()
    fwd = n.feed(invite(), PROV)[0][0]
    n.feed(answer(fwd, "486 Busy Here"), LK)
    n.r.calls["call-1"]["ended_at"] -= 301
    n.feed(invite("call-2", "z9hG4bKp2"), PROV)
    assert list(n.r.calls) == ["call-2"]


def test_cancel_follows_its_invite_when_livekit_moves():
    n = Net()
    n.feed(invite(), PROV)
    n.r.target, n.r.target_ips = ("10.0.0.10", 5060), {"10.0.0.10"}
    cancel = (
        invite().replace(b"INVITE sip", b"CANCEL sip").replace(b"1 INVITE", b"1 CANCEL")
    )
    assert n.feed(cancel, PROV)[0][1] == LK
    assert n.feed(invite("call-2", "z9hG4bKp2"), PROV)[0][1] == ("10.0.0.10", 5060)


async def test_the_registrars_own_address_may_call_without_a_list():
    reg = await FakeRegistrar(users={"line-test": "pw"}).start()
    lk = await Listener().start()
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password="pw",
        local_host="127.0.0.1",
        relay_to=f"127.0.0.1:{lk.addr[1]}",
        keepalive=0,
    )
    r = lines.Registration(c)
    await r.start()
    try:
        end = time.monotonic() + 5
        while r.state["state"] != "registered" and time.monotonic() < end:
            await asyncio.sleep(0.02)
        assert r.relay.from_provider("127.0.0.1")
        assert not r.relay.from_provider("54.172.60.2")  # Twilio, but not a Twilio line
    finally:
        await r.stop()
        reg.close()
        lk.close()


def test_provider_addresses_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("SIPLINE_PROVIDERS", "198.51.100.0/24, 203.0.113.9")
    c = lines.LineConfig.from_env()
    assert c.relay_providers == ["198.51.100.0/24", "203.0.113.9"]


def test_our_route_carries_only_a_calls_own_requests():
    """Even from the provider or LiveKit: no sign-in and no new call through our Route."""
    n = Net()
    reg = in_dialog("REGISTER", PROV, "sip:test.sip.twilio.com").replace(
        b";tag=lk1", b""
    )
    ((m, addr, _),) = n.feed(reg, PROV)
    assert addr == PROV and m.status == 403
    new = in_dialog("INVITE", LK, "sip:victim@198.51.100.99").replace(b";tag=lk1", b"")
    ((m, addr, _),) = n.feed(new, LK)
    assert addr == LK and m.status == 403
    ((m, addr, _),) = n.feed(in_dialog("BYE", LK, f"sip:robot@{PROV[0]}:5060"), LK)
    assert addr != LK  # a call's own BYE still goes through


# -- requests outside a call: OPTIONS, the provider's voicemail NOTIFY ---------------------


def notify(
    user="line-test", host="10.20.30.40:5062", event="message-summary", src=PROV
):
    """An unsolicited voicemail summary, as some providers send it: the Request-URI can name
    another device of the line (its own address), not our Contact."""
    body = b"Messages-Waiting: no\r\nMessage-Account: sip:line-test@pbx.example\r\n"
    return msg(
        f"NOTIFY sip:{user}@{host} SIP/2.0",
        [
            ("Via", f"SIP/2.0/UDP {src[0]}:{src[1]};branch=z9hG4bKn1;rport"),
            ("Max-Forwards", "70"),
            ("From", "<sip:line-test@pbx.example>;tag=n1"),
            ("To", f"<sip:{user}@pbx.example>"),
            ("Call-ID", "mwi-1"),
            ("CSeq", "1 NOTIFY"),
            ("Event", event),
            ("Subscription-State", "active"),
            ("Content-Type", "application/simple-message-summary"),
        ],
        body,
    )


def test_voicemail_notify_from_the_provider_is_answered_200_and_not_relayed():
    net = Net()
    out = net.feed(notify(), PROV)
    assert len(out) == 1
    r, addr, _ = out[0]
    assert r.start == "SIP/2.0 200 OK" and addr == PROV
    assert r.get("call-id") == "mwi-1" and r.get("cseq") == "1 NOTIFY"
    assert not net.r.calls  # nothing went to LiveKit


def test_voicemail_notify_compact_event_header_is_accepted():
    net = Net()
    data = notify().replace(
        b"\r\nEvent: message-summary", b"\r\no: message-summary;id=1"
    )
    assert net.feed(data, PROV)[0][0].start == "SIP/2.0 200 OK"


def test_voicemail_notify_for_another_user_is_refused():
    net = Net()
    data = notify(user="someone-else").replace(
        b"To: <sip:someone-else@", b"To: <sip:someone-else@"
    )
    assert net.feed(data, PROV)[0][0].start == "SIP/2.0 404 Not Found"


def test_voicemail_notify_from_a_stranger_is_refused():
    net = Net()
    assert (
        net.feed(notify(src=STRANGER), STRANGER)[0][0].start == "SIP/2.0 403 Forbidden"
    )


def test_other_notify_events_get_405_with_our_allow_list():
    net = Net()
    r = net.feed(notify(event="presence"), PROV)[0][0]
    assert r.start == "SIP/2.0 405 Method Not Allowed"
    assert _allow(r) == "INVITE, ACK, CANCEL, BYE, OPTIONS, NOTIFY"


def test_options_from_the_provider_lists_what_we_accept():
    net = Net()
    data = (
        notify()
        .replace(b"NOTIFY sip:", b"OPTIONS sip:")
        .replace(b"1 NOTIFY", b"1 OPTIONS")
    )
    r = net.feed(data, PROV)[0][0]
    assert r.start == "SIP/2.0 200 OK"
    assert _allow(r) == "INVITE, ACK, CANCEL, BYE, OPTIONS, NOTIFY"


def test_message_and_subscribe_get_405():
    net = Net()
    for method in ("MESSAGE", "SUBSCRIBE", "INFO"):
        data = notify().replace(b"NOTIFY sip:", method.encode() + b" sip:")
        data = data.replace(b"1 NOTIFY", b"1 " + method.encode())
        assert net.feed(data, PROV)[0][0].start == "SIP/2.0 405 Method Not Allowed"


def _allow(m):
    """The whole Allow list (a parsed message keeps each item as its own header)."""
    return ", ".join(v for k, v in m.headers if k.lower() == "allow")

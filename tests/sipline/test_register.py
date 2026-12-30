"""REGISTER against the fake registrar: auth, errors, renewals, conflicts, and where calls go."""

import asyncio
import time

import pytest

from shipvoice.sipline import _line as lines
from tests.sipline.fake_registrar import FakeRegistrar, Listener

PW = "s3cret-pw"


async def until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def line(reg: FakeRegistrar, **kw) -> lines.Registration:
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password=kw.pop("password", PW),
        local_host="127.0.0.1",
        **kw,
    )
    r = lines.Registration(c)
    await r.start()
    return r


@pytest.fixture
async def reg():
    r = await FakeRegistrar(users={"line-test": PW}).start()
    yield r
    r.close()


@pytest.mark.parametrize(
    "challenge,qop", [(401, True), (401, False), (407, True), (407, False)]
)
async def test_digest_variants(challenge, qop):
    fake = await FakeRegistrar(
        users={"line-test": PW}, challenge=challenge, qop=qop
    ).start()
    r = await line(fake)
    await until(lambda: r.state["state"] == "registered")
    assert r.state["granted"] == 600
    assert r.state["received"] == "127.0.0.1" and r.state["rport"] == r.local[1]
    assert fake.contacts("line-test") == [r.our_contact()]
    await r.stop()
    fake.close()


async def test_same_call_id_rising_cseq_and_no_secrets_in_messages(reg):
    r = await line(reg)
    await until(lambda: r.state["state"] == "registered")
    call_ids = {m.get("call-id") for m, _ in reg.seen}
    cseqs = [int(m.get("cseq").split()[0]) for m, _ in reg.seen]
    assert (
        len(call_ids) == 1 and cseqs == sorted(cseqs) and len(set(cseqs)) == len(cseqs)
    )
    raw = "".join(m.start + str(m.headers) for m, _ in reg.seen)
    assert PW not in raw
    assert "<redacted>" in lines.redact(
        'REGISTER x\r\nAuthorization: Digest response="abc"\r\n'
    )
    events = str(r.state["events"])
    assert PW not in events and "response=" not in events
    await r.stop()


async def test_wrong_password_retries(reg):
    r = await line(reg, password="wrong")
    await until(lambda: r.state["state"] == "retrying")
    assert "401" in r.state["last_error"]
    await r.stop()


async def test_403_is_not_permanent(reg):
    reg.forbid = 1
    r = await line(reg)
    await until(
        lambda: r.state["state"] == "retrying" and "403" in r.state["last_error"]
    )
    await until(lambda: r.state["state"] == "registered")
    await r.stop()


async def test_423_uses_min_expires(reg):
    reg.min_expires = 1200
    r = await line(reg, expires=300)
    await until(lambda: r.state["state"] == "registered")
    assert r.expires == 1200 and r.state["granted"] == 1200
    assert any(e["kind"] == "min_expires" for e in r.state["events"])
    await r.stop()


async def test_lost_replies_are_retransmitted(reg):
    reg.drop = 2  # two copies lost, the third gets through
    r = await line(reg)
    await until(lambda: r.state["state"] == "registered")
    await r.stop()


async def test_registrar_gone_then_back(reg):
    reg.drop = 10_000
    r = await line(reg)
    await until(
        lambda: r.state["state"] == "retrying" and "no reply" in r.state["last_error"]
    )
    reg.drop = 0
    await until(lambda: r.state["state"] == "registered")
    await r.stop()


async def test_renews_at_half_the_granted_expiry(reg):
    reg.max_expires = 2
    r = await line(reg, expires=600)
    await until(lambda: r.state["state"] == "registered")
    assert r.state["granted"] == 2
    n = len(reg.seen)
    await asyncio.sleep(2.3)  # about two renewals at 1 s each
    assert (
        len(reg.seen) - n >= 2 * 2
    )  # each renewal is a challenge plus an authorized REGISTER
    assert reg.contacts("line-test") == [r.our_contact()]
    await r.stop()


PHONE = "sip:line-test@10.9.9.9:5060"  # a person's phone: a Contact without our marker


async def test_conflict_keeps_checking_unless_takeover(reg):
    phone = await line(reg, contact=PHONE)  # an existing device on the line
    await until(lambda: phone.state["state"] == "registered")
    ours = await line(reg)
    await until(lambda: ours.state["state"] == "conflict")
    assert reg.contacts("line-test") == [PHONE]
    await ours.stop()
    taker = await line(reg, takeover=True)
    await until(lambda: taker.state["state"] == "registered")
    assert set(reg.contacts("line-test")) == {PHONE, taker.our_contact()}
    assert taker.state["other_contacts"]
    # A clean stop removes only our Contact; the phone stays registered.
    await taker.stop()
    assert reg.contacts("line-test") == [PHONE]
    assert all("Contact: *" not in str(m.headers) for m, _ in reg.seen)
    await phone.stop()


async def test_conflict_is_not_final(reg):
    phone = await line(reg, contact=PHONE)
    await until(lambda: phone.state["state"] == "registered")
    ours = await line(reg)
    await until(lambda: ours.state["state"] == "conflict")
    await phone.stop()  # the phone leaves the line
    await until(
        lambda: ours.state["state"] == "registered"
    )  # the backoff check finds the line free
    assert reg.contacts("line-test") == [ours.our_contact()]
    await ours.stop()


async def test_restart_with_a_fixed_contact_is_not_a_conflict(reg):
    a = await line(reg, contact="sip:poc@lk.example:5060")
    await until(lambda: a.state["state"] == "registered")
    a.task.cancel()  # a crash: no un-register
    a.transport.close()
    b = await line(reg, contact="sip:poc@lk.example:5060")
    await until(lambda: b.state["state"] == "registered")
    assert reg.contacts("line-test") == ["sip:poc@lk.example:5060"]
    await b.stop()


async def test_killed_copy_without_sigterm_is_taken_over(reg):
    a = await line(reg)
    await until(lambda: a.state["state"] == "registered")
    a.task.cancel()  # killed: no un-register, its binding stays
    a.transport.close()
    b = await line(reg)
    await until(lambda: b.state["state"] == "registered")
    assert reg.contacts("line-test") == [b.our_contact()]  # the stale copy is gone
    assert any(e["kind"] == "removed_stale_copy" for e in b.state["events"])
    await b.stop()
    assert reg.contacts("line-test") == []


async def test_overlap_old_copy_steps_back_and_new_copy_keeps_the_line(reg):
    reg.route = "source"
    old = await line(reg, expires=2)  # renews every second
    await until(lambda: old.state["state"] == "registered")
    new = await line(
        reg, expires=2
    )  # the redeployed container, while the old one still runs
    await until(lambda: new.state["state"] == "registered")
    assert reg.contacts("line-test") == [new.our_contact()]
    await until(lambda: old.state["state"] == "superseded")  # at its next renewal
    await asyncio.sleep(1.5)  # more renewals: the old copy does not come back
    assert reg.contacts("line-test") == [new.our_contact()]
    assert new.state["state"] == "registered"
    # Calls now come to the new copy's socket.
    assert reg.call("line-test") == [new.local]
    assert (
        old.transport and not old.transport.is_closing()
    )  # the old copy can still finish its calls
    await old.stop()  # its graceful stop must not remove the new copy's binding
    assert reg.contacts("line-test") == [new.our_contact()]
    await new.stop()


async def test_foreign_contact_is_never_removed(reg):
    phone = await line(reg, contact=PHONE)
    await until(lambda: phone.state["state"] == "registered")
    old = await line(reg)
    await until(lambda: old.state["state"] == "conflict")
    old.task.cancel()
    old.transport.close()
    stale = await line(reg, takeover=True)  # a copy of ours, then killed
    await until(lambda: stale.state["state"] == "registered")
    stale.task.cancel()
    stale.transport.close()
    new = await line(reg, takeover=True)
    await until(lambda: new.state["state"] == "registered")
    assert set(reg.contacts("line-test")) == {
        PHONE,
        new.our_contact(),
    }  # stale copy gone, phone kept
    removed = [m for m, _ in reg.seen if m.get("expires") == "0"]
    assert removed and all("10.9.9.9" not in m.get("contact") for m in removed)
    await new.stop()
    await phone.stop()


def test_marker_and_order():
    assert lines.marker("sip:u@1.2.3.4:5070;sl=ab12;sli=19a.ff") == ("ab12", "19a.ff")
    assert lines.marker("<sip:u@1.2.3.4:5070>") == ("", "")
    assert lines._inst_order("19a.ff") < lines._inst_order("19b.00")


# -- where does the call go? --------------------------------------------------------------


async def test_mode_a_call_goes_to_the_contact(reg):
    lk = await Listener().start()
    reg.route = "contact"
    r = await line(reg, contact=f"sip:poc@127.0.0.1:{lk.addr[1]}")
    await until(lambda: r.state["state"] == "registered")
    reg.call("line-test")
    await until(lambda: lk.got)
    await asyncio.sleep(0.2)
    assert lk.got[0].method == "INVITE" and r.state["inbound_requests"] == []
    await r.stop()
    lk.close()


async def test_mode_b_call_comes_back_to_our_socket(reg):
    lk = await Listener().start()
    reg.route = "source"
    r = await line(reg, contact=f"sip:poc@127.0.0.1:{lk.addr[1]}")
    await until(lambda: r.state["state"] == "registered")
    reg.call("line-test")
    await until(lambda: r.state["inbound_requests"])
    await asyncio.sleep(0.2)
    got = r.state["inbound_requests"][0]
    assert got["method"] == "INVITE" and lk.got == []
    assert any(e["kind"] == "inbound_request" for e in r.state["events"])
    await r.stop()
    lk.close()


# -- several workers --------------------------------------------------------------------


async def test_two_workers_without_a_lock_end_with_one_binding(reg):
    w1, w2 = (
        await line(reg, expires=2),
        await line(reg, expires=2),
    )  # two workers, own sockets
    await until(
        lambda: (
            sorted([w1.state["state"], w2.state["state"]])
            == ["registered", "superseded"]
        )
    )
    assert (
        len(reg.contacts("line-test")) == 1
    )  # the newer one holds the line; still, use a lock
    for w in (w1, w2):
        await w.stop()


async def test_file_lock_keeps_one_worker(reg, tmp_path):
    lock = str(tmp_path / "line.lock")
    c = dict(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password=PW,
        local_host="127.0.0.1",
        contact="sip:poc@lk.example:5060",
    )
    w1 = lines.Registration(lines.LineConfig(**c), leader=lines.file_leader(lock))
    w2 = lines.Registration(lines.LineConfig(**c), leader=lines.file_leader(lock))
    await w1.start()
    await w2.start()
    await until(
        lambda: {w1.state["state"], w2.state["state"]} == {"registered", "standby"}
    )
    await w1.stop()
    await w2.stop()


async def test_a_stop_in_the_middle_of_a_renewal_still_signs_out(reg):
    r = await line(reg)
    await until(lambda: r.state["state"] == "registered")
    r._set("registering")  # where a renewal waits for its reply
    await r.stop()
    assert reg.contacts("line-test") == []


async def test_a_registrar_that_refuses_the_query_is_asked_once(reg, monkeypatch):
    r = await line(reg)
    await until(lambda: r.state["state"] == "registered")
    await r.stop()
    r = lines.Registration(r.c)
    real, asked = r._register, []

    async def register(expires, contact=""):
        if contact is None:
            asked.append(1)
            return lines.Message("SIP/2.0 405 Method Not Allowed", [])
        return await real(expires, contact)

    async def soon(seconds):
        await asyncio.sleep(0.02)

    monkeypatch.setattr(r, "_register", register)
    monkeypatch.setattr(r, "_sleep_until", soon)
    await r.start()
    await until(lambda: r.state["last_ok"])
    first = r.cseq
    await until(lambda: r.cseq > first + 2)
    await r.stop()
    assert asked == [1]


async def test_an_older_copy_takes_the_line_back_only_when_the_newer_one_is_gone(
    reg, monkeypatch
):
    monkeypatch.setattr(lines, "RECHECK", 0.05)
    old = await line(reg, expires=2)
    await until(lambda: old.state["state"] == "registered")
    new = await line(reg)
    await until(lambda: new.state["state"] == "registered")
    await until(lambda: old.state["state"] == "superseded")
    asked = old.cseq
    await until(
        lambda: old.cseq > asked + 3
    )  # it looks, and leaves a healthy copy alone
    assert old.state["state"] == "superseded"
    assert reg.contacts("line-test") == [new.our_contact()]
    await new.stop()
    await until(lambda: old.state["state"] == "registered")
    assert reg.contacts("line-test") == [old.our_contact()]
    await old.stop()
    assert reg.contacts("line-test") == []


async def test_a_copy_that_stepped_back_does_not_sign_in_while_stopping(
    reg, monkeypatch
):
    monkeypatch.setattr(lines, "RECHECK", 0.05)
    old = await line(reg, expires=2)
    await until(lambda: old.state["state"] == "registered")
    new = await line(reg)
    await until(lambda: old.state["state"] == "superseded")
    await old.stop()
    await new.stop()
    await asyncio.sleep(0.3)
    assert old.state["state"] == "stopped"
    assert reg.contacts("line-test") == []


async def test_a_busy_port_is_retried_and_reported(reg, monkeypatch):
    monkeypatch.setattr(lines, "PORT_RETRY_FIRST", 0.05)
    other = await line(reg)
    port = other.local[1]
    r = await line(reg, local_port=port)
    await until(lambda: r.state["state"] == "retrying")
    assert f"UDP port {port}" in r.state["last_error"]
    await other.stop()
    await until(lambda: r.state["state"] == "registered")
    assert r.local[1] == port
    await r.stop()


async def test_stop_while_the_port_is_still_busy(reg):
    other = await line(reg)
    r = await line(reg, local_port=other.local[1])
    await until(lambda: r.state["state"] == "retrying")
    await r.stop()
    assert r.state["state"] == "stopped"
    await other.stop()


# -- one phone per login: each reply lists only the newest phone ----------------------------


@pytest.fixture
async def one():
    r = await FakeRegistrar(users={"line-test": PW}, one_phone=True).start()
    yield r
    r.close()


async def test_one_phone_redeploy_hands_over_without_ping_pong(one, monkeypatch):
    monkeypatch.setattr(lines, "RECHECK", 0.05)
    old = await line(one, expires=2)  # renews every second
    await until(lambda: old.state["state"] == "registered")
    new = await line(one, expires=2)
    await until(lambda: new.state["state"] == "registered")
    await until(lambda: old.state["state"] == "superseded")  # at its next renewal
    await asyncio.sleep(
        2.5
    )  # several renewals of both: the old copy never takes it back
    assert one.contacts("line-test") == [new.our_contact()]
    assert new.state["state"] == "registered"
    await old.stop()  # the old copy's stop must not sign the new copy out
    assert one.contacts("line-test") == [new.our_contact()]
    await new.stop()
    assert one.contacts("line-test") == []


async def test_one_phone_old_copy_stopping_during_handover_does_not_sign_out(one):
    old = await line(one)  # renews only after 300 s: still "registered" when it stops
    await until(lambda: old.state["state"] == "registered")
    new = await line(one)
    await until(lambda: new.state["state"] == "registered")
    assert old.state["state"] == "registered"  # it has not noticed yet
    await old.stop()
    assert one.contacts("line-test") == [new.our_contact()]
    assert any(e["kind"] == "unregister_skipped" for e in old.state["events"])
    await new.stop()


async def test_one_phone_old_copy_takes_back_when_the_new_one_dies(one, monkeypatch):
    monkeypatch.setattr(lines, "RECHECK", 0.05)
    old = await line(one, expires=2)
    await until(lambda: old.state["state"] == "registered")
    new = await line(one, expires=2)
    await until(lambda: old.state["state"] == "superseded")
    new.task.cancel()  # killed without SIGTERM: its binding runs out after 2 s
    new.transport.close()
    await until(lambda: old.state["state"] == "registered", timeout=8)
    assert one.contacts("line-test") == [old.our_contact()]
    await old.stop()


async def test_one_phone_a_persons_phone_is_not_kicked_at_renewal(one):
    r = await line(one, expires=2)
    await until(lambda: r.state["state"] == "registered")
    phone = await line(
        one, contact=PHONE, takeover=True
    )  # a person signs in their phone
    await until(lambda: phone.state["state"] == "registered")
    await until(lambda: r.state["state"] == "conflict")  # at its next renewal
    await asyncio.sleep(1.5)
    assert one.contacts("line-test") == [PHONE]
    await r.stop()
    assert one.contacts("line-test") == [PHONE]  # nor at its stop
    await phone.stop()


async def test_one_phone_with_a_provider_that_drops_contact_parameters(monkeypatch):
    reg = await FakeRegistrar(
        users={"line-test": PW}, one_phone=True, drop_params=True
    ).start()
    r = await line(reg, expires=2)
    await until(lambda: r.state["state"] == "registered")
    await asyncio.sleep(1.5)  # renewals: it still recognises itself by its address
    assert r.state["state"] == "registered"
    assert reg.contacts("line-test") == [r.our_contact()]
    await r.stop()
    assert reg.contacts("line-test") == []
    reg.close()

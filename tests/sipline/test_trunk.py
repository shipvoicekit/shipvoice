"""The optional LiveKit trunk allow-list: follows our public address, never empties, never blocks
the registration."""

import asyncio
import json
import logging

from shipvoice.sipline import _line as lines
from shipvoice.sipline._trunk import TrunkAllowList
from tests.sipline.fake_registrar import FakeRegistrar
from tests.sipline.test_register import PW, until


class FakeTrunks:
    """Stands in for LiveKit: one trunk, its allowed addresses and metadata."""

    def __init__(self, addresses=(), metadata=""):
        self.addresses = list(addresses)
        self.metadata = metadata
        self.writes: list[list[str]] = []
        self.fail = 0  # fail the next N calls

    async def get(self, trunk_id):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("livekit unreachable")
        assert trunk_id == "ST_test"
        return list(self.addresses), self.metadata

    async def set(self, trunk_id, addresses, metadata):
        assert addresses, "an empty list would open the trunk"
        self.writes.append(list(addresses))
        self.addresses = list(addresses)
        if metadata is not None:
            self.metadata = metadata


async def make(reg, trunks, ip, **kw):
    reg.received = ip
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{reg.addr[1]}",
        user="line-test",
        password=PW,
        local_host="127.0.0.1",
        **kw,
    )
    r = lines.Registration(c, trunk=TrunkAllowList("ST_test", trunks))
    await r.start()
    return r


async def test_adds_our_address_and_keeps_others():
    t = FakeTrunks(["198.51.100.10/32"])  # someone's own entry
    a = TrunkAllowList("ST_test", t)
    out = await a.sync("203.0.113.1")
    assert t.addresses == ["198.51.100.10/32", "203.0.113.1/32"]
    assert out["added"] == "203.0.113.1/32"
    assert "203.0.113.1/32" in json.loads(t.metadata)["sipline_added"]


async def test_overlap_keeps_both_then_drops_only_our_stale_one(monkeypatch):
    t = FakeTrunks(["198.51.100.10/32"])
    clock = [1000.0]
    monkeypatch.setattr("shipvoice.sipline._trunk.time.time", lambda: clock[0])
    old, new = (
        TrunkAllowList("ST_test", t, stale_after=600),
        TrunkAllowList("ST_test", t, stale_after=600),
    )
    await old.sync("203.0.113.1")
    clock[0] += 10
    await new.sync("203.0.113.2")  # redeploy: both allowed while both run
    assert t.addresses == ["198.51.100.10/32", "203.0.113.1/32", "203.0.113.2/32"]
    clock[0] += (
        700  # the old container is gone and its address unseen for longer than stale_after
    )
    out = await new.sync("203.0.113.2")
    assert out["dropped"] == ["203.0.113.1/32"]
    assert t.addresses == [
        "198.51.100.10/32",
        "203.0.113.2/32",
    ]  # the foreign entry stays


async def test_never_empty_and_open_trunk_is_reported(monkeypatch):
    t = FakeTrunks([])
    out = await TrunkAllowList("ST_test", t).sync("203.0.113.1")
    assert out["was_open"] and t.addresses == ["203.0.113.1/32"]
    clock = [5000.0]
    monkeypatch.setattr("shipvoice.sipline._trunk.time.time", lambda: clock[0])
    t2 = FakeTrunks(
        ["203.0.113.1/32"], json.dumps({"sipline_added": {"203.0.113.1/32": 1}})
    )
    await TrunkAllowList("ST_test", t2, stale_after=60).sync("203.0.113.9")
    assert t2.addresses == ["203.0.113.9/32"]
    assert all(t2.writes)


async def test_foreign_metadata_is_left_alone():
    t = FakeTrunks(["198.51.100.10/32"], "owned by the ops team")
    await TrunkAllowList("ST_test", t).sync("203.0.113.1")
    assert t.metadata == "owned by the ops team"
    assert t.addresses == ["198.51.100.10/32", "203.0.113.1/32"]


async def test_registration_updates_trunk_when_address_changes():
    reg = await FakeRegistrar(users={"line-test": PW}).start()
    t = FakeTrunks(["198.51.100.10/32"])
    r = await make(reg, t, "203.0.113.1", expires=2)
    await until(lambda: "203.0.113.1/32" in t.addresses)
    reg.received = (
        "203.0.113.2"  # the NAT, or a new container, changes the public address
    )
    await until(lambda: "203.0.113.2/32" in t.addresses, timeout=4)
    assert r.state["trunk"]["ok"] and r.state["trunk"]["ip"] == "203.0.113.2"
    assert "198.51.100.10/32" in t.addresses
    await r.stop()
    reg.close()


async def test_livekit_failure_does_not_block_the_line(caplog):
    caplog.set_level(logging.WARNING, logger="sipline")
    reg = await FakeRegistrar(users={"line-test": PW}).start()
    t = FakeTrunks(["198.51.100.10/32"])
    t.fail = 2
    r = await make(reg, t, "203.0.113.1")
    await until(lambda: r.state["state"] == "registered")
    await until(lambda: r.state["trunk"] and r.state["trunk"]["ok"] is False)
    assert "could not update LiveKit trunk ST_test" in caplog.text
    assert reg.contacts("line-test") == [r.our_contact()]  # registered all the same
    await until(lambda: r.state["trunk"]["ok"], timeout=5)  # retried with backoff
    assert "203.0.113.1/32" in t.addresses
    await r.stop()
    reg.close()


async def test_missing_livekit_settings_is_a_clear_error(monkeypatch):
    from shipvoice.sipline._trunk import LiveKitTrunks

    for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(k, raising=False)
    try:
        await LiveKitTrunks().get("ST_test")
    except RuntimeError as e:
        assert "LIVEKIT_URL" in str(e)
    else:
        raise AssertionError("expected an error")
    await asyncio.sleep(0)

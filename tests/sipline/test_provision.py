"""Automatic LiveKit setup against a fake LiveKit SIP API: safe to repeat, never touches others."""

import asyncio
import itertools
import json
import logging
import time

import pytest

from shipvoice.sipline import _line as lines
from shipvoice.sipline import _provision as provision
from shipvoice.sipline import _trunk as trunk
from shipvoice.sipline._provision import (
    Provisioner,
    Want,
    derived_login,
    outbound_trunk,
    reachable_address,
)
from tests.sipline.fake_provider import FakeLiveKit, FakeProvider

SECRET = "lk-api-secret-for-tests"
ENV = {
    "LIVEKIT_URL": "wss://fake.livekit.test",
    "LIVEKIT_API_KEY": "APIfake",
    "LIVEKIT_API_SECRET": SECRET,
}


class FakeSip:
    """In-memory LiveKit SIP objects. pause>0 yields between calls, so two copies interleave."""

    ids = itertools.count(1)

    def __init__(self, pause: float = 0.0) -> None:
        self.objs: dict[str, dict[str, dict]] = {
            "inbound": {},
            "outbound": {},
            "rule": {},
        }
        self.calls: list[tuple[str, str]] = []
        self.pause = pause

    async def _p(self):
        await asyncio.sleep(self.pause)

    async def list(self, kind):
        await self._p()
        self.calls.append(("list", kind))
        return [dict(o) for o in self.objs[kind].values()]

    async def create(self, kind, obj):
        await self._p()
        oid = {"inbound": "ST_in", "outbound": "ST_out", "rule": "SDR_"}[kind] + str(
            next(self.ids)
        )
        self.objs[kind][oid] = {**obj, "id": oid, "created": time.time()}
        self.calls.append(("create", kind))
        return dict(self.objs[kind][oid])

    async def update(self, kind, oid, obj):
        await self._p()
        self.objs[kind][oid].update(obj)
        self.calls.append(("update", kind))
        return dict(self.objs[kind][oid])

    async def delete(self, kind, oid):
        await self._p()
        del self.objs[kind][oid]
        self.calls.append(("delete", kind))

    # the allow-list's interface (trunk.Trunks)
    async def get(self, tid):
        t = self.objs["inbound"][tid]
        return list(t["allowed_addresses"]), t["metadata"]

    async def set(self, tid, addresses, metadata):
        t = self.objs["inbound"][tid]
        t["allowed_addresses"] = list(addresses)
        if metadata is not None:
            t["metadata"] = metadata


def want(**kw):
    u, p = derived_login(SECRET, "1001@fake.test")
    base = dict(
        line_key="1001@fake.test",
        user="1001",
        agent="front-desk",
        out_address="sipline.example.net:5070",
        out_username=u,
        out_password=p,
    )
    return Want(**{**base, **kw})


def kinds(sip):
    return {k: len(v) for k, v in sip.objs.items()}


async def test_first_start_makes_all_three_closed_to_strangers():
    sip = FakeSip()
    res = await Provisioner(sip, want()).ensure("203.0.113.9")
    assert res["ok"] and kinds(sip) == {"inbound": 1, "outbound": 1, "rule": 1}
    inb = sip.objs["inbound"][res["inbound_trunk_id"]]
    assert inb["numbers"] == ["1001"] and inb["allowed_addresses"] == ["203.0.113.9/32"]
    rule = sip.objs["rule"][res["rule_id"]]
    assert rule["trunk_ids"] == [inb["id"]] and rule["agent"] == "front-desk"
    out = sip.objs["outbound"][res["outbound_trunk_id"]]
    assert out["address"] == "sipline.example.net:5070" and out["transport"] == "tcp"
    # the password is in the trunk (LiveKit needs it) but never in metadata, names or results
    pw = want().out_password
    for o in [
        *sip.objs["inbound"].values(),
        *sip.objs["outbound"].values(),
        *sip.objs["rule"].values(),
    ]:
        assert pw not in o["metadata"] and pw not in o["name"]
    assert pw not in json.dumps(res)


async def test_restart_reuses_everything():
    sip = FakeSip()
    a = await Provisioner(sip, want()).ensure("203.0.113.9")
    before = json.dumps(sip.objs, sort_keys=True)
    b = await Provisioner(sip, want()).ensure(
        "198.51.100.4"
    )  # a redeploy with a new address
    assert [b[k] for k in ("inbound_trunk_id", "rule_id", "outbound_trunk_id")] == [
        a[k] for k in ("inbound_trunk_id", "rule_id", "outbound_trunk_id")
    ]
    assert (
        json.dumps(sip.objs, sort_keys=True) == before
    )  # nothing written; the allow-list does addresses
    assert all(x.startswith("reused") for x in b["actions"])


async def test_changed_settings_update_in_place():
    sip = FakeSip()
    a = await Provisioner(sip, want()).ensure("203.0.113.9")
    u, p = derived_login("rotated-secret", "1001@fake.test")
    b = await Provisioner(
        sip,
        want(
            agent="night-desk",
            out_address="new.example.net:6000",
            out_username=u,
            out_password=p,
        ),
    ).ensure("203.0.113.9")
    assert (
        b["rule_id"] == a["rule_id"]
        and b["outbound_trunk_id"] == a["outbound_trunk_id"]
    )
    assert sip.objs["rule"][a["rule_id"]]["agent"] == "night-desk"
    out = sip.objs["outbound"][a["outbound_trunk_id"]]
    assert out["address"] == "new.example.net:6000" and out["auth_password"] == p
    assert "updated inbound" not in " ".join(
        b["actions"]
    )  # the inbound trunk did not change
    assert kinds(sip) == {"inbound": 1, "outbound": 1, "rule": 1}


async def test_allow_list_entries_survive_a_settings_update():
    sip = FakeSip()
    a = await Provisioner(sip, want()).ensure("203.0.113.9")
    await trunk.TrunkAllowList(a["inbound_trunk_id"], sip).sync("203.0.113.9")
    await Provisioner(sip, want(user="1001")).ensure("203.0.113.9")
    meta = json.loads(sip.objs["inbound"][a["inbound_trunk_id"]]["metadata"])
    assert trunk.KEY in meta and provision.MARK in meta


async def test_two_copies_starting_together_end_with_one_of_each():
    sip = FakeSip(pause=0.01)
    a, b = await asyncio.gather(
        Provisioner(sip, want()).ensure("203.0.113.9"),
        Provisioner(sip, want()).ensure("203.0.113.9"),
    )
    assert kinds(sip) == {"inbound": 1, "outbound": 1, "rule": 1}
    for k in ("inbound_trunk_id", "rule_id", "outbound_trunk_id"):
        assert a[k] == b[k]
    assert (
        "delete",
        "inbound",
    ) in sip.calls  # the newer duplicate was removed by its maker
    rule = next(iter(sip.objs["rule"].values()))
    assert rule["trunk_ids"] == [a["inbound_trunk_id"]]


async def test_foreign_trunk_with_the_same_number_is_reported_not_touched():
    sip = FakeSip()
    sip.objs["inbound"]["ST_theirs"] = {
        "id": "ST_theirs",
        "name": "their trunk",
        "metadata": "",
        "numbers": ["1001"],
        "allowed_addresses": ["0.0.0.0/0"],
        "created": 1,
    }
    sip.objs["outbound"]["ST_theirs_out"] = {
        "id": "ST_theirs_out",
        "name": "sipline 1001@fake.test",
        "metadata": "not json",
        "address": "x",
        "numbers": [],
        "created": 1,
    }
    snapshot = json.dumps(sip.objs, sort_keys=True)
    res = await Provisioner(sip, want()).ensure("203.0.113.9")
    assert not res["ok"] and "ST_theirs" in res["problems"][0]
    assert res["inbound_trunk_id"] == "" and "rule_id" not in res
    theirs = json.loads(snapshot)
    assert sip.objs["inbound"]["ST_theirs"] == theirs["inbound"]["ST_theirs"]
    assert (
        sip.objs["outbound"]["ST_theirs_out"] == theirs["outbound"]["ST_theirs_out"]
    )  # same name, not ours
    assert kinds(sip) == {
        "inbound": 1,
        "outbound": 2,
        "rule": 0,
    }  # our outbound trunk was still made


async def test_no_agent_no_incoming_objects_and_no_address_no_outbound():
    sip = FakeSip()
    res = await Provisioner(sip, want(agent="", out_address="")).ensure("203.0.113.9")
    assert kinds(sip) == {"inbound": 0, "outbound": 0, "rule": 0}
    assert "SIPLINE_AGENT" in res["actions"][0]


async def test_inbound_trunk_waits_for_the_public_address():
    sip = FakeSip()
    res = await Provisioner(sip, want()).ensure("")
    assert kinds(sip)["inbound"] == 0 and "public address" in res["problems"][0]


async def test_agent_helper_finds_the_trunk_by_marker():
    sip = FakeSip()
    sip.objs["outbound"]["ST_x"] = {
        "id": "ST_x",
        "name": "other",
        "metadata": "",
        "created": 1,
    }
    res = await Provisioner(sip, want()).ensure("203.0.113.9")
    assert await outbound_trunk(lk=sip) == res["outbound_trunk_id"]
    assert await outbound_trunk("1001@fake.test", lk=sip) == res["outbound_trunk_id"]
    with pytest.raises(LookupError):
        await outbound_trunk("9999@fake.test", lk=sip)


def test_derived_login_is_stable_and_per_line():
    assert derived_login(SECRET, "1001@a") == derived_login(SECRET, "1001@a")
    assert derived_login(SECRET, "1001@a") != derived_login(SECRET, "1002@a")
    assert derived_login(SECRET, "1001@a") != derived_login("other", "1001@a")


def test_reachable_address():
    assert reachable_address({"SIPLINE_OUT_ADDRESS": "h:1"})[:2] == ("h:1", "tcp")
    assert reachable_address(
        {
            "RAILWAY_TCP_PROXY_DOMAIN": "x.proxy.rlwy.net",
            "RAILWAY_TCP_PROXY_PORT": "15140",
        }
    )[:2] == ("x.proxy.rlwy.net:15140", "tcp")
    a, _, why = reachable_address({})
    assert a == "" and "SIPLINE_OUT_ADDRESS" in why


# -- the whole app: .env only ------------------------------------------------------------------


def _env(monkeypatch, sip, **extra):
    for k, v in {**ENV, **extra}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(provision, "LiveKitSip", lambda *a, **k: sip)
    monkeypatch.setattr(trunk, "LiveKitTrunks", lambda *a, **k: sip)


async def until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def _app_line(prov, **kw):
    c = lines.LineConfig(
        registrar=f"127.0.0.1:{prov.addr[1]}",
        domain=prov.realm,
        user="1001",
        password="pw",
        local_host="127.0.0.1",
        keepalive=0,
        drain=0,
        **kw,
    )
    r = lines.Registration(c)
    await r.start()
    return r


async def test_env_only_both_directions(monkeypatch, caplog):
    sip = FakeSip()
    import socket

    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        tcp = so.getsockname()[1]
    _env(monkeypatch, sip)
    prov = await FakeProvider(users={"1001": "pw"}, route="source").start()
    caplog.set_level(logging.INFO)
    r = await _app_line(
        prov, agent="front-desk", out_address=f"127.0.0.1:{tcp}", out_tcp_port=tcp
    )
    await until(
        lambda: (
            r.state.get("livekit_setup", {}).get("done")
            and (r.state.get("trunk") or {}).get("ok")
        )
    )
    assert kinds(sip) == {"inbound": 1, "outbound": 1, "rule": 1}
    out = next(iter(sip.objs["outbound"].values()))
    # LiveKit dials the app with the trunk's login: the call goes through
    lk = await FakeLiveKit(out["auth_username"], out["auth_password"]).start(
        ("127.0.0.1", tcp), tcp=True
    )
    lk.invite()
    assert (await asyncio.wait_for(lk.final, 3)).status == 200
    pub = lines._public(r.state)
    assert pub["outgoing"] == "on" and pub["livekit_setup_problems"] == []
    assert out["auth_password"] not in caplog.text and out[
        "auth_password"
    ] not in json.dumps(r.state, default=str)
    lk.close()
    await r.stop()
    prov.close()


async def test_missing_keys_incoming_still_works_and_says_why(monkeypatch, caplog):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    prov = await FakeProvider(users={"1001": "pw"}, route="source").start()
    caplog.set_level(logging.WARNING)
    r = await _app_line(prov, agent="front-desk")
    await until(lambda: r.state["state"] == "registered")
    assert r.setup is None and r.outbound is None
    assert "LIVEKIT_API_SECRET" in lines._public(r.state)["outgoing"]
    assert "outgoing calls are off" in caplog.text
    await r.stop()
    prov.close()


async def test_keys_but_no_address(monkeypatch, caplog):
    sip = FakeSip()
    _env(monkeypatch, sip)
    for k in (
        "SIPLINE_OUT_ADDRESS",
        "RAILWAY_TCP_PROXY_DOMAIN",
        "RAILWAY_TCP_PROXY_PORT",
    ):
        monkeypatch.delenv(k, raising=False)
    prov = await FakeProvider(users={"1001": "pw"}, route="source").start()
    r = await _app_line(prov, agent="front-desk")
    await until(lambda: r.state.get("livekit_setup", {}).get("done"))
    assert kinds(sip) == {"inbound": 1, "outbound": 0, "rule": 1}
    assert "SIPLINE_OUT_ADDRESS" in lines._public(r.state)["outgoing"]
    await r.stop()
    prov.close()


async def test_existing_trunk_setting_keeps_working(monkeypatch):
    sip = FakeSip()
    sip.objs["inbound"]["ST_mine_by_hand"] = {
        "id": "ST_mine_by_hand",
        "name": "x",
        "metadata": "",
        "numbers": ["1001"],
        "allowed_addresses": ["192.0.2.1/32"],
        "created": 1,
    }
    _env(monkeypatch, sip)
    prov = await FakeProvider(users={"1001": "pw"}, route="source").start()
    r = await _app_line(prov, agent="front-desk", livekit_trunk="ST_mine_by_hand")
    await until(lambda: (r.state.get("trunk") or {}).get("ok"))
    assert (
        kinds(sip)["inbound"] == 1 and kinds(sip)["rule"] == 0
    )  # nothing new for incoming
    assert "127.0.0.1/32" in sip.objs["inbound"]["ST_mine_by_hand"]["allowed_addresses"]
    await r.stop()
    prov.close()


async def test_crash_leftover_is_removed_but_only_ours():
    sip = FakeSip()
    a = await Provisioner(sip, want()).ensure("203.0.113.9")
    # a copy crashed after creating a second outbound trunk, ten minutes ago
    left = await sip.create(
        "outbound", {**sip.objs["outbound"][a["outbound_trunk_id"]], "id": None}
    )
    sip.objs["outbound"][left["id"]]["created"] = time.time() - 600
    sip.objs["outbound"][a["outbound_trunk_id"]]["created"] = time.time() - 900
    # and someone's own trunk, unmarked, equally old
    sip.objs["outbound"]["ST_theirs"] = {
        "id": "ST_theirs",
        "name": "sipline 1001@fake.test",
        "metadata": "",
        "created": 1,
    }
    # a duplicate of another line's
    other = await Provisioner(
        sip, want(line_key="1002@fake.test", user="1002", agent="")
    ).ensure("1.2.3.4")
    sip.objs["outbound"][other["outbound_trunk_id"]]["created"] = 1
    b = await Provisioner(sip, want()).ensure("203.0.113.9")
    assert left["id"] not in sip.objs["outbound"]
    assert f"deleted leftover outbound {left['id']}" in b["actions"]
    assert {"ST_theirs", a["outbound_trunk_id"], other["outbound_trunk_id"]} <= set(
        sip.objs["outbound"]
    )


async def test_a_fresh_duplicate_is_not_treated_as_a_leftover():
    sip = FakeSip()
    a = await Provisioner(sip, want()).ensure("203.0.113.9")
    fresh = await sip.create(
        "outbound", {**sip.objs["outbound"][a["outbound_trunk_id"]], "id": None}
    )
    sip.objs["outbound"][a["outbound_trunk_id"]]["created"] = time.time() - 900
    await Provisioner(sip, want()).ensure("203.0.113.9")
    assert (
        fresh["id"] in sip.objs["outbound"]
    )  # another copy may still be deciding about it

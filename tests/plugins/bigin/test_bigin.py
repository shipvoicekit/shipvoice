"""Bigin for ShipVoice: what a client who connects it relies on.

Ported from ShipVoice Pro's test_crms.py and test_bigin_hooks.py (phase 136):
the same behaviour, now through the integration contract. Only Bigin's API
is faked; the plugin and the SDK's fake host are real.
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from shipvoice.plugins.bigin import alerts, crm
from shipvoice.sdk.plugins import (
    NEW_DEAL,
    CallLog,
    CrmRefused,
    HookRequest,
    NewDeal,
    RouteRequest,
    Session,
)
from shipvoice.sdk.plugins.testing import context, load_integration

# Bigin's API, as far as the integration uses it: httpx's MockTransport
# answering as Zoho and Bigin do. The vendor is the only thing faked.
CALLER = "+14165550142"
GOOD = {
    "data_center": "ca",
    "client_id": "id",
    "client_secret": "s",
    "refresh_token": "1000.good",
}


# Team pipelines as Bigin's layouts API describes them: the first with two
# sub-pipelines, the second limited to two of the three stages.
LAYOUTS = [
    {
        "id": "pl1",
        "display_label": "Sales Pipeline Standard",
        "sections": [
            {
                "fields": [
                    {
                        "api_name": "Stage",
                        "pick_list_values": [
                            {"display_value": "Qualification"},
                            {"display_value": "Proposal"},
                            {"display_value": "Closed Won"},
                        ],
                    },
                    {
                        "api_name": "Sub_Pipeline",
                        "pick_list_values": [
                            {"display_value": "New business"},
                            {
                                "display_value": "Renewals",
                                "maps": [
                                    {
                                        "api_name": "Stage",
                                        "pick_list_values": [
                                            {"display_value": "Proposal"},
                                            {"display_value": "Closed Won"},
                                        ],
                                    }
                                ],
                            },
                        ],
                    },
                ],
            }
        ],
    },
    # A second team pipeline, with no sub-pipelines.
    {"id": "pl2", "display_label": "Client Intake", "sections": []},
]
# One deal in each team pipeline.
DEALS = [
    {
        "id": "d1",
        "Deal_Name": "Acme",
        "Stage": "Proposal",
        "Sub_Pipeline": "Renewals",
        "Layout": {"id": "pl1"},
    },
    {"id": "d2", "Deal_Name": "Shah", "Stage": "Intake", "Layout": {"id": "pl2"}},
]


class Bigin:
    def __init__(self, known: bool = True) -> None:
        self.known = known
        self.asked: list[httpx.Request] = []
        self.tokens = 0
        self.codes_used: list[str] = []
        self.created: list[Any] = []
        self.logged: list[Any] = []
        self.noted: list[tuple[str, Any]] = []
        self.channels: dict[str, dict[str, Any]] = {}
        self.refuse_watch = False
        self.refuse_call = False
        self.contacts: dict[str, dict[str, Any]] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        host, path = request.url.host, request.url.path
        body = json.loads(request.content) if request.content else None
        if host == "accounts.zohocloud.ca":
            params = request.url.params
            if params.get("grant_type") == "authorization_code":
                code = params.get("code", "")
                if not code.startswith("1000.code") or code in self.codes_used:
                    return httpx.Response(200, json={"error": "invalid_code"})
                self.codes_used.append(code)
                return httpx.Response(
                    200,
                    json={
                        "access_token": "1000.tok",
                        "refresh_token": "1000.good-from-code",
                    },
                )
            self.tokens += 1
            if not params.get("refresh_token", "").startswith("1000.good"):
                return httpx.Response(200, json={"error": "invalid_code"})
            return httpx.Response(
                200,
                json={
                    "access_token": "1000.tok",
                    "api_domain": "https://www.zohoapis.ca",
                    "expires_in": 3600,
                },
            )
        if host != "www.zohoapis.ca" or not path.startswith("/bigin/v2/"):
            return httpx.Response(404)
        if request.headers.get("authorization") != "Zoho-oauthtoken 1000.tok":
            return httpx.Response(401, json={"code": "INVALID_TOKEN"})
        if path == "/bigin/v2/Contacts/search":
            if not self.known or request.url.params.get("phone") not in (None, CALLER):
                return httpx.Response(204)
            found = {"id": "b1", "First_Name": "John", "Last_Name": "Doe"}
            return httpx.Response(200, json={"data": [found]})
        if path == "/bigin/v2/Contacts" and request.method == "POST":
            self.created.append(body)
            return httpx.Response(201, json={"data": [{"details": {"id": "b2"}}]})
        if path == "/bigin/v2/Calls":
            if self.refuse_call:
                # Bigin turns down one record with a 202 and the reason inside.
                return httpx.Response(
                    202,
                    json={
                        "data": [
                            {
                                "code": "INVALID_DATA",
                                "status": "error",
                                "details": {"api_name": "Call_Duration"},
                                "message": "Please provide a valid call start time and duration",
                            }
                        ]
                    },
                )
            self.logged.append(body)
            return httpx.Response(201, json={"data": [{"details": {"id": "bc1"}}]})
        if path.endswith("/Notes"):
            self.noted.append((path, body))
            return httpx.Response(201, json={"data": [{"details": {"id": "bn1"}}]})
        if path == "/bigin/v2/actions/watch":
            return self._watch(request, body)
        if path == "/bigin/v2/settings/layouts":
            return httpx.Response(200, json={"layouts": LAYOUTS})
        if path == "/bigin/v2/Pipelines" and request.method == "GET":
            return httpx.Response(200, json={"data": DEALS, "info": {}})
        if path.startswith("/bigin/v2/Contacts/") and request.method == "GET":
            found = self.contacts.get(path.rsplit("/", 1)[1])
            return (
                httpx.Response(200, json={"data": [found]})
                if found
                else httpx.Response(204)
            )
        return httpx.Response(404)

    def _watch(self, request: httpx.Request, body: Any) -> httpx.Response:
        if request.method == "DELETE":
            self.channels.pop(request.url.params.get("channel_ids", ""), None)
            return httpx.Response(200, json={"watch": [{"status": "success"}]})
        if self.refuse_watch:
            return httpx.Response(
                200, json={"watch": [{"status": "error", "message": "No permission"}]}
            )
        (item,) = body["watch"]
        if request.method == "PATCH" and item["channel_id"] not in self.channels:
            return httpx.Response(
                200, json={"watch": [{"status": "error", "code": "NOT_FOUND"}]}
            )
        self.channels[item["channel_id"]] = item
        return httpx.Response(200, json={"watch": [{"status": "success"}]})


def client(bigin: Bigin) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(bigin))


LOG = CallLog(
    at=datetime(2026, 11, 27, 9, 30, tzinfo=UTC),
    title="Call with ShipVoice",
    body="Booked a cleaning on Tuesday.",
    duration_ms=125_000,
    from_number=CALLER,
    to_number="+14165550100",
    inbound=True,
)
PUBLIC = "https://sv.example.test"
CAMPAIGN = "New leads"


@pytest.fixture(autouse=True)
def _fresh_tokens():
    crm._zoho_tokens.clear()
    yield
    crm._zoho_tokens.clear()


def _run(go):
    return asyncio.run(go())


def _connected(bigin: Bigin, *, campaign: str | None = CAMPAIGN, public: str = PUBLIC):
    values = dict(GOOD, lead_campaign=campaign or "")
    fake = context(values=values, http=client(bigin), public_url=public)
    if campaign:
        fake.host.campaigns.add(campaign)
    return fake


def _alert(hook_id: str, token: str, **body) -> HookRequest:
    payload = {"token": token, **body}
    return HookRequest(
        path=hook_id, headers={}, query={}, body=json.dumps(payload).encode()
    )


def test_bigin_loads_as_shipvoice_loads_it():
    plugin = load_integration("bigin")
    assert plugin.category == "CRM"
    assert plugin.crm.name == "Bigin"
    assert [f.name for f in plugin.fields if f.secret] == [
        "client_secret",
        "code",
        "refresh_token",
    ]


def test_the_test_signs_in_and_reads_once():
    plugin = load_integration("bigin")
    passed = _run(lambda: plugin.test(client(Bigin()), GOOD))
    assert passed.ok, passed.message
    refused = _run(
        lambda: plugin.test(client(Bigin()), {**GOOD, "refresh_token": "1000.bad"})
    )
    assert not refused.ok
    assert "refused the refresh token" in refused.message


def test_a_known_caller_gets_the_call_on_their_contact_and_a_note():
    bigin = Bigin(known=True)
    c = crm.BiginCrm()

    async def go():
        http = client(bigin)
        s = await c.open(http, GOOD)
        contact = await c.find_or_create(http, s, CALLER)
        await c.log_call(http, s, contact, LOG)
        return contact

    assert _run(go) == "b1"
    assert bigin.created == []
    (call,) = bigin.logged
    assert call["data"][0]["Contact_Name"] == {"id": "b1"}
    assert call["data"][0]["Call_Duration"] == "02:05"
    ((path, note),) = bigin.noted
    assert path == "/bigin/v2/Contacts/b1/Notes"
    assert note["data"][0]["Note_Content"] == LOG.body


def test_a_call_bigin_turns_down_says_why_and_adds_no_note():
    bigin = Bigin(known=True)
    bigin.refuse_call = True
    c = crm.BiginCrm()

    async def go():
        http = client(bigin)
        s = await c.open(http, GOOD)
        await c.log_call(http, s, "b1", LOG)

    with pytest.raises(CrmRefused, match="valid call start time and duration"):
        _run(go)
    assert bigin.noted == []


def test_a_new_caller_is_made_a_contact_first():
    bigin = Bigin(known=False)
    c = crm.BiginCrm()

    async def go():
        http = client(bigin)
        return await c.find_or_create(http, await c.open(http, GOOD), CALLER)

    assert _run(go) == "b2"
    (made,) = bigin.created
    assert CALLER in json.dumps(made)


def test_the_agent_is_told_who_is_calling_before_the_greeting():
    c = crm.BiginCrm()

    async def go():
        http = client(Bigin())
        return await c.caller(http, await c.open(http, GOOD), CALLER, 2.0)

    found = _run(go)
    assert found is not None
    assert "John" in " ".join(found.values())


def test_a_canadian_account_signs_in_at_zohocloud_ca_and_one_token_serves_many_reads():
    bigin = Bigin()
    c = crm.BiginCrm()

    async def go():
        http = client(bigin)
        for _ in range(3):
            await c.caller(http, await c.open(http, GOOD), CALLER, 2.0)

    _run(go)
    assert bigin.asked[0].url.host == "accounts.zohocloud.ca"
    assert bigin.tokens == 1


def test_connect_swaps_the_code_once_and_keeps_only_the_refresh_token():
    plugin = load_integration("bigin")
    bigin = Bigin()
    values = {k: v for k, v in GOOD.items() if k != "refresh_token"}
    swapped = _run(
        lambda: plugin.prepare(client(bigin), {**values, "code": "1000.code-a"})
    )
    assert isinstance(swapped, dict)
    assert swapped["refresh_token"] == "1000.good-from-code"
    assert "code" not in swapped
    again = _run(
        lambda: plugin.prepare(client(bigin), {**values, "code": "1000.code-a"})
    )
    assert not isinstance(again, dict)
    assert "works once" in again.message


def test_saving_bigin_with_a_campaign_asks_bigin_for_changes():
    bigin = Bigin()
    fake = _connected(bigin)
    said = _run(lambda: alerts.subscribe(fake.context))
    assert said == f"New Bigin contacts join {CAMPAIGN}."
    (channel,) = bigin.channels.values()
    kept = _run(lambda: fake.state.get(alerts.KEY))
    assert kept is not None and kept.value["state"] == "active"
    assert (
        channel["notify_url"] == f"{PUBLIC}/api/v1/hooks/bigin/{kept.value['hook_id']}"
    )
    assert "Contacts.create" in channel["events"]


def test_a_campaign_that_does_not_exist_is_said_and_nothing_is_asked():
    bigin = Bigin()
    fake = context(
        values=dict(GOOD, lead_campaign="Nope"), http=client(bigin), public_url=PUBLIC
    )
    said = _run(lambda: alerts.subscribe(fake.context))
    assert said == "No campaign is called Nope. Make it, then save Bigin again."
    assert bigin.channels == {}


def test_without_a_public_address_bigin_is_not_asked():
    bigin = Bigin()
    fake = _connected(bigin, public="")
    said = _run(lambda: alerts.subscribe(fake.context))
    assert "no public address" in said
    assert bigin.channels == {}


def test_a_new_contact_with_a_number_joins_the_campaign_once():
    bigin = Bigin()
    bigin.contacts["n1"] = {
        "id": "n1",
        "First_Name": "Ada",
        "Last_Name": "Lee",
        "Mobile": "+15550001111",
    }
    bigin.contacts["n2"] = {"id": "n2", "First_Name": "No", "Last_Name": "Number"}
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    (channel,) = bigin.channels.values()
    hook_id = _run(lambda: fake.state.get(alerts.KEY)).value["hook_id"]
    alert = _alert(
        hook_id,
        channel["token"],
        module="Contacts",
        operation="insert",
        ids=["n1", "n2"],
    )

    async def twice():
        return [await alerts.receive(fake.context, alert) for _ in range(2)]

    answers = _run(twice)
    assert [a.status for a in answers] == [204, 204]
    assert [(c, lead.phone, lead.name) for c, lead in fake.host.leads] == [
        (CAMPAIGN, "+15550001111", "Ada Lee")
    ]
    assert fake.host.leads[0][1].fields == {"bigin_contact": "n1"}
    assert fake.host.changes == 2


def test_an_alert_with_the_wrong_token_or_address_adds_nobody():
    bigin = Bigin()
    bigin.contacts["n1"] = {"id": "n1", "Mobile": "+15550001111"}
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    hook_id = _run(lambda: fake.state.get(alerts.KEY)).value["hook_id"]
    wrong = _alert(
        hook_id, "not-the-token", module="Contacts", operation="insert", ids=["n1"]
    )
    assert _run(lambda: alerts.receive(fake.context, wrong)).status == 404
    assert (
        alerts.placed(HookRequest(path="not_ours", headers={}, query={}, body=b""))
        is None
    )
    assert alerts.placed(HookRequest(path=hook_id, headers={}, query={}, body=b"")) == (
        "hook_id",
        hook_id,
    )
    assert fake.host.leads == []
    assert fake.host.changes == 0


def test_a_channel_near_its_end_is_renewed_with_a_new_token():
    bigin = Bigin()
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    (first,) = bigin.channels.values()
    old_token = first["token"]

    async def near_end():
        kept = await fake.state.get(alerts.KEY)
        soon = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
        await fake.state.put(alerts.KEY, {**kept.value, "expires_at": soon})
        await alerts.renew(fake.context)
        return await fake.state.get(alerts.KEY)

    kept = _run(near_end)
    (renewed,) = bigin.channels.values()
    assert renewed["token"] != old_token
    assert datetime.fromisoformat(kept.value["expires_at"]) > datetime.now(
        UTC
    ) + timedelta(hours=20)
    stale = _alert(
        kept.value["hook_id"], old_token, module="Contacts", operation="edit"
    )
    assert _run(lambda: alerts.receive(fake.context, stale)).status == 404


def test_a_channel_with_time_left_is_not_renewed():
    bigin = Bigin()
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    asked = len(bigin.asked)
    _run(lambda: alerts.renew(fake.context))
    assert len(bigin.asked) == asked


def test_disconnecting_bigin_stops_the_alerts():
    bigin = Bigin()
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    assert bigin.channels
    _run(lambda: alerts.unsubscribe(fake.context))
    assert bigin.channels == {}
    assert _run(lambda: fake.state.get(alerts.KEY)) is None


def _settings(fake, change: dict[str, Any] | None = None) -> dict[str, Any]:
    plugin = load_integration("bigin")
    method = "GET" if change is None else "POST"
    (route,) = [
        r for r in plugin.routes if r.path == "/settings" and r.method == method
    ]
    request = RouteRequest(query={}, body=change)
    return _run(lambda: route.handle(fake.context, request))


def _overview(fake, **query: str) -> dict[str, Any]:
    plugin = load_integration("bigin")
    (route,) = [r for r in plugin.routes if r.path == "/overview"]
    return _run(
        lambda: route.handle(fake.context, RouteRequest(query=query, body=None))
    )


def test_the_page_shows_the_four_settings_and_every_pipeline_live():
    fake = _connected(Bigin())
    fake.host.campaigns.add("Reactivation")
    every = ["Qualification", "Proposal", "Closed Won"]
    subs = [
        {"name": "New business", "stages": every},
        {"name": "Renewals", "stages": every[1:]},
    ]
    assert _settings(fake) == {
        "campaign": CAMPAIGN,
        "campaigns": [CAMPAIGN, "Reactivation"],
        "pipeline": None,
        "pipelines": [
            {"id": "pl1", "name": "Sales Pipeline Standard", "subs": subs},
            {"id": "pl2", "name": "Client Intake", "subs": []},
        ],
        "deal": None,
        "call_notes": True,
        "refused": None,
    }


def test_a_refused_alert_channel_is_the_pages_one_line():
    bigin = Bigin()
    bigin.refuse_watch = True
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    assert _overview(fake)["problem"] == {
        "title": "New Bigin leads are not being called",
        "detail": "Bigin refused to send new-contact alerts: No permission.",
    }


def test_a_code_made_without_the_alerts_scope_says_how_to_fix_it():
    mismatch = {"code": "OAUTH_SCOPE_MISMATCH", "message": "invalid oauth scope"}
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(401, json=mismatch))
    )
    opened = Session(token="t", base="https://bigin.example", extra={"dc": "com"})

    async def ask() -> None:
        await crm.BiginCrm().watch(
            client,
            opened,
            channel_id="1",
            notify_url="https://us.example/hook",
            token="t",
            until=datetime.now(UTC),
        )

    with pytest.raises(CrmRefused, match=r"ZohoBigin\.notifications\.ALL\. Make a new"):
        _run(ask)


def test_the_page_says_why_when_bigin_cannot_be_read():
    revoked = dict(GOOD, client_id="other", refresh_token="1000.revoked")
    fake = context(values=revoked, http=client(Bigin()), public_url=PUBLIC)
    assert _settings(fake)["pipelines"] == []
    assert _overview(fake)["problem"]["title"] == "Bigin could not be read"


def test_turning_new_leads_off_saves_it_and_stops_bigins_alerts():
    bigin = Bigin()
    fake = _connected(bigin)
    _run(lambda: alerts.subscribe(fake.context))
    assert len(bigin.channels) == 1
    shown = _settings(fake, {"campaign": None})
    assert fake.host.saved == [{"lead_campaign": ""}]
    assert shown["campaign"] is None
    assert bigin.channels == {}


def test_picking_a_campaign_starts_bigins_alerts_for_it():
    bigin = Bigin()
    fake = _connected(bigin, campaign=None)
    fake.host.campaigns.add("Reactivation")
    shown = _settings(fake, {"campaign": "Reactivation"})
    assert shown["campaign"] == "Reactivation"
    assert len(bigin.channels) == 1


def test_a_campaign_that_does_not_exist_is_refused_and_nothing_is_saved():
    fake = _connected(Bigin())
    shown = _settings(fake, {"campaign": "Nope"})
    assert shown["refused"] == "No campaign is called Nope."
    assert fake.host.saved == []


def test_picking_a_pipeline_keeps_only_its_deals_in_step():
    bigin = Bigin()
    fake = _connected(bigin)
    shown = _settings(fake, {"pipeline": "pl2"})
    assert fake.host.saved == [{"pipeline": "pl2"}]
    assert fake.host.changes == 1
    assert shown["pipeline"] == "pl2"
    big = crm.BiginCrm()

    async def read():
        opened = await big.open(fake.context.http, fake.context.values)
        return await big.pipelines(fake.context.http, opened), await big.deals(
            fake.context.http, opened, None
        )

    pipelines, deals = _run(read)
    assert [p.external_id for p in pipelines] == ["pl2"]
    assert [d.external_id for d in deals] == ["d2"]


def test_a_new_contacts_deal_starts_at_the_stage_picked_from_now_on():
    fake = _connected(Bigin())
    picked = {"pipeline": "pl1", "sub": "Renewals", "stage": "Proposal"}
    shown = _settings(fake, {"deal": picked})
    assert shown["refused"] is None and shown["deal"] == picked
    first = NewDeal.read(fake.context.values)
    assert first is not None
    assert datetime.now(UTC) - datetime.fromisoformat(first.since) < timedelta(
        minutes=1
    )

    # Another stage keeps who counts as new; off and on again starts over.
    _settings(fake, {"deal": {**picked, "stage": "Closed Won"}})
    moved = NewDeal.read(fake.context.values)
    assert moved == replace(first, stage="Closed Won")
    assert _settings(fake, {"deal": None})["deal"] is None
    assert NewDeal.read(fake.context.values) is None


def test_a_stage_bigin_does_not_have_there_is_refused():
    fake = _connected(Bigin())
    wrong = {"pipeline": "pl1", "sub": "Renewals", "stage": "Nope"}
    shown = _settings(fake, {"deal": wrong})
    assert (shown["refused"], shown["deal"]) == ("Bigin has no such stage.", None)


def test_keeping_another_pipeline_in_step_stops_new_deals_in_this_one():
    fake = _connected(Bigin())
    picked = {"pipeline": "pl1", "sub": "Renewals", "stage": "Proposal"}
    _settings(fake, {"deal": picked})
    assert _settings(fake, {"pipeline": "pl2"})["deal"] is None


def test_a_stage_gone_from_bigin_is_said_on_the_page():
    fake = _connected(Bigin())
    gone = NewDeal("pl1", "Renewals", "Old stage", "2026-12-24T00:00:00+00:00")
    fake.context.values[NEW_DEAL] = gone.kept()
    assert _overview(fake)["problem"] == {
        "title": "New contacts start no deal",
        "detail": "Bigin no longer has the stage Old stage. Pick another.",
    }


def _made(id: str, created: datetime, **more: Any) -> dict[str, Any]:
    at = created.isoformat()
    return {"id": id, "Stage": "Any", "Created_Time": at, "Modified_Time": at, **more}


def test_overview_counts_new_deals_a_day_and_in_each_pipeline(monkeypatch):
    now = datetime.now(UTC)
    sales = {"Layout": {"id": "pl1"}, "Sub_Pipeline": "Renewals"}
    deals = [
        _made("d1", now, **sales),
        _made("d2", now, Layout={"id": "pl2"}),
        # Older, and changed in the week: updated, not new.
        _made("d3", now - timedelta(days=90), **sales),
    ]
    monkeypatch.setattr(sys.modules[__name__], "DEALS", deals)
    bigin = Bigin()
    fake = _connected(bigin)
    shown = _overview(fake, days="14", zone="UTC")
    assert shown["new"] == 2
    assert len(shown["days"]) == 14
    assert shown["days"][-1] == {"day": now.date().isoformat(), "deals": 2}
    rows = {(r["name"], r["sub"]): (r["new"], r["updated"]) for r in shown["pipelines"]}
    assert rows == {
        ("Sales Pipeline Standard", "New business"): (0, 0),
        ("Sales Pipeline Standard", "Renewals"): (1, 1),
        ("Client Intake", None): (1, 0),
    }
    last = {r["sub"]: r["changed_at"] for r in shown["pipelines"]}
    assert last == {"New business": None, "Renewals": now.isoformat(), None: last[None]}
    assert shown["read_at"] >= now.isoformat()
    # Bigin is asked only for what changed in that time.
    (read,) = [r for r in bigin.asked if r.url.path.endswith("/Pipelines")]
    since = datetime.fromisoformat(read.headers["If-Modified-Since"])
    assert since.date() == now.date() - timedelta(days=13)

    _settings(fake, {"pipeline": "pl2"})
    assert [r["name"] for r in _overview(fake)["pipelines"]] == ["Client Intake"]


def test_a_pipeline_bigin_does_not_have_is_refused():
    fake = _connected(Bigin())
    assert _settings(fake, {"pipeline": "gone"})["refused"] == (
        "Bigin has no such pipeline."
    )
    assert fake.host.saved == []


def test_turning_call_notes_off_saves_off():
    fake = _connected(Bigin())
    shown = _settings(fake, {"call_notes": False})
    assert fake.host.saved == [{"call_notes": "off"}]
    assert shown["call_notes"] is False


def test_a_bigin_contact_reads_and_writes_as_a_person():
    c = crm.BiginCrm()
    seen = c.person(
        {
            "First_Name": "Ada",
            "Last_Name": "Lovelace",
            "Email": " Ada@Example.com ",
            "Phone": "+15555550123",
            "Tag": [{"name": "vip"}, {"name": "lead"}],
            "Modified_Time": "2026-12-20T10:00:00+00:00",
        }
    )
    assert (seen.name, seen.email, seen.phone) == (
        "Ada Lovelace",
        "ada@example.com",
        "+15555550123",
    )
    assert seen.tags == ("lead", "vip")
    assert seen.at is not None
    # Bigin needs a last name: one word is the last name.
    assert c.person_fields({"name": "Ada"}) == {"First_Name": "", "Last_Name": "Ada"}
    assert c.person_fields({"email": "a@b.co", "phone": "+1"}) == {
        "Email": "a@b.co",
        "Mobile": "+1",
    }


def _deal_bigin(answer: httpx.Response, sent: list[Any]) -> httpx.AsyncClient:
    def bigin(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return answer

    return httpx.AsyncClient(transport=httpx.MockTransport(bigin))


def test_a_new_deal_names_its_pipeline_as_bigin_documents_it():
    sent: list[Any] = []
    made = httpx.Response(201, json={"data": [{"details": {"id": "d9"}}]})
    s = crm.Session(token="t", base="https://www.zohoapis.ca", extra={})

    async def go() -> str:
        async with _deal_bigin(made, sent) as http:
            return await crm.BiginCrm().create_deal(
                http,
                s,
                name="Ada Lovelace",
                contact="c1",
                pipeline="pl1",
                sub_pipeline="Sales",
                stage="Intake",
            )

    assert _run(go) == "d9"
    (row,) = sent[0]["data"]
    assert row["Pipeline"] == {"id": "pl1"}
    assert "Layout" not in row


def test_a_new_deal_carries_the_closing_date_a_default_pipeline_requires():
    # Bigin's default pipeline makes Closing_Date mandatory: without it every
    # new deal comes back 400 MANDATORY_NOT_FOUND.
    sent: list[Any] = []
    made = httpx.Response(201, json={"data": [{"details": {"id": "d9"}}]})
    s = crm.Session(token="t", base="https://www.zohoapis.ca", extra={})

    async def go() -> str:
        async with _deal_bigin(made, sent) as http:
            return await crm.BiginCrm().create_deal(
                http,
                s,
                name="Ada Lovelace",
                contact="c1",
                pipeline="pl1",
                sub_pipeline="Sales",
                stage="Intake",
            )

    _run(go)
    (row,) = sent[0]["data"]
    due = datetime.strptime(row["Closing_Date"], "%Y-%m-%d").date()
    today = datetime.now(UTC).date()
    assert due == today + timedelta(days=crm.CLOSING_DAYS)


def test_a_refused_deal_says_bigin_own_words_and_the_field():
    # Zoho puts the reason inside the record, not at the top.
    refused = httpx.Response(
        400,
        json={
            "data": [
                {
                    "code": "MANDATORY_NOT_FOUND",
                    "status": "error",
                    "message": "required field not found",
                    "details": {"api_name": "Closing_Date"},
                }
            ]
        },
    )
    s = crm.Session(token="t", base="https://www.zohoapis.ca", extra={})

    async def go() -> str:
        async with _deal_bigin(refused, []) as http:
            return await crm.BiginCrm().create_deal(
                http,
                s,
                name="Ada",
                contact="c1",
                pipeline="pl1",
                sub_pipeline="Sales",
                stage="Intake",
            )

    with pytest.raises(CrmRefused) as said:
        _run(go)
    assert "required field not found" in str(said.value)
    assert "Closing_Date" in str(said.value)

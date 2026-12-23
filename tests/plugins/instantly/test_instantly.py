"""Instantly through ShipVoice's Outreach capability, against Instantly's API
v2 stood in for at the network with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest

from shipvoice.plugins.instantly import OUTREACH, plugin
from shipvoice.plugins.instantly import test as check_key
from shipvoice.plugins.instantly.outreach import (
    campaign_of,
    mailbox_of,
    sequence_of,
    steps_of,
)
from shipvoice.sdk.plugins import (
    EmailLead,
    NewCampaign,
    Outreach,
    OutreachRefused,
    OutreachUnreachable,
    RouteRefused,
    Step,
    Variant,
    Window,
)
from shipvoice.sdk.plugins.contract import RouteRequest
from shipvoice.sdk.plugins.testing import context, load_integration

KEY = {"api_key": "inst-" + "k" * 30}


class FakeInstantly:
    def __init__(self) -> None:
        self.accounts: list[dict[str, Any]] = [
            {
                "email": "Ana@Send.io",
                "status": 1,
                "warmup_status": 1,
                "stat_warmup_score": 95,
                "daily_limit": 30,
            },
            {
                "email": "bo@send.io",
                "status": 1,
                "warmup_status": 1,
                "stat_warmup_score": 40,
            },
            {
                "email": "cy@send.io",
                "status": -1,
                "status_message": {"e_message": "Bad password"},
            },
        ]
        self.campaigns: dict[str, dict[str, Any]] = {}
        self.leads: dict[str, list[dict[str, Any]]] = {}
        self.adds: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.refuse: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v2")
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.method, path))
        if self.refuse:
            return httpx.Response(self.refuse, json={"message": "Invalid API key"})
        if path == "/accounts":
            return httpx.Response(200, json={"items": self.accounts})
        if path == "/accounts/analytics/daily":
            today = "2026-12-20"
            return httpx.Response(
                200,
                json=[
                    {
                        "email_account": "ana@send.io",
                        "date": today,
                        "sent": 12,
                        "unique_replies": 3,
                        "unique_replies_automatic": 1,
                    }
                ],
            )
        if path == "/campaigns" and request.method == "GET":
            return httpx.Response(200, json={"items": list(self.campaigns.values())})
        if path == "/campaigns" and request.method == "POST":
            cid = f"c{len(self.campaigns) + 1}"
            self.campaigns[cid] = {**body, "id": cid, "status": 0}
            return httpx.Response(200, json=self.campaigns[cid])
        if path == "/campaigns/analytics":
            return httpx.Response(
                200,
                json=[
                    {
                        "campaign_id": c,
                        "leads_count": len(self.leads.get(c, [])),
                        "emails_sent_count": 7,
                        "reply_count_unique": 2,
                    }
                    for c in self.campaigns
                ],
            )
        if path.endswith("/activate"):
            self.campaigns[path.split("/")[2]]["status"] = 1
            return httpx.Response(200, json={})
        if path.endswith("/pause"):
            self.campaigns[path.split("/")[2]]["status"] = 2
            return httpx.Response(200, json={})
        if path.startswith("/campaigns/"):
            cid = path.split("/")[2]
            if request.method == "PATCH":
                self.campaigns[cid].update(body)
            return httpx.Response(200, json=self.campaigns[cid])
        if path == "/leads/add":
            self.adds.append(body)
            have = self.leads.setdefault(body["campaign_id"], [])
            taken = [lead for lead in body["leads"] if "blocked" not in lead["email"]]
            have.extend(taken)
            return httpx.Response(
                200,
                json={"created_leads": [{"email": lead["email"]} for lead in taken]},
            )
        if path == "/leads/list":
            rows = [
                {
                    **lead,
                    "email_click_count": 2,
                    "timestamp_last_click": "2026-12-19T10:00:00Z",
                }
                if i == 0
                else lead
                for i, lead in enumerate(self.leads.get(body["campaign"], []))
            ]
            return httpx.Response(200, json={"items": rows})
        if path.startswith("/leads/") and request.method == "DELETE":
            gone = path.split("/")[2]
            for cid, have in self.leads.items():
                self.leads[cid] = [r for r in have if r.get("id") != gone]
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"message": "Not found"})


def _run(fake: Any, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            s = await OUTREACH.open(client, KEY)
            return await body(client, s)

    return asyncio.run(go())


NEW = NewCampaign(
    name="December",
    mailboxes=("ana@send.io",),
    window=Window(
        days=(0, 1, 2, 3, 4), start="08:00", end="16:00", time_zone="America/Toronto"
    ),
    steps=(
        Step(0, (Variant("Hi {{firstName}}", "Here is {{report_link}}"),)),
        Step(3, (Variant("Again", "Following up"),)),
    ),
)


def test_the_plugin_offers_outreach_and_is_found_by_its_entry_point():
    assert isinstance(OUTREACH, Outreach)
    assert load_integration("instantly").outreach is OUTREACH
    assert plugin.fields[0].secret


def test_a_key_instantly_takes_counts_its_mailboxes_and_a_refused_one_says_where_to_make_one():
    fake = FakeInstantly()

    async def check(values: dict[str, str]) -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            return await check_key(client, values)

    ok = asyncio.run(check(KEY))
    fake.refuse = 401
    no = asyncio.run(check(KEY))
    assert ok.ok and ok.detail == "3 mailboxes"
    assert not no.ok and "Settings, Integrations, API keys" in no.message


def test_mailboxes_read_as_healthy_warming_or_a_problem_with_instantlys_words():
    boxes = _run(FakeInstantly(), lambda c, s: OUTREACH.mailboxes(c, s))
    assert [(b.address, b.state) for b in boxes] == [
        ("ana@send.io", "healthy"),
        ("bo@send.io", "warming"),
        ("cy@send.io", "problem"),
    ]
    assert boxes[0].daily_limit == 30 and boxes[2].problem == "Bad password"


def test_a_day_counts_only_replies_a_person_wrote():
    (day,) = _run(
        FakeInstantly(),
        lambda c, s: OUTREACH.days(
            c, s, date(2026, 12, 14), date(2026, 12, 20), ["ana@send.io"]
        ),
    )
    assert (day.address, day.day, day.sent, day.replies) == (
        "ana@send.io",
        date(2026, 12, 20),
        12,
        2,
    )


def test_a_new_campaign_keeps_its_steps_waits_days_and_a_zone_instantly_takes():
    # Instantly takes no 'America/Toronto': the zone with the same hours all
    # year goes instead.
    fake = FakeInstantly()

    async def body(c: Any, s: Any) -> Any:
        made = await OUTREACH.create_campaign(c, s, NEW)
        return await OUTREACH.campaign(c, s, made.id)

    read = _run(fake, body)
    sent = fake.campaigns["c1"]
    assert sent["stop_on_reply"] is True and sent["stop_on_auto_reply"] is False
    # Monday to Friday is Instantly's 1 to 5.
    assert sent["campaign_schedule"]["schedules"][0]["days"] == {
        "0": False,
        "1": True,
        "2": True,
        "3": True,
        "4": True,
        "5": True,
        "6": False,
    }
    assert read.steps == NEW.steps
    assert read.window == Window((0, 1, 2, 3, 4), "08:00", "16:00", "America/Detroit")
    assert read.status == "draft" and read.mailboxes == ("ana@send.io",)


def test_starting_a_campaign_ends_a_sequence_on_a_reply_not_an_auto_reply():
    fake = FakeInstantly()

    async def body(c: Any, s: Any) -> Any:
        made = await OUTREACH.create_campaign(c, s, NEW)
        fake.campaigns[made.id]["stop_on_reply"] = False
        await OUTREACH.start(c, s, made.id)
        started = await OUTREACH.campaign(c, s, made.id)
        await OUTREACH.pause(c, s, made.id)
        return started, await OUTREACH.campaign(c, s, made.id)

    started, paused = _run(fake, body)
    assert started.status == "active" and fake.campaigns["c1"]["stop_on_reply"] is True
    assert paused.status == "paused"


def test_leads_go_with_their_values_and_only_those_instantly_took_come_back():
    fake = FakeInstantly()

    async def body(c: Any, s: Any) -> Any:
        made = await OUTREACH.create_campaign(c, s, NEW)
        taken = await OUTREACH.add_leads(
            c,
            s,
            made.id,
            [
                EmailLead(
                    "Ada@x.io",
                    first_name="Ada",
                    company="X",
                    values={"report_link": "https://r/1"},
                ),
                EmailLead("blocked@x.io"),
            ],
            once_ever=True,
        )
        return taken, await OUTREACH.clicks(c, s, made.id)

    taken, clicks = _run(fake, body)
    (sent,) = fake.adds
    assert taken == {"ada@x.io"}
    assert sent["skip_if_in_workspace"] is True
    assert sent["leads"][0] == {
        "email": "Ada@x.io",
        "first_name": "Ada",
        "company_name": "X",
        "custom_variables": {"report_link": "https://r/1"},
    }
    assert [(k.email, k.count) for k in clicks] == [("ada@x.io", 2)]


def test_instantly_fills_its_own_values_and_the_sender_s_but_not_a_lead_value():
    assert OUTREACH.fills("firstName") and OUTREACH.fills("sendingAccountFirstName")
    assert not OUTREACH.fills("report_link")


def test_a_connection_with_no_key_is_refused_before_any_call():
    async def go() -> Any:
        async with httpx.AsyncClient() as client:
            return await OUTREACH.open(client, {})

    with pytest.raises(OutreachRefused):
        asyncio.run(go())


def test_a_paused_warmup_reads_as_paused_and_a_stopped_campaign_as_paused():
    assert (
        mailbox_of({"email": "a@x.io", "status": 1, "warmup_status": 0}).state
        == "paused"
    )
    assert campaign_of({"id": "c", "name": "x", "status": -2}).status == "paused"
    assert campaign_of({"id": "c", "name": "x", "status": 4}).status == "active"


def test_replies_count_unique_people_not_every_reply():
    shown = campaign_of(
        {"id": "c-1", "name": "Clinics", "status": 1},
        {
            "leads_count": 3,
            "emails_sent_count": 9,
            "reply_count": 5,
            "reply_count_unique": 2,
        },
    )
    assert (shown.leads, shown.sent, shown.replies) == (3, 9, 2)


def test_a_step_shows_the_wait_instantly_keeps_on_the_step_before():
    found = {
        "sequences": [
            {
                "steps": [
                    {
                        "delay": 3,
                        "delay_unit": "days",
                        "variants": [
                            {"subject": "A", "body": "a"},
                            {"subject": "Off", "body": "x", "v_disabled": True},
                        ],
                    },
                    {
                        "delay": 1,
                        "delay_unit": "weeks",
                        "variants": [{"subject": "B", "body": "b"}],
                    },
                    {"delay": 0, "variants": [{"subject": "C", "body": "c"}]},
                ]
            }
        ]
    }
    steps = steps_of(found)
    assert [s.wait_days for s in steps] == [0, 3, 7]
    assert [v.subject for v in steps[0].variants] == ["A"]
    (sequence,) = sequence_of(steps)
    assert [step["delay"] for step in sequence["steps"]] == [3, 7, 0]


def test_a_wait_of_minutes_or_hours_is_kept_to_the_minute():
    steps = (
        Step(0, (Variant("A", "a"),)),
        Step(0, (Variant("B", "b"),), wait_minutes=90),
        Step(2, (Variant("C", "c"),), wait_minutes=60),
        Step(3, (Variant("D", "d"),)),
    )
    sequences = sequence_of(steps)
    assert [(s["delay"], s["delay_unit"]) for s in sequences[0]["steps"]] == [
        (90, "minutes"),
        (2940, "minutes"),
        (3, "days"),
        (0, "days"),
    ]
    assert steps_of({"sequences": sequences}) == steps
    made_by_hand = {
        "sequences": [
            {
                "steps": [
                    {"delay": 5, "delay_unit": "hours", "variants": []},
                    {"variants": []},
                ]
            }
        ]
    }
    assert steps_of(made_by_hand)[1].wait_minutes == 300


def test_one_person_is_taken_out_of_a_campaign_and_nobody_else():
    fake = FakeInstantly()
    fake.leads["c1"] = [
        {"id": "l1", "email": "Ana@Lead.test"},
        {"id": "l2", "email": "bo@lead.test"},
    ]
    fake.leads["c2"] = [{"id": "l3", "email": "ana@lead.test"}]

    async def body(c: Any, s: Any) -> None:
        # The stand-in ignores the email filter, as a changed API might.
        await OUTREACH.remove_lead(c, s, "c1", "ana@lead.test")
        await OUTREACH.remove_lead(c, s, "c1", "ana@lead.test")

    _run(fake, body)
    assert [r["id"] for r in fake.leads["c1"]] == ["l2"]
    assert [r["id"] for r in fake.leads["c2"]] == ["l3"]
    assert [p for m, p in fake.calls if m == "DELETE"] == ["/leads/l1"]


def test_a_campaigns_sending_hours_change_and_nothing_else_does():
    fake = FakeInstantly()

    async def body(c: Any, s: Any) -> Any:
        made = await OUTREACH.create_campaign(c, s, NEW)
        hours = Window((5,), "10:00", "12:00", "America/Chicago")
        await OUTREACH.set_window(c, s, made.id, hours)
        return await OUTREACH.campaign(c, s, made.id)

    read = _run(fake, body)
    assert (read.window.days, read.window.start) == ((5,), "10:00")
    assert read.steps == NEW.steps


def test_a_busy_instantly_is_asked_again_after_its_wait():
    calls: list[int] = []

    def busy(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"items": [{"email": "a@x.io"}]})

    boxes = _run(busy, lambda c, s: OUTREACH.mailboxes(c, s))  # type: ignore[arg-type]
    assert [b.address for b in boxes] == ["a@x.io"] and len(calls) == 3


def test_an_instantly_that_does_not_answer_is_named_unreachable():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(OutreachUnreachable):
        _run(down, lambda c, s: OUTREACH.campaigns(c, s))  # type: ignore[arg-type]


def _mail(n: int, **over: Any) -> dict[str, Any]:
    return {
        "id": f"e-{n}",
        "thread_id": f"t-{n}",
        "message_id": f"<m{n}@mail.test>",
        "from_address_email": "alex@getacme.test",
        "to_address_email_list": "Ada <ada@lead.test>;bo@lead.test",
        "subject": "A question",
        "timestamp_created": f"2026-12-1{n}T10:00:00.000Z",
        "timestamp_email": f"2026-12-1{n}T09:59:00.000Z",
        "ue_type": 1,
        "eaccount": "Alex@GetAcme.test",
        "body": {"text": "Hello", "html": "<p>Hello</p>"},
        **over,
    }


def test_the_inbox_reads_in_pages_oldest_first_from_where_it_was_asked():
    pages = {
        None: ([_mail(1), _mail(2)], "e-2"),
        "e-2": ([_mail(3, ue_type=2, is_auto_reply=1)], None),
    }
    asked: list[dict[str, Any]] = []

    def inbox(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        items, more = pages[request.url.params.get("starting_after")]
        return httpx.Response(200, json={"items": items, "next_starting_after": more})

    since = datetime(2026, 12, 1, tzinfo=UTC)
    first = _run(inbox, lambda c, s: OUTREACH.emails(c, s, since, None, 2))  # type: ignore[arg-type]
    second = _run(inbox, lambda c, s: OUTREACH.emails(c, s, since, first.after, 2))  # type: ignore[arg-type]
    assert [e.id for e in first.emails] == ["e-1", "e-2"] and first.after == "e-2"
    assert [e.id for e in second.emails] == ["e-3"] and second.after is None
    assert (
        asked[0]["min_timestamp_created"] == "2026-12-01T00:00:00Z"
        and asked[0]["sort_order"] == "asc"
    )
    one = first.emails[0]
    assert (one.sent, one.mailbox, one.to, one.text) == (
        True,
        "alex@getacme.test",
        "Ada <ada@lead.test>,bo@lead.test",
        "Hello",
    )
    assert one.created_at == datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    reply = second.emails[0]
    assert (reply.sent, reply.automatic) == (False, True)


def test_an_email_instantly_no_longer_has_reads_as_none():
    def gone(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not found"})

    assert _run(gone, lambda c, s: OUTREACH.email(c, s, "e-9")) is None  # type: ignore[arg-type]


def _reply(answer: Any, **over: Any) -> Any:
    asked = {"mailbox": "alex@getacme.test", "subject": "Re: A question", **over}
    asked.setdefault("text", "Hi Ada,\n\nTuesday at 2 < 3 works.")
    return _run(answer, lambda c, s: OUTREACH.reply(c, s, "e-3", **asked))


def test_a_reply_goes_from_the_mailbox_it_reached_and_keeps_its_line_breaks():
    asked: list[Any] = []

    def inbox(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, request.url.path, json.loads(request.content)))
        # Instantly promises neither who sent it nor its type.
        made = _mail(4, thread_id="t-3")
        del made["from_address_email"], made["ue_type"]
        return httpx.Response(200, json=made)

    sent = _reply(inbox, cc=["bo@lead.test", "cy@lead.test"])
    assert asked == [
        (
            "POST",
            "/api/v2/emails/reply",
            {
                "reply_to_uuid": "e-3",
                "eaccount": "alex@getacme.test",
                "subject": "Re: A question",
                "body": {
                    "text": "Hi Ada,\n\nTuesday at 2 < 3 works.",
                    "html": "Hi Ada,<br/><br/>Tuesday at 2 &lt; 3 works.",
                },
                "cc_address_email_list": "bo@lead.test,cy@lead.test",
            },
        )
    ]
    assert (sent.id, sent.thread_id, sent.sent, sent.sender) == (
        "e-4",
        "t-3",
        True,
        "alex@getacme.test",
    )


def test_a_reply_written_in_html_goes_as_it_was_written():
    bodies: list[Any] = []

    def inbox(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content)["body"])
        return httpx.Response(200, json=_mail(4))

    _reply(inbox, text="Hello", html="<p>Hello</p>")
    assert bodies == [{"text": "Hello", "html": "<p>Hello</p>"}]


@pytest.mark.parametrize(
    ("status", "body", "raised"),
    [
        (400, {"message": "Bad mailbox"}, OutreachRefused),
        (400, {"message": "Lost", "send_outcome_unknown": True}, OutreachUnreachable),
        (502, {"message": "Bad gateway"}, OutreachUnreachable),
    ],
)
def test_a_reply_that_may_have_gone_out_is_not_called_refused(
    status: int, body: Any, raised: type[Exception]
):
    asked: list[int] = []

    def fails(request: httpx.Request) -> httpx.Response:
        asked.append(1)
        return httpx.Response(status, json=body)

    with pytest.raises(raised):
        _reply(fails)
    assert len(asked) == 1


# The console page's own routes, run as any host runs them.


def _call(
    fake: FakeInstantly, method: str, path: str, body: Any = None, **query: str
) -> Any:
    route = next(r for r in plugin.routes if r.method == method and r.path == path)

    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
            fake_ctx = context(values=KEY, http=client)
            return await route.handle(
                fake_ctx.context, RouteRequest(query=query, body=body)
            )

    return asyncio.run(go())


NEW_PAGE = {
    "name": "December",
    "mailboxes": ["Ana@Send.io"],
    "days": [0, 1, 2],
    "from": "08:00",
    "to": "16:00",
    "steps": [{"wait_days": 0, "variants": [{"subject": "Hi", "body": "Hello"}]}],
}


def test_every_route_that_changes_instantly_is_a_write():
    assert {(r.method, r.access) for r in plugin.routes} == {
        ("GET", "read"),
        ("POST", "write"),
    }


def test_mailboxes_are_named_by_address_with_their_warmup():
    boxes = _call(FakeInstantly(), "GET", "/mailboxes")
    assert [b["id"] for b in boxes] == ["ana@send.io", "bo@send.io", "cy@send.io"]
    assert boxes[0]["warmup_score"] == 95
    assert boxes[2]["problem"] == "Bad password"


def test_a_new_campaign_is_a_draft_with_its_steps_and_mailboxes():
    fake = FakeInstantly()
    made = _call(fake, "POST", "/campaigns", NEW_PAGE)
    assert made["status"] == "draft"
    whole = _call(fake, "GET", "/campaign", id=made["id"])
    assert whole["mailbox_ids"] == ["ana@send.io"]
    assert whole["steps"][0]["variants"] == [{"subject": "Hi", "body": "Hello"}]
    assert (whole["from"], whole["to"]) == ("08:00", "16:00")


def test_a_campaign_starts_and_pauses_and_says_its_status():
    fake = FakeInstantly()
    made = _call(fake, "POST", "/campaigns", NEW_PAGE)
    assert (
        _call(fake, "POST", "/campaign/start", {"id": made["id"]})["status"] == "active"
    )
    assert (
        _call(fake, "POST", "/campaign/pause", {"id": made["id"]})["status"] == "paused"
    )


def test_people_added_by_email_say_who_was_left_out():
    fake = FakeInstantly()
    made = _call(fake, "POST", "/campaigns", NEW_PAGE)
    added = _call(
        fake,
        "POST",
        "/campaign/leads",
        {"id": made["id"], "leads": [{"email": "a@x.io"}, {"email": "blocked@x.io"}]},
    )
    assert added["added"] == 1
    assert [s["name"] for s in added["skipped"]] == ["blocked@x.io"]


@pytest.mark.parametrize(
    "body",
    [
        None,
        {**NEW_PAGE, "name": ""},
        {**NEW_PAGE, "steps": []},
        {**NEW_PAGE, "mailboxes": "ana@send.io"},
    ],
)
def test_a_campaign_the_page_cannot_make_is_refused_with_the_reason(body: Any):
    with pytest.raises(RouteRefused) as refused:
        _call(FakeInstantly(), "POST", "/campaigns", body)
    assert refused.value.status == 422


def test_a_key_instantly_refuses_reads_as_its_own_words():
    fake = FakeInstantly()
    fake.refuse = 401
    with pytest.raises(RouteRefused) as refused:
        _call(fake, "GET", "/campaigns")
    assert refused.value.status == 401
    assert "Invalid API key" in refused.value.message

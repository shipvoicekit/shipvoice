"""Attio for ShipVoice: what a client who connects it relies on.

Only Attio's API is faked, with httpx's MockTransport answering as Attio
does; the plugin and the SDK's fake host are real.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from shipvoice.plugins.attio import crm
from shipvoice.sdk.plugins import CallLog, CrmRefused, HookRequest, RouteRequest
from shipvoice.sdk.plugins.testing import context, load_integration

TOKEN = {"token": "good"}
LIST = "lst_1"


class FakeAttio:
    """Attio's API as far as the plugin uses it."""

    def __init__(self) -> None:
        self.people: dict[str, dict[str, Any]] = {}
        self.companies: dict[str, str] = {}
        self.entries: dict[str, dict[str, Any]] = {}
        self.notes: list[dict[str, Any]] = []
        self.options: set[str] = set()
        self.webhooks: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []

    def person(self, record: str, **values: Any) -> None:
        row: dict[str, Any] = {}
        if "name" in values:
            row["name"] = [
                {
                    "full_name": values["name"],
                    "active_from": "2026-12-20T10:00:00.123456789Z",
                }
            ]
        if "email" in values:
            row["email_addresses"] = [{"email_address": values["email"]}]
        if "phone" in values:
            row["phone_numbers"] = [{"original_phone_number": values["phone"]}]
        if "tags" in values:
            row["tags"] = [{"option": {"title": t}} for t in values["tags"]]
        self.people[record] = row

    def _row(self, record: str) -> dict[str, Any]:
        return {"id": {"record_id": record}, "values": self.people[record]}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v2")
        method = request.method
        self.calls.append((method, path))
        if request.headers.get("Authorization") != "Bearer good":
            return httpx.Response(401, json={"message": "Invalid access token."})
        body = json.loads(request.content) if request.content else {}
        if (method, path) == ("GET", "/self"):
            return httpx.Response(200, json={"active": True, "workspace_name": "Acme"})
        if (method, path) == ("GET", "/lists"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": {"list_id": LIST},
                            "name": "Sales",
                            "parent_object": ["people"],
                        },
                        {
                            "id": {"list_id": "lst_co"},
                            "name": "Accounts",
                            "parent_object": ["companies"],
                        },
                        {
                            "id": {"list_id": "lst_plain"},
                            "name": "Plain",
                            "parent_object": ["people"],
                        },
                    ]
                },
            )
        if (
            method == "GET"
            and path.endswith("/attributes")
            and path.startswith("/lists/")
        ):
            has = path == f"/lists/{LIST}/attributes"
            data = [{"type": "status", "api_slug": "stage"}] if has else []
            return httpx.Response(200, json={"data": data})
        if path == f"/lists/{LIST}/attributes/stage/statuses":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"title": "Lead"},
                        {"title": "Old", "is_archived": True},
                        {"title": "Won"},
                    ]
                },
            )
        if (method, path) == ("POST", f"/lists/{LIST}/entries/query"):
            rows = [
                {
                    "id": {"entry_id": entry},
                    "parent_record_id": e["person"],
                    "entry_values": {
                        "stage": [
                            {
                                "status": {"title": e["stage"]},
                                "active_from": "2026-12-20T11:00:00Z",
                            }
                        ]
                    },
                }
                for entry, e in self.entries.items()
            ]
            return httpx.Response(200, json={"data": rows})
        if (method, path) == ("PUT", f"/lists/{LIST}/entries"):
            data = body["data"]
            entry = f"ent_{len(self.entries) + 1}"
            self.entries[entry] = {
                "person": data["parent_record_id"],
                "stage": data["entry_values"]["stage"],
            }
            return httpx.Response(200, json={"data": {"id": {"entry_id": entry}}})
        if method == "PATCH" and path.startswith(f"/lists/{LIST}/entries/"):
            entry = path.rsplit("/", 1)[1]
            self.entries[entry]["stage"] = body["data"]["entry_values"]["stage"]
            return httpx.Response(200, json={"data": {}})
        if method == "DELETE" and path.startswith(f"/lists/{LIST}/entries/"):
            if self.entries.pop(path.rsplit("/", 1)[1], None) is None:
                return httpx.Response(404, json={"message": "No such entry."})
            return httpx.Response(204)
        if (method, path) == ("GET", "/objects/people/attributes"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "Tags",
                            "api_slug": "tags",
                            "type": "select",
                            "is_multiselect": True,
                        }
                    ]
                },
            )
        if method == "POST" and path == "/objects/people/attributes/tags/options":
            title = body["data"]["title"]
            if title in self.options:
                return httpx.Response(409, json={"message": "Option exists."})
            self.options.add(title)
            return httpx.Response(200, json={"data": {}})
        if (method, path) == ("PUT", "/objects/companies/records"):
            domain = body["data"]["values"]["domains"][0]["domain"]
            company = self.companies.setdefault(domain, f"co_{len(self.companies) + 1}")
            return httpx.Response(200, json={"data": {"id": {"record_id": company}}})
        if (method, path) in (
            ("PUT", "/objects/people/records"),
            ("POST", "/objects/people/records"),
        ):
            values = dict(body["data"]["values"])
            emails = values.get("email_addresses") or []
            if emails:
                values["email_addresses"] = [{"email_address": e} for e in emails]
            record = next(
                (
                    r
                    for r, v in self.people.items()
                    if emails
                    and (v.get("email_addresses") or [{}])[0].get("email_address")
                    == emails[0]
                ),
                f"per_{len(self.people) + 1}",
            )
            self.people[record] = {**self.people.get(record, {}), **values}
            return httpx.Response(200, json={"data": {"id": {"record_id": record}}})
        if method == "PATCH" and path.startswith("/objects/people/records/"):
            record = path.rsplit("/", 1)[1]
            values = body["data"]["values"]
            if "tags" in values:
                values = {
                    **values,
                    "tags": [{"option": {"title": t}} for t in values["tags"]],
                }
            self.people[record] = {**self.people[record], **values}
            return httpx.Response(200, json={"data": {}})
        if method == "GET" and path.startswith("/objects/people/records/"):
            record = path.rsplit("/", 1)[1]
            if record not in self.people:
                return httpx.Response(404, json={"message": "No such record."})
            return httpx.Response(200, json={"data": self._row(record)})
        if (method, path) == ("POST", "/objects/people/records/query"):
            wanted = body["filter"]
            if "record_id" in wanted:
                ids = wanted["record_id"]["$in"]
                rows = [self._row(r) for r in ids if r in self.people]
            elif "phone_numbers" in wanted:
                phone = wanted["phone_numbers"]["original_phone_number"]
                rows = [
                    self._row(r)
                    for r, v in self.people.items()
                    if (v.get("phone_numbers") or [{}])[0].get("original_phone_number")
                    == phone
                ]
            else:
                email = wanted["email_addresses"]
                rows = [
                    self._row(r)
                    for r, v in self.people.items()
                    if (v.get("email_addresses") or [{}])[0].get("email_address")
                    == email
                ]
            return httpx.Response(200, json={"data": rows})
        if method == "PATCH" and path.startswith("/notes/"):
            at = int(path.rpartition("_")[2]) - 1
            if at >= len(self.notes):
                return httpx.Response(404, json={"message": "Not Found"})
            self.notes[at].update(body["data"])
            return httpx.Response(200, json={"data": {}})
        if (method, path) == ("POST", "/notes"):
            self.notes.append(body["data"])
            return httpx.Response(
                200, json={"data": {"id": {"note_id": f"note_{len(self.notes)}"}}}
            )
        if (method, path) == ("POST", "/webhooks"):
            webhook = f"wh_{len(self.webhooks) + 1}"
            self.webhooks[webhook] = body["data"]["target_url"]
            return httpx.Response(
                200, json={"data": {"id": {"webhook_id": webhook}, "secret": "shh"}}
            )
        if method == "DELETE" and path.startswith("/webhooks/"):
            self.webhooks.pop(path.rsplit("/", 1)[1], None)
            return httpx.Response(204)
        return httpx.Response(404, json={"message": f"No route {method} {path}"})


@pytest.fixture(autouse=True)
def _fresh_caches() -> None:
    crm._tags.clear()
    crm._statuses.clear()


def client(attio: FakeAttio) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(attio.handle))


async def opened(attio: FakeAttio, **extra: str) -> tuple[httpx.AsyncClient, Any]:
    http = client(attio)
    return http, await crm.AttioCrm().open(http, {**TOKEN, **extra})


def test_the_plugin_loads_as_the_host_loads_it():
    plugin = load_integration("attio")
    assert plugin.id == "attio" and plugin.crm is not None
    assert plugin.source and plugin.sign_in


def test_a_good_token_names_its_workspace_and_a_bad_one_says_why():
    plugin = load_integration("attio")
    attio = FakeAttio()
    good = asyncio.run(plugin.test(client(attio), TOKEN))
    assert good.ok and "Acme" in good.message
    bad = asyncio.run(plugin.test(client(attio), {"token": "nope"}))
    assert not bad.ok and "Invalid access token" in bad.message
    empty = asyncio.run(plugin.test(client(attio), {}))
    assert not empty.ok


def test_only_the_picked_list_is_kept_in_step():
    async def go() -> None:
        http, s = await opened(FakeAttio())
        assert await crm.AttioCrm().pipelines(http, s) == []
        http, s = await opened(FakeAttio(), pipeline=LIST)
        assert [p.external_id for p in await crm.AttioCrm().pipelines(http, s)] == [
            LIST
        ]

    asyncio.run(go())


def test_only_lists_on_people_with_stages_are_pipelines():
    async def go() -> None:
        http, s = await opened(FakeAttio())
        found = await crm.AttioCrm().every_pipeline(http, s)
        assert [(p.external_id, p.name) for p in found] == [(LIST, "Sales")]
        # Archived statuses are not stages; the list is its own sub-pipeline.
        assert found[0].subs == ((LIST, ("Lead", "Won")),)

    asyncio.run(go())


def test_the_picked_lists_entries_are_deals_and_move_and_go_both_ways():
    async def go() -> None:
        attio = FakeAttio()
        attio.person("per_a", name="Ada Lovelace", email="ada@acme.io")
        http, s = await opened(attio, pipeline=LIST)
        c = crm.AttioCrm()
        made = await c.create_deal(
            http,
            s,
            name="",
            contact="per_a",
            pipeline=LIST,
            sub_pipeline=LIST,
            stage="Lead",
        )
        deals = await c.deals(http, s, None)
        assert [(d.external_id, d.contact, d.stage) for d in deals] == [
            (made, "per_a", "Lead")
        ]
        await c.move_deal(http, s, made, stage="Won", sub_pipeline=LIST)
        assert (await c.deals(http, s, None))[0].stage == "Won"
        await c.delete_deal(http, s, made)
        # A deal deleted twice is not an error.
        await c.delete_deal(http, s, made)
        assert await c.deals(http, s, None) == []

    asyncio.run(go())


def test_no_picked_list_reads_no_deals():
    async def go() -> None:
        http, s = await opened(FakeAttio())
        assert await crm.AttioCrm().deals(http, s, None) == []

    asyncio.run(go())


def test_a_new_person_gets_their_company_by_domain_but_not_for_free_mail():
    async def go() -> None:
        attio = FakeAttio()
        http, s = await opened(attio)
        c = crm.AttioCrm()
        ada = await c.create_person(
            http, s, c.person_fields({"name": "Ada Lovelace", "email": "Ada@Acme.io"})
        )
        bob = await c.create_person(http, s, {"name": "Bob", "email": "bob@gmail.com"})
        assert attio.companies == {"acme.io": "co_1"}
        assert attio.people[ada]["company"][0]["target_record_id"] == "co_1"
        assert "company" not in attio.people[bob]
        # Matched by email: the same person again is not a second one.
        again = await c.create_person(http, s, {"email": "ada@acme.io"})
        assert again == ada

    asyncio.run(go())


def test_a_person_reads_as_a_person_with_tags_and_when_it_changed():
    async def go() -> None:
        attio = FakeAttio()
        attio.person(
            "per_a", name="Ada", email="ADA@acme.io", phone="+15555550123", tags=["vip"]
        )
        http, s = await opened(attio)
        c = crm.AttioCrm()
        rows = await c.contacts_by_ids(http, s, ["per_a", "per_missing"])
        seen = c.person(rows["per_a"])
        assert (seen.name, seen.email, seen.phone, seen.tags) == (
            "Ada",
            "ada@acme.io",
            "+15555550123",
            ("vip",),
        )
        assert seen.at == datetime(2026, 12, 20, 10, 0, 0, 123456, tzinfo=UTC)
        assert list(rows) == ["per_a"]

    asyncio.run(go())


def test_tags_change_as_a_whole_set_and_new_ones_become_options():
    async def go() -> None:
        attio = FakeAttio()
        attio.person("per_a", name="Ada", tags=["vip", "cold"])
        attio.options = {"vip", "cold"}
        http, s = await opened(attio)
        c = crm.AttioCrm()
        await c.tag(http, s, "per_a", add=["warm"], remove=["COLD"])
        row = await c.contact(http, s, "per_a")
        assert row is not None
        assert c.person(row).tags == ("vip", "warm")
        assert "warm" in attio.options

    asyncio.run(go())


def test_a_caller_is_found_by_number_and_a_call_is_a_note_on_them():
    async def go() -> None:
        attio = FakeAttio()
        attio.person("per_a", name="Ada", email="ada@acme.io", phone="+15555550123")
        http, s = await opened(attio)
        c = crm.AttioCrm()
        assert await c.caller(http, s, "+15555550123", 2.0) == {
            "name": "Ada",
            "email": "ada@acme.io",
        }
        assert await c.caller(http, s, "+15555550999", 2.0) is None
        log = CallLog(
            at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            title="Call answered",
            body="Asked about a refund.",
            duration_ms=95_000,
            from_number="+15555550123",
            to_number="+15555550100",
            inbound=True,
        )
        contact = await c.find_or_create(http, s, "+15555550123")
        note = await c.log_call(http, s, contact, log)
        assert note == "note_1" and contact == "per_a"
        assert attio.notes[0]["parent_record_id"] == "per_a"
        assert "1m 35s" in attio.notes[0]["content"]
        assert "Asked about a refund." in attio.notes[0]["content"]
        # A number Attio does not know becomes a new person.
        assert await c.find_or_create(http, s, "+15555550777") != "per_a"

    asyncio.run(go())


def test_one_note_is_rewritten_and_written_again_once_deleted():
    async def go() -> None:
        attio = FakeAttio()
        http, s = await opened(attio)
        c = crm.AttioCrm()
        first = await c.keep_note(http, s, "per_a", None, "Campaigns", "one")
        same = await c.keep_note(http, s, "per_a", first, "Campaigns", "two")
        assert (first, same) == ("note_1", "note_1")
        assert [n["content"] for n in attio.notes] == ["two"]
        assert await c.keep_note(http, s, "per_a", "note_9", "Campaigns", "x") == (
            "note_2"
        )

    asyncio.run(go())


def test_only_a_signed_delivery_to_our_address_asks_for_a_round():
    plugin = load_integration("attio")
    attio = FakeAttio()
    fake = context(values=dict(TOKEN), http=client(attio))
    assert asyncio.run(plugin.on_connect(fake.context)) == ""  # type: ignore[misc]
    kept = asyncio.run(fake.state.get("webhook"))
    assert kept is not None
    hook_id = kept.value["hook_id"]
    assert attio.webhooks["wh_1"].endswith(f"/api/v1/hooks/attio/{hook_id}")
    body = json.dumps({"events": [{"event_type": "record.updated"}]}).encode()
    good = hmac.new(b"shh", body, hashlib.sha256).hexdigest()

    def deliver(path: str, signature: str) -> int:
        request = HookRequest(
            path=path, headers={"Attio-Signature": signature}, query={}, body=body
        )
        assert plugin.hooks[0].key(request) is not None or not path.startswith("att_")
        return asyncio.run(plugin.hooks[0].handle(fake.context, request)).status

    assert deliver(hook_id, "0" * 64) == 404
    assert deliver("att_someone_else", good) == 404
    assert fake.host.changes == 0
    assert deliver(hook_id, good) == 204
    assert fake.host.changes == 1
    # Disconnecting drops the webhook at Attio.
    asyncio.run(plugin.on_disconnect(fake.context))  # type: ignore[misc]
    assert attio.webhooks == {}


def test_the_page_picks_only_a_list_with_stages():
    plugin = load_integration("attio")
    attio = FakeAttio()
    fake = context(values=dict(TOKEN), http=client(attio))
    get, post = plugin.routes[0], plugin.routes[1]
    shown = asyncio.run(get.handle(fake.context, RouteRequest(query={}, body=None)))
    assert [x["id"] for x in shown["lists"]] == [LIST] and shown["pipeline"] is None
    with pytest.raises(CrmRefused):
        asyncio.run(
            post.handle(
                fake.context, RouteRequest(query={}, body={"pipeline": "lst_plain"})
            )
        )
    saved = asyncio.run(
        post.handle(fake.context, RouteRequest(query={}, body={"pipeline": LIST}))
    )
    assert fake.host.saved[-1] == {"pipeline": LIST}
    # The page reads back the settings as saved.
    assert saved["pipeline"] == LIST
    assert fake.host.changes == 1


def test_a_connection_moved_from_pro_drops_the_old_webhook_and_makes_its_own():
    plugin = load_integration("attio")
    attio = FakeAttio()
    attio.webhooks["wh_old"] = "https://shipvoice.example/api/v1/hooks/attio/att_old"
    fake = context(values=dict(TOKEN), http=client(attio))
    asyncio.run(fake.state.put("webhook", {"old_webhook_id": "wh_old"}))
    asyncio.run(plugin.every[0].run(fake.context))
    kept = asyncio.run(fake.state.get("webhook"))
    assert kept is not None and kept.value["hook_id"].startswith("att_")
    assert list(attio.webhooks) == ["wh_1"]
    # Once made, the timer leaves it alone.
    asyncio.run(plugin.every[0].run(fake.context))
    assert list(attio.webhooks) == ["wh_1"]

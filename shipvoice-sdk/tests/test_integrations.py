"""The integration contract: what the host can rely on from an integration plugin."""

from __future__ import annotations

import asyncio

import pytest
from shipvoice.sdk.check import check_package
from shipvoice.sdk.integrations import (
    CALL_ENDED,
    GROUP,
    Entry,
    Every,
    Field,
    HostActions,
    Integration,
    IntegrationPlugin,
    Lead,
    Outcome,
    StaleWrite,
    Tool,
    update,
)
from shipvoice.sdk.integrations.testing import MemoryState, context


async def _test(http, values):
    return Outcome(ok=True, message="ok")


async def _on(event, payload, ctx):
    return None


async def _run(ctx, args):
    return {}


async def _tick(ctx):
    return None


def test_an_integration_fits_what_the_host_loads():
    plugin = Integration(id="acme", name="Acme", test=_test)
    assert isinstance(plugin, IntegrationPlugin)
    assert plugin.slot == "integration"
    assert plugin.state_version == 1


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"id": "Acme"}, "lowercase"),
        ({"events": ("deal.won",)}, "does not send: deal.won"),
        ({"events": (CALL_ENDED,)}, "no 'on'"),
        ({"state_version": 2}, "no 'upgrade'"),
        (
            {"tools": (Tool("find", "Find", "", "read", _run),) * 2},
            "names a tool twice: find",
        ),
        ({"every": (Every("renew", 5, _tick),)}, "more often than once a minute"),
    ],
)
def test_a_malformed_integration_is_refused_when_built(given, said):
    with pytest.raises(ValueError, match=said):
        Integration(**{"id": "acme", "name": "Acme", "test": _test, **given})


def test_an_integration_that_lists_events_has_them_handled():
    plugin = Integration(
        id="acme", name="Acme", test=_test, events=(CALL_ENDED,), on=_on
    )
    assert plugin.events == (CALL_ENDED,)


def test_state_keeps_revisions_and_refuses_a_write_from_an_old_read():
    state = MemoryState()

    async def go():
        first = await state.put("channel", {"id": "ch1"}, lookup={"channel_id": "ch1"})
        assert first.revision == 1
        await state.put("channel", {"id": "ch1", "renewed": True}, expect=1)
        with pytest.raises(StaleWrite):
            await state.put("channel", {"id": "lost"}, expect=1)
        with pytest.raises(StaleWrite):
            await state.put("channel", {"id": "new"}, expect=0)
        found = await state.find("channel_id", "ch1")
        assert [e.value for e in found] == [{"id": "ch1", "renewed": True}]
        assert await state.find("channel_id", "ch2") == []

    asyncio.run(go())


class _Yielding(MemoryState):
    """Gives other tasks a turn between reading and writing, as a database does."""

    async def get(self, key: str) -> Entry | None:
        found = await super().get(key)
        await asyncio.sleep(0)
        return found


def test_two_concurrent_updates_both_land():
    state = _Yielding()

    async def go():
        await asyncio.gather(
            update(state, "seen", lambda v: (v or []) + ["a"]),
            update(state, "seen", lambda v: (v or []) + ["b"]),
        )
        return await state.get("seen")

    entry = asyncio.run(go())
    assert entry is not None
    assert sorted(entry.value) == ["a", "b"]
    assert entry.revision == 2


def test_a_fake_context_records_leads_and_leaves_out_a_number_twice():
    fake = context(values={"lead_campaign": "New leads"})
    fake.host.campaigns.add("New leads")
    ada = Lead("+15550100", "Ada", {"vendor_contact": "1"})

    async def go():
        host = fake.context.host
        assert await host.has_campaign("New leads") is True
        assert await host.has_campaign("Old leads") is False
        assert await host.add_leads("New leads", [ada, ada]) == 1
        assert await host.add_leads("Old leads", [ada]) == 0
        await host.changed()

    asyncio.run(go())
    assert fake.host.leads == [("New leads", ada)]
    assert fake.host.changes == 1
    assert fake.context.values == {"lead_campaign": "New leads"}


def test_an_integration_says_where_its_keys_come_from_and_how_it_signs_in():
    """The connect dialog's two pointers travel with the plugin, so a host
    needs no entry of its own for them."""
    plugin = Integration(
        id="acme",
        name="Acme",
        test=_test,
        source="the Acme developer console",
        sign_in="Acme service account",
    )
    assert plugin.source == "the Acme developer console"
    assert plugin.sign_in == "Acme service account"
    assert Integration(id="acme", name="Acme", test=_test).source == ""


def test_a_setting_saved_from_the_page_reaches_the_connections_values():
    fake = context(values={"lead_campaign": "New leads", "notes": "on"})
    fake.host.campaigns.update({"New leads", "Reactivation"})

    async def go():
        host = fake.context.host
        assert list(await host.campaigns()) == ["New leads", "Reactivation"]
        await host.save_values({"lead_campaign": "Reactivation", "notes": ""})

    asyncio.run(go())
    assert fake.host.saved == [{"lead_campaign": "Reactivation", "notes": ""}]
    assert fake.context.values == {"lead_campaign": "Reactivation"}


def test_a_host_without_settings_says_to_update_and_lists_no_campaigns():
    async def nothing(*_):
        return None

    async def none(*_):
        return 0

    host = HostActions(has_campaign=nothing, add_leads=none, changed=nothing)

    async def go():
        assert list(await host.campaigns()) == []
        with pytest.raises(NotImplementedError, match="Update it"):
            await host.save_values({"x": "y"})

    asyncio.run(go())
    assert Field("x", "X").shown is True


INTEGRATION = """
from shipvoice.sdk.integrations import Integration, Outcome

async def test(http, values):
    return Outcome(ok=True, message="ok")

plugin = Integration(id="acme", name="Acme", test=test)
"""


def test_an_integration_package_passes_check(make_package):
    name = make_package(
        "acme-integration", {"integration.acme": "plugin"}, INTEGRATION, group=GROUP
    )
    assert check_package(name) == []


def test_an_integration_named_for_another_id_is_one_problem(make_package):
    name = make_package(
        "acme-integration-id", {"integration.other": "plugin"}, INTEGRATION, group=GROUP
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "calls itself integration.acme" in problems[0].problem


def test_an_integration_not_built_with_integration_is_one_problem(make_package):
    name = make_package(
        "acme-integration-shape",
        {"integration.acme": "plugin"},
        "plugin = object()\n",
        group=GROUP,
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "does not fit the integration Protocol" in problems[0].problem

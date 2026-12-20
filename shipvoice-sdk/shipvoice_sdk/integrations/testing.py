"""A fake host for an integration's own tests.

    from shipvoice_sdk.integrations.testing import context, load_integration

    async def test_a_new_contact_joins_the_campaign():
        fake = context(values={"lead_campaign": "New leads"}, http=client)
        fake.host.campaigns.add("New leads")
        await plugin.hooks[0].handle(fake.context, request)
        assert [lead.phone for _, lead in fake.host.leads] == ["+15550100"]

'MemoryState' keeps state the way the host does: revisions, StaleWrite on a
put that read an old revision, and lookups by indexed field.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any

from shipvoice_sdk.integrations.contract import (
    GROUP,
    SLOT,
    Context,
    HostActions,
    IntegrationPlugin,
    Lead,
)
from shipvoice_sdk.integrations.state import MOST_LOOKUPS, Entry, StaleWrite


class MemoryState:
    """One connection's state, in memory."""

    def __init__(self) -> None:
        self._rows: dict[str, Entry] = {}

    async def get(self, key: str) -> Entry | None:
        return self._rows.get(key)

    async def put(
        self,
        key: str,
        value: Any,
        *,
        expect: int | None = None,
        lookup: Mapping[str, str] | None = None,
    ) -> Entry:
        current = self._rows.get(key)
        revision = current.revision if current else 0
        if expect is not None and expect != revision:
            raise StaleWrite(f"{key!r} is at revision {revision}, not {expect}")
        fields = (
            dict(lookup)
            if lookup is not None
            else dict(current.lookup if current else {})
        )
        if len(fields) > MOST_LOOKUPS:
            raise ValueError(f"at most {MOST_LOOKUPS} lookup fields, got {len(fields)}")
        entry = Entry(key=key, value=value, revision=revision + 1, lookup=fields)
        self._rows[key] = entry
        return entry

    async def delete(self, key: str) -> None:
        self._rows.pop(key, None)

    async def entries(self, prefix: str = "") -> list[Entry]:
        return [e for k, e in sorted(self._rows.items()) if k.startswith(prefix)]

    async def find(self, lookup: str, value: str) -> list[Entry]:
        return [e for e in self._rows.values() if e.lookup.get(lookup) == value]


@dataclass
class FakeHost:
    """Records what the plugin asked ShipVoice to do."""

    campaigns: set[str] = field(default_factory=set)
    leads: list[tuple[str, Lead]] = field(default_factory=list)
    changes: int = 0
    # Numbers the host treats as on do-not-call.
    refused: set[str] = field(default_factory=set)
    # Each save_values call, in order; the context's values change with it.
    saved: list[dict[str, str]] = field(default_factory=list)

    async def has_campaign(self, name: str) -> bool:
        return name in self.campaigns

    async def add_leads(self, campaign: str, leads: Sequence[Lead]) -> int:
        if campaign not in self.campaigns:
            return 0
        added = 0
        for lead in leads:
            taken = {kept.phone for name, kept in self.leads if name == campaign}
            if lead.phone in self.refused or lead.phone in taken:
                continue
            self.leads.append((campaign, lead))
            added += 1
        return added

    async def changed(self) -> None:
        self.changes += 1

    async def campaign_names(self) -> Sequence[str]:
        return sorted(self.campaigns)

    def actions(self, values: dict[str, str]) -> HostActions:
        async def save_values(changes: Mapping[str, str]) -> None:
            self.saved.append(dict(changes))
            for name, value in changes.items():
                if value:
                    values[name] = value
                else:
                    values.pop(name, None)

        return HostActions(
            has_campaign=self.has_campaign,
            add_leads=self.add_leads,
            changed=self.changed,
            campaigns=self.campaign_names,
            save_values=save_values,
        )


@dataclass(frozen=True)
class FakeContext:
    """A Context, plus the fakes behind it for assertions."""

    context: Context
    state: MemoryState
    host: FakeHost


def context(
    *,
    values: Mapping[str, str] | None = None,
    http: Any = None,
    connection_id: str = "conn_1",
    public_url: str = "https://shipvoice.example",
    state: MemoryState | None = None,
    host: FakeHost | None = None,
) -> FakeContext:
    """A connection's Context for a test. Pass an httpx client with a mock transport as 'http'."""
    kept = state if state is not None else MemoryState()
    acting = host if host is not None else FakeHost()
    kept_values = dict(values or {})
    return FakeContext(
        context=Context(
            connection_id=connection_id,
            values=kept_values,
            http=http,
            state=kept,
            host=acting.actions(kept_values),
            log=logging.getLogger(f"shipvoice.integration.{connection_id}"),
            public_url=public_url,
        ),
        state=kept,
        host=acting,
    )


def load_integration(integration_id: str) -> IntegrationPlugin:
    """The installed integration, loaded as the host loads it and checked against its Protocol."""
    found = [
        ep for ep in entry_points(group=GROUP) if ep.name == f"{SLOT}.{integration_id}"
    ]
    assert found, f"no integration {integration_id!r} is installed in this environment"
    plugin = found[0].load()
    assert isinstance(plugin, IntegrationPlugin), (
        f"integration.{integration_id} does not fit the IntegrationPlugin Protocol"
    )
    assert plugin.id == integration_id, (
        f"integration.{integration_id} calls itself {plugin.id}"
    )
    return plugin

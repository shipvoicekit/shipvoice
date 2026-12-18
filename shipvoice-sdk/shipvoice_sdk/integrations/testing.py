"""A fake host for an integration's own tests.

    from shipvoice_sdk.integrations.testing import context, load_integration

    async def test_a_new_contact_joins_the_campaign():
        ctx = context(values={"lead_campaign": "c1"}, http=client)
        await plugin.hooks[0].handle(ctx, request)
        assert ctx.host.leads == [("c1", "+15550100", "Ada")]

'MemoryState' keeps state the way the host does: revisions, StaleWrite on a
put that read an old revision, and lookups by indexed field.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any

from shipvoice_sdk.integrations.contract import (
    GROUP,
    SLOT,
    Context,
    HostActions,
    IntegrationPlugin,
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

    leads: list[tuple[str, str, str | None]] = field(default_factory=list)
    changes: int = 0
    # Numbers the host treats as already on the campaign or on do-not-call.
    refused: set[str] = field(default_factory=set)

    async def add_lead(self, campaign: str, phone: str, name: str | None) -> bool:
        if phone in self.refused or any(phone == lead[1] for lead in self.leads):
            return False
        self.leads.append((campaign, phone, name))
        return True

    async def changed(self) -> None:
        self.changes += 1

    def actions(self) -> HostActions:
        return HostActions(add_lead=self.add_lead, changed=self.changed)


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
    return FakeContext(
        context=Context(
            connection_id=connection_id,
            values=dict(values or {}),
            http=http,
            state=kept,
            host=acting.actions(),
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

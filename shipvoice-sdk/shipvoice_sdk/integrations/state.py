"""A connection's own state: keys it picks, JSON values, kept by the host.

The host keeps every integration's state in one table it owns, under the
same row-level security as the rest of a project. A plugin never ships a
migration: it declares 'state_version' and an 'upgrade', and the host runs
the upgrade over that plugin's rows at boot.

Each entry carries a revision. A put that names the revision it read is
refused with StaleWrite when someone wrote in between, so 'update' reads
again and retries instead of overwriting.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# Up to three fields of an entry the host indexes, so a webhook can find the
# connection it is for ('channel_id') without reading every row.
MOST_LOOKUPS = 3


class StaleWrite(Exception):
    """The entry changed since it was read. Read it again and retry."""


@dataclass(frozen=True)
class Entry:
    key: str
    value: Any
    revision: int
    lookup: Mapping[str, str] = field(default_factory=dict)


@runtime_checkable
class State(Protocol):
    async def get(self, key: str) -> Entry | None: ...

    async def put(
        self,
        key: str,
        value: Any,
        *,
        expect: int | None = None,
        lookup: Mapping[str, str] | None = None,
    ) -> Entry:
        """Write 'value'. With 'expect', refuse with StaleWrite unless the
        entry is still at that revision (0: it must not exist yet)."""
        ...

    async def delete(self, key: str) -> None: ...

    async def entries(self, prefix: str = "") -> list[Entry]:
        """This connection's entries whose key starts with 'prefix'."""
        ...

    async def find(self, lookup: str, value: str) -> list[Entry]:
        """This connection's entries whose indexed field 'lookup' is 'value'."""
        ...


async def update(
    state: State,
    key: str,
    change: Callable[[Any | None], Any],
    *,
    lookup: Mapping[str, str] | None = None,
    tries: int = 5,
) -> Entry:
    """Apply 'change' to the current value, retrying when another write lands first."""
    for _ in range(tries):
        current = await state.get(key)
        value = change(current.value if current else None)
        try:
            return await state.put(
                key, value, expect=current.revision if current else 0, lookup=lookup
            )
        except StaleWrite:
            continue
    raise StaleWrite(f"{key!r} kept changing; gave up after {tries} tries")

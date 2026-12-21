"""Releases a client ships, posted to the host by webhook (clean-Core step
12): each delivery's signature checked, and what it says read into one plain
shape.

The host keeps the webhook's address and secret, which repositories are
off, and what a release starts (such as adding it to Knowledge). The plugin
knows how its vendor signs and words a delivery.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class Release:
    """One published release, as a Knowledge item would hold it."""

    id: str | None
    # The item's name, such as 'acme/app v1.2.0', and its text.
    name: str
    text: str


@dataclass(frozen=True)
class Delivery:
    """What one delivery said: the repository, and the release it published,
    or in plain words why it publishes none."""

    repository: str
    release: Release | None = None
    skipped: str = ""
    # The release it is about, even when it publishes none.
    release_id: str | None = None


@runtime_checkable
class Releases(Protocol):
    """Where a client ships releases, as its webhook deliveries say."""

    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        """Whether the delivery is signed with this secret over its body."""
        ...

    def read(self, event: str, payload: Mapping[str, Any]) -> Delivery:
        """What a verified delivery of this event says."""
        ...

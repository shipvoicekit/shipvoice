"""A fake host for a plugin's own tests: no ShipVoice install, no LiveKit server.

    from shipvoice.sdk.testing import load, settings

    def test_it_registers():
        plugin = load("provider", "acme")
        assert plugin.credentials == ("ACME_API_KEY",)

'load' finds the plugin by its entry point, the way ShipVoice Core does, and
checks it against its slot's Protocol. 'settings' stands in for the install's
settings a feature plugin is built with.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import distribution
from types import SimpleNamespace
from typing import Any

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import Listing, PluginRegistry, discover


def listing(slot: str, plugin_id: str) -> Listing:
    """The installed plugin's listing. Fails when it is not installed."""
    found = [item for item in discover() if item.key == (slot, plugin_id)]
    assert found, f"no plugin {slot}.{plugin_id} is installed in this environment"
    return found[0]


def load(slot: str, plugin_id: str) -> Any:
    """The plugin object, loaded as ShipVoice Core loads it and checked against its Protocol."""
    plugin = PluginRegistry(discover()).load((slot, plugin_id))
    assert isinstance(plugin, PROTOCOLS[slot]), (
        f"{slot}.{plugin_id} does not fit the {slot} Protocol"
    )
    named = (getattr(plugin, "slot", None), getattr(plugin, "id", None))
    assert named == (slot, plugin_id), (
        f"{slot}.{plugin_id} calls itself {named[0]}.{named[1]}"
    )
    return plugin


def installed_version(package: str) -> str:
    """The installed version of a package, as its listing reports it."""
    return distribution(package).version


def settings(**values: Any) -> SimpleNamespace:
    """The install's settings, as a feature plugin's 'build' receives them."""
    return SimpleNamespace(**values)


@dataclass
class Participant:
    """A caller in the room, for a channel or tool plugin."""

    identity: str = "caller"
    kind: int = 0
    attributes: dict[str, str] = field(default_factory=dict)
    metadata: str = ""


@dataclass
class Room:
    """The room of one call, for a tool plugin."""

    name: str = "call-1"
    metadata: str = ""
    remote_participants: dict[str, Participant] = field(default_factory=dict)

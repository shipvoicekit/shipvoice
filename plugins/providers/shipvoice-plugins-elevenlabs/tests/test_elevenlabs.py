"""The elevenlabs provider is its own package (phase 58), registered under its old name."""

from core.boot.plugin_registry import PluginRegistry, discover
from core.contracts import PROTOCOLS


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.elevenlabs"]
    assert listing.package == "shipvoice-plugins-elevenlabs"
    assert listing.version == "1.0.0"
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "elevenlabs"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "elevenlabs"))
    plugin.load()

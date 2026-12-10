"""The sarvam provider is its own package (the natural-voice spec)."""

from core.boot.plugin_registry import PluginRegistry, discover
from core.contracts import PROTOCOLS


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.sarvam"]
    assert listing.package == "shipvoice-plugins-sarvam"
    assert listing.version == "0.12.0"
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "sarvam"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "sarvam"))
    plugin.load()

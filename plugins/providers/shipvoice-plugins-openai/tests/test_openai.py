"""The openai provider is its own package (phase 58), registered under its old name."""

from core.boot.plugin_registry import PluginRegistry, discover
from core.contracts import PROTOCOLS


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.openai"]
    assert listing.package == "shipvoice-plugins-openai"
    assert listing.version == "0.12.0"
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "openai"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "openai"))
    plugin.load()

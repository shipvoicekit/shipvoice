"""The sarvam provider is its own package (the natural-voice spec)."""

from importlib.metadata import version

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.sarvam"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "sarvam"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "sarvam"))
    plugin.load()

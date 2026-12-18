"""The smallestai provider is its own package."""

from importlib.metadata import version

from shipvoice_sdk.contracts import PROTOCOLS
from shipvoice_sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_smallestai():
    (listing,) = [item for item in discover() if item.name == "provider.smallestai"]
    assert listing.package == "shipvoice-plugins-smallestai"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "smallestai"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "smallestai"))
    plugin.load()

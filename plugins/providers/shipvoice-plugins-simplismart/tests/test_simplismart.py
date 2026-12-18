"""The simplismart provider is its own package."""

from importlib.metadata import version

from core.boot.plugin_registry import PluginRegistry, discover
from core.contracts import PROTOCOLS


def test_it_registers_as_provider_simplismart():
    (listing,) = [item for item in discover() if item.name == "provider.simplismart"]
    assert listing.package == "shipvoice-plugins-simplismart"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "simplismart"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "simplismart"))
    plugin.load()

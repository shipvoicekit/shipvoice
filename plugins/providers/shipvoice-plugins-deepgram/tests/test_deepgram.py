"""The deepgram provider is its own package (phase 58), registered under its old name."""

from importlib.metadata import version

from core.boot.plugin_registry import PluginRegistry, discover
from core.contracts import PROTOCOLS


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.deepgram"]
    assert listing.package == "shipvoice-plugins-deepgram"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "deepgram"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "deepgram"))
    plugin.load()

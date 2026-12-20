"""The silero voice detector, one of the providers in shipvoice-plugins-providers;
every call needs one, so Pro installs it by default."""

from importlib.metadata import version

from shipvoice_sdk.contracts import PROTOCOLS
from shipvoice_sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.silero"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "silero"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "silero"))
    plugin.load()

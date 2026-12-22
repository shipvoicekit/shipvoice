"""The google provider is its own package."""

from importlib.metadata import version

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_google():
    (listing,) = [item for item in discover() if item.name == "provider.google"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "google"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "google"))
    plugin.load()


def test_its_full_duplex_model_takes_tools_itself():
    from livekit.agents import llm

    plugin = PluginRegistry(discover()).load(("provider", "google"))
    assert "duplex" in plugin.stages
    assert issubclass(plugin.target("duplex"), llm.DuplexModel)
    assert not hasattr(plugin, "delegates")

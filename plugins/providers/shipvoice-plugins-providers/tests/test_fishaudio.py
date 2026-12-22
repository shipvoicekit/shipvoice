"""The fishaudio provider is its own package."""

from importlib.metadata import version

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_fishaudio():
    (listing,) = [item for item in discover() if item.name == "provider.fishaudio"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "fishaudio"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "fishaudio"))
    plugin.load()


def test_its_speech_to_speech_model_is_a_livekit_realtime_model():
    from livekit.agents import llm

    plugin = PluginRegistry(discover()).load(("provider", "fishaudio"))
    assert issubclass(plugin.target("realtime"), llm.RealtimeModel)

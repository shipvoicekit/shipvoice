"""The soniox provider is its own package (the natural-voice spec)."""

from importlib.metadata import version

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.soniox"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "soniox"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "soniox"))
    plugin.load()


def test_speech_to_text_runs_the_model_the_agent_names(monkeypatch):
    """Soniox's STT takes its model inside its options, not as a keyword."""
    monkeypatch.setenv("SONIOX_API_KEY", "test-key")
    plugin = PluginRegistry(discover()).load(("provider", "soniox"))
    stt = plugin.build("stt", "stt-rt-v4")
    assert stt.model == "stt-rt-v4"

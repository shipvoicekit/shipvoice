"""The openai provider, one of the providers in shipvoice-plugins-providers."""

from importlib.metadata import version

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.openai"]
    assert listing.package == "shipvoice-plugins-providers"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "openai"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "openai"))
    plugin.load()


def test_its_full_duplex_model_hands_its_work_to_the_agent():
    from livekit.agents import llm

    plugin = PluginRegistry(discover()).load(("provider", "openai"))
    assert "duplex" in plugin.stages
    assert issubclass(plugin.target("duplex"), llm.DuplexModel)
    assert plugin.delegates("duplex", "gpt-live-1")
    assert not plugin.delegates("realtime", "gpt-realtime-2.1")
    built = plugin.build("duplex", "gpt-live-1", api_key="k")
    assert built._opts.delegation == "client"


def test_an_answer_goes_back_on_the_delegation_it_answers():
    from types import SimpleNamespace

    said = []
    session = SimpleNamespace(
        append_commentary=lambda text, delegation_id=None: said.append(
            (text, delegation_id)
        )
    )
    plugin = PluginRegistry(discover()).load(("provider", "openai"))
    plugin.answer_delegation(session, "d1", "It is covered.")
    assert said == [("It is covered.", "d1")]

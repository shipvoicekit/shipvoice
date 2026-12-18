"""The elevenlabs provider is its own package (phase 58), registered under its old name."""

from importlib.metadata import version

from shipvoice_sdk.contracts import PROTOCOLS
from shipvoice_sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.elevenlabs"]
    assert listing.package == "shipvoice-plugins-elevenlabs"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "elevenlabs"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "elevenlabs"))
    plugin.load()


def test_it_reads_elevenlabs_voice_list_with_its_labels():
    """The natural-voice spec: a voice is picked by name from ElevenLabs' own list."""
    import asyncio

    import httpx
    from shipvoice_sdk.registry import PluginRegistry, discover

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["xi-api-key"] == "el-test"
        return httpx.Response(
            200,
            json={
                "voices": [
                    {
                        "voice_id": "21m00",
                        "name": "Rachel",
                        "labels": {
                            "language": "en",
                            "accent": "american",
                            "gender": "female",
                        },
                    }
                ],
                "has_more": False,
            },
        )

    plugin = PluginRegistry(discover()).load(("provider", "elevenlabs"))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            return await plugin.voices(http, "el-test")

    (voice,) = asyncio.run(go())
    assert (voice["id"], voice["name"], voice["accent"]) == (
        "21m00",
        "Rachel",
        "american",
    )

"""The cartesia provider is its own package (phase 58), registered under its old name."""

from importlib.metadata import version

from shipvoice_sdk.contracts import PROTOCOLS
from shipvoice_sdk.registry import PluginRegistry, discover


def test_it_registers_as_provider_():
    (listing,) = [item for item in discover() if item.name == "provider.cartesia"]
    assert listing.package == "shipvoice-plugins-cartesia"
    # The listing names the version installed, which is this release's.
    assert listing.version == version(listing.package)
    plugin = PluginRegistry(discover()).load(listing.key)
    assert isinstance(plugin, PROTOCOLS["provider"])
    assert plugin.id == "cartesia"


def test_it_loads_livekits_own_plugin():
    plugin = PluginRegistry(discover()).load(("provider", "cartesia"))
    plugin.load()


def test_it_reads_cartesias_voice_list_page_by_page():
    """The natural-voice spec: a voice is picked by name from Cartesia's own list."""
    import asyncio

    import httpx

    pages = {
        None: {
            "data": [
                {"id": "v1", "name": "Skylar", "language": "en", "gender": "feminine"}
            ],
            "has_more": True,
            "next_page": "v1",
        },
        "v1": {
            "data": [{"id": "v2", "name": "Remy", "language": "fr"}],
            "has_more": False,
        },
    }
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json=pages[request.url.params.get("starting_after")])

    plugin = PluginRegistry(discover()).load(("provider", "cartesia"))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            return await plugin.voices(http, "sk_car_test")

    voices = asyncio.run(go())
    assert [v["name"] for v in voices] == ["Skylar", "Remy"]
    assert asked[0].headers["Authorization"] == "Bearer sk_car_test"
    assert asked[0].headers["Cartesia-Version"]

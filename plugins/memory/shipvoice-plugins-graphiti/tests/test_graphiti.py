"""Graphiti: the memory plugin behind the LongTermMemory contract (moved from the core suite, phase 58)."""

import asyncio

import pytest
from core.features.memory.contract import LongTermMemory, MemoryRecord
from settings import Settings

def test_graphiti_fails_fast_without_api_key(monkeypatch):
    # A provider selected with a blank key fails at construction.
    import shipvoice_plugins.graphiti as gm

    s = Settings()
    monkeypatch.setattr(s, "graphiti_url", "bolt://localhost")
    monkeypatch.setattr(s, "graphiti_api_key", "")
    with pytest.raises(ValueError, match="GRAPHITI_API_KEY"):
        gm.GraphitiMemory(s)


def test_graphiti_adapter_maps_search(monkeypatch):
    import shipvoice_plugins.graphiti as gm

    class FakeEdge:
        uuid = "g-1"
        fact = "caller is a returning customer"

    class FakeGraphiti:
        async def add_episode(self, **kwargs):
            return type("R", (), {"episode": type("E", (), {"uuid": "g-1"})()})()

        async def search(self, query, group_ids=None, num_results=5):
            return [FakeEdge()]

    monkeypatch.setattr(gm.GraphitiMemory, "_make_client", lambda self: FakeGraphiti())
    s = Settings()
    monkeypatch.setattr(s, "graphiti_url", "bolt://localhost")
    monkeypatch.setattr(s, "graphiti_api_key", "key")
    mem = gm.GraphitiMemory(s)

    hits = asyncio.run(mem.search("user-3", "history"))
    assert hits and hits[0].id == "g-1"
    assert hits[0].text == "caller is a returning customer"



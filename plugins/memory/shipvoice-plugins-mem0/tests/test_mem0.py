"""Mem0: the memory plugin behind the LongTermMemory contract (moved from the core suite, phase 58)."""

import asyncio

import pytest
from core.features.memory.contract import LongTermMemory, MemoryRecord
from settings import Settings

def _fake_mem0_client(seen):
    class FakeMem0:
        async def add(self, messages, user_id=None, metadata=None):
            seen["add"] = {
                "messages": messages,
                "user_id": user_id,
                "metadata": metadata,
            }
            return {"results": [{"id": "mem0-1"}]}

        async def search(self, query, user_id=None, limit=5):
            seen["search"] = {"query": query, "user_id": user_id, "limit": limit}
            return {"results": [{"id": "mem0-1", "memory": "likes tea", "score": 0.9}]}

        async def get_all(self, user_id=None, limit=50):
            return {"results": [{"id": "mem0-1", "memory": "likes tea"}]}

        async def delete(self, memory_id):
            seen["delete"] = memory_id

    return FakeMem0()


def test_mem0_adapter_maps_add_and_search(monkeypatch):
    import shipvoice_plugins.mem0 as mm

    seen = {}
    monkeypatch.setattr(
        mm.Mem0Memory, "_make_client", lambda self: _fake_mem0_client(seen)
    )
    s = Settings()
    monkeypatch.setattr(s, "mem0_api_key", "key")
    mem = mm.Mem0Memory(s)

    new_id = asyncio.run(mem.add("user-9", "likes tea"))
    assert new_id == "mem0-1"
    assert seen["add"]["user_id"] == "user-9"

    hits = asyncio.run(mem.search("user-9", "drink"))
    assert hits and hits[0].id == "mem0-1"
    assert hits[0].text == "likes tea"
    assert hits[0].score == 0.9
    assert seen["search"]["user_id"] == "user-9"



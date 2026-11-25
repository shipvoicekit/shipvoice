"""Zep: the memory plugin behind the LongTermMemory contract (moved from the core suite, phase 58)."""

import asyncio

import pytest
from core.features.memory.contract import LongTermMemory, MemoryRecord
from settings import Settings

def test_zep_blank_url_falls_back_to_hosted_default(monkeypatch):
    # A blank URL falls back to the hosted default. Only the key is required.
    import shipvoice_plugins.zep as zm

    s = Settings()
    monkeypatch.setattr(s, "zep_api_key", "key")
    monkeypatch.setattr(s, "zep_url", "")
    mem = zm.ZepMemory(s)
    assert mem._base_url == "https://api.getzep.com"


def test_zep_adapter_maps_add_and_search(monkeypatch):
    import shipvoice_plugins.zep as zm

    seen = {}

    class FakeMemory:
        async def add(self, user_id, messages):
            seen["add_user"] = user_id
            return type("R", (), {"uuid": "zep-1"})()

        async def search(self, user_id, query, limit=5):
            seen["search_user"] = user_id
            return [
                type(
                    "H",
                    (),
                    {"uuid": "zep-1", "content": "prefers email", "score": 0.7},
                )()
            ]

    class FakeZep:
        def __init__(self):
            self.memory = FakeMemory()

    monkeypatch.setattr(zm.ZepMemory, "_make_client", lambda self: FakeZep())
    s = Settings()
    monkeypatch.setattr(s, "zep_api_key", "key")
    mem = zm.ZepMemory(s)

    new_id = asyncio.run(mem.add("user-7", "prefers email"))
    assert new_id == "zep-1"
    assert seen["add_user"] == "user-7"

    hits = asyncio.run(mem.search("user-7", "contact"))
    assert hits and hits[0].id == "zep-1"
    assert hits[0].text == "prefers email"
    assert hits[0].score == 0.7



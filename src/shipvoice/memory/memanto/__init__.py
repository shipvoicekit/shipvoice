"""The Memanto adapter for Memory, on Memanto Cloud's HTTPS API.

Memanto keeps memories in agents: one agent is one memory namespace. Every
caller of one business shares that agent (`SHIPVOICE_MEMANTO_AGENT`, made the
first time a call finds it missing), and each caller's memories carry a tag of
their own, made from a hash of our id for them, so the phone number is never
stored. Every read
filters on that tag and keeps only memories that carry it, and delete reads the
memory first and refuses one that is not the caller's.

`add` stores the text as one memory and returns its id. `search` is Memanto's
recall, by meaning, best first; `get_all` is its newest-first recall. Memanto
returns a memory as a card (a `[TYPE] title` line, the text, a `Tags:` line);
records carry the text alone. Memanto has no free-form metadata, so `add`
keeps none. It needs no package of its own: it talks HTTPS with httpx.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
from typing import Any

import httpx

from shipvoice.memory import Memory, MemoryRecord
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal

URL = "https://api.memanto.ai"
#: The Memanto agent a business's callers share, unless one is named.
AGENT = "shipvoice"
#: Memanto refuses a memory longer than this.
CONTENT_CHARS = 10_000
#: Who wrote the memory, as Memanto's console shows it.
SOURCE = "shipvoice"
_AGENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CARD_HEAD = re.compile(r"^\[[A-Z_]+\][^\n]*\n\n")
_CARD_TAGS = re.compile(r"\n\nTags: [^\n]*$")


def caller_tag(user_id: str) -> str:
    """The tag a caller's memories carry: a hash of our id for them, so the
    number never reaches Memanto, the same for every call from them."""
    return "caller-" + hashlib.sha256(user_id.encode()).hexdigest()[:40]


def _plain(card: str) -> str:
    """The memory's own text, from Memanto's card."""
    return _CARD_TAGS.sub("", _CARD_HEAD.sub("", card or "", count=1)).strip()


class MemantoMemory(Memory):
    """Keeps and recalls memories in Memanto."""

    def __init__(self, settings: Any) -> None:
        if not reveal(settings.key):
            raise ValueError(
                "This client's Memanto memory has no key. Set it in the console, "
                "Memory."
            )
        self._settings = settings
        self._url = (getattr(settings, "url", "") or URL).rstrip("/")
        self.agent = (
            getattr(settings, "agent", "")
            or os.environ.get("SHIPVOICE_MEMANTO_AGENT", "")
            or AGENT
        )
        if not _AGENT_ID.match(self.agent):
            raise ValueError(
                "SHIPVOICE_MEMANTO_AGENT is letters, digits, - and _ only, "
                "at most 64 of them"
            )
        self._client_obj: httpx.AsyncClient | None = None
        self._ready = False
        self._tried = False
        self._making = asyncio.Lock()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client_obj is None:
            self._client_obj = httpx.AsyncClient(
                base_url=self._url,
                headers={"x-api-key": reveal(self._settings.key)},
                timeout=10.0,
            )
        return self._client_obj

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        answer = await self._send(method, path, body)
        if answer.status_code in (403, 404) and not self._ready and not self._tried:
            # No agent by this name yet (Memanto answers 404 on reads and 403 on
            # writes for that): make it once, then retry.
            await self.ready()
            answer = await self._send(method, path, body)
        answer.raise_for_status()
        self._ready = True
        return answer.json() if answer.content else {}

    async def _send(self, method: str, path: str, body: Any) -> httpx.Response:
        return await self.client.request(
            method, f"/agents/{self.agent}{path}", json=body
        )

    async def ready(self) -> None:
        """Make the shared Memanto agent; one that already exists is fine.

        Calls do not wait for this: the first one that finds no agent makes it,
        so a call to an agent that exists costs one request, not two.
        """
        if self._ready:
            return
        async with self._making:
            if self._ready:
                return
            self._tried = True
            made = await self.client.post(
                "/agents",
                json={
                    "agent_id": self.agent,
                    "pattern": "support",
                    "description": "Caller memory for a ShipVoice voice agent",
                },
            )
            if made.status_code != 409:  # 409: it exists already
                made.raise_for_status()
            self._ready = True

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        kept = await self._call(
            "POST",
            "/remember",
            {
                "content": text[:CONTENT_CHARS],
                "type": "fact",
                "tags": [caller_tag(user_id)],
                "source": SOURCE,
            },
        )
        return str(kept.get("memory_id", ""))

    async def remember_many(self, user_id: str, memories: list[dict[str, Any]]) -> int:
        """Store typed memories (Memanto's own fields: content, type, title,
        confidence, provenance) as this caller's, up to 100. Returns how many
        Memanto kept."""
        if not memories:
            return 0
        tag = caller_tag(user_id)
        items = [
            {
                **{
                    k: m[k]
                    for k in ("type", "title", "confidence", "provenance")
                    if m.get(k) is not None
                },
                "content": str(m["content"])[:CONTENT_CHARS],
                "tags": [tag],
                "source": SOURCE,
            }
            for m in memories[:100]
            if m.get("content")
        ]
        if not items:
            return 0
        kept = await self._call("POST", "/batch-remember", {"memories": items})
        return int(kept.get("successful", 0))

    async def extract(self, messages: list[dict[str, str]]) -> list[dict[str, Any]]:
        """Memanto's reading of a conversation as typed memories, not stored:
        the caller's tag is added when they are."""
        found = await self._call(
            "POST", "/remember/extract", {"messages": messages, "dry_run": True}
        )
        return list(found.get("candidates") or [])

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        tag = caller_tag(user_id)
        found = await self._call(
            "POST",
            "/recall",
            {"query": query, "limit": limit, "tags": [tag], "status": "active"},
        )
        return self._records(found, tag)[:limit]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        tag = caller_tag(user_id)
        found = await self._call(
            "POST",
            "/recall/recent",
            {"limit": min(limit, 100), "tags": [tag], "status": "active"},
        )
        return self._records(found, tag)[:limit]

    async def delete(self, user_id: str, memory_id: str) -> None:
        found = await self._call("POST", "/memories/get", {"ids": [memory_id]})
        items = found.get("items") or []
        if not any(caller_tag(user_id) in (i.get("tags") or []) for i in items):
            raise ValueError(f"Memanto memory {memory_id} is not this caller's.")
        await self._call("DELETE", f"/memories/{memory_id}")

    async def close(self) -> None:
        if self._client_obj is not None:
            await self._client_obj.aclose()
            self._client_obj = None

    @staticmethod
    def _records(found: dict[str, Any], tag: str) -> list[MemoryRecord]:
        # Kept only when the memory carries the caller's tag, whatever the
        # service returned.
        return [
            MemoryRecord(
                id=str(m["id"]),
                text=_plain(m.get("content") or m.get("text") or ""),
                metadata={"type": m.get("type"), "title": m.get("title")},
                score=m.get("score"),
            )
            for m in found.get("memories") or []
            if tag in (m.get("tags") or [])
        ]


plugin = Feature("memory", "memanto", MemantoMemory, credentials=())


def __getattr__(name: str) -> object:
    # MemantoAgent needs LiveKit Agents, so it loads only when asked for.
    if name == "MemantoAgent":
        from shipvoice.sdk.extras import require

        require("livekit", "MemantoAgent", "livekit.agents")
        from shipvoice.memory.memanto.agent import MemantoAgent

        return MemantoAgent
    raise AttributeError(name)

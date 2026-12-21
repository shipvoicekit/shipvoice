"""Cartesia's own voice list, read with the agency's key (the natural-voice spec).

Follows https://docs.cartesia.ai/api-reference/voices/list: GET /voices, a page
of up to 100, then 'starting_after' the 'next_page' while 'has_more'.
"""

from __future__ import annotations

from typing import Any

URL = "https://api.cartesia.ai/voices"
VERSION = "2026-08-14"
MOST_PAGES = 5


async def list_voices(http: Any, key: str) -> list[dict[str, Any]]:
    voices: list[dict[str, Any]] = []
    after: str | None = None
    for _ in range(MOST_PAGES):
        params: dict[str, Any] = {"limit": 100}
        if after:
            params["starting_after"] = after
        resp = await http.get(
            URL,
            params=params,
            headers={"Authorization": f"Bearer {key}", "Cartesia-Version": VERSION},
        )
        resp.raise_for_status()
        page = resp.json()
        for row in page.get("data") or []:
            voices.append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "language": row.get("language"),
                    "gender": row.get("gender"),
                    "description": row.get("description"),
                }
            )
        after = page.get("next_page")
        if not page.get("has_more") or not after:
            break
    return voices

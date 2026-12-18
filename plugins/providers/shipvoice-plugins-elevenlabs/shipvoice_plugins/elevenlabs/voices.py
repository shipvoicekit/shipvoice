"""ElevenLabs' own voice list, read with the agency's key (the natural-voice spec).

Follows https://elevenlabs.io/docs/api-reference/voices/search: GET /v2/voices
with the 'xi-api-key' header, a page of up to 100, then 'next_page_token' while
'has_more'. A voice's language, gender and accent are in its labels.
"""

from __future__ import annotations

from typing import Any

URL = "https://api.elevenlabs.io/v2/voices"
MOST_PAGES = 5


async def list_voices(http: Any, key: str) -> list[dict[str, Any]]:
    voices: list[dict[str, Any]] = []
    token: str | None = None
    for _ in range(MOST_PAGES):
        params: dict[str, Any] = {"page_size": 100}
        if token:
            params["next_page_token"] = token
        resp = await http.get(URL, params=params, headers={"xi-api-key": key})
        resp.raise_for_status()
        page = resp.json()
        for row in page.get("voices") or []:
            labels = row.get("labels") or {}
            voices.append(
                {
                    "id": row.get("voice_id"),
                    "name": row.get("name"),
                    "language": labels.get("language"),
                    "gender": labels.get("gender"),
                    "accent": labels.get("accent"),
                    "description": row.get("description"),
                }
            )
        token = page.get("next_page_token")
        if not page.get("has_more") or not token:
            break
    return voices

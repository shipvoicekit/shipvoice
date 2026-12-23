"""The bits of Daily's REST API the bot needs: short-lived rooms and meeting tokens."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import aiohttp

API_URL = "https://api.daily.co/v1"


class DailyError(RuntimeError):
    pass


@dataclass
class Room:
    name: str
    url: str
    sip_endpoint: str = ""  # with ``sip_dial_in``: the address a phone provider dials


class DailyREST:
    """``DAILY_API_KEY`` calls. The key is only ever sent as a header, never logged."""

    def __init__(self, api_key: str, *, api_url: str = API_URL) -> None:
        if not api_key:
            raise DailyError("DAILY_API_KEY is not set (Daily dashboard > Developers)")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._api_url = api_url.rstrip("/")
        self._http: aiohttp.ClientSession | None = None

    async def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(headers=self._headers)
        async with self._http.request(
            method, f"{self._api_url}{path}", json=body
        ) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400:
                raise DailyError(f"{method} {path}: {resp.status} {data}")
            return data

    async def create_room(
        self,
        *,
        ttl_s: int = 2 * 3600,
        max_participants: int = 4,
        sip_dial_in: str | None = None,
    ) -> Room:
        """A private, audio-first room that expires (and removes everyone) after ``ttl_s``.

        ``sip_dial_in`` (the caller's display name) turns on SIP dial-in on Daily's own SIP
        provider: the room gets one audio-only SIP address, returned as ``sip_endpoint``.
        """
        properties: dict[str, Any] = {
            "exp": int(time.time()) + ttl_s,
            "eject_at_room_exp": True,
            "max_participants": max_participants,
            "start_video_off": True,
            "enable_prejoin_ui": False,
            "enable_screenshare": False,
            "enable_chat": False,
        }
        if sip_dial_in is not None:
            properties["sip"] = {
                "sip_mode": "dial-in",
                "display_name": sip_dial_in or "Phone",
                "provider": "daily",
                "video": False,
            }
        data = await self._request(
            "POST", "/rooms", {"privacy": "private", "properties": properties}
        )
        endpoint = ((data.get("config") or {}).get("sip_uri") or {}).get("endpoint", "")
        return Room(name=data["name"], url=data["url"], sip_endpoint=endpoint)

    async def meeting_token(
        self, room: str, *, user_name: str, owner: bool = False, ttl_s: int = 2 * 3600
    ) -> str:
        data = await self._request(
            "POST",
            "/meeting-tokens",
            {
                "properties": {
                    "room_name": room,
                    "user_name": user_name,
                    "is_owner": owner,
                    "exp": int(time.time()) + ttl_s,
                    "start_video_off": True,
                }
            },
        )
        return data["token"]

    async def delete_room(self, room: str) -> None:
        await self._request("DELETE", f"/rooms/{room}")

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()

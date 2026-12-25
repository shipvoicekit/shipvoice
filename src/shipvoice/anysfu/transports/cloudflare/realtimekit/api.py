"""The two RealtimeKit REST calls meeting mode needs: add the agent to a meeting as a
participant, and remove it again."""

from __future__ import annotations

from types import TracebackType
from typing import Any

import aiohttp

API = "https://api.cloudflare.com/client/v4"


class RealtimeKitError(Exception):
    pass


class RealtimeKitAPI:
    def __init__(
        self, account_id: str, api_token: str, app_id: str, *, base_url: str = API
    ) -> None:
        self._base = f"{base_url}/accounts/{account_id}/realtime/kit/{app_id}"
        self._http = aiohttp.ClientSession(
            headers={"Authorization": f"Bearer {api_token}"},
            timeout=aiohttp.ClientTimeout(total=20),
            trust_env=True,
        )

    async def __aenter__(self) -> RealtimeKitAPI:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._http.close()

    async def add_participant(
        self, meeting_id: str, *, name: str, preset: str
    ) -> tuple[str, str]:
        """Add the agent to the meeting. Returns its participant id and its token."""
        data = await self._call(
            "POST",
            f"/meetings/{meeting_id}/participants",
            {
                "name": name,
                "preset_name": preset,
                "custom_participant_id": "shipvoice-agent",
            },
        )
        return data["id"], data["token"]

    async def remove_participant(self, meeting_id: str, participant_id: str) -> None:
        await self._call(
            "DELETE", f"/meetings/{meeting_id}/participants/{participant_id}"
        )

    async def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        try:
            async with self._http.request(method, self._base + path, json=body) as resp:
                answer = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            raise RealtimeKitError(f"RealtimeKit's API did not answer: {e!r}") from e
        if resp.status in (401, 403):
            raise RealtimeKitError(
                "Cloudflare refused CF_API_TOKEN: it needs the Realtime Admin permission "
                "on the account in CF_ACCOUNT_ID."
            )
        if resp.status >= 400:
            raise RealtimeKitError(
                f"RealtimeKit answered {resp.status}: {_reason(answer)}"
            )
        return (answer or {}).get("data") or {}


def _reason(answer: Any) -> str:
    if isinstance(answer, dict):
        for error in answer.get("errors") or []:
            if isinstance(error, dict) and error.get("message"):
                return str(error["message"])
        error = answer.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    return "no reason given"

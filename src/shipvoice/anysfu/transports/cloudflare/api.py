"""Minimal client for the Cloudflare Realtime SFU HTTPS API.

Only the calls the connector needs: sessions, tracks, renegotiate, WebSocket adapters, and
SIP dial-in (phone calls).
Docs: https://developers.cloudflare.com/realtime/sfu/get-started/connection-patterns/
      https://developers.cloudflare.com/realtime/sfu/media-transport-adapters/websocket-adapter/
      https://developers.cloudflare.com/realtime/sfu/features/sip/api/
"""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

logger = logging.getLogger("shipvoice.anysfu.cloudflare")

API_BASE = "https://rtc.live.cloudflare.com/v1"


class CloudflareError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def _redact(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: ("***" if k == "password" else _redact(v)) for k, v in data.items()}
    return data


class RealtimeSFU:
    def __init__(
        self, app_id: str, app_secret: str, http: aiohttp.ClientSession
    ) -> None:
        self._base = f"{API_BASE}/apps/{app_id}"
        self._headers = {"Authorization": f"Bearer {app_secret}"}
        self._http = http

    async def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict:
        async with self._http.request(
            method, f"{self._base}{path}", json=body, headers=self._headers
        ) as resp:
            raw = await resp.read()
            data = json.loads(raw) if raw.strip() else {}
            if resp.status >= 400 or (isinstance(data, dict) and data.get("errorCode")):
                # never log the request body: it can hold endpoint tokens or SIP secrets
                code = data.get("errorCode", "") if isinstance(data, dict) else ""
                raise CloudflareError(
                    f"{method} {path} -> {resp.status}: {_redact(data)}",
                    resp.status,
                    code,
                )
            return data

    @staticmethod
    def _check_items(data: dict, key: str) -> list[dict]:
        items = data.get(key) or []
        failed = [i for i in items if i.get("errorCode")]
        if failed:
            raise CloudflareError(f"{key} failed: {failed}")
        return items

    # -- sessions and tracks -------------------------------------------------------------

    async def new_session(self) -> str:
        data = await self._call("POST", "/sessions/new")
        return data["sessionId"]

    async def publish_tracks(
        self, session_id: str, offer_sdp: str, tracks: list[dict]
    ) -> dict:
        """tracks: [{"location": "local", "mid": ..., "trackName": ...}]; returns the answer."""
        data = await self._call(
            "POST",
            f"/sessions/{session_id}/tracks/new",
            {
                "sessionDescription": {"type": "offer", "sdp": offer_sdp},
                "tracks": tracks,
            },
        )
        self._check_items(data, "tracks")
        return data["sessionDescription"]

    async def pull_tracks(self, session_id: str, tracks: list[dict]) -> dict:
        """tracks: [{"location": "remote", "sessionId": ..., "trackName": ...}].

        Returns the full response; ``sessionDescription`` is an SFU offer the browser answers.
        """
        data = await self._call(
            "POST", f"/sessions/{session_id}/tracks/new", {"tracks": tracks}
        )
        self._check_items(data, "tracks")
        return data

    async def renegotiate(self, session_id: str, answer_sdp: str) -> None:
        await self._call(
            "PUT",
            f"/sessions/{session_id}/renegotiate",
            {"sessionDescription": {"type": "answer", "sdp": answer_sdp}},
        )

    # -- WebSocket adapters --------------------------------------------------------------

    async def adapter_egress(
        self, session_id: str, track_name: str, endpoint: str, *, codec: str = "pcm"
    ) -> str:
        """Stream an existing publication to ``endpoint``.

        An Opus publication arrives as 48 kHz stereo PCM. A G.711 publication (a SIP caller)
        arrives as its raw 8 kHz G.711 bytes, 160 per 20 ms, with no word on which law. With
        ``codec="jpeg"`` a video publication arrives as JPEG frames (about 1 per second).
        """
        data = await self._call(
            "POST",
            "/adapters/websocket/new",
            {
                "tracks": [
                    {
                        "location": "remote",
                        "sessionId": session_id,
                        "trackName": track_name,
                        "endpoint": endpoint,
                        "outputCodec": codec,
                    }
                ]
            },
        )
        return self._check_items(data, "tracks")[0]["adapterId"]

    async def adapter_ingest(self, track_name: str, endpoint: str) -> tuple[str, str]:
        """Publish PCM read from ``endpoint`` as a new track. Returns (adapterId, sessionId)."""
        data = await self._call(
            "POST",
            "/adapters/websocket/new",
            {
                "tracks": [
                    {
                        "location": "local",
                        "trackName": track_name,
                        "endpoint": endpoint,
                        "inputCodec": "pcm",
                    }
                ]
            },
        )
        item = self._check_items(data, "tracks")[0]
        return item["adapterId"], item["sessionId"]

    async def close_adapters(self, adapter_ids: list[str]) -> None:
        if not adapter_ids:
            return
        try:
            await self._call(
                "POST",
                "/adapters/websocket/close",
                {"tracks": [{"adapterId": a} for a in adapter_ids]},
            )
        except CloudflareError:
            logger.exception("closing adapters failed")

    # -- SIP dial-in -----------------------------------------------------------------------
    # https://developers.cloudflare.com/realtime/sfu/features/sip/api/

    async def sip_list_configs(self) -> list[dict]:
        data = await self._call("GET", "/sip/configs?limit=100")
        return data.get("configs") or []

    async def sip_create_config(
        self, name: str, webhook_url: str, signing_secret: str
    ) -> dict:
        """Returns the config, with the one-time ``password``. Never log it."""
        return await self._call(
            "POST",
            "/sip/configs",
            {
                "name": name,
                "webhook": {"url": webhook_url, "signingSecret": signing_secret},
            },
        )

    async def sip_get_config(self, config_id: str) -> dict:
        return await self._call("GET", f"/sip/configs/{config_id}")

    async def sip_update_webhook(
        self, config_id: str, url: str, signing_secret: str
    ) -> dict:
        return await self._call(
            "PATCH",
            f"/sip/configs/{config_id}",
            {"webhook": {"url": url, "signingSecret": signing_secret}},
        )

    async def sip_rotate_credentials(self, config_id: str) -> dict:
        """New SIP password (in the response); the old one stops working at once."""
        return await self._call(
            "POST", f"/sip/configs/{config_id}/rotate-credentials", {}
        )

    async def sip_call(self, call_id: str) -> dict:
        return await self._call("GET", f"/sip/calls/{call_id}")

    async def sip_accept(self, call_id: str, mix: list[dict[str, str]]) -> dict:
        """Answer a ringing call; the caller hears ``mix`` ([{sessionId, trackName}])."""
        return await self._call(
            "POST",
            f"/sip/calls/{call_id}/accept",
            {"initialMixConfig": {"inputs": mix}},
        )

    async def sip_reject(
        self, call_id: str, status_code: int = 480, reason: str = ""
    ) -> dict:
        return await self._call(
            "POST",
            f"/sip/calls/{call_id}/reject",
            {"statusCode": status_code, "reason": reason or "Temporarily Unavailable"},
        )

    async def sip_terminate(self, call_id: str, reason: str = "agent_hangup") -> dict:
        return await self._call(
            "POST", f"/sip/calls/{call_id}/terminate", {"reason": reason}
        )

    async def sip_mix(
        self, call_id: str, request_id: str, mix: list[dict[str, str]]
    ) -> dict:
        return await self._call(
            "POST",
            f"/sip/calls/{call_id}/mix",
            {"requestId": request_id, "mixConfig": {"inputs": mix}},
        )

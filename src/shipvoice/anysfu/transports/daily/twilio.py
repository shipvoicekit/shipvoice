"""The bits of Twilio's REST API phone calls need: place a call, and change or end a live one.

Credentials come from the environment and are only ever sent as basic auth, never logged:
``TWILIO_ACCOUNT_SID`` with ``TWILIO_AUTH_TOKEN``, or with an API key
(``TWILIO_API_KEY`` and ``TWILIO_API_SECRET``). ``TWILIO_PHONE_NUMBER`` is the number calls
go out from.

Docs: https://www.twilio.com/docs/voice/api/call-resource
"""

from __future__ import annotations

import base64
from typing import Any

import aiohttp

API_URL = "https://api.twilio.com/2010-04-01"


class TwilioError(RuntimeError):
    pass


class TwilioREST:
    def __init__(
        self,
        account_sid: str,
        *,
        auth_token: str = "",
        api_key: str = "",
        api_secret: str = "",
        api_url: str = API_URL,
    ) -> None:
        if not account_sid or not (auth_token or (api_key and api_secret)):
            raise TwilioError(
                "Twilio REST needs TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN "
                "(or TWILIO_API_KEY and TWILIO_API_SECRET)"
            )
        user, password = (
            (api_key, api_secret)
            if api_key and api_secret
            else (account_sid, auth_token)
        )
        basic = base64.b64encode(f"{user}:{password}".encode()).decode()
        self._headers = {"Authorization": f"Basic {basic}"}
        self._base = f"{api_url.rstrip('/')}/Accounts/{account_sid}"
        self._http: aiohttp.ClientSession | None = None

    async def _post(self, path: str, form: dict[str, str]) -> Any:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(headers=self._headers)
        async with self._http.post(f"{self._base}{path}", data=form) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400:
                msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
                raise TwilioError(f"POST {path}: {resp.status} {msg}".rstrip())
            return data

    async def create_call(
        self,
        *,
        to: str,
        from_: str,
        url: str,
        timeout_s: int = 30,
        time_limit_s: int = 3600,
    ) -> str:
        """Ring ``to`` from ``from_``; when answered, Twilio fetches TwiML from ``url``.
        Returns the CallSid."""
        data = await self._post(
            "/Calls.json",
            {
                "To": to,
                "From": from_,
                "Url": url,
                "Method": "POST",
                "Timeout": str(timeout_s),
                "TimeLimit": str(time_limit_s),
            },
        )
        return str(data["sid"])

    async def update_call(self, sid: str, *, twiml: str = "", status: str = "") -> None:
        """Give a live call new TwiML, or end it with ``status="completed"``."""
        form = {"Twiml": twiml} if twiml else {}
        if status:
            form["Status"] = status
        await self._post(f"/Calls/{sid}.json", form)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()

"""The bits of Twilio's REST API phone calls need: place a call, and change or end a live one.

Credentials come from the environment and are only ever sent as basic auth, never logged:
``TWILIO_ACCOUNT_SID`` with ``TWILIO_AUTH_TOKEN``, or with an API key
(``TWILIO_API_KEY`` and ``TWILIO_API_SECRET``). ``TWILIO_PHONE_NUMBER`` is the number calls
go out from.

Docs: https://www.twilio.com/docs/voice/api/call-resource
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Any
from xml.sax.saxutils import escape

import aiohttp

API_URL = "https://api.twilio.com/2010-04-01"
E164 = re.compile(r"^\+[1-9]\d{6,14}$")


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
        status_callback: str = "",
        sip_auth_username: str = "",
        sip_auth_password: str = "",
    ) -> str:
        """Ring ``to`` from ``from_``; when answered, Twilio fetches TwiML from ``url``.

        With ``status_callback``, Twilio posts the call's final status there (completed,
        busy, no-answer, failed or canceled). ``to`` may be a SIP URI
        (``sip:...;transport=tls``), with ``sip_auth_*`` for digest auth. Returns the
        CallSid."""
        form = {
            "To": to,
            "From": from_,
            "Url": url,
            "Method": "POST",
            "Timeout": str(timeout_s),
            "TimeLimit": str(time_limit_s),
        }
        if status_callback:
            form |= {
                "StatusCallback": status_callback,
                "StatusCallbackMethod": "POST",
                "StatusCallbackEvent": "completed",
            }
        if sip_auth_username:
            form |= {
                "SipAuthUsername": sip_auth_username,
                "SipAuthPassword": sip_auth_password,
            }
        data = await self._post("/Calls.json", form)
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


# -- helpers both transports use --------------------------------------------------------


def twilio_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Twilio's ``X-Twilio-Signature`` for a form POST: HMAC-SHA1 over the full URL followed
    by each parameter name and value, sorted by name, base64-encoded."""
    data = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def transfer_target(to: str) -> str:
    """``+1...``, ``tel:+1...`` or ``sip:...`` as a phone number or a SIP URI; raises
    ValueError for anything else."""
    to = to.strip()
    if to.startswith("tel:"):
        to = to[4:]
    if E164.match(to) or to.startswith("sip:"):
        return to
    raise ValueError(
        f"transfer target must be +<country><number>, tel: or sip:, not {to!r}"
    )


def transfer_twiml(
    target: str, action_url: str = "", *, timeout_s: int | None = None
) -> str:
    """TwiML that connects the call to ``target`` (a number or a SIP URI). With
    ``action_url``, Twilio reports how the transfer went there when it ends; with
    ``timeout_s``, it rings that long (Twilio's default is 30 s)."""
    noun = "Sip" if target.startswith("sip:") else "Number"
    action = f' action="{escape(action_url)}"' if action_url else ""
    if timeout_s is not None:
        action += f' timeout="{int(timeout_s)}"'
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Response><Dial{action}>'
        f"<{noun}>{escape(target)}</{noun}></Dial></Response>"
    )

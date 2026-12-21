"""X as a social network (Social): an account to act through, and the checks
on what X's webhook sends.

X signs each event with the app's client secret: 'sha256=' and the base64
HMAC-SHA256 of the body, in x-twitter-webhooks-signature-oauth2. Its CRC
check is answered the same way over the token it sends.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections.abc import Mapping
from typing import Any

from shipvoice_integrations.x.api import EVENTS, XApi

SIGNATURE = "x-twitter-webhooks-signature-oauth2"
# X's CRC token, as its webhook docs say to check it before signing.
_CRC = re.compile(r"^[A-Za-z0-9_-]{48}$")


def signature(secret: str, message: bytes) -> str:
    """X's 'sha256=' + base64 HMAC-SHA256, keyed by the app's client secret."""
    digest = hmac.new(secret.encode(), message, hashlib.sha256).digest()
    return "sha256=" + base64.b64encode(digest).decode()


class XNetwork:
    events: tuple[str, ...] = EVENTS

    def account(
        self,
        *,
        bearer_token: str | None = None,
        access_token: str | None = None,
        session: Any = None,
    ) -> XApi:
        return XApi(
            bearer_token=bearer_token, access_token=access_token, session=session
        )

    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        found = {k.lower(): v for k, v in headers.items()}
        given = found.get(SIGNATURE) or ""
        return bool(secret) and hmac.compare_digest(
            given.encode(), signature(secret, body).encode()
        )

    def challenge(self, secret: str, token: str) -> dict[str, str] | None:
        if not _CRC.match(token or ""):
            return None
        return {"response_token": signature(secret, token.encode())}

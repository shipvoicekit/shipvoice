"""Twilio for ShipVoice: the carrier behind a client's numbers ('carrier'),
on the client's own Twilio account, signed in with an API key or the Auth
token.

The host keeps the sealed values, the LiveKit trunk the numbers ride on, and
which agent answers each number. This package names no part of ShipVoice.
"""

from __future__ import annotations

import shipvoice.plugins.twilio._extra  # noqa: F401  (first: names the extra)
from shipvoice.plugins.twilio.carrier import (
    SHAKEN_STIR_POLICY,
    TRUNK_RECORDING_MODES,
    Twilio,
    country_of,
    signed_level,
    type_of,
)
from shipvoice.plugins.twilio.check import check as test
from shipvoice.plugins.twilio.login import twilio_login, uses_api_key
from shipvoice.sdk.plugins import Field, Integration, Way
from shipvoice.sdk.version import __version__

plugin = Integration(
    id="twilio",
    name="Twilio",
    category="Telephony",
    does="Text the caller a confirmation or a link, and use your numbers.",
    fields=(
        Field(
            "account_sid",
            "Account SID",
            placeholder="AC...",
            hint="On the Twilio console's home page, under Account info.",
        ),
        Field("api_key_sid", "API key SID", required=False, placeholder="SK..."),
        Field("api_key_secret", "Secret", secret=True, required=False),
        Field("auth_token", "Auth token", secret=True, required=False),
    ),
    ways=(
        Way(
            "api_key",
            "API key",
            ("api_key_sid", "api_key_secret"),
            hint=(
                "Twilio console, Account, API keys and tokens. A Standard "
                "key does everything here; Main only adds managing "
                "accounts and keys. A Restricted key reaches only what "
                "it was granted, and the test lists what it reaches."
            ),
        ),
        Way(
            "auth_token",
            "Auth token",
            ("auth_token",),
            hint=(
                "Full access to the whole account, like a Main key. "
                "Rotating it in Twilio signs this connection out."
            ),
        ),
    ),
    test=test,
    carrier=Twilio,
    multiple=True,
)

__all__ = [
    "SHAKEN_STIR_POLICY",
    "TRUNK_RECORDING_MODES",
    "Twilio",
    "__version__",
    "country_of",
    "plugin",
    "signed_level",
    "twilio_login",
    "type_of",
    "uses_api_key",
]

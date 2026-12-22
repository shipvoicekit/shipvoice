"""X for ShipVoice: a client's X account ('social') posts, replies and
answers direct messages, on xdk, X's official SDK.

The host keeps the sign-in with X and its refresh, the account's spend cap,
and what is said (its agent drafts, a person approves). This package names
no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

import shipvoice.plugins.x._extra  # noqa: F401  (first: names the extra)
from shipvoice.plugins.x.api import EVENTS, XApi, XRefused
from shipvoice.plugins.x.network import XNetwork, signature
from shipvoice.sdk.plugins import Integration, Outcome
from shipvoice.sdk.version import __version__

SOCIAL = XNetwork()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Nothing to test here: the host signs in with X and says what X said."""
    return Outcome(True, "Sign in with X to connect an account.")


plugin = Integration(
    id="x",
    name="X",
    category="Social",
    does="Your agent drafts posts, replies and direct messages; a person approves.",
    test=test,
    social=SOCIAL,
)

__all__ = [
    "EVENTS",
    "SOCIAL",
    "XApi",
    "XNetwork",
    "XRefused",
    "__version__",
    "plugin",
    "signature",
]

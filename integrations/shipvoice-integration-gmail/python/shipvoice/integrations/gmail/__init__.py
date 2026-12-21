"""Gmail for ShipVoice: each person's own mailbox ('mail'), read forward,
one message at a time, and sent from.

The host signs each person in with Google, keeps the token fresh, and files
and threads what it reads. This package gets the access token and names no
part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice.integrations.gmail.mailbox import API, GmailProvider, mail
from shipvoice.integrations.gmail.version import __version__
from shipvoice.sdk.integrations import Integration, Outcome

TIMEOUT_S = 15.0


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The mailbox's address, read with the signed-in person's access token."""
    token = (values.get("access_token") or "").strip()
    if not token:
        return Outcome(False, "Sign in with Google first.")
    try:
        answer = await client.get(
            f"{API}/profile",
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError:
        return Outcome(False, "Could not reach Gmail. Try again in a moment.")
    if answer.status_code in (401, 403):
        return Outcome(False, "Gmail refused this sign-in. Sign in with Google again.")
    if answer.status_code != 200:
        return Outcome(
            False, f"Gmail answered {answer.status_code}. Try again in a moment."
        )
    address = str(answer.json().get("emailAddress") or "this mailbox")
    return Outcome(True, f"Gmail reads {address}.", address)


plugin = Integration(
    id="gmail",
    name="Gmail",
    category="Email",
    source="Google, with each person's own sign-in",
    sign_in="Sign in with Google",
    does="Each person's mailbox, read and filed on contacts, and mail sent from it.",
    test=test,
    mail=mail,
)

__all__ = ["GmailProvider", "__version__", "mail", "plugin"]

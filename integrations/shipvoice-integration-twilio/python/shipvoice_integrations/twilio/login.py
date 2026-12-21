"""How the host signs in to a client's Twilio account.

Twilio takes two kinds of sign-in on its REST API, both as HTTP basic auth:
an API key (its 'SK' SID and secret) or the account's Auth token (the 'AC'
Account SID and the token). Twilio prefers API keys. A Standard key reaches
every resource except Accounts and Keys, and this package uses neither, so a
Standard key does everything this package asks; a Main key is the same as the Auth token.
A Restricted key reaches only the products it was granted. Every request to a
client's Twilio takes its pair from here, so a key and a token behave alike.
"""

from __future__ import annotations

from collections.abc import Mapping

# The connection's fields for each kind of sign-in.
API_KEY = ("api_key_sid", "api_key_secret")
AUTH_TOKEN = ("auth_token",)


def uses_api_key(values: Mapping[str, str]) -> bool:
    return all((values.get(name) or "").strip() for name in API_KEY)


def twilio_login(values: Mapping[str, str]) -> tuple[str, str]:
    """The username and password Twilio's REST API takes for this account:
    the API key's SID and secret when the connection has one, otherwise the
    Account SID and its Auth token."""
    if uses_api_key(values):
        return values["api_key_sid"].strip(), values["api_key_secret"].strip()
    return values["account_sid"].strip(), (values.get("auth_token") or "").strip()

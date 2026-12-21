"""The connect dialog's test of a client's Twilio: the account's numbers,
then one read on each part of Twilio an agent uses, so a Restricted key shows
what it was not granted.

A Standard API key cannot read the Accounts resource, so the account record
is read only for its name and status, and only when it answers.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice_integrations.twilio.login import twilio_login, uses_api_key
from shipvoice_sdk.integrations import Outcome, Reach

TIMEOUT_S = 15.0
API = "https://api.twilio.com/2010-04-01/Accounts"
# One read each, to show what the key reaches: the label, the address, and
# what fails without it. Buying a number cannot be tried without buying one,
# so its line is the search for one.
REACHES = (
    (
        "Search numbers to buy",
        "{base}/{sid}/AvailablePhoneNumbers.json",
        "Buy a number will not work.",
    ),
    (
        "SIP trunks",
        "https://trunking.twilio.com/v1/Trunks?PageSize=1",
        "Record every call on a trunk will not work.",
    ),
    (
        "Recordings",
        "{base}/{sid}/Recordings.json?PageSize=1",
        "Calls Twilio recorded will not play.",
    ),
    (
        "Verify",
        "https://verify.twilio.com/v2/Services?PageSize=1",
        "Agents cannot send or check a code.",
    ),
)


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return str(body["message"])
    return ""


def _fix(values: Mapping[str, str]) -> str:
    if uses_api_key(values):
        return (
            "Check the API key SID (SK...) and its secret, and that the key "
            "was made in this Account SID's account or one of its subaccounts."
        )
    return "Copy the Account SID and Auth token from the Twilio console's home page."


def _refused(answer: httpx.Response, values: Mapping[str, str]) -> Outcome:
    said = _said(answer)
    words = f"Twilio refused these details ({answer.status_code})"
    words += f": {said.rstrip('.')}." if said else "."
    return Outcome(False, f"{words} {_fix(values)}")


async def _reach(
    client: httpx.AsyncClient, url: str, login: tuple[str, str]
) -> bool | None:
    try:
        answer = await client.get(url, auth=login, timeout=TIMEOUT_S)
    except httpx.HTTPError:
        return None
    if answer.status_code == 200:
        return True
    if answer.status_code in (401, 403):
        return False
    return None


def _listed(names: list[str]) -> str:
    lowered = [n[0].lower() + n[1:] if n != "SIP trunks" else n for n in names]
    if len(lowered) < 2:
        return lowered[0] if lowered else ""
    return f"{', '.join(lowered[:-1])} or {lowered[-1]}"


def _numbers(count: int) -> str:
    return f"{count} {'number' if count == 1 else 'numbers'}"


async def check(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    sid = (values.get("account_sid") or "").strip()
    login = twilio_login(values)
    try:
        listed = await client.get(
            f"{API}/{sid}/IncomingPhoneNumbers.json",
            params={"PageSize": 1000},
            auth=login,
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError as error:
        return Outcome(
            False,
            f"Could not reach Twilio ({type(error).__name__}). Check the address "
            "and that this server can reach the internet, then test again.",
        )
    numbers_ok = listed.status_code == 200
    reaches = [
        Reach(
            "Your numbers",
            True if numbers_ok else False if listed.status_code in (401, 403) else None,
            "" if numbers_ok else "Numbers will not be listed or routed.",
        )
    ]
    for part, address, note in REACHES:
        ok = await _reach(client, address.format(base=API, sid=sid), login)
        reaches.append(Reach(part, ok, "" if ok is not False else note))
    if not any(r.ok for r in reaches):
        return _refused(listed, values)
    name: str | None = None
    status: str | None = None
    try:
        account = await client.get(f"{API}/{sid}.json", auth=login, timeout=TIMEOUT_S)
        if account.status_code == 200:
            data = account.json()
            name, status = data.get("friendly_name"), data.get("status")
    except httpx.HTTPError:
        pass
    if status and status != "active":
        return Outcome(False, f"Twilio says this account is {status}, not active.")
    refused = [r for r in reaches if r.ok is False]
    known = (
        f"Twilio knows this account: {name}." if name else "Twilio knows this account."
    )
    if refused:
        known += f" This key cannot reach {_listed([r.name for r in refused])}."
    count = (
        len(listed.json().get("incoming_phone_numbers") or []) if numbers_ok else None
    )
    return Outcome(
        True,
        known,
        detail=_numbers(count) if count is not None else "",
        reaches=tuple(
            Reach(f"{r.name} ({count})", r.ok, r.note)
            if r.name == "Your numbers" and count is not None
            else r
            for r in reaches
        ),
    )

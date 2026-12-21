"""Twilio as the carrier behind a client's numbers (Carrier): list, search,
quote and buy numbers, how each number's calls are trusted (Trust Hub and
Messaging, read and never written), and how its outbound calls were signed.

Twilio also does more than a carrier does, on the same account: Lookup, WhatsApp
templates, one message's status, a SIP trunk's recording and its recordings,
and Verify. The host reaches those through the same object. Every request
goes out through the client the host lends, and Twilio is asked with the API
key or Auth token from login.py.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote as url_quote

import httpx
import phonenumbers
from shipvoice.integrations.twilio.login import twilio_login
from shipvoice.sdk.integrations.carriers import (
    Bought,
    CarrierRefused,
    Number,
    Offer,
    Search,
    Signed,
    Step,
)

TIMEOUT_S = 15.0
# North American toll free prefixes. A carrier's list does not say a number's
# type, so it is read off the number.
NANP_TOLL_FREE = ("800", "833", "844", "855", "866", "877", "888")


def signed_level(raw: object) -> str | None:
    """A, B, C or "failed" from what a carrier says about a call's signature.

    Twilio writes 'TN-Validation-Passed-A' on a call it verified, or the bare
    level on one it signed; anything naming a failure is "failed".
    """
    text = str(raw or "").strip()
    if not text:
        return None
    if "fail" in text.lower():
        return "failed"
    last = text.rsplit("-", 1)[-1].upper()
    return last if last in ("A", "B", "C") else None


def country_of(number: str) -> str:
    try:
        return phonenumbers.region_code_for_number(phonenumbers.parse(number)) or ""
    except phonenumbers.NumberParseException:
        return ""


def type_of(number: str) -> str:
    digits = number.lstrip("+")
    if digits.startswith("1") and digits[1:4] in NANP_TOLL_FREE:
        return "toll_free"
    return "local"


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    errors = body.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return str(errors[0].get("detail") or errors[0].get("title") or "")
    return str(body.get("message") or "")


def _refused(name: str, answer: httpx.Response) -> CarrierRefused:
    said = _said(answer)
    return CarrierRefused(
        f"{name} refused this ({answer.status_code})"
        + (f": {said.rstrip('.')}." if said else ".")
    )


# The modes a trunk records in: not at all, or every call from answer, mixed
# or with each side on its own channel.
TRUNK_RECORDING_MODES = (
    "do-not-record",
    "record-from-answer",
    "dual-record-from-answer",
)
# How far apart our start and Twilio's may be for one call.
CALL_MATCH_SECONDS = 120
RECORDING_TIMEOUT_S = 60.0


def _twilio_time(raw: object) -> datetime | None:
    """Twilio's RFC 2822 time, as UTC."""
    if not raw:
        return None
    try:
        when = parsedate_to_datetime(str(raw))
    except (TypeError, ValueError):
        return None
    return when.astimezone(UTC).replace(tzinfo=None)


# Twilio Verify takes a service name of at most 32 characters; the code's text
# names it.
VERIFY_NAME_MAX = 32
VERIFY_FALLBACK_NAME = "Verification"

_TWILIO_TYPE = {"local": "Local", "toll_free": "TollFree", "mobile": "Mobile"}
_TWILIO_PRICE_TYPE = {"local": "local", "toll_free": "toll free", "mobile": "mobile"}
_TWILIO_REQUIREMENT = {
    "any": "Twilio needs an address on file in your account before it sells this number.",
    "local": "Twilio needs an address in this country on file before it sells this number.",
    "foreign": "Twilio needs an address outside this country on file before it sells this number.",
}
# Twilio's error codes for a purchase that needs paperwork first.
_TWILIO_PAPERWORK = {
    21631: "Twilio needs an address on file for this number. Add one in the Twilio console, then buy again.",
    21649: "Twilio needs a regulatory bundle approved for this number. Create one in the Twilio console, then buy again.",
}


@dataclass
class Twilio:
    name: str = "Twilio"
    base: str = "https://api.twilio.com/2010-04-01"
    pricing: str = "https://pricing.twilio.com/v1/PhoneNumbers/Countries"
    trust_hub: str = "https://trusthub.twilio.com/v1"
    lookups: str = "https://lookups.twilio.com/v2"
    messaging: str = "https://messaging.twilio.com/v1"
    content: str = "https://content.twilio.com/v1"
    verify: str = "https://verify.twilio.com/v2"
    trunking: str = "https://trunking.twilio.com/v1"
    _prices: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)

    def _auth(self, values: Mapping[str, str]) -> tuple[str, str]:
        return twilio_login(values)

    def _account(self, values: Mapping[str, str]) -> str:
        return f"{self.base}/Accounts/{values['account_sid'].strip()}"

    async def prices(
        self, client: httpx.AsyncClient, values: Mapping[str, str], country: str
    ) -> dict[str, tuple[str, str]]:
        """Monthly price by type for one country: {"local": ("1.15", "USD")}."""
        if country in self._prices:
            return self._prices[country]
        answer = await client.get(
            f"{self.pricing}/{country}", auth=self._auth(values), timeout=TIMEOUT_S
        )
        found: dict[str, tuple[str, str]] = {}
        if answer.status_code == 200:
            body = answer.json()
            unit = str(body.get("price_unit") or "USD").upper()
            for row in body.get("phone_number_prices") or []:
                for ours, theirs in _TWILIO_PRICE_TYPE.items():
                    if row.get("number_type") == theirs:
                        price = row.get("current_price") or row.get("base_price")
                        if price is not None:
                            found[ours] = (str(price), unit)
        self._prices[country] = found
        return found

    async def lookup(
        self, client: httpx.AsyncClient, values: Mapping[str, str], phone: str
    ) -> dict[str, Any]:
        """What Twilio Lookup v2 knows of a number: valid, its country and
        national form, and its line type and carrier. Billed per lookup."""
        answer = await client.get(
            f"{self.lookups}/PhoneNumbers/{url_quote(phone, safe='')}",
            params={"Fields": "line_type_intelligence"},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        body = answer.json()
        line = body.get("line_type_intelligence") or {}
        return {
            "phone": str(body.get("phone_number") or phone),
            "valid": bool(body.get("valid")),
            "country": body.get("country_code"),
            "national": body.get("national_format"),
            "line_type": line.get("type"),
            "carrier": line.get("carrier_name"),
        }

    async def whatsapp_templates(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> list[dict[str, Any]]:
        """The account's WhatsApp templates that Meta approved, from the
        Content API: content ID, name, language, variable names in order, and
        the text body with its {{1}} placeholders."""
        answer = await client.get(
            f"{self.content}/ContentAndApprovals",
            params={"PageSize": 500},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        out: list[dict[str, Any]] = []
        for row in answer.json().get("contents") or []:
            approval = row.get("approval_requests") or {}
            if str(approval.get("status") or "").lower() != "approved":
                continue
            variables = row.get("variables") or {}
            ordered = sorted(variables, key=lambda k: int(k) if str(k).isdigit() else 0)
            types = row.get("types") or {}
            text: dict[str, Any] = types.get("twilio/text") or next(
                iter(types.values()), {}
            )
            out.append(
                {
                    "sid": str(row.get("sid") or ""),
                    "name": str(row.get("friendly_name") or ""),
                    "language": row.get("language"),
                    "variables": [str(variables[k]) for k in ordered],
                    "body": str((text or {}).get("body") or ""),
                }
            )
        return out

    async def send_template(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        sender: str,
        to: str,
        template: str,
        variables: list[str],
    ) -> str:
        """Send an approved WhatsApp template by its content ID, with its
        variables filled in order. Returns the message SID."""
        answer = await client.post(
            f"{self._account(values)}/Messages.json",
            data={
                "From": f"whatsapp:{sender}",
                "To": f"whatsapp:{to}",
                "ContentSid": template,
                "ContentVariables": json.dumps(
                    {str(i + 1): v for i, v in enumerate(variables)}
                ),
            },
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise _refused(self.name, answer)
        return str(answer.json().get("sid") or "")

    async def send_text(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        sender: str,
        to: str,
        body: str,
    ) -> str:
        """Send one text from one of the account's numbers. Returns the
        message SID."""
        answer = await client.post(
            f"{self._account(values)}/Messages.json",
            data={"From": sender, "To": to, "Body": body},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise _refused(self.name, answer)
        return str(answer.json().get("sid") or "")

    async def message(
        self, client: httpx.AsyncClient, values: Mapping[str, str], sid: str
    ) -> dict[str, Any] | None:
        """One message's delivery status and error code, from the account's
        own Messages; never its body or numbers. None when the account has no
        message by that ID."""
        answer = await client.get(
            f"{self._account(values)}/Messages/{url_quote(sid, safe='')}.json",
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code == 404:
            return None
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        body = answer.json()
        return {"status": body.get("status"), "error_code": body.get("error_code")}

    # Recording on a SIP trunk (the founder, 2026-12-05). Twilio records a
    # trunk as a whole: every call on its numbers, from answer, or none. There
    # is no start, stop or pause for one call.

    async def trunk(
        self, client: httpx.AsyncClient, values: Mapping[str, str], sid: str
    ) -> dict[str, Any] | None:
        """A SIP trunk's name and recording mode, or None when the account
        has no trunk by that SID."""
        answer = await client.get(
            f"{self.trunking}/Trunks/{url_quote(sid, safe='')}",
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code == 404:
            return None
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        body = answer.json()
        recording = body.get("recording") or {}
        return {
            "sid": str(body.get("sid") or sid),
            "name": str(body.get("friendly_name") or body.get("domain_name") or sid),
            "mode": str(recording.get("mode") or "do-not-record"),
        }

    async def set_trunk_recording(
        self, client: httpx.AsyncClient, values: Mapping[str, str], sid: str, mode: str
    ) -> str:
        """Set a trunk's recording mode. Returns the mode Twilio now holds."""
        answer = await client.post(
            f"{self.trunking}/Trunks/{url_quote(sid, safe='')}/Recording",
            data={"Mode": mode},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201, 202):
            raise _refused(self.name, answer)
        return str(answer.json().get("mode") or mode)

    async def call_recording(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        ours: str,
        other: str | None,
        started_at: datetime,
    ) -> dict[str, Any] | None:
        """The recording Twilio made of one of our calls: the call on a trunk
        between our number and the other party that started nearest our own
        start, within two minutes. Its SID and length, or None."""
        day = started_at.strftime("%Y-%m-%d")
        candidates: list[tuple[float, str]] = []
        for params in (
            {"To": ours, "StartTime>": day},
            {"From": ours, "StartTime>": day},
        ):
            if other:
                params = {**params, ("From" if "To" in params else "To"): other}
            answer = await client.get(
                f"{self._account(values)}/Calls.json",
                params={**params, "PageSize": 50},
                auth=self._auth(values),
                timeout=TIMEOUT_S,
            )
            if answer.status_code != 200:
                raise _refused(self.name, answer)
            for row in answer.json().get("calls") or []:
                when = _twilio_time(row.get("start_time"))
                if when is None or not row.get("sid"):
                    continue
                gap = abs((when - started_at).total_seconds())
                if gap <= CALL_MATCH_SECONDS:
                    candidates.append((gap, str(row["sid"])))
        for _, call_sid in sorted(candidates):
            answer = await client.get(
                f"{self._account(values)}/Recordings.json",
                params={"CallSid": call_sid, "PageSize": 5},
                auth=self._auth(values),
                timeout=TIMEOUT_S,
            )
            if answer.status_code != 200:
                raise _refused(self.name, answer)
            for row in answer.json().get("recordings") or []:
                if row.get("sid"):
                    return {
                        "sid": str(row["sid"]),
                        "seconds": int(row.get("duration") or 0),
                        "status": str(row.get("status") or ""),
                    }
        return None

    async def recording_audio(
        self, client: httpx.AsyncClient, values: Mapping[str, str], sid: str
    ) -> bytes | None:
        """A recording's audio as MP3, or None when Twilio no longer has it."""
        answer = await client.get(
            f"{self._account(values)}/Recordings/{url_quote(sid, safe='')}.mp3",
            auth=self._auth(values),
            timeout=RECORDING_TIMEOUT_S,
            follow_redirects=True,
        )
        if answer.status_code == 404:
            return None
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        return answer.content

    async def delete_recording(
        self, client: httpx.AsyncClient, values: Mapping[str, str], sid: str
    ) -> None:
        """Delete a recording from the account. Gone already counts as done."""
        answer = await client.delete(
            f"{self._account(values)}/Recordings/{url_quote(sid, safe='')}.json",
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (204, 404):
            raise _refused(self.name, answer)

    async def verify_service(
        self, client: httpx.AsyncClient, values: Mapping[str, str], name: str
    ) -> str:
        """The account's Verify service named 'name', made on first use (the
        founder's B, 2026-12-05), so the agency sets nothing up. Its name is
        what the code's text says it is from. Returns the service SID."""
        label = name.strip()[:VERIFY_NAME_MAX] or VERIFY_FALLBACK_NAME
        answer = await client.get(
            f"{self.verify}/Services",
            params={"PageSize": 100},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        for row in answer.json().get("services") or []:
            if str(row.get("friendly_name") or "") == label and row.get("sid"):
                return str(row["sid"])
        made = await client.post(
            f"{self.verify}/Services",
            data={"FriendlyName": label},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if made.status_code not in (200, 201):
            raise _refused(self.name, made)
        return str(made.json().get("sid") or "")

    async def start_verification(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        service: str,
        to: str,
        channel: str,
    ) -> str:
        """Send a one-time code by text or voice call. Returns its status."""
        answer = await client.post(
            f"{self.verify}/Services/{url_quote(service, safe='')}/Verifications",
            data={"To": to, "Channel": channel},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            raise _refused(self.name, answer)
        return str(answer.json().get("status") or "pending")

    async def check_verification(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        service: str,
        to: str,
        code: str,
    ) -> str:
        """Check a code the person read back: 'approved', 'pending' (wrong
        code), or 'gone' when Twilio has no open code for the number (expired
        after ten minutes, already approved, or too many tries)."""
        answer = await client.post(
            f"{self.verify}/Services/{url_quote(service, safe='')}/VerificationCheck",
            data={"To": to, "Code": code},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code == 404:
            return "gone"
        if answer.status_code not in (200, 201):
            raise _refused(self.name, answer)
        return str(answer.json().get("status") or "pending")

    async def numbers(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> list[Number]:
        answer = await client.get(
            f"{self._account(values)}/IncomingPhoneNumbers.json",
            params={"PageSize": 1000},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        out: list[Number] = []
        for row in answer.json().get("incoming_phone_numbers") or []:
            number = str(row.get("phone_number") or "")
            caps = row.get("capabilities") or {}
            country = country_of(number)
            kind = type_of(number)
            price = (
                (await self.prices(client, values, country)).get(kind)
                if country
                else None
            )
            points = (
                "sip"
                if row.get("trunk_sid")
                else "webhook"
                if row.get("voice_url") or row.get("voice_application_sid")
                else "none"
            )
            out.append(
                Number(
                    number=number,
                    label=str(row.get("friendly_name") or ""),
                    country=country,
                    type=kind,
                    voice=bool(caps.get("voice")),
                    sms=bool(caps.get("sms") or caps.get("SMS")),
                    mms=bool(caps.get("mms") or caps.get("MMS")),
                    points=points,
                    monthly_price=price[0] if price else None,
                    currency=price[1] if price else None,
                    trunk=str(row.get("trunk_sid") or "") or None,
                )
            )
        return out

    async def search(
        self, client: httpx.AsyncClient, values: Mapping[str, str], query: Search
    ) -> list[Offer]:
        params: dict[str, Any] = {"PageSize": query.limit}
        if query.area_code:
            params["AreaCode"] = query.area_code
        if query.contains:
            params["Contains"] = query.contains
        if query.voice:
            params["VoiceEnabled"] = "true"
        if query.sms:
            params["SmsEnabled"] = "true"
        answer = await client.get(
            f"{self._account(values)}/AvailablePhoneNumbers/{query.country}/"
            f"{_TWILIO_TYPE[query.type]}.json",
            params=params,
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        price = (await self.prices(client, values, query.country)).get(query.type)
        out: list[Offer] = []
        for row in answer.json().get("available_phone_numbers") or []:
            caps = row.get("capabilities") or {}
            out.append(
                Offer(
                    number=str(row.get("phone_number") or ""),
                    country=query.country,
                    type=query.type,
                    locality=", ".join(
                        p for p in (row.get("locality"), row.get("region")) if p
                    ),
                    voice=bool(caps.get("voice")),
                    sms=bool(caps.get("SMS") or caps.get("sms")),
                    mms=bool(caps.get("MMS") or caps.get("mms")),
                    monthly_price=price[0] if price else None,
                    currency=price[1] if price else None,
                    requirement=_TWILIO_REQUIREMENT.get(
                        str(row.get("address_requirements") or "none"), ""
                    ),
                )
            )
        return out

    async def quote(
        self, client: httpx.AsyncClient, values: Mapping[str, str], offer: Offer
    ) -> Offer | None:
        """Today's monthly price for this number's country and type."""
        price = (await self.prices(client, values, offer.country)).get(offer.type)
        if price is None:
            return None
        return Offer(
            **{**offer.__dict__, "monthly_price": price[0], "currency": price[1]}
        )

    async def buy(
        self, client: httpx.AsyncClient, values: Mapping[str, str], offer: Offer
    ) -> Bought:
        answer = await client.post(
            f"{self._account(values)}/IncomingPhoneNumbers.json",
            data={"PhoneNumber": offer.number},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code not in (200, 201):
            try:
                code = int(answer.json().get("code") or 0)
            except (ValueError, AttributeError):
                code = 0
            if code in _TWILIO_PAPERWORK:
                raise CarrierRefused(_TWILIO_PAPERWORK[code])
            raise _refused(self.name, answer)
        body = answer.json()
        return Bought(
            number=str(body.get("phone_number") or offer.number),
            carrier_id=str(body.get("sid") or ""),
            status="active",
        )

    # Caller reputation (phase 71): read from Trust Hub, never written here.

    async def _trust(
        self, client: httpx.AsyncClient, values: Mapping[str, str], path: str
    ) -> list[dict[str, Any]]:
        answer = await client.get(
            f"{self.trust_hub}/{path}",
            params={"PageSize": 100},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        return [r for r in answer.json().get("results") or [] if isinstance(r, dict)]

    async def _number_sid(
        self, client: httpx.AsyncClient, values: Mapping[str, str], number: str
    ) -> str | None:
        answer = await client.get(
            f"{self._account(values)}/IncomingPhoneNumbers.json",
            params={"PhoneNumber": number},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        rows = answer.json().get("incoming_phone_numbers") or []
        return str(rows[0].get("sid")) if rows else None

    async def _assigned(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        kind: str,
        sid: str,
        number_sid: str,
    ) -> bool:
        rows = await self._trust(
            client, values, f"{kind}/{sid}/ChannelEndpointAssignments"
        )
        return any(r.get("channel_endpoint_sid") == number_sid for r in rows)

    async def reputation(
        self, client: httpx.AsyncClient, values: Mapping[str, str], number: str
    ) -> list[Step]:
        number_sid = await self._number_sid(client, values, number)
        profiles = sorted(
            await self._trust(client, values, "CustomerProfiles"),
            key=lambda r: _TRUST_ORDER.get(str(r.get("status")), 9),
        )
        products = await self._trust(client, values, "TrustProducts")
        profile = profiles[0] if profiles else None

        steps = [
            Step(
                "business_profile",
                "Business Profile",
                _trust_state(profile.get("status")) if profile else "missing",
                f"{TWILIO_CONSOLE}/customer-profiles",
                "Twilio vets the business behind the number: legal name, tax id, address.",
            )
        ]
        on_profile = bool(
            profile
            and number_sid
            and await self._assigned(
                client, values, "CustomerProfiles", str(profile["sid"]), number_sid
            )
        )
        steps.append(
            Step(
                "number_on_profile",
                "Number on the profile",
                "done" if on_profile else "missing",
                f"{TWILIO_CONSOLE}/customer-profiles",
                "Ties this number to the vetted business.",
            )
        )
        steps.append(
            await self._product_step(
                client,
                values,
                [p for p in products if p.get("policy_sid") == SHAKEN_STIR_POLICY],
                number_sid,
                Step(
                    "shaken_stir",
                    "SHAKEN/STIR",
                    "missing",
                    f"{TWILIO_CONSOLE}/shaken-stir",
                    "Without it Twilio signs this number's calls C, and carriers trust them least.",
                ),
            )
        )
        steps.append(
            Step(
                "voice_integrity",
                "Voice Integrity",
                "unknown",
                f"{TWILIO_CONSOLE}/voice-integrity",
                "Registers the number with the spam engines (Hiya, First Orion, TNS). "
                "Check it in Twilio: no read reports it yet.",
            )
        )
        cnam = Step(
            "cnam",
            "Caller name (CNAM)",
            "unknown",
            f"{TWILIO_CONSOLE}/cnam",
            "Shows the business name to the person called, at most 15 characters.",
        )
        if country_of(number) != "US" or type_of(number) == "toll_free":
            steps.append(
                Step(
                    cnam.id,
                    cnam.name,
                    "not_available",
                    cnam.link,
                    "Twilio offers CNAM only on US local numbers.",
                )
            )
        else:
            named = [
                p for p in products if "cnam" in str(p.get("friendly_name", "")).lower()
            ]
            steps.append(
                await self._product_step(client, values, named, number_sid, cnam)
                if named
                else cnam
            )
        steps.append(await self._texting(client, values, number, number_sid))
        return steps

    async def _messaging(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        path: str,
        key: str,
        params: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        answer = await client.get(
            f"{self.messaging}/{path}",
            params={"PageSize": 100, **(params or {})},
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        return [r for r in answer.json().get(key) or [] if isinstance(r, dict)]

    async def _texting(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        number: str,
        number_sid: str | None,
    ) -> Step:
        """US carriers filter texts (error 30034) from a local number with no
        verified A2P 10DLC campaign, and from a toll-free number that is not
        verified. Read from Messaging, never written here."""
        toll_free = type_of(number) == "toll_free"
        step = Step(
            "texting",
            "Toll-free verification" if toll_free else "A2P 10DLC campaign",
            "missing",
            f"{TWILIO_CONSOLE}/{'toll-free-verification' if toll_free else 'a2p-10dlc'}",
            "US carriers block texts from this number until it is registered, so"
            " send_sms and follow-up texts do not arrive.",
        )
        if country_of(number) != "US":
            return Step(
                step.id,
                step.name,
                "not_available",
                step.link,
                "A US rule: carriers elsewhere do not ask for it.",
            )
        if not number_sid:
            return step
        if toll_free:
            rows = await self._messaging(
                client,
                values,
                "Tollfree/Verifications",
                "verifications",
                {"TollfreePhoneNumberSid": number_sid},
            )
            states = [
                _TOLL_FREE_STATE.get(str(r.get("status")), "unknown") for r in rows
            ]
        else:
            states = []
            for service in await self._messaging(
                client, values, "Services", "services"
            ):
                sid = str(service.get("sid") or "")
                held = await self._messaging(
                    client, values, f"Services/{sid}/PhoneNumbers", "phone_numbers"
                )
                if not any(r.get("sid") == number_sid for r in held):
                    continue
                campaigns = await self._messaging(
                    client, values, f"Services/{sid}/Compliance/Usa2p", "compliance"
                )
                states += [
                    _CAMPAIGN_STATE.get(str(r.get("campaign_status")), "unknown")
                    for r in campaigns
                ]
        if not states:
            return step
        best = min(states, key=lambda s: _STEP_ORDER.get(s, 9))
        return Step(step.id, step.name, best, step.link, step.why)

    async def _product_step(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        products: list[dict[str, Any]],
        number_sid: str | None,
        missing: Step,
    ) -> Step:
        """The step as done, pending or rejected when a product holds the number."""
        for product in sorted(
            products, key=lambda r: _TRUST_ORDER.get(str(r.get("status")), 9)
        ):
            if number_sid and await self._assigned(
                client, values, "TrustProducts", str(product["sid"]), number_sid
            ):
                state = _trust_state(product.get("status"))
                return Step(
                    missing.id,
                    missing.name,
                    "pending" if state == "missing" else state,
                    missing.link,
                    missing.why,
                )
        return missing

    async def outbound(
        self,
        client: httpx.AsyncClient,
        values: Mapping[str, str],
        *,
        number: str | None = None,
        to: str | None = None,
        since: str | None = None,
        limit: int = 20,
    ) -> list[Signed] | None:
        params: dict[str, Any] = {"PageSize": max(1, min(limit, 1000))}
        if number:
            params["From"] = number
        if to:
            params["To"] = to
        if since:
            params["StartTime>"] = since
        answer = await client.get(
            f"{self._account(values)}/Calls.json",
            params=params,
            auth=self._auth(values),
            timeout=TIMEOUT_S,
        )
        if answer.status_code != 200:
            raise _refused(self.name, answer)
        out: list[Signed] = []
        for row in answer.json().get("calls") or []:
            if not str(row.get("direction") or "").startswith("outbound"):
                continue
            out.append(
                Signed(
                    to=str(row.get("to") or ""),
                    started_at=str(row.get("start_time") or ""),
                    level=signed_level(row.get("stir_verstat")),
                    status=str(row.get("status") or ""),
                    duration_s=int(row.get("duration") or 0),
                )
            )
        return out


# Trust Hub: the best status first, so an approved profile wins over a draft.
_TRUST_ORDER = {
    "twilio-approved": 0,
    "in-review": 1,
    "pending-review": 2,
    "draft": 3,
    "twilio-rejected": 4,
}
# Twilio's own SHAKEN/STIR policy, the same on every account (Twilio's docs).
SHAKEN_STIR_POLICY = "RN7a97559effdf62d00f4298208492a5ea"
TWILIO_CONSOLE = "https://console.twilio.com/us1/account/trust-hub"


_CAMPAIGN_STATE = {
    "VERIFIED": "done",
    "PENDING": "pending",
    "IN_PROGRESS": "pending",
    "FAILED": "rejected",
    "SUSPENDED": "rejected",
}
_TOLL_FREE_STATE = {
    "TWILIO_APPROVED": "done",
    "PENDING_REVIEW": "pending",
    "IN_REVIEW": "pending",
    "TWILIO_REJECTED": "rejected",
}
# The best of several: a verified campaign wins over a failed one.
_STEP_ORDER = {"done": 0, "pending": 1, "rejected": 2, "unknown": 3, "missing": 4}


def _trust_state(status: object) -> str:
    return {
        "twilio-approved": "done",
        "pending-review": "pending",
        "in-review": "pending",
        "draft": "missing",
        "twilio-rejected": "rejected",
    }.get(str(status), "unknown")

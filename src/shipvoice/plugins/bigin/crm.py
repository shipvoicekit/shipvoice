"""Zoho Bigin: the CRM side of the Bigin integration.

Moved from ShipVoice Pro's backend/services/crms.py (phase 136) with its
behaviour unchanged. A caller is a Contact found by phone; a call is a Call
record on the contact, with its summary also kept as a Note on the contact.
Bigin signs in with a Zoho Self Client: no OAuth app of ours, and no vendor
SDK (a handful of requests httpx already makes, as decision 0009 asks).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import httpx

from shipvoice.sdk.plugins import (
    CallLog,
    CrmRefused,
    Deal,
    Person,
    Pipeline,
    Session,
)

TIMEOUT_S = 10.0


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    if isinstance(body, list) and body:
        body = body[0]
    if not isinstance(body, dict):
        return ""
    # Zoho puts a refused record's reason inside it: data[0], with the field.
    rows = body.get("data")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        row = rows[0]
        said = _words(row)
        details = row.get("details")
        field = details.get("api_name") if isinstance(details, dict) else None
        if said and isinstance(field, str) and field:
            return f"{said.rstrip('.')} ({field})"
        if said:
            return said
    return _words(body)


def _words(body: dict[str, Any]) -> str:
    for key in ("message", "error_description", "error", "msg", "code"):
        value = body.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _checked(name: str, answer: httpx.Response, what: str) -> Any:
    if answer.status_code in (200, 201, 202, 204):
        if answer.status_code == 204 or not answer.content:
            return {}
        return answer.json()
    said = _said(answer)
    if answer.status_code in (401, 403):
        raise CrmRefused(
            f"{name} refused the key to {what}"
            + (f": {said.rstrip('.')}." if said else ". Check it and its permissions.")
        )
    raise CrmRefused(
        f"{name} refused to {what} ({answer.status_code})"
        + (f": {said.rstrip('.')}." if said else ".")
    )


def _named(found: Mapping[str, Any], fields: Mapping[str, str]) -> dict[str, str]:
    """The fields the agent is told, by their label, where the CRM gave them."""
    out: dict[str, str] = {}
    for key, label in fields.items():
        value = found.get(key)
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value if v)
        if isinstance(value, dict):
            value = value.get("name") or value.get("Name")
        if value:
            out[label] = str(value)
    return out


# Zoho's sign-in server for each data center. Canada's is on zohocloud.ca,
# not zoho.ca (https://www.bigin.com/developer/docs/apis/v2/multi-dc.html).
ZOHO_CLOUD = {"ca": "zohocloud.ca"}
# A Zoho access token lives an hour, and Zoho makes at most 5 a minute for a
# client: one is kept per set of values and used until 5 minutes before it
# ends, shared by every sweep and lookup of this process.
ZOHO_TOKEN_S = 3600
ZOHO_SPARE_S = 300
_zoho_tokens: dict[str, tuple[Session, float]] = {}
_zoho_locks: dict[tuple[int, str], asyncio.Lock] = {}


def zoho_accounts(dc: str) -> str:
    """The data center's sign-in server, e.g. https://accounts.zohocloud.ca."""
    return f"https://accounts.{ZOHO_CLOUD.get(dc, f'zoho.{dc}')}"


def zoho_web(app: str, dc: str) -> str:
    """Where a person opens one of Zoho's apps in that data center."""
    return f"https://{app}.{ZOHO_CLOUD.get(dc, f'zoho.{dc}')}"


def _zoho_key(dc: str, values: Mapping[str, str]) -> str:
    raw = "|".join(
        (
            dc,
            values.get("client_id", "").strip(),
            values.get("refresh_token", "").strip(),
        )
    )
    return hashlib.sha256(raw.encode()).hexdigest()


async def zoho_swap_code(
    client: httpx.AsyncClient, values: Mapping[str, str], name: str
) -> dict[str, str]:
    """The values with a Self Client's code swapped for its refresh token.

    The code from Zoho's API Console lives 10 minutes and works once, so it is
    swapped here, on Connect, and only the refresh token is kept. Values with
    no code come back as they are.
    """
    code = (values.get("code") or "").strip()
    out = {k: v for k, v in values.items() if k != "code"}
    if not code:
        return out
    dc = (values.get("data_center") or "com").strip().lstrip(".")
    answer = await client.post(
        f"{zoho_accounts(dc)}/oauth/v2/token",
        params={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": values.get("client_id", "").strip(),
            "client_secret": values.get("client_secret", "").strip(),
        },
        timeout=TIMEOUT_S,
    )
    got = _checked(name, answer, "swap the code")
    token = got.get("refresh_token") if isinstance(got, dict) else None
    if not token:
        said = got.get("error") if isinstance(got, dict) else ""
        raise CrmRefused(
            f"Zoho did not accept the code ({said or 'no token came back'}). A code"
            " lives 10 minutes and works once: generate a new one in the API Console,"
            " check the data center, and press Connect within 10 minutes."
        )
    out["refresh_token"] = str(token)
    return out


def forget_zoho_token(values: Mapping[str, str]) -> None:
    """Drop the kept token, so the next open asks Zoho for a new one."""
    dc = (values.get("data_center") or "com").strip().lstrip(".")
    _zoho_tokens.pop(_zoho_key(dc, values), None)


async def zoho_session(
    client: httpx.AsyncClient, values: Mapping[str, str], name: str
) -> Session:
    """A Zoho token for a self client's values, kept until it nearly ends."""
    dc = (values.get("data_center") or "com").strip().lstrip(".")
    key = _zoho_key(dc, values)
    kept = _zoho_tokens.get(key)
    if kept and kept[1] > time.monotonic():
        return kept[0]
    lock = _zoho_locks.setdefault((id(asyncio.get_running_loop()), key), asyncio.Lock())
    async with lock:
        kept = _zoho_tokens.get(key)
        if kept and kept[1] > time.monotonic():
            return kept[0]
        answer = await client.post(
            f"{zoho_accounts(dc)}/oauth/v2/token",
            params={
                "grant_type": "refresh_token",
                "refresh_token": values.get("refresh_token", "").strip(),
                "client_id": values.get("client_id", "").strip(),
                "client_secret": values.get("client_secret", "").strip(),
            },
            timeout=TIMEOUT_S,
        )
        got = _checked(name, answer, "renew its token")
        if "access_token" not in got:
            raise CrmRefused(
                f"Zoho refused the refresh token: {got.get('error') or 'no token came back'}."
            )
        opened = Session(
            token=str(got["access_token"]),
            # Zoho names the API's address; every data center's is zohoapis.<dc>.
            base=str(got.get("api_domain") or f"https://www.zohoapis.{dc}"),
            extra={"dc": dc},
        )
        life = got.get("expires_in")
        seconds = life if isinstance(life, int) and life > 0 else ZOHO_TOKEN_S
        _zoho_tokens[key] = (opened, time.monotonic() + seconds - ZOHO_SPARE_S)
        return opened


DEAL_FIELDS = (
    "Deal_Name,Stage,Sub_Pipeline,Layout,Amount,Contact_Name,Closing_Date,Modified_Time,"
    "Modified_By,Created_Time"
)
# 200 deals a page: 40,000 deals at most a read.
DEAL_PAGES = 200
# Bigin's default pipeline makes a deal's Closing_Date mandatory. A deal an
# agent opens is due this many days on; the team moves it as the matter goes.
CLOSING_DAYS = 30


def _closing_date() -> str:
    return (datetime.now(UTC) + timedelta(days=CLOSING_DAYS)).date().isoformat()


def _values(field_: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [v for v in field_.get("pick_list_values") or [] if isinstance(v, Mapping)]


def _shown(value: Mapping[str, Any]) -> str:
    return str(value.get("display_value") or value.get("actual_value") or "")


def _pipeline(layout: Mapping[str, Any]) -> Pipeline:
    """A Bigin layout as a team pipeline: each Sub_Pipeline value with the
    Stage values its map allows, or every stage when it maps none."""
    fields = [
        f
        for section in layout.get("sections") or []
        for f in section.get("fields") or []
        if isinstance(f, Mapping)
    ]
    by_name = {str(f.get("api_name")): f for f in fields}
    every = tuple(_shown(v) for v in _values(by_name.get("Stage") or {}))
    subs: list[tuple[str, tuple[str, ...]]] = []
    for value in _values(by_name.get("Sub_Pipeline") or {}):
        stages = every
        for mapped in value.get("maps") or []:
            if isinstance(mapped, Mapping) and mapped.get("api_name") == "Stage":
                stages = tuple(_shown(v) for v in _values(mapped))
        subs.append((_shown(value), stages))
    return Pipeline(
        external_id=str(layout["id"]),
        name=str(layout.get("display_label") or layout.get("name") or "Pipeline"),
        subs=tuple(subs),
    )


def _lookup(value: Any) -> tuple[str | None, str | None]:
    if isinstance(value, Mapping):
        found = value.get("id")
        return (str(found) if found else None), (
            str(value.get("name")) if value.get("name") else None
        )
    return None, None


def _deal(row: Mapping[str, Any]) -> Deal:
    pipeline, _ = _lookup(row.get("Layout") or row.get("Pipeline"))
    contact, contact_name = _lookup(row.get("Contact_Name"))
    amount = row.get("Amount")
    modified = row.get("Modified_Time")
    created = row.get("Created_Time")
    return Deal(
        external_id=str(row["id"]),
        name=str(row.get("Deal_Name") or "Deal"),
        pipeline=pipeline,
        sub_pipeline=str(row["Sub_Pipeline"]) if row.get("Sub_Pipeline") else None,
        stage=str(row.get("Stage") or ""),
        amount=float(amount) if isinstance(amount, int | float) else None,
        contact=contact,
        contact_name=contact_name,
        closing_date=str(row["Closing_Date"]) if row.get("Closing_Date") else None,
        modified_at=datetime.fromisoformat(modified) if modified else None,
        modified_by=_lookup(row.get("Modified_By"))[1],
        created_at=datetime.fromisoformat(created) if created else None,
    )


def _record_ok(name: str, body: Mapping[str, Any], what: str) -> None:
    """Bigin answers a write with each record's own status, even on a 200."""
    for record in body.get("data") or []:
        if isinstance(record, Mapping) and record.get("status") == "error":
            said = str(record.get("message") or record.get("code") or "")
            raise CrmRefused(
                f"{name} refused to {what}"
                + (f": {said.rstrip('.')}." if said else ".")
            )


WATCHED = (
    "Contacts.create",
    "Contacts.edit",
    "Contacts.delete",
    "Pipelines.create",
    "Pipelines.edit",
    "Pipelines.delete",
)
CONTACT_FIELDS = "First_Name,Last_Name,Email,Mobile,Phone,Tag,Modified_Time"


class BiginCrm:
    """Zoho Bigin: the same self client values as Zoho CRM, its own /bigin/v2
    API. A caller is a Contact found by phone; a call is a Call record on the
    contact, with its summary also kept as a Note on the contact."""

    name = "Bigin"
    FIELDS: ClassVar[dict[str, str]] = {
        "First_Name": "First name",
        "Last_Name": "Last name",
        "Email": "Email",
        "Account_Name": "Company",
    }

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        opened = await zoho_session(client, values, self.name)
        # The one pipeline the client keeps in step, when it picked one.
        picked = values.get("pipeline", "").strip()
        if not picked:
            return opened
        return replace(opened, extra={**opened.extra, "pipeline": picked})

    @staticmethod
    def _kept(s: Session, pipeline: str | None) -> bool:
        picked = s.extra.get("pipeline")
        return not picked or pipeline == picked

    def _h(self, s: Session) -> dict[str, str]:
        return {"Authorization": f"Zoho-oauthtoken {s.token}"}

    def _url(self, s: Session, path: str) -> str:
        return f"{s.base}/bigin/v2/{path}"

    async def _find(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> dict[str, Any] | None:
        # Bigin's phone search looks in every phone field of a contact.
        answer = await client.get(
            self._url(s, "Contacts/search"),
            params={"phone": phone},
            headers=self._h(s),
            timeout=timeout,
        )
        data = _checked(self.name, answer, "search contacts").get("data") or []
        return data[0] if data else None

    async def find_or_create(
        self, client: httpx.AsyncClient, s: Session, phone: str
    ) -> str:
        found = await self._find(client, s, phone, TIMEOUT_S)
        if found:
            return str(found["id"])
        # Last_Name is the one field Bigin requires; Mobile holds the number.
        answer = await client.post(
            self._url(s, "Contacts"),
            json={"data": [{"Last_Name": phone, "Mobile": phone}]},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        body = _checked(self.name, answer, "create contacts")
        _record_ok(self.name, body, "create contacts")
        return str(body["data"][0]["details"]["id"])

    async def log_call(
        self, client: httpx.AsyncClient, s: Session, contact: str, log: CallLog
    ) -> str:
        seconds = log.duration_ms // 1000
        answer = await client.post(
            self._url(s, "Calls"),
            json={
                "data": [
                    {
                        "Subject": log.title,
                        "Call_Type": "Inbound" if log.inbound else "Outbound",
                        "Call_Start_Time": log.at.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
                        # Bigin's own sample writes a duration as mm:ss.
                        "Call_Duration": f"{seconds // 60:02d}:{seconds % 60:02d}",
                        "Description": log.body,
                        "Contact_Name": {"id": contact},
                    }
                ]
            },
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        body = _checked(self.name, answer, "create calls")
        _record_ok(self.name, body, "create calls")
        logged = str(body["data"][0]["details"]["id"])
        note = await client.post(
            self._url(s, f"Contacts/{contact}/Notes"),
            json={
                "data": [
                    {
                        "Note_Title": log.title,
                        "Note_Content": log.body,
                        "Parent_Id": contact,
                        "se_module": "Contacts",
                    }
                ]
            },
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _record_ok(self.name, _checked(self.name, note, "add notes"), "add notes")
        return logged

    async def caller(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> dict[str, str] | None:
        found = await self._find(client, s, phone, timeout)
        return _named(found, self.FIELDS) or None if found else None

    def contact_url(self, s: Session, contact: str) -> str | None:
        # A Bigin page's address carries the org's id, which the API calls
        # here never read.
        return None

    async def find_contact(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> str | None:
        """The caller's Contact id, found by phone, or None. Never creates one."""
        found = await self._find(client, s, phone, timeout)
        return str(found["id"]) if found else None

    # Pipelines and deals (the founder, 2026-12-08). A team pipeline is a
    # layout of Bigin's Pipelines module; its Sub_Pipeline picklist maps each
    # sub-pipeline to its own Stage values.

    async def pipelines(self, client: httpx.AsyncClient, s: Session) -> list[Pipeline]:
        """The team pipelines kept in step: the one picked, or every one."""
        found = await self.every_pipeline(client, s)
        return [p for p in found if self._kept(s, p.external_id)]

    async def every_pipeline(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[Pipeline]:
        """Every team pipeline in Bigin, picked or not."""
        answer = await client.get(
            self._url(s, "settings/layouts"),
            params={"module": "Pipelines"},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        layouts = _checked(self.name, answer, "read pipelines").get("layouts") or []
        return [_pipeline(layout) for layout in layouts if layout.get("id")]

    async def deals(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[Deal]:
        """Every deal, or those changed since a moment, page by page."""
        headers = self._h(s)
        if since is not None:
            headers["If-Modified-Since"] = since.astimezone(UTC).strftime(
                "%Y-%m-%dT%H:%M:%S+00:00"
            )
        out: list[Deal] = []
        params: dict[str, str] = {"fields": DEAL_FIELDS, "per_page": "200"}
        for _ in range(DEAL_PAGES):
            answer = await client.get(
                self._url(s, "Pipelines"),
                params=params,
                headers=headers,
                timeout=TIMEOUT_S,
            )
            if answer.status_code == 304:
                break
            body = _checked(self.name, answer, "read deals")
            out += [
                deal
                for deal in (
                    _deal(row) for row in body.get("data") or [] if row.get("id")
                )
                if self._kept(s, deal.pipeline)
            ]
            info = body.get("info") or {}
            if not info.get("more_records"):
                break
            # Past 2,000 records Bigin pages by token, not by number.
            token = info.get("next_page_token")
            page = int(info.get("page") or 1) + 1
            params = {"fields": DEAL_FIELDS, "per_page": "200"}
            if token:
                params["page_token"] = str(token)
            else:
                params["page"] = str(page)
        return out

    async def move_deal(
        self,
        client: httpx.AsyncClient,
        s: Session,
        deal: str,
        *,
        stage: str,
        sub_pipeline: str | None,
    ) -> None:
        row: dict[str, Any] = {"id": deal, "Stage": stage}
        if sub_pipeline:
            row["Sub_Pipeline"] = sub_pipeline
        answer = await client.put(
            self._url(s, "Pipelines"),
            json={"data": [row]},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _record_ok(self.name, _checked(self.name, answer, "move deals"), "move deals")

    async def create_deal(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        name: str,
        contact: str,
        pipeline: str,
        sub_pipeline: str,
        stage: str,
    ) -> str:
        answer = await client.post(
            self._url(s, "Pipelines"),
            json={
                "data": [
                    {
                        "Deal_Name": name,
                        "Pipeline": {"id": pipeline},
                        "Sub_Pipeline": sub_pipeline,
                        "Stage": stage,
                        "Contact_Name": {"id": contact},
                        "Closing_Date": _closing_date(),
                    }
                ]
            },
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        body = _checked(self.name, answer, "create deals")
        _record_ok(self.name, body, "create deals")
        return str(body["data"][0]["details"]["id"])

    async def update_contact(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        fields: Mapping[str, str],
    ) -> None:
        """Write the given fields (First_Name, Last_Name, Email) on a contact."""
        answer = await client.put(
            self._url(s, "Contacts"),
            json={"data": [{"id": contact, **fields}]},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _record_ok(
            self.name, _checked(self.name, answer, "update contacts"), "update contacts"
        )

    async def create_task(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        contact: str,
        subject: str,
        due_date: str | None,
        description: str | None,
    ) -> str:
        """A task for the team on the caller's contact. Its id."""
        row: dict[str, Any] = {
            "Subject": subject,
            "Related_To": {"id": contact},
            "$related_module": "Contacts",
            "Status": "Not Started",
        }
        if due_date:
            row["Due_Date"] = due_date
        if description:
            row["Description"] = description
        answer = await client.post(
            self._url(s, "Tasks"),
            json={"data": [row]},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        body = _checked(self.name, answer, "create tasks")
        _record_ok(self.name, body, "create tasks")
        return str(body["data"][0]["details"]["id"])

    # New-contact alerts (the founder, 2026-12-08): a channel Bigin keeps for
    # a day at most, renewed before it ends.

    async def watch(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        channel_id: str,
        notify_url: str,
        token: str,
        until: datetime,
        renew: bool = False,
    ) -> None:
        """Start, or with renew stretch, the channel for new contacts."""
        item = {
            "channel_id": channel_id,
            # New contacts start follow-up; every change to a contact or
            # deal reaches its linked board (phase 132b).
            "events": list(WATCHED),
            "notify_url": notify_url,
            "token": token,
            "channel_expiry": until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        }
        tries = (client.patch, client.post) if renew else (client.post,)
        refused = ""
        for send in tries:
            answer = await send(
                self._url(s, "actions/watch"),
                json={"watch": [item]},
                headers=self._h(s),
                timeout=TIMEOUT_S,
            )
            if answer.status_code == 401 and "SCOPE_MISMATCH" in answer.text:
                raise CrmRefused(
                    f"The {self.name} code was made without the scope"
                    " ZohoBigin.notifications.ALL. Make a new code with it and"
                    " connect again."
                )
            body = _checked(self.name, answer, "send new-contact alerts")
            (result,) = body.get("watch") or [{}]
            if str(result.get("status") or "").lower() == "success":
                return
            refused = str(result.get("message") or result.get("code") or "")
        raise CrmRefused(
            f"{self.name} refused to send new-contact alerts"
            + (f": {refused.rstrip('.')}." if refused else ".")
        )

    async def unwatch(
        self, client: httpx.AsyncClient, s: Session, channel_id: str
    ) -> None:
        answer = await client.delete(
            self._url(s, "actions/watch"),
            params={"channel_ids": channel_id},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _checked(self.name, answer, "stop new-contact alerts")

    # A person found or written to by email (the founder, 2026-12-15: an
    # outbound campaign shows in Bigin, not only calls).

    async def find_by_email(
        self, client: httpx.AsyncClient, s: Session, email: str
    ) -> str | None:
        """The Contact with this email, or None. Never creates one."""
        answer = await client.get(
            self._url(s, "Contacts/search"),
            params={"email": email},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        # No match is 204, with no body: read as no data.
        data = _checked(self.name, answer, "search contacts").get("data") or []
        return str(data[0]["id"]) if data else None

    async def create_person(
        self, client: httpx.AsyncClient, s: Session, fields: Mapping[str, str]
    ) -> str:
        """A new Contact from its fields (Last_Name, which Bigin requires,
        First_Name, Email, Title, Description). Its id."""
        answer = await client.post(
            self._url(s, "Contacts"),
            json={"data": [dict(fields)]},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        body = _checked(self.name, answer, "create contacts")
        _record_ok(self.name, body, "create contacts")
        return str(body["data"][0]["details"]["id"])

    async def add_note(
        self, client: httpx.AsyncClient, s: Session, contact: str, title: str, body: str
    ) -> None:
        """A Note on the Contact's timeline."""
        answer = await client.post(
            self._url(s, f"Contacts/{contact}/Notes"),
            json={
                "data": [
                    {
                        "Note_Title": title[:120],
                        "Note_Content": body[:4000],
                        "Parent_Id": contact,
                        "se_module": "Contacts",
                    }
                ]
            },
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _checked(self.name, answer, "add notes")

    # Two ways (phase 132b): contacts read when changed or by id, written
    # field by field, tagged and untagged; deals deleted and read as deleted.

    async def contacts_changed(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[dict[str, Any]]:
        """Contacts changed since a moment, or every one, page by page."""
        headers = self._h(s)
        if since is not None:
            headers["If-Modified-Since"] = since.astimezone(UTC).strftime(
                "%Y-%m-%dT%H:%M:%S+00:00"
            )
        out: list[dict[str, Any]] = []
        params: dict[str, str] = {"fields": CONTACT_FIELDS, "per_page": "200"}
        for _ in range(DEAL_PAGES):
            answer = await client.get(
                self._url(s, "Contacts"),
                params=params,
                headers=headers,
                timeout=TIMEOUT_S,
            )
            if answer.status_code in (204, 304):
                break
            body = _checked(self.name, answer, "read contacts")
            out += [dict(r) for r in body.get("data") or [] if r.get("id")]
            info = body.get("info") or {}
            if not info.get("more_records"):
                break
            token = info.get("next_page_token")
            params = {"fields": CONTACT_FIELDS, "per_page": "200"}
            if token:
                params["page_token"] = str(token)
            else:
                params["page"] = str(int(info.get("page") or 1) + 1)
        return out

    async def contacts_by_ids(
        self, client: httpx.AsyncClient, s: Session, ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Contacts by id, a hundred at a time. An id Bigin no longer has is
        left out."""
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 100):
            answer = await client.get(
                self._url(s, "Contacts"),
                params={
                    "ids": ",".join(ids[start : start + 100]),
                    "fields": CONTACT_FIELDS,
                },
                headers=self._h(s),
                timeout=TIMEOUT_S,
            )
            if answer.status_code == 204:
                continue
            body = _checked(self.name, answer, "read contacts")
            for row in body.get("data") or []:
                if row.get("id"):
                    out[str(row["id"])] = dict(row)
        return out

    async def tag(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        *,
        add: list[str],
        remove: list[str],
    ) -> None:
        if add:
            answer = await client.post(
                self._url(s, "Contacts/actions/add_tags"),
                json={"tags": [{"name": n} for n in add], "ids": [contact]},
                headers=self._h(s),
                timeout=TIMEOUT_S,
            )
            _checked(self.name, answer, "add tags")
        if remove:
            answer = await client.post(
                self._url(s, "Contacts/actions/remove_tags"),
                params={"ids": contact, "tag_names": ",".join(remove)},
                headers=self._h(s),
                timeout=TIMEOUT_S,
            )
            _checked(self.name, answer, "remove tags")

    def person(self, row: Mapping[str, Any]) -> Person:
        """A Bigin contact as the host's two-way sync compares it."""
        name = " ".join(
            str(row.get(k) or "").strip() for k in ("First_Name", "Last_Name")
        ).strip()
        phone = str(row.get("Mobile") or row.get("Phone") or "").strip()
        modified = row.get("Modified_Time")
        try:
            at = datetime.fromisoformat(str(modified)) if modified else None
        except ValueError:
            at = None
        return Person(
            name=name or None,
            email=str(row.get("Email") or "").strip().lower() or None,
            phone=phone or None,
            tags=tuple(
                sorted(
                    str(t.get("name"))
                    for t in row.get("Tag") or []
                    if isinstance(t, Mapping) and t.get("name")
                )
            ),
            at=at,
        )

    def person_fields(self, changes: Mapping[str, Any]) -> dict[str, str]:
        """The fields a change writes on a Bigin contact. Bigin requires a
        last name, so a one-word name is the last name."""
        fields: dict[str, str] = {}
        if "name" in changes:
            name = str(changes["name"] or "").strip()
            first, _, last = name.rpartition(" ")
            if name:
                fields["First_Name"], fields["Last_Name"] = first, last
        if "email" in changes:
            fields["Email"] = str(changes["email"] or "")
        if changes.get("phone"):
            fields["Mobile"] = str(changes["phone"])
        return fields

    async def delete_deal(
        self, client: httpx.AsyncClient, s: Session, deal: str
    ) -> None:
        answer = await client.delete(
            self._url(s, "Pipelines"),
            params={"ids": deal, "wf_trigger": "false"},
            headers=self._h(s),
            timeout=TIMEOUT_S,
        )
        _checked(self.name, answer, "delete deals")

    async def deleted_deals(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[str]:
        """Deals deleted since a moment, by id. Empty when Bigin does not
        say: the next full read finds them gone instead."""
        headers = self._h(s)
        if since is not None:
            headers["If-Modified-Since"] = since.astimezone(UTC).strftime(
                "%Y-%m-%dT%H:%M:%S+00:00"
            )
        answer = await client.get(
            self._url(s, "Pipelines/deleted"),
            params={"type": "all", "per_page": "200"},
            headers=headers,
            timeout=TIMEOUT_S,
        )
        if answer.status_code in (204, 304) or answer.status_code >= 400:
            return []
        try:
            body = answer.json()
        except ValueError:
            return []
        return [str(r["id"]) for r in body.get("data") or [] if r.get("id")]

    async def contact(
        self, client: httpx.AsyncClient, s: Session, contact: str
    ) -> dict[str, Any] | None:
        """One contact by id: its name and the number to call, or None."""
        answer = await client.get(
            self._url(s, f"Contacts/{contact}"), headers=self._h(s), timeout=TIMEOUT_S
        )
        (found,) = _checked(self.name, answer, "read contacts").get("data") or [None]
        return dict(found) if isinstance(found, Mapping) else None

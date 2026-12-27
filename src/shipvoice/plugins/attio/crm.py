"""Attio's REST API v2, as the host's CRM capabilities ask for it.

Moved from ShipVoice Pro's backend/services/attio/client.py (clean-Core step
5). People are the CRM's contacts; one list on people with a status
attribute is a pipeline, its statuses the stages and its entries the deals.
A person's company is found or made from their email's domain. Every call
carries a 10 second timeout; a 429 is retried after its Retry-After, at most
twice; anything else Attio refuses is raised with its own words.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx

from shipvoice.sdk.plugins import (
    CallLog,
    CrmRefused,
    Deal,
    Person,
    Pipeline,
    Session,
)

BASE = "https://api.attio.com/v2"
APP = "https://app.attio.com"
TIMEOUT_S = 10.0
RETRIES = 2
MOST_WAIT_S = 5.0
# Records read in one query, and the most pages of a list read in a round.
PAGE = 500
MOST_PAGES = 20
# The connection value naming the picked list (the page's setting).
PIPELINE = "pipeline"
# Mail hosts that are not a company: their domain is never sent as one.
FREE_MAIL = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "hotmail.com",
        "outlook.com",
        "live.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
    }
)
# A raw person row carries the workspace's tags attribute under this key, so
# person(row) can read the tags without another call.
TAGS_KEY = "_tags_slug"


class AttioRefused(CrmRefused):
    """Attio answered with an error: its status and its own message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message or f"Attio refused it ({status}).")
        self.status = status


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return str(body["message"])
    return ""


def _wait(answer: httpx.Response) -> float:
    try:
        return min(float(answer.headers.get("Retry-After") or 1), MOST_WAIT_S)
    except ValueError:
        # Attio sends an HTTP date, usually the next second.
        return 1.0


def _first(values: Mapping[str, Any], slug: str) -> dict[str, Any]:
    found = values.get(slug) or []
    return found[0] if found and isinstance(found[0], dict) else {}


def when(text: Any) -> datetime | None:
    if not text:
        return None
    try:
        # Attio writes nanoseconds; Python reads microseconds.
        cut = re.sub(r"(\.\d{6})\d*", r"\1", str(text)).replace("Z", "+00:00")
        return datetime.fromisoformat(cut)
    except ValueError:
        return None


def domain_of(email: str) -> str | None:
    host = email.rpartition("@")[2].strip().lower()
    return host if host and "." in host and host not in FREE_MAIL else None


def _record_id(row: Mapping[str, Any]) -> str:
    return str((row.get("id") or {}).get("record_id") or "")


def _name_value(name: str) -> list[dict[str, str]]:
    name = name.strip()
    if not name:
        return []
    first, _, last = name.partition(" ")
    return [{"first_name": first, "last_name": last, "full_name": name}]


# Per workspace, read once: the tags attribute and each list's status slug.
_tags: dict[str, str] = {}
_statuses: dict[tuple[str, str], str] = {}


def _key(s: Session) -> str:
    return hashlib.sha256(s.token.encode()).hexdigest()[:16]


class AttioCrm:
    name = "Attio"
    # Attio cannot list the entries changed since a time, so every read of
    # deals is the whole list: a card whose entry is not in it was deleted.
    full_deals = True
    # Every contact with an email goes over, not only those with a deal, and
    # every touch is a note on the person (what Pro's Attio sync did).
    sends_contacts = True
    notes_touches = True

    # Calls.

    async def _call(
        self,
        client: httpx.AsyncClient,
        s: Session,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        timeout: float = TIMEOUT_S,
    ) -> Any:
        answer = None
        for attempt in range(RETRIES + 1):
            answer = await client.request(
                method,
                BASE + path,
                headers={"Authorization": f"Bearer {s.token}"},
                params=params,
                json=body,
                timeout=timeout,
            )
            if answer.status_code == 429 and attempt < RETRIES:
                await asyncio.sleep(_wait(answer))
                continue
            break
        assert answer is not None
        if answer.status_code >= 400:
            raise AttioRefused(answer.status_code, _said(answer))
        if not answer.content:
            return {}
        return answer.json()

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        token = str(values.get("token") or "").strip()
        if not token:
            raise CrmRefused("Paste an Attio access token, then try again.")
        return Session(
            token=token, base=BASE, extra={PIPELINE: values.get(PIPELINE, "")}
        )

    async def workspace(self, client: httpx.AsyncClient, s: Session) -> str:
        """The workspace the token belongs to, by name."""
        me = await self._call(client, s, "GET", "/self")
        if not me.get("active"):
            raise AttioRefused(401, "This access token is not active.")
        return str(me.get("workspace_name") or "")

    # A caller and their calls.

    async def find_contact(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> str | None:
        found = await self._by_phone(client, s, phone, timeout)
        return _record_id(found) if found else None

    async def _by_phone(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> dict[str, Any] | None:
        found = await self._call(
            client,
            s,
            "POST",
            "/objects/people/records/query",
            body={
                "filter": {"phone_numbers": {"original_phone_number": phone}},
                "limit": 1,
            },
            timeout=timeout,
        )
        rows = found.get("data") or []
        return rows[0] if rows else None

    async def caller(
        self, client: httpx.AsyncClient, s: Session, phone: str, timeout: float
    ) -> dict[str, str] | None:
        found = await self._by_phone(client, s, phone, timeout)
        if found is None:
            return None
        seen = self.person(found)
        out = {"name": seen.name or "", "email": seen.email or ""}
        return {k: v for k, v in out.items() if v} or None

    async def find_or_create(
        self, client: httpx.AsyncClient, s: Session, phone: str
    ) -> str:
        found = await self.find_contact(client, s, phone, TIMEOUT_S)
        if found:
            return found
        return await self.create_person(client, s, {"phone": phone})

    async def add_note(
        self, client: httpx.AsyncClient, s: Session, contact: str, title: str, body: str
    ) -> str:
        made = await self._call(
            client,
            s,
            "POST",
            "/notes",
            body={
                "data": {
                    "parent_object": "people",
                    "parent_record_id": contact,
                    "title": title,
                    "format": "plaintext",
                    "content": body,
                }
            },
        )
        return str(((made.get("data") or {}).get("id") or {}).get("note_id") or "")

    async def keep_note(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        note: str | None,
        title: str,
        body: str,
    ) -> str:
        if note:
            data = {"title": title, "format": "plaintext", "content": body}
            try:
                await self._call(
                    client, s, "PATCH", f"/notes/{note}", body={"data": data}
                )
                return note
            except AttioRefused as refused:
                if refused.status != 404:
                    raise
        return await self.add_note(client, s, contact, title, body)

    async def log_call(
        self, client: httpx.AsyncClient, s: Session, contact: str, log: CallLog
    ) -> str:
        """A call is a note on the person: Attio has no call record to write."""
        minutes, seconds = divmod(max(log.duration_ms, 0) // 1000, 60)
        way = "from" if log.inbound else "to"
        number = log.from_number if log.inbound else log.to_number
        lines = [
            f"{log.title} {way} {number}, {minutes}m {seconds:02d}s,"
            f" {log.at.strftime('%b %d, %Y %H:%M UTC')}.",
            log.body,
            "From ShipVoice.",
        ]
        return await self.add_note(
            client, s, contact, log.title, "\n".join(x for x in lines if x)
        )

    def contact_url(self, s: Session, contact: str) -> str | None:
        return f"{APP}/people/{contact}"

    # Lists as pipelines.

    async def pipelines(self, client: httpx.AsyncClient, s: Session) -> list[Pipeline]:
        """The picked list, as the one pipeline kept in step; none until one
        is picked."""
        picked = s.extra.get(PIPELINE) or ""
        if not picked:
            return []
        return [
            p for p in await self.every_pipeline(client, s) if p.external_id == picked
        ]

    async def every_pipeline(
        self, client: httpx.AsyncClient, s: Session
    ) -> list[Pipeline]:
        """Each list on people with a status attribute, its statuses in order.
        A list has no sub-pipelines, so its one sub-pipeline is itself."""
        found: list[Pipeline] = []
        for item in (await self._call(client, s, "GET", "/lists")).get("data") or []:
            list_id = str((item.get("id") or {}).get("list_id") or "")
            if not list_id or "people" not in (item.get("parent_object") or []):
                continue
            slug = await self._status(client, s, list_id)
            if not slug:
                continue
            stages = await self._call(
                client, s, "GET", f"/lists/{list_id}/attributes/{slug}/statuses"
            )
            titles = tuple(
                str(x.get("title"))
                for x in stages.get("data") or []
                if not x.get("is_archived") and x.get("title")
            )
            name = str(item.get("name") or "")
            found.append(Pipeline(list_id, name, ((list_id, titles),)))
        return found

    async def _status(
        self, client: httpx.AsyncClient, s: Session, list_id: str
    ) -> str | None:
        """The slug of the list's status attribute, read once."""
        key = (_key(s), list_id)
        if key not in _statuses:
            attributes = await self._call(
                client, s, "GET", f"/lists/{list_id}/attributes"
            )
            slug = next(
                (
                    str(a.get("api_slug") or "")
                    for a in attributes.get("data") or []
                    if a.get("type") == "status" and not a.get("is_archived")
                ),
                "",
            )
            if not slug:
                return None
            _statuses[key] = slug
        return _statuses[key]

    async def deals(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[Deal]:
        """Every entry of the picked list ('since' cannot narrow it in Attio)."""
        list_id = s.extra.get(PIPELINE) or ""
        if not list_id:
            return []
        slug = await self._status(client, s, list_id)
        if not slug:
            return []
        out: list[Deal] = []
        for page in range(MOST_PAGES):
            found = await self._call(
                client,
                s,
                "POST",
                f"/lists/{list_id}/entries/query",
                body={"limit": PAGE, "offset": page * PAGE},
            )
            rows = found.get("data") or []
            for row in rows:
                entry = str((row.get("id") or {}).get("entry_id") or "")
                person = str(row.get("parent_record_id") or "")
                status = _first(row.get("entry_values") or {}, slug)
                title = str((status.get("status") or {}).get("title") or "")
                if entry and person and title:
                    out.append(
                        Deal(
                            external_id=entry,
                            name="",
                            pipeline=list_id,
                            sub_pipeline=list_id,
                            stage=title,
                            contact=person,
                            modified_at=when(status.get("active_from")),
                        )
                    )
            if len(rows) < PAGE:
                break
        return out

    async def deleted_deals(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[str]:
        # Deletions show as entries missing from a whole read (full_deals).
        return []

    async def move_deal(
        self,
        client: httpx.AsyncClient,
        s: Session,
        deal: str,
        *,
        stage: str,
        sub_pipeline: str | None,
    ) -> None:
        list_id = sub_pipeline or s.extra.get(PIPELINE) or ""
        slug = await self._status(client, s, list_id)
        if not slug:
            raise CrmRefused("That Attio list has no status to move the entry to.")
        await self._call(
            client,
            s,
            "PATCH",
            f"/lists/{list_id}/entries/{deal}",
            body={"data": {"entry_values": {slug: stage}}},
        )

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
        """The person's entry in the list, at this stage. The entry's id."""
        list_id = sub_pipeline or pipeline
        slug = await self._status(client, s, list_id)
        if not slug:
            raise CrmRefused("That Attio list has no status to put the entry at.")
        made = await self._call(
            client,
            s,
            "PUT",
            f"/lists/{list_id}/entries",
            body={
                "data": {
                    "parent_record_id": contact,
                    "parent_object": "people",
                    "entry_values": {slug: stage},
                }
            },
        )
        return str(((made.get("data") or {}).get("id") or {}).get("entry_id") or "")

    async def delete_deal(
        self, client: httpx.AsyncClient, s: Session, deal: str
    ) -> None:
        list_id = s.extra.get(PIPELINE) or ""
        try:
            await self._call(client, s, "DELETE", f"/lists/{list_id}/entries/{deal}")
        except AttioRefused as refused:
            if refused.status != 404:
                raise

    # People, both ways.

    async def _tags_slug(self, client: httpx.AsyncClient, s: Session) -> str:
        """The multi-select 'Tags' attribute on people: the workspace's own
        when it has one, else made here. Read once per workspace."""
        key = _key(s)
        if key in _tags:
            return _tags[key]
        found = await self._call(client, s, "GET", "/objects/people/attributes")
        for item in found.get("data") or []:
            if (
                str(item.get("title") or "").strip().lower() == "tags"
                and item.get("type") == "select"
                and item.get("is_multiselect")
                and not item.get("is_archived")
            ):
                _tags[key] = str(item.get("api_slug") or "")
                return _tags[key]
        slugs = {str(i.get("api_slug") or "") for i in found.get("data") or []}
        slug = "tags" if "tags" not in slugs else "shipvoice_tags"
        await self._call(
            client,
            s,
            "POST",
            "/objects/people/attributes",
            body={
                "data": {
                    "title": "Tags",
                    "description": "Tags kept in step with ShipVoice.",
                    "api_slug": slug,
                    "type": "select",
                    "is_required": False,
                    "is_unique": False,
                    "is_multiselect": True,
                    "config": {},
                }
            },
        )
        _tags[key] = slug
        return slug

    async def contact(
        self, client: httpx.AsyncClient, s: Session, contact: str
    ) -> dict[str, Any] | None:
        try:
            found = await self._call(
                client, s, "GET", f"/objects/people/records/{contact}"
            )
        except AttioRefused as refused:
            if refused.status == 404:
                return None
            raise
        row = dict(found.get("data") or {})
        row[TAGS_KEY] = await self._tags_slug(client, s)
        return row

    async def find_by_email(
        self, client: httpx.AsyncClient, s: Session, email: str
    ) -> str | None:
        found = await self._call(
            client,
            s,
            "POST",
            "/objects/people/records/query",
            body={"filter": {"email_addresses": email.strip().lower()}, "limit": 1},
        )
        rows = found.get("data") or []
        return _record_id(rows[0]) if rows else None

    async def _company(self, client: httpx.AsyncClient, s: Session, domain: str) -> str:
        made = await self._call(
            client,
            s,
            "PUT",
            "/objects/companies/records",
            params={"matching_attribute": "domains"},
            body={"data": {"values": {"domains": [{"domain": domain}]}}},
        )
        return str(made["data"]["id"]["record_id"])

    async def _values(
        self, client: httpx.AsyncClient, s: Session, fields: Mapping[str, str]
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if "name" in fields:
            values["name"] = _name_value(str(fields["name"] or ""))
        if "email" in fields:
            email = str(fields["email"] or "").strip().lower()
            values["email_addresses"] = [email] if email else []
            domain = domain_of(email) if email else None
            if domain:
                company = await self._company(client, s, domain)
                values["company"] = [
                    {"target_object": "companies", "target_record_id": company}
                ]
        if fields.get("phone"):
            values["phone_numbers"] = [str(fields["phone"])]
        return values

    async def create_person(
        self, client: httpx.AsyncClient, s: Session, fields: Mapping[str, str]
    ) -> str:
        """A new person, matched by email when there is one, with their company."""
        values = await self._values(client, s, fields)
        if values.get("email_addresses"):
            made = await self._call(
                client,
                s,
                "PUT",
                "/objects/people/records",
                params={"matching_attribute": "email_addresses"},
                body={"data": {"values": values}},
            )
        else:
            made = await self._call(
                client,
                s,
                "POST",
                "/objects/people/records",
                body={"data": {"values": values}},
            )
        return str(made["data"]["id"]["record_id"])

    async def update_contact(
        self,
        client: httpx.AsyncClient,
        s: Session,
        contact: str,
        fields: Mapping[str, str],
    ) -> None:
        """Write the fields given; every other value on the person stays."""
        values = await self._values(client, s, fields)
        if values:
            await self._call(
                client,
                s,
                "PATCH",
                f"/objects/people/records/{contact}",
                body={"data": {"values": values}},
            )

    async def contacts_changed(
        self, client: httpx.AsyncClient, s: Session, since: datetime | None
    ) -> list[dict[str, Any]]:
        # Attio cannot list people changed since a time; linked people are
        # read by id each round, and its webhook asks for a round at once.
        return []

    async def contacts_by_ids(
        self, client: httpx.AsyncClient, s: Session, ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        slug = await self._tags_slug(client, s)
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), PAGE):
            batch = ids[start : start + PAGE]
            found = await self._call(
                client,
                s,
                "POST",
                "/objects/people/records/query",
                body={"filter": {"record_id": {"$in": batch}}, "limit": PAGE},
            )
            for row in found.get("data") or []:
                record = _record_id(row)
                if record:
                    out[record] = {**row, TAGS_KEY: slug}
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
        """Attio writes a multi-select whole: the person's tags, changed."""
        if not add and not remove:
            return
        row = await self.contact(client, s, contact)
        if row is None:
            return
        slug = str(row[TAGS_KEY])
        gone = {t.lower() for t in remove}
        kept = [t for t in self.person(row).tags if t.lower() not in gone]
        have = {t.lower() for t in kept}
        tags = kept + [t for t in add if t.lower() not in have]
        for title in add:
            try:
                await self._call(
                    client,
                    s,
                    "POST",
                    f"/objects/people/attributes/{slug}/options",
                    body={"data": {"title": title}},
                )
            except AttioRefused as refused:
                # 409: the option is there already.
                if refused.status != 409:
                    raise
        await self._call(
            client,
            s,
            "PATCH",
            f"/objects/people/records/{contact}",
            body={"data": {"values": {slug: tags}}},
        )

    def person(self, row: Mapping[str, Any]) -> Person:
        """A person row: name, email, number, tags, and when the latest of
        those last changed."""
        values = row.get("values") or {}
        slug = str(row.get(TAGS_KEY) or "")
        name = _first(values, "name")
        email = _first(values, "email_addresses")
        phone = _first(values, "phone_numbers")
        tags = [
            str((v.get("option") or {}).get("title") or "")
            for v in (values.get(slug) or [] if slug else [])
            if isinstance(v, dict)
        ]
        times = [
            when(v.get("active_from"))
            for key in ("name", "email_addresses", "phone_numbers", slug)
            if key
            for v in values.get(key) or []
            if isinstance(v, dict)
        ]
        return Person(
            name=str(name.get("full_name") or "").strip() or None,
            email=str(email.get("email_address") or "").strip().lower() or None,
            phone=str(
                phone.get("phone_number") or phone.get("original_phone_number") or ""
            )
            or None,
            tags=tuple(sorted(t for t in tags if t)),
            at=max((t for t in times if t), default=None),
        )

    def person_fields(self, changes: Mapping[str, Any]) -> dict[str, str]:
        """Attio's values are nested, so the fields stay as the Person names
        them; create_person and update_contact write them."""
        fields: dict[str, str] = {}
        for key in ("name", "email"):
            if key in changes:
                fields[key] = str(changes[key] or "")
        if changes.get("phone"):
            fields["phone"] = str(changes["phone"])
        return fields

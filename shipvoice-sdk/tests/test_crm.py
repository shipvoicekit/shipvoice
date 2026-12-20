"""The CRM contracts a host's two-way sync runs on, for any CRM plugin."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from shipvoice_sdk.integrations import ContactSync, Person


class _Reads:
    """A CRM that reads and writes contacts, minus the plugin's own mapping."""

    async def contact(self, client: Any, s: Any, contact: str) -> dict[str, Any] | None:
        return None

    async def find_by_email(self, client: Any, s: Any, email: str) -> str | None:
        return None

    async def create_person(
        self, client: Any, s: Any, fields: Mapping[str, str]
    ) -> str:
        return "p1"

    async def update_contact(
        self, client: Any, s: Any, contact: str, fields: Mapping[str, str]
    ) -> None:
        return None

    async def contacts_changed(
        self, client: Any, s: Any, since: datetime | None
    ) -> list[dict[str, Any]]:
        return []

    async def contacts_by_ids(
        self, client: Any, s: Any, ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        return {}

    async def tag(
        self, client: Any, s: Any, contact: str, *, add: list[str], remove: list[str]
    ) -> None:
        return None


class _Maps(_Reads):
    """The same CRM, saying how its rows read and are written."""

    def person(self, row: Mapping[str, Any]) -> Person:
        return Person(name=row.get("n"), email=row.get("e"), at=None)

    def person_fields(self, changes: Mapping[str, Any]) -> dict[str, str]:
        return {"n": str(changes.get("name") or "")}


def test_contact_sync_needs_the_crm_to_say_how_its_rows_map():
    """The host's sync compares Person values; only the plugin knows its
    vendor's field names, so a CRM without the mapping does not offer it."""
    assert not isinstance(_Reads(), ContactSync)
    crm = _Maps()
    assert isinstance(crm, ContactSync)
    seen = crm.person({"n": "Ada Lovelace", "e": "ada@example.com"})
    assert seen.name == "Ada Lovelace" and seen.email == "ada@example.com"
    assert seen.tags == () and seen.phone is None
    assert crm.person_fields({"name": "Ada"}) == {"n": "Ada"}


def test_a_person_keeps_when_the_crm_last_changed_it():
    at = datetime(2026, 12, 20, tzinfo=UTC)
    assert Person(name="A", at=at).at == at

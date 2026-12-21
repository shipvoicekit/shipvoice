"""What the host tells an integration about, as typed payloads.

An integration lists the events it wants in 'events'; the host calls its
'on(event, payload, ctx)' for each, after the change is saved in ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from shipvoice.sdk.integrations.crm import CallLog

CALL_ENDED = "call.ended"
CONTACT_CHANGED = "contact.changed"
CARD_MOVED = "card.moved"
EVENTS = (CALL_ENDED, CONTACT_CHANGED, CARD_MOVED)


@dataclass(frozen=True)
class CallEnded:
    """A call finished and its summary is written."""

    call_id: str
    # The other party's number: the caller on an inbound call, the callee out.
    phone: str
    log: CallLog
    contact_id: str | None = None


@dataclass(frozen=True)
class ContactChanged:
    """A contact changed in ShipVoice. 'fields' holds only what changed."""

    contact_id: str
    fields: Mapping[str, str] = field(default_factory=dict)
    tags_added: tuple[str, ...] = ()
    tags_removed: tuple[str, ...] = ()
    phone: str | None = None
    email: str | None = None
    # The contact's id in this integration's vendor, when they are linked.
    external_id: str | None = None


@dataclass(frozen=True)
class CardMoved:
    """A person moved a contact's card on a board in ShipVoice."""

    card_id: str
    board: str
    column: str
    contact_id: str
    # The vendor's id for what the card mirrors (a deal), when linked.
    external_id: str | None = None

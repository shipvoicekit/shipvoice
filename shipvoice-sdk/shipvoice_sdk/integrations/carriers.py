"""Phone numbers on a carrier account (Carrier, clean-Core step 14): list,
search, quote, buy, how a number's calls are trusted, and how its outbound
calls were signed.

Listing, searching and quoting are free; buying charges the account, so the
host asks for a fresh quote and an idempotency key first. Nothing here
releases a number. The host keeps the account's sealed values, the trunk
the numbers ride on, and which agent answers each one.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import httpx

TYPES = ("local", "toll_free", "mobile")


@dataclass(frozen=True)
class Number:
    """A number the account owns."""

    number: str
    label: str
    country: str
    type: str
    voice: bool
    sms: bool
    mms: bool
    # "webhook", "sip" or "none": where the carrier sends a call to it today.
    points: str
    # Monthly price, as the carrier quotes it for this country and type.
    monthly_price: str | None = None
    currency: str | None = None
    # The carrier's SIP trunk the number is on, when it points at one.
    trunk: str | None = None


@dataclass(frozen=True)
class Offer:
    """A number the carrier would sell."""

    number: str
    country: str
    type: str
    locality: str
    voice: bool
    sms: bool
    mms: bool
    monthly_price: str | None
    currency: str | None
    # What the carrier needs on file first, in plain words, or "".
    requirement: str = ""


@dataclass(frozen=True)
class Bought:
    number: str
    # The carrier's own id for the number or the order.
    carrier_id: str
    status: str


@dataclass(frozen=True)
class Search:
    country: str
    type: str = "local"
    area_code: str = ""
    contains: str = ""
    voice: bool = False
    sms: bool = False
    limit: int = 20


class CarrierRefused(Exception):
    """The carrier said no, in words a builder can act on."""


# What a reputation step can be (phase 71). 'not_available' is a step this
# number's country or type cannot use, which is not the same as missing.
STATES = ("done", "pending", "missing", "rejected", "unknown", "not_available")


@dataclass(frozen=True)
class Step:
    """One thing a carrier needs on file before a number's calls are trusted."""

    id: str
    name: str
    state: str
    # The carrier's own page where the step is done.
    link: str
    why: str
    # No API reports it, so the person who did it ticks it.
    tickable: bool = False


@dataclass(frozen=True)
class Signed:
    """One outbound call as the carrier recorded it."""

    to: str
    started_at: str
    # A, B, C or "failed"; None when the carrier said nothing.
    level: str | None
    status: str
    duration_s: int


@runtime_checkable
class Carrier(Protocol):
    async def numbers(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> list[Number]: ...

    async def search(
        self, client: httpx.AsyncClient, values: Mapping[str, str], query: Search
    ) -> list[Offer]: ...

    async def quote(
        self, client: httpx.AsyncClient, values: Mapping[str, str], offer: Offer
    ) -> Offer | None: ...

    async def buy(
        self, client: httpx.AsyncClient, values: Mapping[str, str], offer: Offer
    ) -> Bought: ...

    async def reputation(
        self, client: httpx.AsyncClient, values: Mapping[str, str], number: str
    ) -> list[Step]: ...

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
        """Outbound calls as the carrier recorded them, newest first. None when
        the carrier does not report how they were signed."""
        ...


# A fresh carrier for one request: it may cache what it read (prices).
CarrierFactory = Callable[[], Carrier]

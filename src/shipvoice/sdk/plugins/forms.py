"""Lead forms an integration may read (clean-Core step 8): the pages an
account reads leads on, each page's forms that take leads now, and each
form's leads made after a time.

The host keeps everything else: when to read, which leads it already has,
and where each lead goes (a contact, its tags, a card, a call). The plugin
reaches its vendor and reads each lead's name, phone and email from the
form's own answers, and puts every other answer in the words the form used.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from shipvoice.sdk.plugins.crm import Session

if TYPE_CHECKING:
    import httpx


class FormsRefused(Exception):
    """The service answered with an error. The message is its own words."""


@dataclass(frozen=True)
class FormPage:
    """A page (or account) the token reads leads on. key is what the plugin
    needs to read it again, such as a page token; the host passes it back
    and never shows or keeps it."""

    id: str
    name: str
    key: str = field(default="", repr=False)


@dataclass(frozen=True)
class FormQuestion:
    """A question a form asks besides name, phone and email. key is the name
    its answers come under; options maps each choice's key to its words, and
    is empty when the answer is typed."""

    key: str
    label: str
    options: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LeadForm:
    """One form that takes leads now, on its page, and what it asks.
    asks_phone and asks_email are None when the service does not say."""

    id: str
    name: str
    page: FormPage
    questions: tuple[FormQuestion, ...] = ()
    asks_phone: bool | None = None
    asks_email: bool | None = None


@dataclass(frozen=True)
class FormAnswer:
    """What a lead said to one question, both in the form's words. Several
    choices ticked are several answers."""

    question: str
    answers: tuple[str, ...]


@dataclass(frozen=True)
class FormLead:
    """One lead a form took: when (seconds since 1970), every answer by the
    form's field name, the name, phone and email read from them, and what was
    said to every other question, in the form's words."""

    id: str
    created_at: int
    answers: Mapping[str, str] = field(default_factory=dict)
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    said: tuple[FormAnswer, ...] = ()


@runtime_checkable
class LeadForms(Protocol):
    """Lead forms in one connected account."""

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def pages(self, client: httpx.AsyncClient, s: Session) -> list[FormPage]:
        """The pages the token reads leads on. Raises FormsRefused."""
        ...

    async def forms(
        self, client: httpx.AsyncClient, s: Session, page: FormPage
    ) -> list[LeadForm]:
        """The page's forms that take leads now. Raises FormsRefused."""
        ...

    async def leads(
        self, client: httpx.AsyncClient, s: Session, form: LeadForm, after: int
    ) -> list[FormLead]:
        """The form's leads made after 'after', in seconds since 1970.
        Raises FormsRefused."""
        ...

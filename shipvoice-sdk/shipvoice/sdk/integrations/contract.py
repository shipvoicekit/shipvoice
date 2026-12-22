"""The integration contract: what a client connects, tests, and lets agents use.

The value shapes (Field, Way, Reach, Outcome, Param, Tool) are the ones the
ShipVoice Pro console has drawn its connect form and integration page from
since phase 82, so the host passes them through unchanged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from shipvoice.sdk.integrations.events import EVENTS
from shipvoice.sdk.integrations.state import State
from shipvoice.sdk.registry import GROUP as GROUP
from shipvoice.sdk.registry import INTEGRATION

if TYPE_CHECKING:
    import httpx

# An integration is an entry point in the one plugin group, named 'integration.<id>'.
SLOT = INTEGRATION

# How a tool runs: an agent picks it by id, or it runs on every call while
# the integration is connected.
PICKED, EVERY_CALL = "agent", "every_call"

_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


@dataclass(frozen=True)
class Field:
    """One value the connect form asks for."""

    name: str
    label: str
    secret: bool = False
    required: bool = True
    placeholder: str = ""
    hint: str = ""
    # The only values it takes, offered as a list to pick from.
    choices: tuple[str, ...] = ()
    # Picked from the client's own records instead of typed: "campaign".
    pick: str = ""
    # Asked in the connect form. False keeps it off the form: a setting the
    # integration's own page changes with HostActions.save_values.
    shown: bool = True


@dataclass(frozen=True)
class Way:
    """One way to sign in, when a vendor takes more than one. Its fields are
    asked only when it is picked."""

    id: str
    label: str
    fields: tuple[str, ...]
    hint: str = ""
    # Its value works once (an OAuth code): swapped on Connect, never tested alone.
    once: bool = False


@dataclass(frozen=True)
class Reach:
    """One part of the vendor the tested values can or cannot use."""

    name: str
    # True: allowed; False: refused; None: the vendor did not answer.
    ok: bool | None
    # What fails without it, said when it is refused.
    note: str = ""


@dataclass(frozen=True)
class Outcome:
    """What a test of the values found, in plain words."""

    ok: bool
    message: str
    # A few words the console keeps from a passing test, like "12 pipelines".
    detail: str = ""
    reaches: tuple[Reach, ...] = ()


@dataclass(frozen=True)
class Param:
    """One argument a tool takes, as the model fills it in."""

    name: str
    # Plain words a builder reads: text, phone, number, list of text, choice.
    type: str
    does: str
    required: bool = True


@dataclass(frozen=True)
class Lead:
    """A number to call, with what the vendor knows of it."""

    phone: str
    name: str | None = None
    # Kept on the lead, like the vendor's own id for the contact.
    fields: Mapping[str, str] = field(default_factory=dict)


async def _no_campaigns() -> Sequence[str]:
    return ()


async def _cannot_save(values: Mapping[str, str]) -> None:
    raise NotImplementedError(
        "This ShipVoice cannot save an integration's settings. Update it, then try again."
    )


@dataclass(frozen=True)
class HostActions:
    """What an integration may ask ShipVoice to do. The host fills these in;
    a plugin never touches ShipVoice's tables itself."""

    # Whether the project has a campaign by this name.
    has_campaign: Callable[[str], Awaitable[bool]]
    # Put numbers on a campaign's list. How many were added: a number already
    # there, or on do-not-call, is left out.
    add_leads: Callable[[str, Sequence[Lead]], Awaitable[int]]
    # Say the vendor changed, so the host reads this connection's changes now.
    changed: Callable[[], Awaitable[None]]
    # The names of the project's campaigns, for a setting that picks one.
    campaigns: Callable[[], Awaitable[Sequence[str]]] = _no_campaigns
    # Save non-secret values of this connection, by field name; "" clears one.
    # Only the integration's own non-secret fields are taken.
    save_values: Callable[[Mapping[str, str]], Awaitable[None]] = _cannot_save


@dataclass(frozen=True)
class Context:
    """What the host lends one connection, for one call into the plugin."""

    connection_id: str
    # This connection's values, secrets decrypted. Nothing else's.
    values: Mapping[str, str]
    http: httpx.AsyncClient
    state: State
    host: HostActions
    log: logging.Logger
    # Where the install answers, for a vendor's webhook address.
    public_url: str


Run = Callable[[Context, Mapping[str, Any]], Awaitable[Mapping[str, Any]]]


@dataclass(frozen=True)
class Tool:
    """One thing a connected integration lets an agent, or ShipVoice AI, do.

    It runs in the Control Plane with the connection's Context; the call's
    agent reaches it through the host. 'id' is the snake_case name an agent
    calls it by.
    """

    id: str
    name: str
    does: str
    # read: looks something up; write: changes something outside the call.
    access: str
    run: Run
    runs: str = PICKED
    params: tuple[Param, ...] = ()
    for_agents: bool = True
    for_ai: bool = True
    # The vendor charges per use, on the client's own account.
    billed: bool = False


@dataclass(frozen=True)
class HookRequest:
    # What follows '/api/v1/hooks/<integration>/' in the address.
    path: str
    headers: Mapping[str, str]
    query: Mapping[str, str]
    body: bytes


@dataclass(frozen=True)
class HookResponse:
    status: int = 200
    body: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Hook:
    """A webhook under '/api/v1/hooks/<integration>/'.

    'key' reads which connection a request is for, as an indexed state lookup
    the plugin wrote when it started the vendor's channel (for example
    ('hook_id', request.path)). The host tries each hook in order, finds the
    connection the first placement names, and calls 'handle' with its
    Context; a request no hook places is refused without reaching the
    plugin. Checking the vendor's signature or token is the plugin's job.
    'name' is for logs.
    """

    name: str
    key: Callable[[HookRequest], tuple[str, str] | None]
    handle: Callable[[Context, HookRequest], Awaitable[HookResponse]]


@dataclass(frozen=True)
class Every:
    """Work the host runs for each connection on a timer, like renewing a
    vendor's push channel before it lapses."""

    name: str
    seconds: int
    run: Callable[[Context], Awaitable[None]]


@dataclass(frozen=True)
class RouteRequest:
    # What follows the route's own path, as the console sent it.
    query: Mapping[str, str]
    body: Any


class RouteRefused(Exception):
    """A route's answer when it cannot do what the page asked: the host
    answers with this status and the message as its detail."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Route:
    """One call the integration's own console page makes, under
    '/api/v1/projects/<project>/integrations/<integration>/x/<path>'. The
    host checks the person may use the integration before 'handle' runs."""

    method: str
    path: str
    handle: Callable[[Context, RouteRequest], Awaitable[Any]]
    # write: changes something; only a person who may edit the integration.
    access: str = "read"


Test = Callable[["httpx.AsyncClient", Mapping[str, str]], Awaitable[Outcome]]
Prepare = Callable[
    ["httpx.AsyncClient", Mapping[str, str]], Awaitable["dict[str, str] | Outcome"]
]
On = Callable[[str, Any, Context], Awaitable[None]]
# Run when a connection is saved, or removed. What the person is told, or "".
Connect = Callable[[Context], Awaitable[str]]
Disconnect = Callable[[Context], Awaitable[None]]
Upgrade = Callable[[Any, int], Any]


@runtime_checkable
class IntegrationPlugin(Protocol):
    """What the host loads from an 'integration.<id>' entry point."""

    slot: str
    id: str
    name: str
    category: str
    does: str
    fields: tuple[Field, ...]
    ways: tuple[Way, ...]
    test: Test
    prepare: Prepare | None
    events: tuple[str, ...]
    on: On | None
    on_connect: Connect | None
    on_disconnect: Disconnect | None
    hooks: tuple[Hook, ...]
    every: tuple[Every, ...]
    routes: tuple[Route, ...]
    tools: tuple[Tool, ...]
    # The object behind the CRM capabilities it offers (Crm, CrmPipelines,
    # ContactSync, Watch), or None.
    crm: Any
    # The object behind Outreach (mailboxes, campaigns, leads), or None.
    outreach: Any
    # The object behind Market (paid tools in one account), or None.
    market: Any
    # The object behind LeadForms (pages, forms and their leads), or None.
    lead_forms: Any
    # The object behind Docs (a workspace of pages), or None.
    docs: Any
    # The object behind Booking (a calendar an agent books in), or None.
    booking: Any
    # The object behind Chats (chat channels), or None.
    chats: Any
    # A factory for one person's calendar (team_calendars.Factory), or None.
    team_calendar: Any
    # A factory for one mailbox (mail.MailFactory), or None.
    mail: Any
    # The object behind Alerts (where a team hears alerts), or None.
    alerts: Any
    # The object behind Releases (releases posted by webhook), or None.
    releases: Any
    # A factory for the carrier behind a number (carriers.CarrierFactory), or None.
    carrier: Any
    # Whether a client may connect more than one account of it.
    multiple: bool
    # The object behind Social (an account on a social network), or None.
    social: Any
    # The MCP server a person signs in to with its own OAuth, or ''.
    mcp_server: str
    state_version: int
    upgrade: Upgrade | None


@dataclass(frozen=True)
class Integration:
    """Build an integration plugin. Fits IntegrationPlugin; never subclassed."""

    id: str
    name: str
    test: Test
    category: str = ""
    does: str = ""
    fields: tuple[Field, ...] = ()
    ways: tuple[Way, ...] = ()
    # The connect dialog's pointers: where the keys come from, when it is not
    # the service's own site, and how it signs in, when the method's own name
    # does not say (Bigin: "the Zoho API Console", "Zoho Self Client").
    source: str = ""
    sign_in: str = ""
    prepare: Prepare | None = None
    events: tuple[str, ...] = ()
    on: On | None = None
    on_connect: Connect | None = None
    on_disconnect: Disconnect | None = None
    hooks: tuple[Hook, ...] = ()
    every: tuple[Every, ...] = ()
    routes: tuple[Route, ...] = ()
    tools: tuple[Tool, ...] = ()
    crm: Any = None
    outreach: Any = None
    # Paid tools in one account (market.Market), or None.
    market: Any = None
    # Lead forms in one account (forms.LeadForms), or None.
    lead_forms: Any = None
    # A workspace of pages (docs.Docs), or None.
    docs: Any = None
    # A calendar an agent books a caller in (booking.Booking), or None.
    booking: Any = None
    # Chat channels in one account (chats.Chats), or None.
    chats: Any = None
    # A factory for one team member's own calendar (team_calendars.Factory).
    team_calendar: Any = None
    # A factory for one signed-in mailbox (mail.MailFactory).
    mail: Any = None
    # Where a team hears its alerts (alerts.Alerts).
    alerts: Any = None
    # Releases a client ships, posted by webhook (releases.Releases).
    releases: Any = None
    # The carrier behind a client's numbers (carriers.CarrierFactory), or None.
    carrier: Any = None
    # A client may connect more than one account (two Twilio accounts).
    multiple: bool = False
    # A client's account on a social network (social.Social), or None.
    social: Any = None
    # The MCP server a person signs in to with its own OAuth; the host runs
    # the sign-in and passes the token as values['access_token'].
    mcp_server: str = ""
    state_version: int = 1
    upgrade: Upgrade | None = None
    slot: str = field(default=SLOT, init=False)

    def __post_init__(self) -> None:
        if not _ID.match(self.id):
            raise ValueError(
                f"integration id {self.id!r} must be 1 to 40 lowercase letters,"
                " digits or underscores, starting with a letter"
            )
        unknown = [e for e in self.events if e not in EVENTS]
        if unknown:
            raise ValueError(
                f"{self.id} asks for events ShipVoice does not send: {', '.join(unknown)}"
                f" (it sends {', '.join(EVENTS)})"
            )
        if self.events and self.on is None:
            raise ValueError(f"{self.id} lists events but has no 'on' to handle them")
        short = [e.name for e in self.every if e.seconds < 60]
        if short:
            raise ValueError(
                f"{self.id} runs {', '.join(short)} more often than once a minute"
            )
        if self.state_version > 1 and self.upgrade is None:
            raise ValueError(
                f"{self.id} is at state version {self.state_version} with no 'upgrade'"
            )
        for kind, names in (
            ("field", [f.name for f in self.fields]),
            ("hook", [h.name for h in self.hooks]),
            ("tool", [t.id for t in self.tools]),
            ("timer", [e.name for e in self.every]),
            ("route", [f"{r.method} {r.path}" for r in self.routes]),
        ):
            twice = sorted({n for n in names if names.count(n) > 1})
            if twice:
                raise ValueError(f"{self.id} names a {kind} twice: {', '.join(twice)}")

"""The integration contract: what a client connects, tests, and lets agents use.

The value shapes (Field, Way, Reach, Outcome, Param, Tool) are the ones the
ShipVoice Pro console has drawn its connect form and integration page from
since phase 82, so the host passes them through unchanged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from shipvoice_sdk.integrations.events import EVENTS
from shipvoice_sdk.integrations.state import State

if TYPE_CHECKING:
    import httpx

GROUP = "shipvoice.integrations"
SLOT = "integration"

# How a tool runs: an agent picks it by id, or it runs on every call while
# the integration is connected.
PICKED, EVERY_CALL = "agent", "every_call"

_ID = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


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
class HostActions:
    """What an integration may ask ShipVoice to do. The host fills these in;
    a plugin never touches ShipVoice's tables itself."""

    # Put a number on a campaign's list. False when it is already there or on
    # do-not-call.
    add_lead: Callable[[str, str, str | None], Awaitable[bool]]
    # Say the vendor changed, so the host reads this connection's changes now.
    changed: Callable[[], Awaitable[None]]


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
    headers: Mapping[str, str]
    query: Mapping[str, str]
    body: bytes


@dataclass(frozen=True)
class HookResponse:
    status: int = 200
    body: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Hook:
    """A webhook the host mounts at '/api/v1/hooks/<integration>/<name>'.

    'key' reads which connection a request is for, as an indexed state lookup
    the plugin wrote when it started the vendor's channel ('channel_id',
    '...'). The host finds that connection and calls 'handle' with its
    Context; a request it cannot place is refused without reaching the
    plugin. Checking the vendor's signature or token is the plugin's job.
    """

    name: str
    key: Callable[[HookRequest], tuple[str, str] | None]
    handle: Callable[[Context, HookRequest], Awaitable[HookResponse]]


Test = Callable[["httpx.AsyncClient", Mapping[str, str]], Awaitable[Outcome]]
Prepare = Callable[
    ["httpx.AsyncClient", Mapping[str, str]], Awaitable["dict[str, str] | Outcome"]
]
On = Callable[[str, Any, Context], Awaitable[None]]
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
    hooks: tuple[Hook, ...]
    tools: tuple[Tool, ...]
    # The object behind the CRM capabilities it offers (Crm, CrmPipelines,
    # ContactSync, Watch), or None.
    crm: Any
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
    prepare: Prepare | None = None
    events: tuple[str, ...] = ()
    on: On | None = None
    hooks: tuple[Hook, ...] = ()
    tools: tuple[Tool, ...] = ()
    crm: Any = None
    state_version: int = 1
    upgrade: Upgrade | None = None
    slot: str = field(default=SLOT, init=False)

    def __post_init__(self) -> None:
        if not _ID.match(self.id):
            raise ValueError(
                f"integration id {self.id!r} must be 2 to 40 lowercase letters,"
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
        if self.state_version > 1 and self.upgrade is None:
            raise ValueError(
                f"{self.id} is at state version {self.state_version} with no 'upgrade'"
            )
        for kind, names in (
            ("field", [f.name for f in self.fields]),
            ("hook", [h.name for h in self.hooks]),
            ("tool", [t.id for t in self.tools]),
        ):
            twice = sorted({n for n in names if names.count(n) > 1})
            if twice:
                raise ValueError(f"{self.id} names a {kind} twice: {', '.join(twice)}")

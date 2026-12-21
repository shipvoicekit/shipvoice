"""An integration's agent tools, for any voice agent framework.

The tools are written once per role (a booking calendar first) against the
role's protocol, so every integration with that role gets them. Each tool is
a name, a description, its parameters as JSON Schema and a run that answers
the model in a sentence. ShipVoice Pro's agents answer with the same
sentences. 'shipvoice_sdk.livekit' and 'shipvoice_sdk.pipecat' (planned) turn
these into that framework's own tools:

    from shipvoice_sdk.livekit import tools
    from shipvoice_integrations.calcom import plugin

    agent = Agent(instructions="...", tools=tools(plugin))

The keys come from SHIPVOICE_<ID>_<FIELD> variables, or from 'values'.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from shipvoice_sdk.integrations.contract import IntegrationPlugin
from shipvoice_sdk.integrations.serve import env_values

if TYPE_CHECKING:
    import httpx


@dataclass(frozen=True)
class Call:
    """What a tool knows of the call it runs in."""

    # The caller's number, when the framework knows it.
    caller: str | None = None
    # The caller's own time zone; times are said and read in it.
    zone: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))


Run = Callable[[Mapping[str, Any], Call], Awaitable[str]]


@dataclass(frozen=True)
class AgentTool:
    """One tool an agent calls: its name, what it does, its parameters and its run."""

    name: str
    description: str
    # JSON Schema for the arguments, an object.
    parameters: Mapping[str, Any]
    run: Run


class Connection:
    """One integration's keys and the HTTP client its tools share."""

    def __init__(
        self,
        plugin: IntegrationPlugin,
        values: Mapping[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.plugin = plugin
        self.values = dict(values) if values is not None else env_values(plugin)
        self._client = client

    def http(self) -> httpx.AsyncClient:
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=30)
        return self._client


def agent_tools(
    plugin: IntegrationPlugin,
    values: Mapping[str, str] | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[AgentTool]:
    """Every tool this integration gives an agent, by the roles it fills."""
    from shipvoice_sdk.tools.booking import booking_tools
    from shipvoice_sdk.tools.chats import chat_tools
    from shipvoice_sdk.tools.crm import crm_tools

    connection = Connection(plugin, values, client)
    found: list[AgentTool] = []
    if plugin.booking is not None:
        found.extend(booking_tools(plugin.booking, connection))
    # Only a CRM whose deals sit in pipelines: the tools work on deals.
    if plugin.crm is not None and hasattr(plugin.crm, "pipelines"):
        found.extend(crm_tools(plugin.crm, connection))
    if plugin.chats is not None:
        found.extend(chat_tools(plugin.chats, connection))
    return found


__all__ = ["AgentTool", "Call", "Connection", "agent_tools"]

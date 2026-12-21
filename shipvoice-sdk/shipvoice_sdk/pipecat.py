"""An integration's tools as Pipecat function schemas, each with its handler.

    from shipvoice_sdk.pipecat import tools
    from shipvoice_integrations.calcom import plugin

    context = LLMContext(messages, tools=tools(plugin))

Pipecat registers each handler with the LLM service on its own, so no
register_function call is needed. Install with the 'pipecat' extra. The keys
come from SHIPVOICE_<ID>_<FIELD> variables, or from 'values'. Times are said in
'zone', or in the zone 'call' reads from each call.
"""

from collections.abc import Callable, Mapping
from zoneinfo import ZoneInfo

import httpx
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.services.llm_service import FunctionCallParams

from shipvoice_sdk.integrations.contract import IntegrationPlugin
from shipvoice_sdk.tools import AgentTool, Call, agent_tools


def tools(
    plugin: IntegrationPlugin,
    values: Mapping[str, str] | None = None,
    *,
    zone: str = "UTC",
    call: Callable[[FunctionCallParams], Call] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[FunctionSchema]:
    """This integration's tools, ready for LLMContext(tools=...)."""
    fixed = Call(zone=ZoneInfo(zone))
    return [
        _schema(t, call or (lambda _params: fixed))
        for t in agent_tools(plugin, values, client=client)
    ]


def _schema(
    tool: AgentTool, call: Callable[[FunctionCallParams], Call]
) -> FunctionSchema:
    async def run(params: FunctionCallParams) -> None:
        said = await tool.run(dict(params.arguments), call(params))
        await params.result_callback(said)

    parameters = tool.parameters
    return FunctionSchema(
        name=tool.name,
        description=tool.description,
        properties=dict(parameters.get("properties") or {}),
        required=list(parameters.get("required") or []),
        handler=run,
    )


__all__ = ["tools"]

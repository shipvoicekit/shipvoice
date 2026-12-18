"""The MCPClient contract: the MCP tool sets to attach to the Agent.

Adapters import the MCP SDK lazily, so this module costs nothing without it.
"""

from typing import Any, Protocol


class MCPClient(Protocol):
    def servers(self) -> list[Any]:
        """The LiveKit MCPToolset instances to pass to the Agent."""
        ...

    async def aclose(self) -> None:
        """Release anything the adapter holds."""
        ...

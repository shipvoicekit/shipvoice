"""Run an integration without ShipVoice: its page routes and its tools, in any FastAPI app.

    from fastapi import FastAPI
    from shipvoice.sdk.integrations.serve import router
    from shipvoice.integrations.instantly import plugin

    app = FastAPI()
    app.include_router(router(plugin), prefix="/instantly")

The values come from the environment, one per field: SHIPVOICE_INSTANTLY_API_KEY
for Instantly's 'api_key'. Pass 'values' to give them some other way.

It answers what ShipVoice Pro answers for the integration's console page:

    GET  /           what it is, its routes and its tools
    GET|POST /x/<p>  one of its own routes, as the page calls it
    POST /tools/<id> one of its tools, with the arguments as the JSON body

Nothing here is ShipVoice's: no contacts, campaigns or team. The host actions
a plugin asks for answer as an empty host would (no campaigns, nothing
added), and saved values live in memory for as long as the process. Needs
the 'serve' extra: pip install 'shipvoice-sdk[serve]'.
"""

# No "from __future__ import annotations": FastAPI reads the endpoints'
# annotations at run time, and Request is imported inside router().
import json
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any

from shipvoice.sdk.integrations.contract import (
    Context,
    HostActions,
    IntegrationPlugin,
    Lead,
    RouteRefused,
    RouteRequest,
)
from shipvoice.sdk.integrations.testing import MemoryState

if TYPE_CHECKING:
    import httpx
    from fastapi import APIRouter

# The largest body a route takes, as in ShipVoice Pro.
MOST_BYTES = 1_000_000


def env_values(
    plugin: IntegrationPlugin, environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The plugin's field values from SHIPVOICE_<ID>_<FIELD> variables."""
    found = os.environ if environ is None else environ
    values: dict[str, str] = {}
    for f in plugin.fields:
        value = found.get(f"SHIPVOICE_{plugin.id}_{f.name}".upper(), "")
        if value:
            values[f.name] = value
    return values


def _missing(plugin: IntegrationPlugin, values: Mapping[str, str]) -> list[str]:
    return [
        f"SHIPVOICE_{plugin.id}_{f.name}".upper()
        for f in plugin.fields
        if f.required and f.shown and not values.get(f.name)
    ]


def _empty_host(values: dict[str, str]) -> HostActions:
    async def has_campaign(name: str) -> bool:
        return False

    async def add_leads(campaign: str, leads: Sequence[Lead]) -> int:
        return 0

    async def changed() -> None:
        return None

    async def save_values(changes: Mapping[str, str]) -> None:
        for name, value in changes.items():
            if value:
                values[name] = value
            else:
                values.pop(name, None)

    return HostActions(
        has_campaign=has_campaign,
        add_leads=add_leads,
        changed=changed,
        save_values=save_values,
    )


def router(
    plugin: IntegrationPlugin,
    *,
    values: Mapping[str, str] | None = None,
    public_url: str = "",
    client: "Callable[[], AbstractAsyncContextManager[httpx.AsyncClient]] | None" = None,
) -> "APIRouter":
    """A FastAPI router that runs one integration's routes and tools."""
    from fastapi import APIRouter, HTTPException, Request

    kept = dict(values) if values is not None else env_values(plugin)
    state = MemoryState()
    log = logging.getLogger(f"shipvoice.integration.{plugin.id}")

    def http() -> "AbstractAsyncContextManager[httpx.AsyncClient]":
        if client is not None:
            return client()
        import httpx

        return httpx.AsyncClient(timeout=30)

    def ready() -> None:
        missing = _missing(plugin, kept)
        if missing:
            raise HTTPException(
                status_code=404,
                detail=f"{plugin.name} is not connected. Set {', '.join(missing)}.",
            )

    def context(client: "httpx.AsyncClient") -> Context:
        return Context(
            connection_id=f"{plugin.id}_1",
            values=kept,
            http=client,
            state=state,
            host=_empty_host(kept),
            log=log,
            public_url=public_url,
        )

    async def body_of(request: Request) -> Any:
        raw = await request.body()
        if len(raw) > MOST_BYTES:
            raise HTTPException(status_code=413, detail="That request is too large.")
        try:
            return json.loads(raw) if raw else None
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Send JSON.") from error

    made = APIRouter()

    @made.get("/")
    async def about() -> dict[str, Any]:
        return {
            "id": plugin.id,
            "name": plugin.name,
            "connected": not _missing(plugin, kept),
            "routes": [
                {"method": r.method, "path": r.path, "access": r.access}
                for r in plugin.routes
            ],
            "tools": [
                {
                    "id": t.id,
                    "name": t.name,
                    "does": t.does,
                    "access": t.access,
                    "params": [
                        {
                            "name": p.name,
                            "type": p.type,
                            "does": p.does,
                            "required": p.required,
                        }
                        for p in t.params
                    ],
                }
                for t in plugin.tools
            ],
        }

    @made.get("/x/{path:path}")
    @made.post("/x/{path:path}")
    async def page_route(path: str, request: Request) -> Any:
        wanted = "/" + path.strip("/")
        found = next(
            (
                r
                for r in plugin.routes
                if r.method == request.method and r.path == wanted
            ),
            None,
        )
        if found is None:
            raise HTTPException(status_code=404, detail="No such page route.")
        ready()
        asked = RouteRequest(
            query=dict(request.query_params), body=await body_of(request)
        )
        async with http() as client:
            try:
                return await found.handle(context(client), asked)
            except RouteRefused as error:
                raise HTTPException(
                    status_code=error.status, detail=error.message
                ) from error

    @made.post("/tools/{tool_id}")
    async def run_tool(tool_id: str, request: Request) -> Any:
        found = next((t for t in plugin.tools if t.id == tool_id), None)
        if found is None:
            raise HTTPException(status_code=404, detail="No such tool.")
        ready()
        arguments = await body_of(request)
        if arguments is not None and not isinstance(arguments, dict):
            raise HTTPException(
                status_code=422, detail="Send the arguments as a JSON object."
            )
        async with http() as client:
            return await found.run(context(client), arguments or {})

    return made

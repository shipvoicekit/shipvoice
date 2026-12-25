"""'shipvoice-sdk new <slot> <id>': a plugin package that installs, loads and passes its test.

The package lands in 'plugins/<kind>/shipvoice-plugins-<id>/', a package of its
own that requires 'shipvoice' from this contract up to the next major. Its code goes under
'shipvoice/plugins/<id>/', or 'shipvoice/models/<id>/' for a provider, with no
'__init__.py' in 'shipvoice/', 'shipvoice/plugins/' or 'shipvoice/models/', so
it shares the import path of the plugins 'shipvoice' ships:
'from shipvoice.plugins import calcom', 'from shipvoice.models import openai'.
"""

from __future__ import annotations

import re
from pathlib import Path

from shipvoice.sdk.registry import sdk_requirement

# The slots 'new' writes, and the repository folder each lives in.
KINDS = {
    "provider": "providers",
    "memory": "memory",
    "knowledge": "knowledge",
    "tool": "tools",
}

_ID = re.compile(r"^[a-z][a-z0-9_]*$")


def module(slot: str, plugin_id: str) -> str:
    """The import path of a new plugin: models for a provider, plugins otherwise."""
    space = "models" if slot == "provider" else "plugins"
    return f"shipvoice.{space}.{plugin_id}"


class NewError(ValueError):
    """The slot or id cannot make a package."""


def _pyproject(slot: str, plugin_id: str, what: str, extra: str) -> str:
    return f'''[project]
name = "shipvoice-plugins-{plugin_id.replace("_", "-")}"
version = "0.1.0"
description = "{what}, for ShipVoice"
requires-python = ">=3.11"
license = "MIT"
dependencies = [
    "{sdk_requirement()}",{extra}
]

[project.entry-points."shipvoice.plugins"]
"{slot}.{plugin_id}" = "{module(slot, plugin_id)}:plugin"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
# No __init__.py in shipvoice/, shipvoice/plugins/ or shipvoice/models/: every ShipVoice package shares the one import path.
packages = ["shipvoice"]
'''


def _provider(plugin_id: str) -> tuple[str, str, str]:
    env = f"{plugin_id.upper()}_API_KEY"
    code = f'''"""The {plugin_id} provider, through its LiveKit plugin."""

from shipvoice.sdk import DirectProvider

plugin = DirectProvider(
    id="{plugin_id}",
    package="livekit-plugins-{plugin_id}",
    module="{plugin_id}",
    stages=("tts",),
    credentials=("{env}",),
)
'''
    test = f'''from shipvoice.sdk.testing import load


def test_it_registers_as_a_provider_with_its_key():
    plugin = load("provider", "{plugin_id}")
    assert plugin.stages == ("tts",)
    assert plugin.credentials == ("{env}",)
'''
    return code, test, f"The {plugin_id} provider"


def _memory(plugin_id: str) -> tuple[str, str, str]:
    code = f'''"""{plugin_id}: caller memory behind the Memory base."""

from typing import Any

from shipvoice.sdk import ConfigurationError, Feature, reveal
from shipvoice.memory import Memory, MemoryRecord


class Store(Memory):
    def __init__(self, settings: Any) -> None:
        if not reveal(getattr(settings, "key", None)):
            raise ConfigurationError(
                problem="{plugin_id} memory needs its key",
                cause="no key is set for {plugin_id}",
                fix="add the key in the client's memory settings",
            )
        self._settings = settings

    async def add(self, user_id: str, text: str, metadata: dict[str, Any] | None = None) -> str:
        raise NotImplementedError

    async def search(self, user_id: str, query: str, limit: int = 5) -> list[MemoryRecord]:
        raise NotImplementedError

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        raise NotImplementedError

    async def delete(self, user_id: str, memory_id: str) -> None:
        raise NotImplementedError


plugin = Feature(slot="memory", id="{plugin_id}", factory=Store)
'''
    test = f'''import pytest

from shipvoice.sdk import ConfigurationError
from shipvoice.memory import Memory
from shipvoice.sdk.testing import load, settings


def test_it_builds_a_long_term_memory_with_a_key():
    memory = load("memory", "{plugin_id}").build(settings(key="k", url=""))
    assert isinstance(memory, Memory)


def test_it_refuses_to_build_without_a_key():
    with pytest.raises(ConfigurationError):
        load("memory", "{plugin_id}").build(settings(key="", url=""))
'''
    return code, test, f"{plugin_id} long-term memory"


def _knowledge(plugin_id: str) -> tuple[str, str, str]:
    code = f'''"""{plugin_id}: a vector database behind the VectorDB base."""

from typing import Any

from shipvoice.sdk import Feature
from shipvoice.vectordb import Document, RetrievedChunk, VectorDB


class Store(VectorDB):
    """Stores and searches vectors; VectorDB turns the text into them."""

    def __init__(self, settings: Any) -> None:
        super().__init__()
        self._settings = settings

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        raise NotImplementedError

    async def search(
        self, collection: str, vector: list[float], top_k: int, where: dict[str, Any]
    ) -> list[RetrievedChunk]:
        raise NotImplementedError

    async def delete(self, collection: str, ids: list[str]) -> None:
        raise NotImplementedError

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        raise NotImplementedError


plugin = Feature(slot="knowledge", id="{plugin_id}", factory=Store)
'''
    test = f'''from shipvoice.vectordb import VectorDB
from shipvoice.sdk.testing import load, settings


def test_it_builds_a_knowledge_store():
    store = load("knowledge", "{plugin_id}").build(settings())
    assert isinstance(store, VectorDB)
'''
    return code, test, f"{plugin_id} knowledge search"


def _tool(plugin_id: str) -> tuple[str, str, str]:
    code = f'''"""{plugin_id}: tools the agent can call during a call."""

from typing import Any

from livekit.agents import function_tool

from shipvoice.sdk import ToolSet


@function_tool
async def {plugin_id}_ping() -> str:
    """Answer 'pong'. Replace with what the tool does."""
    return "pong"


class Tools:
    slot = "tool"
    id = "{plugin_id}"

    def build(self, settings: Any, room: Any, participant: Any) -> ToolSet:
        return ToolSet(tools=[{plugin_id}_ping])


plugin = Tools()
'''
    test = f'''from shipvoice.sdk.testing import Participant, Room, load, settings


def test_it_gives_the_agent_its_tools():
    tools = load("tool", "{plugin_id}").build(settings(), Room(), Participant())
    assert len(tools.tools) == 1
'''
    return code, test, f"{plugin_id} tools"


_WRITERS = {
    "provider": _provider,
    "memory": _memory,
    "knowledge": _knowledge,
    "tool": _tool,
}


def new_package(slot: str, plugin_id: str, root: Path) -> Path:
    """Write the package under root/plugins/<kind>/ and return its folder.
    An integration is a repository of its own, under root/."""
    if slot == "integration":
        if not _ID.match(plugin_id):
            raise NewError(
                f"an id is lower case letters, digits and underscores, starting with a letter: {plugin_id!r}"
            )
        if (root / f"shipvoice-integration-{plugin_id.replace('_', '-')}").exists():
            raise NewError(
                f"shipvoice-integration-{plugin_id} already exists in {root}"
            )
        from shipvoice.sdk.new_integration import new_integration

        return new_integration(plugin_id, root)
    if slot not in _WRITERS:
        raise NewError(f"'new' writes a {', '.join(_WRITERS)} plugin, not {slot!r}")
    if not _ID.match(plugin_id):
        raise NewError(
            f"an id is lower case letters, digits and underscores, starting with a letter: {plugin_id!r}"
        )
    folder = (
        root
        / "plugins"
        / KINDS[slot]
        / f"shipvoice-plugins-{plugin_id.replace('_', '-')}"
    )
    if folder.exists():
        raise NewError(f"{folder} already exists")
    code, test, what = _WRITERS[slot](plugin_id)
    # A provider wraps its vendor's LiveKit plugin: add 'livekit-plugins-<vendor>'
    # pinned exactly once you know its name. Tools are LiveKit function tools.
    extra = '\n    "livekit-agents==1.9.1",' if slot in ("provider", "tool") else ""
    code_dir = folder.joinpath(*module(slot, plugin_id).split("."))
    code_dir.mkdir(parents=True)
    (folder / "tests").mkdir()
    (folder / "pyproject.toml").write_text(_pyproject(slot, plugin_id, what, extra))
    (folder / "README.md").write_text(
        f"# shipvoice-plugins-{plugin_id}\n\n{what}, for ShipVoice. MIT.\n"
    )
    (code_dir / "__init__.py").write_text(code)
    (folder / "tests" / f"test_{plugin_id}.py").write_text(test)
    return folder

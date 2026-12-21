"""'shipvoice-sdk new integration <id>': a community integration in a
repository of its own, ready to add to ShipVoice Pro from its GitHub URL.

It writes the package, a test, an MIT licence and a CI workflow that runs the
test and 'shipvoice-sdk check --pro latest', so a requirement that clashes
with the versions Pro runs, or an id Pro's own plugins use, fails in the
author's CI before an agency ever pastes the URL.
"""

from __future__ import annotations

from pathlib import Path

from shipvoice.sdk.registry import sdk_requirement


def _pyproject(plugin_id: str, package: str) -> str:
    return f'''[project]
name = "{package}"
version = "0.1.0"
description = "{plugin_id} for ShipVoice"
readme = "README.md"
requires-python = ">=3.11"
license = "MIT"
# Ranges, not pins: the plugin installs beside ShipVoice Pro and takes the
# versions Pro runs. 'shipvoice-sdk check --pro latest' says when one clashes.
dependencies = [
    "{sdk_requirement()}",
    "httpx>=0.27,<1",
]

[project.entry-points."shipvoice.integrations"]
"integration.{plugin_id}" = "shipvoice.integrations.{plugin_id}:plugin"

[dependency-groups]
dev = ["pytest>=8"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
# No __init__.py in shipvoice/ or shipvoice/integrations/: every ShipVoice package shares the one import path.
packages = ["shipvoice"]
'''


def _code(plugin_id: str) -> str:
    return f'''"""{plugin_id} for ShipVoice. The host keeps the values sealed; this
package names no part of ShipVoice."""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice.sdk.integrations import Field, Integration, Outcome


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Ask the service whether the values work, in words the person can act on."""
    if not values.get("api_key"):
        return Outcome(False, "Paste the API key.")
    return Outcome(True, "The key looks right.")


plugin = Integration(
    id="{plugin_id}",
    name="{plugin_id.replace("_", " ").title()}",
    category="Other",
    does="What this connects, in one line.",
    fields=(Field(name="api_key", label="API key", secret=True),),
    test=test,
)
'''


def _test(plugin_id: str) -> str:
    return f"""import asyncio

import httpx
from shipvoice.integrations.{plugin_id} import plugin


def test_it_asks_for_a_key_before_it_is_connected():
    async def run():
        async with httpx.AsyncClient() as client:
            return await plugin.test(client, {{}})

    assert not asyncio.run(run()).ok
"""


def _workflow(package: str) -> str:
    return f"""name: check
on:
  push:
  pull_request:

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4.4.0
      - uses: astral-sh/setup-uv@v6.8.0
      - run: uv sync
      - run: uv run pytest
      # Fits the ShipVoice Pro an agency runs: no clashing version, no taken id.
      - run: uv run shipvoice-sdk check {package} --pro latest
"""


LICENCE = """MIT License

Copyright (c) the authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def new_integration(plugin_id: str, root: Path) -> Path:
    """Write the repository under root/shipvoice-integration-<id>/ and return it."""
    package = f"shipvoice-integration-{plugin_id.replace('_', '-')}"
    folder = root / package
    code_dir = folder / "shipvoice" / "integrations" / plugin_id
    code_dir.mkdir(parents=True)
    (folder / "tests").mkdir()
    (folder / ".github" / "workflows").mkdir(parents=True)
    (folder / "pyproject.toml").write_text(_pyproject(plugin_id, package))
    (folder / "README.md").write_text(
        f"# {package}\n\n{plugin_id} for ShipVoice. MIT.\n\n"
        "Add it to ShipVoice Pro from this repository's GitHub URL: Integrations,"
        " Add from GitHub.\n"
    )
    (folder / "LICENSE").write_text(LICENCE)
    (code_dir / "__init__.py").write_text(_code(plugin_id))
    (folder / "tests" / f"test_{plugin_id}.py").write_text(_test(plugin_id))
    (folder / ".github" / "workflows" / "check.yml").write_text(_workflow(package))
    return folder

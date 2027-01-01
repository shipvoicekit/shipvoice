"""'shipvoice-sdk autoscale cloudflare <agent>': what Cloudflare needs to run a LiveKit agent
you already have. It writes one folder beside your agent and changes none of your files."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,50}[a-z0-9])?$")
_FILES = (
    "Dockerfile",
    "index.ts",
    "package.json",
    "package-lock.json",
    "wrangler.jsonc",
)
_REQUIREMENT = re.compile(r"^shipvoice\[[^\]]*\bautoscale\b", re.MULTILINE)


class HostError(ValueError):
    """The agent's folder is missing something the host needs."""


def _install(root: Path) -> str:
    """The Dockerfile lines that install the packages your agent already lists."""
    if (root / "uv.lock").is_file() and (root / "pyproject.toml").is_file():
        listed = (root / "pyproject.toml").read_text(encoding="utf-8")
        lines = (
            "RUN pip install uv==0.14.0\n"
            "COPY pyproject.toml uv.lock ./\n"
            "RUN uv sync --locked --no-dev --no-install-project\n"
            'ENV PATH="/app/.venv/bin:$PATH"'
        )
        found = re.search(r"shipvoice\[[^\]]*\bautoscale\b", listed)
        add = 'uv add "shipvoice[autoscale]"'
    elif (root / "requirements.txt").is_file():
        listed = (root / "requirements.txt").read_text(encoding="utf-8")
        lines = "COPY requirements.txt ./\nRUN pip install -r requirements.txt"
        found = _REQUIREMENT.search(listed)
        add = "add shipvoice[autoscale] to requirements.txt"
    else:
        raise HostError(
            "No requirements.txt or uv.lock here. List your agent's packages in one of them,"
            " shipvoice[autoscale] included."
        )
    if not found:
        raise HostError(f"shipvoice[autoscale] is not in your packages: {add}.")
    return lines


def write_cloudflare(root: Path, agent: str, name: str, seats: int = 3) -> Path:
    """Write 'cloudflare/' in 'root' for the agent file 'agent'; returns the folder."""
    if not _NAME.match(name):
        raise HostError(
            f"{name!r} can't name a Cloudflare Worker: use lowercase letters, digits and dashes."
        )
    if seats < 1:
        raise HostError("A worker needs at least 1 seat.")
    path = PurePosixPath(Path(agent).as_posix())
    if path.is_absolute() or ".." in path.parts or not (root / path).is_file():
        raise HostError(f"No {agent} here. Run this in your agent's folder.")
    folder = root / "cloudflare"
    if folder.exists():
        raise HostError("There is a cloudflare folder here already. Move it first.")
    values = {
        "@@INSTALL@@": _install(root),
        "@@AGENT@@": json.dumps(str(path)),
        "@@NAME@@": name,
        "@@SEATS@@": str(seats),
        # a process per call: about half a GiB, and 0.4 GiB for each seat
        "@@MEMORY@@": str(max(2048, -(-(512 + 410 * seats) // 256) * 256)),
    }
    # read as files, so the command runs without LiveKit installed
    source = Path(__file__).parents[1] / "autoscale" / "_cloudflare"
    folder.mkdir()
    for file in _FILES:
        text = (source / file).read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace(key, value)
        (folder / file).write_text(text, encoding="utf-8")
    (folder / ".gitignore").write_text("node_modules/\n.wrangler/\n", encoding="utf-8")
    return folder

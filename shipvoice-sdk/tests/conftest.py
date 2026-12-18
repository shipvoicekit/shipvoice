"""Plugin packages made on the fly: a module and its .dist-info on sys.path."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

Make = Callable[..., str]


@pytest.fixture
def make_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Make]:
    """Install a one-module plugin package into a fresh folder on sys.path."""
    monkeypatch.syspath_prepend(str(tmp_path))
    made: list[str] = []

    def make(
        name: str,
        entry_points: dict[str, str],
        code: str,
        requires: tuple[str, ...] = ("shipvoice-sdk<0.2,>=0.1.0",),
        group: str = "shipvoice.plugins",
    ) -> str:
        module = name.replace("-", "_")
        (tmp_path / f"{module}.py").write_text(code)
        info = tmp_path / f"{module}-0.1.0.dist-info"
        info.mkdir()
        lines = ["Metadata-Version: 2.1", f"Name: {name}", "Version: 0.1.0"]
        lines += [f"Requires-Dist: {r}" for r in requires]
        (info / "METADATA").write_text("\n".join(lines) + "\n")
        eps = "\n".join(f"{k} = {module}:{v}" for k, v in entry_points.items())
        (info / "entry_points.txt").write_text(f"[{group}]\n{eps}\n")
        made.append(module)
        importlib.invalidate_caches()
        return name

    yield make
    for module in made:
        sys.modules.pop(module, None)

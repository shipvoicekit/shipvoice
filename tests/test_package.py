"""What the one 'shipvoice' package holds, from its source tree and, in CI, its built wheel.

Set SHIPVOICE_WHEEL to a built wheel's path to check the wheel itself.
"""

from __future__ import annotations

import os
import tomllib
import zipfile
from email.parser import Parser
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
SRC = ROOT / "src" / "shipvoice"

# ShipVoice Pro's command line lives in the same 'shipvoice' namespace under
# these names, so nothing of ours may sit beside them.
PRO_NAMES = {
    "admin",
    "channels",
    "cli",
    "control_plane",
    "deploy",
    "doctor",
    "init",
    "login",
    "paths",
    "reset",
    "secret",
    "stack",
    "theme",
    "vendors",
}
# The packages before 0.3, which no extra may pull back in.
OLD_PREFIXES = ("shipvoice-sdk", "shipvoice-integration-", "shipvoice-plugins-")


def _old(requirement: str) -> bool:
    name = Requirement(requirement).name.lower().replace("_", "-")
    return name == "shipvoice-sdk" or name.startswith(OLD_PREFIXES[1:])


def test_no_extra_and_no_dependency_pulls_in_an_old_package():
    project = PYPROJECT["project"]
    requirements = list(project["dependencies"])
    for extra in project["optional-dependencies"].values():
        requirements += extra
    assert [r for r in requirements if _old(r)] == []


def test_every_plugin_and_model_has_an_extra_of_its_own():
    extras = PYPROJECT["project"]["optional-dependencies"]
    # A plugin's extra is named for its module: enhancer.managed is livekit-cloud's.
    targets = PYPROJECT["project"]["entry-points"]["shipvoice.plugins"].values()
    assert len(targets) == 70
    modules = [
        target.split(":")[0].rsplit(".", 1)[1].replace("_", "-") for target in targets
    ]
    assert [m for m in modules if m not in extras] == []


def test_the_one_command_is_shipvoice_sdk():
    assert PYPROJECT["project"]["scripts"] == {
        "shipvoice-sdk": "shipvoice.sdk.cli:main"
    }


def test_the_source_tree_leaves_the_namespace_open_and_clear_of_pros_names():
    assert not (SRC / "__init__.py").exists()
    assert not (SRC / "plugins" / "__init__.py").exists()
    assert not (SRC / "models" / "__init__.py").exists()
    assert not (SRC / "anysfu" / "__init__.py").exists()
    assert not (SRC / "anysfu" / "transports" / "__init__.py").exists()
    children = {p.name.removesuffix(".py") for p in SRC.iterdir()}
    assert children == {
        "sdk",
        "plugins",
        "models",
        "anysfu",
        "registers",
        "decisions",
        "queue",
        "memory",
        "isolation",
        "knowledge",
        "vectordb",
        "storage",
        "cache",
        "sipline",
        "redact",
        "learning",
        "autoscale",
    }
    assert children & PRO_NAMES == set()


@pytest.fixture
def wheel() -> zipfile.ZipFile:
    path = os.environ.get("SHIPVOICE_WHEEL")
    if not path:
        pytest.skip("set SHIPVOICE_WHEEL to a built wheel to check it")
    return zipfile.ZipFile(path)


def test_the_wheel_holds_the_sdk_every_plugin_model_and_transport(wheel):
    names = wheel.namelist()
    code = [n for n in names if n.startswith("shipvoice/")]
    assert "shipvoice/sdk/__init__.py" in code
    plugins = {n.split("/")[2] for n in code if n.startswith("shipvoice/plugins/")}
    assert len(plugins) == 16
    models = {
        n.split("/")[2]
        for n in code
        if n.startswith("shipvoice/models/") and n.count("/") == 3
    }
    assert len(models) == 37
    anysfu = {n.split("/")[2] for n in code if n.startswith("shipvoice/anysfu/")}
    assert anysfu == {"_core", "dispatch", "transports"}
    transports = {
        n.split("/")[3]
        for n in code
        if n.startswith("shipvoice/anysfu/transports/") and n.count("/") > 3
    }
    assert transports == {"cloudflare", "daily"}
    assert "shipvoice/anysfu/transports/cloudflare/static/index.html" in code
    for typed in ("_core", "dispatch", "transports/cloudflare", "transports/daily"):
        assert f"shipvoice/anysfu/{typed}/py.typed" in code
    for empty in (
        "shipvoice/",
        "shipvoice/plugins/",
        "shipvoice/models/",
        "shipvoice/anysfu/",
        "shipvoice/anysfu/transports/",
    ):
        assert f"{empty}__init__.py" not in names
    assert [n for n in names if n.endswith(".md") or "/tests/" in n] == []
    top = {n.split("/")[1].removesuffix(".py") for n in code}
    assert top == {
        "sdk",
        "plugins",
        "models",
        "anysfu",
        "registers",
        "decisions",
        "queue",
        "memory",
        "isolation",
        "knowledge",
        "vectordb",
        "storage",
        "cache",
        "sipline",
        "redact",
        "learning",
        "autoscale",
    }
    assert "shipvoice/redact/redact.wasm" in code
    assert top & PRO_NAMES == set()


def test_the_wheels_metadata_is_one_package_with_no_old_ones(wheel):
    (meta,) = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
    metadata = Parser().parsestr(wheel.read(meta).decode())
    assert metadata["Name"] == "shipvoice"
    assert metadata["Version"] == PYPROJECT["project"]["version"]
    requires = metadata.get_all("Requires-Dist") or []
    assert [r for r in requires if _old(r)] == []
    (points,) = [
        n for n in wheel.namelist() if n.endswith(".dist-info/entry_points.txt")
    ]
    text = wheel.read(points).decode()
    assert "[console_scripts]\nshipvoice-sdk = shipvoice.sdk.cli:main" in text
    assert "\nshipvoice =" not in text
    assert (
        text.count(" = shipvoice.") == 72
    )  # 70 plugins and models, the decision kernels and the shipvoice-sdk script

"""A plugin of ours counts as installed only with its extra, and says which one it needs."""

from __future__ import annotations

import ast
from importlib.metadata import PackageNotFoundError
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace

import pytest

from shipvoice.sdk.errors import ConfigurationError
from shipvoice.sdk.extras import MissingExtra, require
from shipvoice.sdk.registry import PluginRegistry, discover, installed_ids

SRC = Path(__file__).parents[2] / "src"

REQUIRES = [
    "pydantic<3,>=2.13.4",
    'mem0ai==2.0.18; extra == "mem0"',
    'slack-sdk==3.46.0; extra == "slack"',
    'aiohttp==3.14.5; extra == "slack"',
    'zep-cloud==3.28.0; extra == "zep" and python_version < "3"',
]


class _Metadata:
    def __init__(self, name: str) -> None:
        self.fields = {"Name": name, "Version": "0.3.0"}

    def __getitem__(self, key: str) -> str:
        return self.fields[key]

    def get_all(self, key: str) -> list[str]:
        return ["calcom", "mem0", "slack", "zep"] if key == "Provides-Extra" else []


def _shipvoice(name: str = "shipvoice") -> SimpleNamespace:
    return SimpleNamespace(
        name=name, version="0.3.0", requires=REQUIRES, metadata=_Metadata(name)
    )


def _points(dist: SimpleNamespace) -> list[SimpleNamespace]:
    names = {
        "integration.calcom": "shipvoice.plugins.calcom:plugin",
        "integration.slack": "shipvoice.plugins.slack:plugin",
        "memory.mem0": "shipvoice.memory.mem0:plugin",
        "memory.zep": "shipvoice.memory.zep:plugin",
    }
    return [SimpleNamespace(name=n, value=v, dist=dist) for n, v in names.items()]


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The packages this pretend environment has, name to version."""
    have: dict[str, str] = {}

    def version(name: str) -> str:
        if name not in have:
            raise PackageNotFoundError(name)
        return have[name]

    monkeypatch.setattr("shipvoice.sdk.registry.version", version)
    return have


def test_the_base_install_lists_every_plugin_but_installs_only_those_with_no_packages(
    installed,
):
    found = {item.name: item for item in discover(_points(_shipvoice()))}
    assert set(found) == {
        "integration.calcom",
        "integration.slack",
        "memory.mem0",
        "memory.zep",
    }
    assert found["integration.calcom"].ready
    assert not found["memory.mem0"].ready
    assert found["memory.mem0"].missing == ("mem0ai==2.0.18",)
    assert found["memory.mem0"].install == 'pip install "shipvoice[mem0]"'
    eps = _points(_shipvoice())
    assert installed_ids("integration", eps) == ("calcom",)
    # Zep's one requirement is for another Python, so it needs nothing here.
    assert installed_ids("memory", eps) == ("zep",)


def test_with_its_extra_a_plugin_counts_as_installed(installed):
    installed["mem0ai"] = "2.0.18"
    assert "mem0" in installed_ids("memory", _points(_shipvoice()))


def test_a_partly_installed_extra_does_not_count(installed):
    installed["aiohttp"] = "3.14.5"
    (slack,) = [
        i for i in discover(_points(_shipvoice())) if i.name == "integration.slack"
    ]
    assert slack.missing == ("slack-sdk==3.46.0",)
    assert "slack" not in installed_ids("integration", _points(_shipvoice()))


def test_an_extra_at_the_wrong_version_does_not_count(installed):
    installed["mem0ai"] = "1.0.0"
    (mem0,) = [i for i in discover(_points(_shipvoice())) if i.name == "memory.mem0"]
    assert mem0.missing == ("mem0ai==2.0.18 (found 1.0.0)",)


def test_another_packages_plugin_counts_as_installed(installed):
    eps = _points(_shipvoice("acme-plugins"))
    assert installed_ids("memory", eps) == ("mem0", "zep")


def test_loading_a_plugin_without_its_extra_names_the_command(installed):
    registry = PluginRegistry(discover(_points(_shipvoice())))
    with pytest.raises(ConfigurationError) as refused:
        registry.load(("memory", "mem0"))
    assert refused.value.fix == 'pip install "shipvoice[mem0]"'
    assert "mem0ai==2.0.18" in refused.value.cause


def test_require_names_the_extra_when_a_package_is_missing():
    with pytest.raises(MissingExtra) as missing:
        require("slack", "Slack", "no_such_module_for_shipvoice")
    assert str(missing.value) == 'Slack needs its extra: pip install "shipvoice[slack]"'
    require("serve", "The host", "json")


def test_every_plugin_of_ours_is_ready_with_every_extra_installed():
    if find_spec("mem0") is None or find_spec("livekit.plugins.deepgram") is None:
        pytest.skip("needs the extras that the README's Contribute section installs")
    ours = [i for i in discover() if i.package == "shipvoice"]
    assert len(ours) == 70
    assert [i.name for i in ours if not i.ready] == []


def test_every_extra_is_checked_by_a_name_python_can_import():
    """A distribution's name, such as 'weaviate-client', is never importable,
    so requiring it says the extra is missing even when it is installed."""
    asked = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "require":
                asked += [(path.name, arg.value) for arg in node.args[2:]]
    assert asked
    assert [
        name for name in asked if not all(p.isidentifier() for p in name[1].split("."))
    ] == []

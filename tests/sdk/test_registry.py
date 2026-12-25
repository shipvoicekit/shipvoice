"""A host finds plugins by entry point and refuses one built on another contract."""

from __future__ import annotations

import tomllib
from importlib.metadata import Distribution, EntryPoint
from pathlib import Path

from packaging.requirements import Requirement

from shipvoice.sdk.check import check_package
from shipvoice.sdk.contracts import SLOTS
from shipvoice.sdk.registry import (
    GROUP,
    PluginRegistry,
    contract_problem,
    discover,
    installed_ids,
    listing_problems,
    sdk_requirement,
)
from shipvoice.sdk.testing import load


def test_a_host_refuses_a_plugin_built_on_another_contract_line():
    assert contract_problem("p", "0.1.4", host="0.1") is None
    assert contract_problem("p", "1.4.2", host="1.0") is None
    problem = contract_problem("p", "0.2.0", host="0.1")
    assert problem is not None
    assert "p is built on contract 0.2, this host runs contract 0.1" in str(problem)


def test_the_sdk_requirement_names_the_contract_and_stops_at_the_next_major():
    assert sdk_requirement("0.5") == "shipvoice>=0.5.0,<1"
    assert sdk_requirement("1.4.2") == "shipvoice>=1.4.2,<2"


def test_a_new_plugin_installs_beside_this_release_and_fits_its_contract():
    """What 'shipvoice-sdk new' writes takes the release that wrote it."""
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    release = tomllib.loads(pyproject.read_text())["project"]["version"]
    asked = Requirement(sdk_requirement())
    assert asked.specifier.contains(release)
    (lower,) = (s.version for s in asked.specifier if s.operator == ">=")
    assert contract_problem("acme", lower) is None


def test_two_packages_claiming_one_plugin_is_a_problem(make_package):
    code = 'from shipvoice.sdk import Feature\nplugin = Feature(slot="memory", id="acme", factory=dict)\n'
    make_package("acme-one", {"memory.acme": "plugin"}, code)
    make_package("acme-two", {"memory.acme": "plugin"}, code)
    found = [item for item in discover() if item.id == "acme"]
    (problem,) = listing_problems(found)
    assert "two plugins claim memory 'acme'" in problem.problem


def test_the_fake_host_loads_a_plugin_as_core_does(make_package):
    code = 'from shipvoice.sdk import Feature\nplugin = Feature(slot="memory", id="acme3", factory=dict)\n'
    make_package("acme-three", {"memory.acme3": "plugin"}, code)
    plugin = load("memory", "acme3")
    assert plugin is PluginRegistry(discover()).load(("memory", "acme3"))
    assert plugin.build({"key": "k"}) == {"key": "k"}


def test_an_integration_and_a_voice_plugin_share_the_group(make_package):
    """Integrations sit in 'shipvoice.plugins' beside voice plugins; neither is a problem,
    and voice slots never see the integration."""
    make_package(
        "acme-voice",
        {"memory.acme4": "plugin"},
        'from shipvoice.sdk import Feature\nplugin = Feature(slot="memory", id="acme4", factory=dict)\n',
    )
    make_package(
        "acme-crm",
        {"integration.acme4": "plugin"},
        "from shipvoice.sdk.plugins import Integration, Outcome\n"
        "async def test(http, values):\n    return Outcome(ok=True, message='ok')\n"
        'plugin = Integration(id="acme4", name="Acme", test=test)\n',
    )
    found = [item for item in discover() if item.id == "acme4"]
    assert {item.name for item in found} == {"memory.acme4", "integration.acme4"}
    assert listing_problems(found) == []
    assert "acme4" in installed_ids("memory")
    voice = [i for slot in SLOTS if slot != "memory" for i in installed_ids(slot)]
    assert "acme4" not in voice
    assert check_package("acme-voice") == []
    assert check_package("acme-crm") == []


class _CountingDistribution(Distribution):
    """A 'shipvoice' distribution with five plugin extras that counts metadata reads."""

    def __init__(self) -> None:
        self.reads = 0

    def read_text(self, filename: str) -> str | None:
        if filename != "METADATA":
            return None
        self.reads += 1
        lines = ["Metadata-Version: 2.1", "Name: shipvoice", "Version: 9.9.9"]
        for n in range(5):
            lines += [
                f"Provides-Extra: p{n}",
                f'Requires-Dist: shipvoice-no-such-package-{n}; extra == "p{n}"',
            ]
        return "\n".join(lines) + "\n"

    def locate_file(self, path):  # pragma: no cover - never asked for
        raise NotImplementedError


def test_discover_reads_a_packages_metadata_once_for_all_its_plugins():
    dist = _CountingDistribution()
    eps = [
        EntryPoint(f"memory.p{n}", f"shipvoice.plugins.p{n}:plugin", GROUP)._for(dist)
        for n in range(5)
    ]
    found = discover(eps)
    assert dist.reads <= 2  # the metadata, and the requirements it holds
    assert [(item.id, item.package, item.version) for item in found] == [
        (f"p{n}", "shipvoice", "9.9.9") for n in range(5)
    ]
    assert [item.missing for item in found] == [
        (f"shipvoice-no-such-package-{n}",) for n in range(5)
    ]
    assert not any(item.ready for item in found)

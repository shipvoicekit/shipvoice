"""A host finds plugins by entry point and refuses one built on another contract."""

from __future__ import annotations

from shipvoice_sdk.registry import (
    PluginRegistry,
    contract_problem,
    discover,
    listing_problems,
    sdk_requirement,
)
from shipvoice_sdk.testing import load


def test_a_host_refuses_a_plugin_built_on_another_contract_line():
    assert contract_problem("p", "0.1.4", host="0.1") is None
    assert contract_problem("p", "1.4.2", host="1.0") is None
    problem = contract_problem("p", "0.2.0", host="0.1")
    assert problem is not None
    assert "p is built on contract 0.2, this host runs contract 0.1" in str(problem)


def test_the_sdk_requirement_covers_this_contract_line_only():
    assert sdk_requirement("0.1.0") == "shipvoice-sdk>=0.1.0,<0.2"
    assert sdk_requirement("1.4.2") == "shipvoice-sdk>=1.4.2,<2"


def test_two_packages_claiming_one_plugin_is_a_problem(make_package):
    code = 'from shipvoice_sdk import Feature\nplugin = Feature(slot="memory", id="acme", factory=dict)\n'
    make_package("acme-one", {"memory.acme": "plugin"}, code)
    make_package("acme-two", {"memory.acme": "plugin"}, code)
    found = [item for item in discover() if item.id == "acme"]
    (problem,) = listing_problems(found)
    assert "two plugins claim memory 'acme'" in problem.problem


def test_the_fake_host_loads_a_plugin_as_core_does(make_package):
    code = 'from shipvoice_sdk import Feature\nplugin = Feature(slot="memory", id="acme3", factory=dict)\n'
    make_package("acme-three", {"memory.acme3": "plugin"}, code)
    plugin = load("memory", "acme3")
    assert plugin is PluginRegistry(discover()).load(("memory", "acme3"))
    assert plugin.build({"key": "k"}) == {"key": "k"}

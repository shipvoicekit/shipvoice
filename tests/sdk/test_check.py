"""'shipvoice-sdk check' passes a plugin ShipVoice will load, and names each reason it would not."""

from __future__ import annotations

from shipvoice.sdk.check import check_package
from shipvoice.sdk.cli import main

PROVIDER = """
from shipvoice.sdk import DirectProvider
plugin = DirectProvider(id="acme", package="livekit-plugins-acme", module="acme",
                        stages=("tts",), credentials=("ACME_API_KEY",))
"""


def test_a_provider_on_this_contract_passes(make_package):
    name = make_package("acme-ok", {"provider.acme": "plugin"}, PROVIDER)
    assert check_package(name) == []
    assert main(["check", name]) == 0


def test_an_entry_point_named_for_another_slot_is_one_problem(make_package):
    name = make_package("acme-slot", {"memory.acme": "plugin"}, PROVIDER)
    problems = check_package(name)
    assert len(problems) == 1
    assert "memory.acme calls itself provider.acme" in problems[0].problem


def test_an_object_that_fits_no_protocol_is_one_problem(make_package):
    code = 'class Plugin:\n    slot = "tool"\n    id = "acme"\n\nplugin = Plugin()\n'
    name = make_package("acme-shape", {"tool.acme": "plugin"}, code)
    problems = check_package(name)
    assert len(problems) == 1
    assert "does not fit the tool Protocol" in problems[0].problem


def test_an_id_that_disagrees_with_the_name_is_one_problem(make_package):
    name = make_package("acme-id", {"provider.other": "plugin"}, PROVIDER)
    problems = check_package(name)
    assert len(problems) == 1
    assert "calls itself provider.acme" in problems[0].problem


def test_a_credential_that_is_not_an_env_name_is_one_problem(make_package):
    code = PROVIDER.replace('"ACME_API_KEY"', '"acme key"')
    name = make_package("acme-key", {"provider.acme": "plugin"}, code)
    problems = check_package(name)
    assert len(problems) == 1
    assert "credential 'acme key'" in problems[0].problem


def test_a_package_on_another_contract_line_is_one_problem(make_package):
    name = make_package(
        "acme-major",
        {"provider.acme": "plugin"},
        PROVIDER,
        requires=("shipvoice>=0.4.0,<0.5",),
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "built on contract 0.4, this host runs contract 0.3" in problems[0].problem
    assert main(["check", name]) == 1


def test_a_package_pinned_exactly_on_this_line_still_passes(make_package):
    name = make_package(
        "acme-exact",
        {"provider.acme": "plugin"},
        PROVIDER,
        requires=("shipvoice==0.3.0",),
    )
    assert check_package(name) == []


def test_a_package_with_no_upper_bound_is_one_problem(make_package):
    name = make_package(
        "acme-open",
        {"provider.acme": "plugin"},
        PROVIDER,
        requires=("shipvoice>=0.3.0",),
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "no upper bound" in problems[0].problem


def test_a_package_that_pins_no_sdk_is_one_problem(make_package):
    name = make_package(
        "acme-nopin", {"provider.acme": "plugin"}, PROVIDER, requires=()
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "does not pin shipvoice" in problems[0].problem


def test_a_plugin_that_does_not_import_is_reported_not_raised(make_package):
    name = make_package(
        "acme-broken", {"provider.acme": "plugin"}, "import nothing_here\n"
    )
    problems = check_package(name)
    assert len(problems) == 1
    assert "does not load" in problems[0].problem


def test_a_package_that_is_not_installed_is_one_problem():
    (problem,) = check_package("shipvoice-plugins-not-here")
    assert "is not installed" in problem.problem


INTEGRATION = """
from shipvoice.sdk.plugins import Integration, Outcome


async def test(http, values):
    return Outcome(ok=True, message="ok")


plugin = Integration(id="acme", name="Acme", test=test)
"""


def test_the_old_integrations_group_says_where_it_moved(make_package):
    name = make_package(
        "acme-old",
        {"integration.acme": "plugin"},
        INTEGRATION,
        requires=("shipvoice>=0.3.0,<0.4",),
        group="shipvoice.integrations",
    )
    (problem,) = check_package(name)
    assert "'shipvoice.integrations'" in problem.problem
    assert "'shipvoice.plugins'" in problem.cause
    assert "shipvoice.sdk.plugins" in problem.cause
    assert "shipvoice.plugins.<id>" in problem.cause
    assert main(["check", name]) == 1


def test_a_package_in_both_groups_is_still_told_about_the_old_one(
    make_package, tmp_path
):
    name = make_package(
        "acme-both",
        {"integration.acme": "plugin"},
        INTEGRATION,
        requires=("shipvoice>=0.3.0,<0.4",),
    )
    points = tmp_path / "acme_both-0.1.0.dist-info" / "entry_points.txt"
    points.write_text(
        points.read_text()
        + "[shipvoice.integrations]\nintegration.acme = acme_both:plugin\n"
    )
    (problem,) = check_package(name)
    assert "'shipvoice.integrations'" in problem.problem


def test_a_package_on_the_old_shipvoice_sdk_is_told_to_require_shipvoice(
    make_package,
):
    name = make_package(
        "acme-oldsdk",
        {"provider.acme": "plugin"},
        PROVIDER,
        requires=("shipvoice-sdk>=0.2.0,<0.3",),
    )
    problems = [str(p) for p in check_package(name)]
    assert any(
        "requires shipvoice-sdk, which ShipVoice no longer ships" in p for p in problems
    )
    assert any("shipvoice>=0.3.0,<0.4" in p for p in problems)

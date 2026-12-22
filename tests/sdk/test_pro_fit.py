"""'shipvoice-sdk check --pro' says, before an agency adds a plugin, whether it
fits the versions ShipVoice Pro runs and keeps clear of Pro's own ids."""

from __future__ import annotations

from importlib.metadata import distribution

import pytest

from shipvoice.sdk.cli import main
from shipvoice.sdk.pro import _shipped_ids as SHIPPED_IDS
from shipvoice.sdk.pro import fit_problems, pins, satisfied

TEAMS = "shipvoice-integration-teams"


class _Point:
    group, name = "shipvoice.plugins", "integration.teams"


class _Teams:
    """What an installed plugin reads as: its name, requirements, entry points."""

    name = TEAMS
    requires = (
        "shipvoice-sdk>=0.1.11,<0.2",
        "httpx==0.28.1",
        "pytest>=8 ; extra == 'dev'",
    )
    entry_points = (_Point(),)


@pytest.fixture(autouse=True)
def _installed(monkeypatch):
    monkeypatch.setattr("shipvoice.sdk.pro.distribution", lambda _: _Teams())
    monkeypatch.setattr("shipvoice.sdk.cli.check_package", lambda _: [])
    # These read Pro's lists alone; the ids 'shipvoice' ships have a test of their own.
    monkeypatch.setattr("shipvoice.sdk.pro._shipped_ids", set)


def _constraints(tmp_path, *lines: str):
    path = tmp_path / "constraints.txt"
    path.write_text("\n".join(["# exported by uv", *lines, "    # via x"]) + "\n")
    return path


def test_pins_read_only_exact_versions():
    assert pins(
        "httpx==0.28.1\n    # via a\nPydantic_Core==2.41.5 ; python_version >= '3.11'\n"
    ) == {
        "httpx": "0.28.1",
        "pydantic-core": "2.41.5",
    }


def test_a_specifier_is_met_or_not_the_way_pip_reads_it():
    assert satisfied("0.28.1", ">=0.27,<1")
    assert not satisfied("0.28.1", ">=0.29")
    assert satisfied("2.13.4", "~=2.13")
    assert not satisfied("3.0.0", "~=2.13")
    assert satisfied("1.4.2", "==1.4.*")


def test_a_package_that_fits_pro_has_no_problem(tmp_path):
    fits = _constraints(tmp_path, "httpx==0.28.1", "shipvoice-integration-teams==0.1.0")
    assert fit_problems(TEAMS, fits.read_text()) == []
    assert main(["check", TEAMS, "--pro", str(fits)]) == 0


def test_a_requirement_pro_does_not_run_is_named_with_both_versions(tmp_path, capsys):
    clash = _constraints(tmp_path, "httpx==0.27.0")
    (problem,) = fit_problems(TEAMS, clash.read_text())
    assert "httpx" in problem.problem and "0.27.0" in problem.problem
    assert main(["check", TEAMS, "--pro", str(clash)]) == 1
    assert TEAMS in capsys.readouterr().out


def test_an_id_one_of_pros_own_plugins_uses_is_refused(tmp_path, monkeypatch):
    class Point:
        group, name = "shipvoice.plugins", "integration.slack"

    class Dist:
        name, requires, entry_points = "acme-slack", [], [Point()]

    monkeypatch.setattr("shipvoice.sdk.pro.distribution", lambda _: Dist())
    taken = _constraints(tmp_path, "shipvoice-integration-slack==0.1.0")
    (problem,) = fit_problems("acme-slack", taken.read_text())
    assert "'slack'" in problem.problem


def test_pro_versions_that_cannot_be_read_fail_the_check(tmp_path, capsys, monkeypatch):
    def offline(*_args, **_kwargs):
        raise OSError("offline")

    monkeypatch.setattr("shipvoice.sdk.pro.urllib.request.urlopen", offline)
    assert main(["check", TEAMS, "--pro", "0.37.12"]) == 1
    assert "could not be read" in capsys.readouterr().err


def test_an_id_the_shipvoice_package_ships_is_refused_even_if_pros_list_lacks_it(
    tmp_path, monkeypatch
):
    class Point:
        group, name = "shipvoice.plugins", "integration.calcom"

    class Dist:
        name, requires, entry_points = "acme-calcom", [], [Point()]

    monkeypatch.setattr(
        "shipvoice.sdk.pro.distribution",
        lambda name: Dist() if name == "acme-calcom" else distribution(name),
    )
    monkeypatch.setattr("shipvoice.sdk.pro._shipped_ids", SHIPPED_IDS)
    (problem,) = fit_problems("acme-calcom", "httpx==0.28.1\n")
    assert "'calcom'" in problem.problem

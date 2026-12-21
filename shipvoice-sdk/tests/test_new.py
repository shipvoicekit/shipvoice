"""'shipvoice-sdk new' writes a package in the layout every ShipVoice plugin uses."""

from __future__ import annotations

import tomllib

import pytest
from shipvoice.sdk.cli import main
from shipvoice.sdk.new import KINDS, NewError, new_package
from shipvoice.sdk.version import __version__


@pytest.mark.parametrize("slot", ["provider", "memory", "knowledge", "tool"])
def test_new_writes_a_package_that_pins_this_sdk_and_compiles(tmp_path, slot):
    folder = new_package(slot, "acme", tmp_path)
    project = tomllib.loads((folder / "pyproject.toml").read_text())["project"]
    assert project["name"] == "shipvoice-plugins-acme"
    major, minor, _ = __version__.split(".")
    below = f"{major}.{int(minor) + 1}"
    assert f"shipvoice-sdk>={__version__},<{below}" in project["dependencies"]
    assert project["entry-points"]["shipvoice.plugins"] == {
        f"{slot}.acme": f"shipvoice.plugins.{KINDS[slot]}.acme:plugin"
    }
    for path in (
        folder / f"shipvoice/plugins/{KINDS[slot]}/acme/__init__.py",
        folder / "tests/test_acme.py",
    ):
        compile(path.read_text(), str(path), "exec")
    assert not (folder / "shipvoice/plugins/__init__.py").exists()
    assert not (folder / f"shipvoice/plugins/{KINDS[slot]}/__init__.py").exists()


def test_new_refuses_a_bad_id_and_an_existing_folder(tmp_path):
    with pytest.raises(NewError):
        new_package("provider", "Acme-Voice", tmp_path)
    new_package("provider", "acme", tmp_path)
    assert main(["new", "provider", "acme", "--root", str(tmp_path)]) == 1


def test_new_integration_writes_a_repository_whose_ci_checks_it_fits_pro(tmp_path):
    folder = new_package("integration", "acme", tmp_path)
    assert folder == tmp_path / "shipvoice-integration-acme"
    project = tomllib.loads((folder / "pyproject.toml").read_text())["project"]
    assert project["license"] == "MIT"
    assert project["entry-points"]["shipvoice.integrations"] == {
        "integration.acme": "shipvoice.integrations.acme:plugin"
    }
    # Ranges, so it installs beside Pro's own pins.
    assert not any("==" in d for d in project["dependencies"])
    workflow = (folder / ".github/workflows/check.yml").read_text()
    assert "shipvoice-sdk check shipvoice-integration-acme --pro latest" in workflow
    assert "MIT License" in (folder / "LICENSE").read_text()
    for path in (
        folder / "shipvoice/integrations/acme/__init__.py",
        folder / "tests/test_acme.py",
    ):
        compile(path.read_text(), str(path), "exec")
    assert not (folder / "shipvoice/integrations/__init__.py").exists()

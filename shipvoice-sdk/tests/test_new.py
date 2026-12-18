"""'shipvoice-sdk new' writes a package in the layout every ShipVoice plugin uses."""

from __future__ import annotations

import tomllib

import pytest
from shipvoice_sdk.cli import main
from shipvoice_sdk.new import KINDS, NewError, new_package
from shipvoice_sdk.version import __version__


@pytest.mark.parametrize("slot", ["provider", "memory", "knowledge", "tool"])
def test_new_writes_a_package_that_pins_this_sdk_and_compiles(tmp_path, slot):
    folder = new_package(slot, "acme", tmp_path)
    project = tomllib.loads((folder / "pyproject.toml").read_text())["project"]
    assert project["name"] == "shipvoice-plugins-acme"
    assert f"shipvoice-sdk>={__version__},<0.2" in project["dependencies"]
    assert project["entry-points"]["shipvoice.plugins"] == {
        f"{slot}.acme": f"shipvoice_plugins.{KINDS[slot]}.acme:plugin"
    }
    for path in (
        folder / f"shipvoice_plugins/{KINDS[slot]}/acme/__init__.py",
        folder / "tests/test_acme.py",
    ):
        compile(path.read_text(), str(path), "exec")
    assert not (folder / "shipvoice_plugins/__init__.py").exists()
    assert not (folder / f"shipvoice_plugins/{KINDS[slot]}/__init__.py").exists()


def test_new_refuses_a_bad_id_and_an_existing_folder(tmp_path):
    with pytest.raises(NewError):
        new_package("provider", "Acme-Voice", tmp_path)
    new_package("provider", "acme", tmp_path)
    assert main(["new", "provider", "acme", "--root", str(tmp_path)]) == 1

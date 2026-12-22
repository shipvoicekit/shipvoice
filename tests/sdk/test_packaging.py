"""The SDK installs beside a host that pins its own libraries."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_each_sdk_requirement_is_a_bounded_range_so_any_host_can_install_it():
    # A host such as ShipVoice Pro's Control Plane pins pydantic to its own
    # version; an exact pin here would make the two impossible to install
    # together. A lower bound and an upper bound on the next major fit both.
    requirements = tomllib.loads(PYPROJECT.read_text())["project"]["dependencies"]
    assert requirements
    for requirement in requirements:
        assert "==" not in requirement, requirement
        assert re.search(r">=[0-9]", requirement), requirement
        assert re.search(r",<[0-9]", requirement), requirement

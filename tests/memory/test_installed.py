"""Mem0 and Zep are installed with their own extras, and Mem0's usage events
are off unless the builder turned them on."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from shipvoice.sdk.extras import MissingExtra
from shipvoice.sdk.registry import discover


def test_each_names_its_own_extra():
    ours = {i.name: i for i in discover() if i.package == "shipvoice"}
    assert ours["memory.mem0"].extra == "mem0"
    assert ours["memory.zep"].extra == "zep"


@pytest.mark.parametrize(
    ("module", "name", "client", "extra"),
    [
        ("shipvoice.memory.mem0", "Mem0Memory", "mem0", "mem0"),
        ("shipvoice.memory.zep", "ZepMemory", "zep_cloud", "zep"),
    ],
)
def test_a_missing_client_names_its_install_line(
    monkeypatch, module, name, client, extra
):
    import importlib

    store_cls = getattr(importlib.import_module(module), name)
    from shipvoice.sdk.testing import settings

    store = store_cls(settings(key="k", url="", scope=""))
    monkeypatch.setitem(sys.modules, client, None)

    with pytest.raises(MissingExtra, match=rf"shipvoice\[{extra}\]"):
        store._make_client()


def _telemetry(env: dict[str, str]) -> str:
    code = (
        "import shipvoice.memory.mem0, os, sys;"
        "import shipvoice.memory.zep;"
        "assert 'mem0' not in sys.modules and 'zep_cloud' not in sys.modules;"
        "print(os.environ['MEM0_TELEMETRY'])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def test_mem0_usage_events_are_off_unless_the_builder_turned_them_on():
    env = {k: v for k, v in os.environ.items() if k != "MEM0_TELEMETRY"}
    assert _telemetry(env) == "False"
    assert _telemetry({**env, "MEM0_TELEMETRY": "True"}) == "True"

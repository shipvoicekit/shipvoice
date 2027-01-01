"""Every Memanto test runs with a salt, as Memanto memory needs one."""

import pytest

SALT = "test-salt"


@pytest.fixture(autouse=True)
def _salt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHIPVOICE_MEMANTO_SALT", SALT)

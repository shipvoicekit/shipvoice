import pytest

from shipvoice.sipline import _line


@pytest.fixture(autouse=True)
def fast_timers(monkeypatch):
    """Shrink SIP and retry timers so lost replies and backoff run in seconds."""
    monkeypatch.setattr(_line, "T1", 0.05)
    monkeypatch.setattr(_line, "TIMEOUT", 0.6)
    monkeypatch.setattr(_line, "RETRY_FIRST", 0.2)
    monkeypatch.setattr(_line, "RETRY_MAX", 0.8)

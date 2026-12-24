"""Noise cancellation on LiveKit Cloud (moved from the core suite, phase 58)."""

import asyncio
import sys
import types
from types import SimpleNamespace

import pytest

from shipvoice.isolation.livekit_cloud import ManagedEnhancer
from shipvoice.sdk.testing import settings


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                enhancer="off", enhancer_model="krisp", enhancer_profile="isolation"
            ),
            **values,
        }
    )


async def _drain(stream):
    return [f async for f in stream]


async def _frames(items):
    for item in items:
        yield item


def _install_fake_krisp(monkeypatch):
    # Stands in for livekit.plugins.noise_cancellation, which is not installed.
    fake = types.ModuleType("livekit.plugins.noise_cancellation")
    seen = {}

    class _BVC:
        def __init__(self):
            seen["ctor"] = "BVC"

    class _NC:
        def __init__(self):
            seen["ctor"] = "NC"

    fake.BVC = _BVC
    fake.NC = _NC
    monkeypatch.setitem(sys.modules, "livekit.plugins.noise_cancellation", fake)
    return seen


def test_managed_krisp_isolation_returns_bvc_object(monkeypatch):
    seen = _install_fake_krisp(monkeypatch)
    enh = ManagedEnhancer(
        Settings(
            enhancer="managed", enhancer_model="krisp", enhancer_profile="isolation"
        )
    )
    assert enh.mode == "managed"
    obj = enh.noise_cancellation()
    assert obj is not None
    assert seen["ctor"] == "BVC"  # voice isolation -> Krisp BVC


def test_managed_krisp_background_returns_nc_object(monkeypatch):
    seen = _install_fake_krisp(monkeypatch)
    enh = ManagedEnhancer(
        Settings(
            enhancer="managed", enhancer_model="krisp", enhancer_profile="background"
        )
    )
    enh.noise_cancellation()
    assert seen["ctor"] == "NC"  # background suppression -> Krisp NC


def test_managed_enhance_is_passthrough(monkeypatch):
    _install_fake_krisp(monkeypatch)
    enh = ManagedEnhancer(Settings(enhancer="managed", enhancer_model="krisp"))
    out = asyncio.run(_drain(enh.enhance(_frames(["x", "y"]), model_settings=None)))
    assert out == ["x", "y"]


def test_managed_missing_plugin_raises_problem_cause_fix(monkeypatch):
    # LiveKit's plugin is missing: importing it raises ImportError.
    import importlib

    real_import = importlib.import_module

    def _no_krisp(name, *a, **k):
        if name == "livekit.plugins.noise_cancellation":
            raise ImportError("No module named 'livekit.plugins.noise_cancellation'")
        return real_import(name, *a, **k)

    monkeypatch.setattr(importlib, "import_module", _no_krisp)
    enh = ManagedEnhancer(Settings(enhancer="managed", enhancer_model="krisp"))
    with pytest.raises(RuntimeError) as exc:
        enh.noise_cancellation()
    msg = str(exc.value)
    assert "Problem" in msg and "Cause" in msg and "Fix" in msg
    # The fix names the one command that installs this package.
    assert "shipvoice plugins add livekit-cloud" in msg


# Phase 106: the noise an agent picked on its Advanced tab.
def _fake_krisp(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("livekit.plugins.noise_cancellation")
    for name in ("NC", "BVC", "BVCTelephony"):
        setattr(fake, name, type(name, (), {}))
    monkeypatch.setitem(sys.modules, "livekit.plugins.noise_cancellation", fake)


def test_a_phone_caller_gets_the_telephony_noise_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Check 3: Krisp voice isolation picked on the Advanced tab is the
    telephony model for a SIP caller and the plain one in the browser."""
    from livekit import rtc

    _fake_krisp(monkeypatch)
    select = ManagedEnhancer(Settings()).for_agent("krisp-viva")
    assert select is not None
    sip = SimpleNamespace(
        participant=SimpleNamespace(kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP)
    )
    web = SimpleNamespace(
        participant=SimpleNamespace(kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD)
    )
    assert type(select(sip)).__name__ == "BVCTelephony"
    assert type(select(web)).__name__ == "BVC"
    assert ManagedEnhancer(Settings()).for_agent("off") is None

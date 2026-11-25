"""The managed enhancer is chosen by the setting (moved from the core suite, phase 58)."""

from core.features.registry import build_enhancer
from settings import Settings
from shipvoice_plugins.noise import ManagedEnhancer

def test_managed_selects_managed():
    enh = build_enhancer(Settings(enhancer="managed"))
    assert isinstance(enh, ManagedEnhancer)
    assert enh.mode == "managed"



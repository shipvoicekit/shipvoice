"""The managed enhancer loads by its entry point and builds from the install's settings."""

from shipvoice_plugins.enhancer.noise import ManagedEnhancer
from shipvoice_sdk.features.enhancer import SpeechEnhancer
from shipvoice_sdk.testing import load, settings


def test_managed_loads_and_builds_a_speech_enhancer():
    enh = load("enhancer", "managed").build(
        settings(
            enhancer="managed", enhancer_model="krisp", enhancer_profile="isolation"
        )
    )
    assert isinstance(enh, ManagedEnhancer)
    assert isinstance(enh, SpeechEnhancer)
    assert enh.mode == "managed"

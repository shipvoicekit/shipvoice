"""The managed enhancer loads by its entry point and builds from the install's settings."""

from shipvoice.isolation.livekit_cloud import ManagedEnhancer
from shipvoice.sdk.features.enhancer import SpeechEnhancer
from shipvoice.sdk.testing import load, settings


def test_managed_loads_and_builds_a_speech_enhancer():
    enh = load("enhancer", "managed").build(
        settings(
            enhancer="managed", enhancer_model="krisp", enhancer_profile="isolation"
        )
    )
    assert isinstance(enh, ManagedEnhancer)
    assert isinstance(enh, SpeechEnhancer)
    assert enh.mode == "managed"

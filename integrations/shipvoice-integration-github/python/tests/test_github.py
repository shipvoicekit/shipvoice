"""GitHub through ShipVoice's releases capability: signed deliveries, read
as GitHub words them."""

from __future__ import annotations

import hashlib
import hmac
import json

from shipvoice.integrations.github import RELEASES, plugin
from shipvoice.sdk.integrations import Releases
from shipvoice.sdk.integrations.testing import load_integration

SECRET = "whsec-test"


def _signed(body: bytes, secret: str = SECRET) -> dict[str, str]:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={digest}"}


def _release(action: str = "published", draft: bool = False) -> dict[str, object]:
    return {
        "action": action,
        "repository": {"full_name": "acme/app"},
        "release": {
            "id": 42,
            "tag_name": "v1.2.0",
            "name": "Faster calls",
            "body": "Calls connect in half the time.",
            "draft": draft,
            "published_at": "2026-12-20T10:00:00Z",
        },
    }


def test_the_plugin_loads_and_offers_releases():
    assert load_integration("github") is plugin
    assert isinstance(plugin.releases, Releases)


def test_only_a_delivery_signed_with_the_secret_is_verified():
    body = json.dumps(_release()).encode()
    assert RELEASES.verified(SECRET, body, _signed(body))
    assert not RELEASES.verified(SECRET, body, _signed(body, "other"))
    assert not RELEASES.verified(SECRET, body + b" ", _signed(body))
    assert not RELEASES.verified(SECRET, body, {})


def test_a_published_release_reads_as_its_name_and_notes():
    found = RELEASES.read("release", _release())
    assert found.repository == "acme/app" and found.release is not None
    assert found.release.id == "42" and found.release.name == "acme/app v1.2.0"
    assert "Release Faster calls of acme/app." in found.release.text
    assert "Calls connect in half the time." in found.release.text


def test_a_draft_an_edit_a_ping_and_other_events_publish_nothing():
    assert (
        RELEASES.read("release", _release(draft=True)).skipped
        == "A draft release adds nothing."
    )
    edited = RELEASES.read("release", _release(action="edited"))
    assert edited.release is None and edited.release_id == "42"
    assert "connected" in RELEASES.read("ping", {}).skipped
    assert RELEASES.read("push", {}).skipped == "The push event starts nothing here."

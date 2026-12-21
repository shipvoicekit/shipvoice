"""GitHub as where a client ships releases (Releases), by repository webhook.

There is no GitHub App and no token: the person adds the host's webhook
address and secret to the repository (Settings, Webhooks, the Releases
event). GitHub signs each delivery with the secret over the exact body
(X-Hub-Signature-256), so one that does not verify is refused before
anything is read from it.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from typing import Any

from shipvoice_sdk.integrations import Delivery, Release

SIGNATURE = "x-hub-signature-256"
# A release's notes past this are cut.
MOST_NOTES = 20_000


def verified(secret: str, body: bytes, header: str | None) -> bool:
    """GitHub's signature: 'sha256=' and the HMAC-SHA256 of the body."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def release_text(repository: str, release: Mapping[str, Any]) -> tuple[str, str]:
    """A release's name and text, as a Knowledge item holds it."""
    tag = str(release.get("tag_name") or "").strip()
    title = str(release.get("name") or "").strip() or tag
    notes = str(release.get("body") or "").strip()[:MOST_NOTES]
    name = f"{repository} {tag}".strip()
    lines = [f"Release {title} of {repository}."]
    if release.get("published_at"):
        lines.append(f"Published {release['published_at']}.")
    lines.append(notes or "No release notes were written.")
    return name, "\n\n".join(lines)


class GithubReleases:
    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        found = {k.lower(): v for k, v in headers.items()}
        return verified(secret, body, found.get(SIGNATURE))

    def read(self, event: str, payload: Mapping[str, Any]) -> Delivery:
        repository = str((payload.get("repository") or {}).get("full_name") or "")
        if event == "ping":
            return Delivery(
                repository, skipped="GitHub checked the webhook. It is connected."
            )
        if event != "release":
            return Delivery(
                repository, skipped=f"The {event} event starts nothing here."
            )
        release = payload.get("release") or {}
        release_id = str(release.get("id") or "")[:32] or None
        action = str(payload.get("action") or "")
        if action != "published":
            return Delivery(
                repository,
                skipped=f"A release was {action}, not published.",
                release_id=release_id,
            )
        if release.get("draft"):
            return Delivery(
                repository,
                skipped="A draft release adds nothing.",
                release_id=release_id,
            )
        name, text = release_text(repository, release)
        return Delivery(
            repository, Release(release_id, name, text), release_id=release_id
        )

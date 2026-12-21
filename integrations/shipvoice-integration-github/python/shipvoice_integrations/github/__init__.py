"""GitHub for ShipVoice: a repository's published releases ('releases'),
posted to the host by webhook.

The host keeps the webhook's address and secret and decides what a release
starts. This package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice_integrations.github.releases import (
    GithubReleases,
    release_text,
    verified,
)
from shipvoice_integrations.github.version import __version__
from shipvoice_sdk.integrations import Integration, Outcome

RELEASES = GithubReleases()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Nothing to ask: GitHub calls the host. Its ping says it is connected."""
    return Outcome(
        True,
        "Add the webhook address and secret to the repository, with the "
        "Releases event. GitHub's ping shows here once it arrives.",
    )


plugin = Integration(
    id="github",
    name="GitHub",
    category="Alerts",
    source="The repository's Settings, Webhooks, with the Releases event",
    sign_in="Webhook address and secret",
    does="A published release adds its title and notes to the client's Knowledge.",
    test=test,
    releases=RELEASES,
)

__all__ = [
    "RELEASES",
    "GithubReleases",
    "__version__",
    "plugin",
    "release_text",
    "verified",
]

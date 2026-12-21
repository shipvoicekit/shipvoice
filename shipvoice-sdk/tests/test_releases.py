"""An integration reads releases posted by webhook: an object with the
Releases methods, on Integration.releases."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice_sdk.integrations import Delivery, Integration, Outcome, Release, Releases


class Fake:
    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        return headers.get("signature") == secret

    def read(self, event: str, payload: Mapping[str, Any]) -> Delivery:
        if event != "release":
            return Delivery(
                "acme/app", skipped=f"The {event} event starts nothing here."
            )
        return Delivery(
            "acme/app", Release("1", "acme/app v1", "Release v1."), release_id="1"
        )


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_releases_methods_is_releases_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Releases)
    assert Integration(id="code", name="Code", test=_ok, releases=fake).releases is fake


def test_a_delivery_says_its_release_or_why_it_has_none():
    fake = Fake()
    assert fake.read("push", {}).release is None
    assert fake.read("release", {}).release == Release(
        "1", "acme/app v1", "Release v1."
    )

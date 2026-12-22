"""Find installed plugins through entry points, and load only the named ones.

A plugin is one entry point in the 'shipvoice.plugins' group, named
'<slot>.<id>'. An integration is one too, named 'integration.<id>': it runs
in the Control Plane, never in a call, so it fills no voice slot. Listing
reads package metadata and imports nothing. ShipVoice Core finds plugins this
way, and so do a plugin's own tests.

The 'shipvoice' package carries every one of its plugins' entry points, but a
plugin's third-party packages come with its extra. A listing from 'shipvoice'
reads that extra's requirements from the package's own metadata and says
which are missing; only a plugin whose extra is installed counts as installed.
A plugin from any other package counts as installed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from importlib.metadata import (
    Distribution,
    EntryPoint,
    PackageNotFoundError,
    entry_points,
    version,
)
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

from shipvoice.sdk.contracts import SLOTS
from shipvoice.sdk.errors import ConfigurationError
from shipvoice.sdk.version import CONTRACT_VERSION, __version__, contract_line

GROUP = "shipvoice.plugins"
# The name an integration's entry point starts with. Not a voice slot.
INTEGRATION = "integration"
# The one package the SDK, our plugins and our models ship in.
SDK_PACKAGE = "shipvoice"

Key = tuple[str, str]


@dataclass(frozen=True)
class Listing:
    """One installed plugin, known from metadata alone."""

    slot: str
    id: str
    target: str
    package: str
    version: str
    entry_point: EntryPoint
    # The extra that installs this plugin's own packages, or None.
    extra: str | None = None
    # That extra's requirements this environment does not meet.
    missing: tuple[str, ...] = ()

    @property
    def key(self) -> Key:
        return (self.slot, self.id)

    @property
    def name(self) -> str:
        return f"{self.slot}.{self.id}"

    @property
    def ready(self) -> bool:
        """Its extra's packages are installed, so it can load."""
        return not self.missing

    @property
    def install(self) -> str:
        """The command that installs what it is missing."""
        return f'pip install "{self.package}[{self.extra}]"'


def extra_name(target: str) -> str:
    """A plugin's extra: its module's name under shipvoice.plugins or shipvoice.models,
    with '-' for '_' as package metadata writes it ('...noise:plugin' is 'noise',
    though its entry point is enhancer.managed)."""
    return target.partition(":")[0].rpartition(".")[2].replace("_", "-")


def _unmet(dist: Distribution, extra: str) -> tuple[str, ...] | None:
    """The requirements of 'extra' this environment does not meet, or None without it."""
    if extra not in (dist.metadata.get_all("Provides-Extra") or []):
        return None
    missing: list[str] = []
    for line in dist.requires or []:
        try:
            requirement = Requirement(line)
        except InvalidRequirement:
            continue
        marker = requirement.marker
        # Only what this extra adds: a base requirement holds without it too.
        if marker is None or not marker.evaluate({"extra": extra}):
            continue
        if marker.evaluate({"extra": ""}):
            continue
        try:
            found = version(requirement.name)
        except PackageNotFoundError:
            missing.append(str(requirement).split(";")[0].strip())
            continue
        if requirement.specifier and not requirement.specifier.contains(
            found, prereleases=True
        ):
            missing.append(f"{str(requirement).split(';')[0].strip()} (found {found})")
    return tuple(missing)


@dataclass(frozen=True)
class Problem:
    """One reason a plugin cannot run, in the shape every refusal uses."""

    problem: str
    cause: str
    fix: str

    def __str__(self) -> str:
        return f"Problem: {self.problem}\n  Cause: {self.cause}\n  Fix: {self.fix}"


def discover(eps: Iterable[EntryPoint] | None = None) -> list[Listing]:
    """Every plugin installed in this environment. Imports nothing."""
    found = entry_points(group=GROUP) if eps is None else eps
    listings: list[Listing] = []
    for ep in found:
        slot, _, plugin_id = ep.name.partition(".")
        dist = getattr(ep, "dist", None)
        extra: str | None = None
        missing: tuple[str, ...] = ()
        if dist is not None and dist.name == SDK_PACKAGE and plugin_id:
            unmet = _unmet(dist, extra_name(ep.value))
            if unmet is not None:
                extra, missing = extra_name(ep.value), unmet
        listings.append(
            Listing(
                slot=slot,
                id=plugin_id,
                target=ep.value,
                package=dist.name if dist is not None else "unknown",
                version=dist.version if dist is not None else "unknown",
                entry_point=ep,
                extra=extra,
                missing=missing,
            )
        )
    return sorted(listings, key=lambda item: (item.slot, item.id, item.package))


def installed_ids(
    slot: str, eps: Iterable[EntryPoint] | None = None
) -> tuple[str, ...]:
    """The ids of every installed plugin in one slot: a plugin of ours only with its extra. Imports nothing."""
    return tuple(item.id for item in discover(eps) if item.slot == slot and item.ready)


def listing_problems(listings: Iterable[Listing]) -> list[Problem]:
    """A malformed name, or two packages claiming one key."""
    problems: list[Problem] = []
    owners: dict[Key, list[Listing]] = {}
    for item in listings:
        if item.slot not in (*SLOTS, INTEGRATION) or not item.id:
            problems.append(
                Problem(
                    problem=f"plugin {item.name!r} in {item.package} has no valid slot and id",
                    cause=f"an entry point in {GROUP!r} is named '<slot>.<id>', with slot one of {', '.join(SLOTS)}, or 'integration.<id>'",
                    fix=f"rename the entry point in {item.package}'s pyproject.toml",
                )
            )
            continue
        owners.setdefault(item.key, []).append(item)
    for key, items in owners.items():
        if len(items) > 1:
            packages = ", ".join(f"{i.package} ({i.target})" for i in items)
            problems.append(
                Problem(
                    problem=f"two plugins claim {key[0]} {key[1]!r}",
                    cause=f"installed by: {packages}",
                    fix="uninstall one of them, or give one a different id",
                )
            )
    return problems


# 'shipvoice', with or without extras, and not 'shipvoice-sdk' or another name it starts.
_REQUIREMENT = re.compile(
    r"^shipvoice(?![-_.A-Za-z0-9])(\[[^\]]*\])?\s*(?P<spec>[^;]*)(;.*)?$"
)
# The SDK's own package before 0.3, when it shipped on its own.
OLD_SDK_PACKAGE = "shipvoice-sdk"
_LOWER = re.compile(r"(?:==|>=)\s*([0-9][0-9A-Za-z.]*)")
_UPPER = re.compile(r"<\s*[0-9]")


def sdk_requirement(version: str = __version__) -> str:
    """What a plugin built on SDK 'version' requires: that version up to the next contract line."""
    line = contract_line(version)
    if line.startswith("0."):
        upper = f"0.{int(line.split('.')[1]) + 1}"
    else:
        upper = str(int(line) + 1)
    return f"{SDK_PACKAGE}>={version},<{upper}"


def _sdk_spec(dist: Distribution) -> str | None:
    for requirement in dist.requires or []:
        found = _REQUIREMENT.match(requirement.strip())
        if found:
            return found.group("spec").replace(" ", "")
    return None


def sdk_pin(dist: Distribution) -> str | None:
    """The SDK version a plugin package was built on: the lowest it accepts, or None."""
    spec = _sdk_spec(dist)
    found = _LOWER.search(spec or "")
    return found.group(1) if found else None


def contract_problem(
    package: str, pinned: str | None, host: str = CONTRACT_VERSION
) -> Problem | None:
    """Why a package built on 'pinned' cannot run on a host of contract 'host', or None."""
    if pinned is None:
        return Problem(
            problem=f"{package} does not pin {SDK_PACKAGE}",
            cause="a plugin names the contract it was built on with its SDK requirement",
            fix=f"add '{sdk_requirement()}' to {package}'s dependencies",
        )
    if contract_line(pinned) != contract_line(host):
        return Problem(
            problem=f"{package} is built on contract {contract_line(pinned)}, this host runs contract {contract_line(host)}",
            cause=f"{package} requires {SDK_PACKAGE} {pinned} or later",
            fix=f"install a release of {package} built on {SDK_PACKAGE} {contract_line(host)}.x",
        )
    return None


def bound_problem(package: str, dist: Distribution) -> Problem | None:
    """Why a package's SDK requirement could take in another contract line, or None."""
    spec = _sdk_spec(dist) or ""
    if ">=" in spec and not _UPPER.search(spec):
        return Problem(
            problem=f"{package} requires {SDK_PACKAGE} with no upper bound",
            cause="a later contract line could install beside it and break it",
            fix=f"require '{sdk_requirement()}' instead",
        )
    return None


class PluginRegistry:
    """The installed plugins by (slot, id), and the loaded ones."""

    def __init__(self, listings: Iterable[Listing]) -> None:
        self.listings = list(listings)
        self._by_key: dict[Key, Listing] = {}
        for item in self.listings:
            self._by_key.setdefault(item.key, item)
        self.loaded: dict[Key, Any] = {}

    def installed(self, key: Key) -> Listing | None:
        return self._by_key.get(key)

    def load(self, key: Key) -> Any:
        """Import one plugin and return its object. Raises on a broken plugin,
        and with the command to run on one whose extra is not installed."""
        if key not in self.loaded:
            listing = self._by_key[key]
            if not listing.ready:
                raise ConfigurationError(
                    problem=f"{listing.name} is not installed: its extra is missing",
                    cause=f"{listing.package}[{listing.extra}] needs {', '.join(listing.missing)}",
                    fix=listing.install,
                )
            self.loaded[key] = listing.entry_point.load()
        return self.loaded[key]

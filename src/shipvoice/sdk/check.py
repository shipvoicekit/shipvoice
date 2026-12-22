"""'shipvoice-sdk check': is an installed package a plugin ShipVoice will load?

Every entry point the package declares in 'shipvoice.plugins' is checked.

For an integration, named 'integration.<id>': the object loads, is built with
Integration and calls itself by the same id.

For any other: the name is '<slot>.<id>' with a known slot, the object loads, fits its slot's Protocol,
calls itself by the same slot and id, names its credentials as environment
variable names; and the package pins this SDK's contract.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from importlib.metadata import (
    EntryPoint,
    PackageNotFoundError,
    distribution,
)

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.plugins.contract import IntegrationPlugin
from shipvoice.sdk.registry import (
    GROUP,
    INTEGRATION,
    OLD_SDK_PACKAGE,
    SDK_PACKAGE,
    Problem,
    bound_problem,
    contract_problem,
    discover,
    listing_problems,
    sdk_pin,
    sdk_requirement,
)

_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def check_package(package: str) -> list[Problem]:
    """Every reason the installed package would be refused. Empty when it is fine."""
    try:
        dist = distribution(package)
    except PackageNotFoundError:
        return [
            Problem(
                problem=f"{package} is not installed",
                cause="check reads the package from this environment",
                fix=f"install it first, for example 'uv pip install {package}'",
            )
        ]
    declared = [ep for ep in dist.entry_points if ep.group == GROUP]
    integrations = [ep for ep in declared if _is_integration(ep)]
    eps = [ep for ep in declared if not _is_integration(ep)]
    renamed = _renamed_group_problem(package, dist.entry_points)
    if not declared:
        if renamed is not None:
            return [renamed]
        return [
            Problem(
                problem=f"{package} declares no plugin",
                cause=f"a plugin is an entry point in the {GROUP!r} group",
                fix=f'add [project.entry-points."{GROUP}"] to its pyproject.toml',
            )
        ]
    problems = [] if renamed is None else [renamed]
    problems.extend(listing_problems(discover(eps)))
    for ep in integrations:
        if ep.name in {i.name for i in discover([ep]) if not i.ready}:
            continue
        problems.extend(_integration_problems(dist.name, ep))
    if any(_requires_old_sdk(line) for line in dist.requires or []):
        problems.append(
            Problem(
                problem=f"{dist.name} requires {OLD_SDK_PACKAGE}, which ShipVoice no longer ships",
                cause=f"from 0.3 the SDK is part of the one package, {SDK_PACKAGE!r}",
                fix=f"require '{sdk_requirement()}' instead of {OLD_SDK_PACKAGE}",
            )
        )
    # The 'shipvoice' package is the contract; any other names the one it is built on.
    if dist.name != SDK_PACKAGE:
        pin = contract_problem(dist.name, sdk_pin(dist))
        if pin is not None:
            problems.append(pin)
        bound = bound_problem(dist.name, dist)
        if bound is not None:
            problems.append(bound)
    # A plugin of ours whose extra is not installed here cannot load here; it is
    # checked where its extra is.
    unready = {item.name for item in discover(declared) if not item.ready}
    for ep in eps:
        slot, _, plugin_id = ep.name.partition(".")
        if slot not in PROTOCOLS or not plugin_id or ep.name in unready:
            continue
        problems.extend(
            _object_problems(dist.name, ep.name, ep.value, slot, plugin_id, ep)
        )
    return problems


def _object_problems(
    package: str, name: str, target: str, slot: str, plugin_id: str, ep: EntryPoint
) -> list[Problem]:
    try:
        plugin = ep.load()
    except Exception as error:  # a broken plugin is reported, not raised
        return [
            Problem(
                problem=f"{name} in {package} does not load",
                cause=f"importing {target} raised {type(error).__name__}: {error}",
                fix=f"fix the import in {package}",
            )
        ]
    problems: list[Problem] = []
    if not isinstance(plugin, PROTOCOLS[slot]):
        problems.append(
            Problem(
                problem=f"{name} does not fit the {slot} Protocol",
                cause=f"{target} lacks an attribute or method the {slot} slot needs",
                fix=f"compare it with shipvoice.sdk.contracts.PROTOCOLS[{slot!r}]",
            )
        )
        return problems
    if (getattr(plugin, "slot", None), getattr(plugin, "id", None)) != (
        slot,
        plugin_id,
    ):
        problems.append(
            Problem(
                problem=f"{name} calls itself {getattr(plugin, 'slot', None)}.{getattr(plugin, 'id', None)}",
                cause="the entry point's name and the object's slot and id must agree",
                fix=f"rename the entry point, or set slot={slot!r} and id={plugin_id!r}",
            )
        )
    for credential in getattr(plugin, "credentials", ()):
        if not isinstance(credential, str) or not _ENV_NAME.match(credential):
            problems.append(
                Problem(
                    problem=f"{name} names a credential {credential!r}",
                    cause="a credential is the name of an environment variable, like 'ACME_API_KEY'",
                    fix="use upper case letters, digits and underscores",
                )
            )
    return problems


# The group integrations used before SDK 0.3. Only named here to say it moved.
_OLD_GROUP = "shipvoice.integrations"


def _renamed_group_problem(package: str, eps: Iterable[EntryPoint]) -> Problem | None:
    """A package still declaring the old integrations group, or None."""
    old = sorted(ep.name for ep in eps if ep.group == _OLD_GROUP)
    if not old:
        return None
    return Problem(
        problem=f"{package} declares {', '.join(old)} in {_OLD_GROUP!r}, which ShipVoice no longer reads",
        cause=(
            f"SDK 0.3 renamed the group to {GROUP!r}; imports moved from"
            " shipvoice.sdk.integrations to shipvoice.sdk.plugins and from"
            " shipvoice.integrations.<id> to shipvoice.plugins.<id>"
        ),
        fix=(
            f'rename [project.entry-points."{_OLD_GROUP}"] to'
            f' [project.entry-points."{GROUP}"], keep the names, and update the imports'
        ),
    )


def _requires_old_sdk(line: str) -> bool:
    try:
        name = Requirement(line).name
    except InvalidRequirement:
        return False
    return canonicalize_name(name) == OLD_SDK_PACKAGE


def _is_integration(ep: EntryPoint) -> bool:
    return ep.name.partition(".")[0] == INTEGRATION


def _integration_problems(package: str, ep: EntryPoint) -> list[Problem]:
    slot, _, integration_id = ep.name.partition(".")
    if slot != INTEGRATION or not integration_id:
        return [
            Problem(
                problem=f"integration {ep.name!r} in {package} has no valid name",
                cause=f"an integration's entry point in {GROUP!r} is named 'integration.<id>'",
                fix=f"rename the entry point in {package}'s pyproject.toml",
            )
        ]
    try:
        plugin = ep.load()
    except Exception as error:  # a broken plugin is reported, not raised
        return [
            Problem(
                problem=f"{ep.name} in {package} does not load",
                cause=f"importing {ep.value} raised {type(error).__name__}: {error}",
                fix=f"fix the import in {package}",
            )
        ]
    if not isinstance(plugin, IntegrationPlugin):
        return [
            Problem(
                problem=f"{ep.name} does not fit the integration Protocol",
                cause=f"{ep.value} is not built with shipvoice.sdk.plugins.Integration",
                fix="build it with Integration(id=..., name=..., test=...)",
            )
        ]
    if plugin.id != integration_id:
        return [
            Problem(
                problem=f"{ep.name} calls itself integration.{plugin.id}",
                cause="the entry point's name and the object's id must agree",
                fix=f"rename the entry point, or set id={integration_id!r}",
            )
        ]
    return []


def plugin_packages() -> list[str]:
    """Every installed package that declares a plugin or an integration."""
    return sorted({item.package for item in discover()})

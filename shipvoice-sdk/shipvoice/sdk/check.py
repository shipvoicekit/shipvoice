"""'shipvoice-sdk check': is an installed package a plugin ShipVoice will load?

For an integration, in 'shipvoice.integrations': the name is
'integration.<id>', and the object loads, is built with Integration and calls
itself by the same id.

For each entry point the package declares in 'shipvoice.plugins': the name is
'<slot>.<id>' with a known slot, the object loads, fits its slot's Protocol,
calls itself by the same slot and id, names its credentials as environment
variable names; and the package pins this SDK's contract.
"""

from __future__ import annotations

import re
from importlib.metadata import (
    EntryPoint,
    PackageNotFoundError,
    distribution,
    entry_points,
)

from shipvoice.sdk.contracts import PROTOCOLS
from shipvoice.sdk.integrations.contract import GROUP as INTEGRATIONS
from shipvoice.sdk.integrations.contract import SLOT as INTEGRATION
from shipvoice.sdk.integrations.contract import IntegrationPlugin
from shipvoice.sdk.registry import (
    GROUP,
    Problem,
    bound_problem,
    contract_problem,
    discover,
    listing_problems,
    sdk_pin,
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
                fix=f"install it first, for example 'uv sync --package {package}'",
            )
        ]
    eps = [ep for ep in dist.entry_points if ep.group == GROUP]
    integrations = [ep for ep in dist.entry_points if ep.group == INTEGRATIONS]
    if not eps and not integrations:
        return [
            Problem(
                problem=f"{package} declares no plugin",
                cause=f"a plugin is an entry point in the {GROUP!r} or {INTEGRATIONS!r} group",
                fix=f'add [project.entry-points."{GROUP}"] to its pyproject.toml',
            )
        ]
    problems = listing_problems(discover(eps))
    for ep in integrations:
        problems.extend(_integration_problems(dist.name, ep))
    pin = contract_problem(dist.name, sdk_pin(dist))
    if pin is not None:
        problems.append(pin)
    bound = bound_problem(dist.name, dist)
    if bound is not None:
        problems.append(bound)
    for ep in eps:
        slot, _, plugin_id = ep.name.partition(".")
        if slot not in PROTOCOLS or not plugin_id:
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


def _integration_problems(package: str, ep: EntryPoint) -> list[Problem]:
    slot, _, integration_id = ep.name.partition(".")
    if slot != INTEGRATION or not integration_id:
        return [
            Problem(
                problem=f"integration {ep.name!r} in {package} has no valid name",
                cause=f"an entry point in {INTEGRATIONS!r} is named 'integration.<id>'",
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
                cause=f"{ep.value} is not built with shipvoice.sdk.integrations.Integration",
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
    names = {item.package for item in discover()}
    for ep in entry_points(group=INTEGRATIONS):
        dist = getattr(ep, "dist", None)
        if dist is not None:
            names.add(dist.name)
    return sorted(names)

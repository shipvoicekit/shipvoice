"""'shipvoice-sdk check': is an installed package a plugin ShipVoice will load?

For each entry point the package declares in 'shipvoice.plugins': the name is
'<slot>.<id>' with a known slot, the object loads, fits its slot's Protocol,
calls itself by the same slot and id, names its credentials as environment
variable names; and the package pins this SDK's contract.
"""

from __future__ import annotations

import re
from importlib.metadata import EntryPoint, PackageNotFoundError, distribution

from shipvoice_sdk.contracts import PROTOCOLS
from shipvoice_sdk.registry import (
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
    if not eps:
        return [
            Problem(
                problem=f"{package} declares no plugin",
                cause=f"a plugin is an entry point in the {GROUP!r} group",
                fix=f'add [project.entry-points."{GROUP}"] to its pyproject.toml',
            )
        ]
    problems = listing_problems(discover(eps))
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
                fix=f"compare it with shipvoice_sdk.contracts.PROTOCOLS[{slot!r}]",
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


def plugin_packages() -> list[str]:
    """Every installed package that declares a plugin."""
    return sorted({item.package for item in discover()})

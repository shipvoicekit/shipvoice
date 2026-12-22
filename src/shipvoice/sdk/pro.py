"""'shipvoice-sdk check --pro': does a plugin fit the versions ShipVoice Pro runs?

A community plugin is installed beside ShipVoice Pro and held to Pro's own
pinned versions (Pro's phase 143). This reads those pins, one list per Pro
release, kept in this public repository under 'pro/<version>/constraints.txt',
and reports, before an agency ever pastes the plugin's URL:

- each requirement of the plugin that no version Pro runs satisfies;
- each integration id that one of Mahimai Labs' own plugins already uses.

Pro runs the same check, with uv's full resolver, when the plugin is added.
"""

from __future__ import annotations

import re
import urllib.request
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from shipvoice.sdk.registry import GROUP, INTEGRATION, SDK_PACKAGE, Problem

RAW = "https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/pro"
OFFICIAL = "shipvoice-integration-"
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;#]+)")
_REQ = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*\(?([^;)]*)\)?\s*(?:;(.*))?$"
)
_CLAUSE = re.compile(r"^\s*(~=|==|!=|>=|<=|>|<)\s*([^\s,]+)\s*$")


def _name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def pins(text: str) -> dict[str, str]:
    """Each package Pro pins, by its normalised name."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = _PIN.match(line.strip())
        if match:
            found[_name(match[1])] = match[2]
    return found


def _version(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in value.split("."):
        digits = re.match(r"\d+", piece)
        if not digits:
            break
        parts.append(int(digits[0]))
    return tuple(parts)


def _holds(version: str, operator: str, wanted: str) -> bool:
    if wanted.endswith(".*") and operator in ("==", "!="):
        same = (
            version.split(".")[: len(wanted.split(".")) - 1] == wanted.split(".")[:-1]
        )
        return same if operator == "==" else not same
    have, want = _version(version), _version(wanted)
    size = max(len(have), len(want))
    have, want = have + (0,) * (size - len(have)), want + (0,) * (size - len(want))
    if operator == "==":
        return have == want
    if operator == "!=":
        return have != want
    if operator == ">=":
        return have >= want
    if operator == "<=":
        return have <= want
    if operator == ">":
        return have > want
    if operator == "<":
        return have < want
    # '~=': at least this, within its last named part.
    prefix = _version(wanted)[:-1]
    return have >= want and have[: len(prefix)] == prefix


def satisfied(version: str, specifier: str) -> bool:
    """Whether a version meets a requirement's specifier ('>=1,<2')."""
    for clause in filter(None, (c.strip() for c in specifier.split(","))):
        match = _CLAUSE.match(clause)
        if match and not _holds(version, match[1], match[2]):
            return False
    return True


def load(pro: str) -> str:
    """Pro's pins: a local file, or a release ('latest' or '0.37.12')."""
    path = Path(pro)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    version = pro.removeprefix("v")
    with urllib.request.urlopen(
        f"{RAW}/{version}/constraints.txt", timeout=30
    ) as answer:
        return str(answer.read().decode("utf-8"))


def _shipped_ids() -> set[str]:
    """Every integration id the 'shipvoice' package itself ships."""
    try:
        ours = distribution(SDK_PACKAGE)
    except PackageNotFoundError:
        return set()
    return {
        point.name.partition(".")[2]
        for point in ours.entry_points
        if point.group == GROUP and point.name.partition(".")[0] == INTEGRATION
    }


def fit_problems(package: str, constraints: str) -> list[Problem]:
    """Every way the installed package would not fit Pro. Empty when it fits."""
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
    pinned = pins(constraints)
    problems: list[Problem] = []
    for requirement in dist.requires or []:
        match = _REQ.match(requirement)
        if not match or (match[3] and "extra" in match[3]):
            continue
        name, specifier = _name(match[1]), match[2].strip()
        if name in pinned and specifier and not satisfied(pinned[name], specifier):
            problems.append(
                Problem(
                    problem=f"{package} needs {name}{specifier}, and ShipVoice Pro runs {name} {pinned[name]}",
                    cause="a plugin is installed beside Pro and never changes a version Pro runs",
                    fix=f"widen the requirement so {name} {pinned[name]} meets it",
                )
            )
    # Pro's own integrations: in today's lists each is its own package; from 0.3
    # every id the 'shipvoice' package ships is taken as well.
    official = {
        name.removeprefix(OFFICIAL).replace("-", "_")
        for name in pinned
        if name.startswith(OFFICIAL) and _name(dist.name) != name
    }
    if _name(dist.name) != SDK_PACKAGE:
        official |= _shipped_ids()
    for point in dist.entry_points:
        slot, _, integration_id = point.name.partition(".")
        if point.group != GROUP or slot != INTEGRATION:
            continue
        if integration_id in official:
            problems.append(
                Problem(
                    problem=f"{package} uses the id {integration_id!r}, which ShipVoice Pro's own plugin uses",
                    cause="an id names one integration in an install",
                    fix="pick an id of your own, in the entry point and in Integration(id=...)",
                )
            )
    return problems

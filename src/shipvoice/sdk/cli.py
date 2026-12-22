"""The 'shipvoice-sdk' command: check a plugin package, or start a new one."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shipvoice.sdk.check import check_package, plugin_packages
from shipvoice.sdk.new import KINDS, NewError, new_package
from shipvoice.sdk.pro import fit_problems, load
from shipvoice.sdk.version import CONTRACT_VERSION, __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shipvoice-sdk", description="Build ShipVoice plugins."
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__} (contract {CONTRACT_VERSION})",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check installed plugin packages")
    check.add_argument(
        "packages", nargs="*", help="package names; every installed plugin when none"
    )
    check.add_argument(
        "--pro",
        metavar="VERSION",
        help="also check each package fits this ShipVoice Pro release's versions"
        " ('latest', a version, or a constraints.txt file)",
    )
    new = commands.add_parser("new", help="start a plugin package")
    new.add_argument("slot", choices=sorted([*KINDS, "integration"]))
    new.add_argument("id")
    new.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="the repository root (default: here)",
    )
    args = parser.parse_args(argv)

    if args.command == "new":
        try:
            folder = new_package(args.slot, args.id, args.root)
        except NewError as error:
            print(error, file=sys.stderr)
            return 1
        print(
            f"Wrote {folder}. Next: 'uv pip install -e {folder}', then 'uv run pytest {folder}/tests'."
        )
        return 0

    packages = args.packages or plugin_packages()
    constraints = ""
    if args.pro:
        try:
            constraints = load(args.pro)
        except OSError as error:
            print(
                f"ShipVoice Pro {args.pro}'s versions could not be read: {error}",
                file=sys.stderr,
            )
            return 1
    failed = 0
    for package in packages:
        problems = check_package(package)
        if args.pro:
            problems = [*problems, *fit_problems(package, constraints)]
        if problems:
            failed += 1
            for problem in problems:
                print(f"{package}: {problem}")
        else:
            print(f"{package}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

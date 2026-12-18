"""The 'shipvoice-sdk' command: check a plugin package, or start a new one."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shipvoice_sdk.check import check_package, plugin_packages
from shipvoice_sdk.new import KINDS, NewError, new_package
from shipvoice_sdk.version import CONTRACT_VERSION, __version__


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
    new = commands.add_parser("new", help="start a plugin package")
    new.add_argument("slot", choices=sorted(KINDS))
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
            f"Wrote {folder}. Next: 'uv sync --all-packages', then 'uv run pytest {folder}/tests'."
        )
        return 0

    packages = args.packages or plugin_packages()
    failed = 0
    for package in packages:
        problems = check_package(package)
        if problems:
            failed += 1
            for problem in problems:
                print(f"{package}: {problem}")
        else:
            print(f"{package}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

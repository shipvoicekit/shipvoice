"""The 'shipvoice-sdk' command: check a plugin package, start a new one, serve a queue,
put a LiveKit agent on autoscaled workers, review what an agent could not answer."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shipvoice.sdk.check import check_package, plugin_packages
from shipvoice.sdk.extras import MissingExtra
from shipvoice.sdk.new import KINDS, NewError, new_package
from shipvoice.sdk.pro import fit_problems, load
from shipvoice.sdk.version import CONTRACT_VERSION, __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shipvoice-sdk", description="Tools for ShipVoice plugins and agents."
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
    queue = commands.add_parser("queue", help="run a call queue's backend")
    serve = queue.add_subparsers(dest="action", required=True).add_parser(
        "serve", help="the queue's API for agents and for @shipvoice/queue-ui"
    )
    serve.add_argument("name", help="the queue's name, as in Queue(name, seats=...)")
    serve.add_argument("--seats", type=int, required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8090)
    serve.add_argument(
        "--db",
        help="postgresql://... or sqlite:///... (default: SHIPVOICE_QUEUE_DB, or a file here)",
    )
    serve.add_argument(
        "--workers",
        type=int,
        default=1,
        help="processes to run; more than 1 needs Postgres",
    )
    serve.add_argument(
        "--origin",
        action="append",
        default=[],
        help="a site whose pages may read it, such as https://console.example.com",
    )
    autoscale = commands.add_parser(
        "autoscale", help="run your LiveKit agent on workers that come and go"
    )
    cloudflare = autoscale.add_subparsers(dest="host", required=True).add_parser(
        "cloudflare", help="write what Cloudflare needs, beside your agent"
    )
    cloudflare.add_argument("agent", help="your agent's file, such as agent.py")
    cloudflare.add_argument(
        "--name", required=True, help="the agent_name in your agent, such as front-desk"
    )
    cloudflare.add_argument(
        "--seats", type=int, default=3, help="calls one worker takes (default: 3)"
    )
    learning = commands.add_parser(
        "learning", help="answer and approve what your agent could not"
    )
    learning.add_argument(
        "--approved",
        action="store_true",
        help="change or remove answers the agent already has",
    )
    args = parser.parse_args(argv)

    if args.command == "learning":
        try:
            from shipvoice.learning._review import main as review

            refused = review(approved=args.approved)
        except MissingExtra as missing:
            refused = str(missing)
        if refused:
            print(refused, file=sys.stderr)
        return 1 if refused else 0

    if args.command == "autoscale":
        from shipvoice.sdk.autoscale import HostError, write_cloudflare

        try:
            folder = write_cloudflare(Path.cwd(), args.agent, args.name, args.seats)
        except HostError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"Wrote {folder.name}/. Next: cd {folder.name} && npm install")
        return 0

    if args.command == "queue":
        try:
            from shipvoice.queue._server import serve as serve_queue

            refused = serve_queue(
                args.name,
                args.seats,
                host=args.host,
                port=args.port,
                origins=args.origin,
                db=args.db,
                workers=args.workers,
            )
        except MissingExtra as missing:
            refused = str(missing)
        if refused:
            print(refused, file=sys.stderr)
        return 1 if refused else 0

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

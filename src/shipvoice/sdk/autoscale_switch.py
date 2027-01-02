"""'shipvoice-sdk autoscale cloudflare switch': release a new version of your agent on
Cloudflare without cutting a live call.

Deploying over the live Worker is what cuts calls: a few minutes later Cloudflare replaces
every running container, with about 20 seconds' notice. So the agent lives on two Workers
in turn, '<name>' and '<name>-b'. A switch deploys the one that is not live, waits until its
spare workers have registered with LiveKit, then stops the old fleet the way
'POST /fleet/down' does: no new call, and the live ones run to their end. Both use the same
agent_name, so LiveKit sends calls to either while they overlap.

It runs 'npx wrangler' in the folder that 'shipvoice-sdk autoscale cloudflare' wrote, and
keeps which Worker is live in '.switch.json' there.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STATE = ".switch.json"
SUFFIX = "-b"
_URL = re.compile(r"https://([a-z0-9-]+)\.([a-z0-9-]+)\.workers\.dev")
_MAX_NAME = 63


class SwitchError(RuntimeError):
    """The switch stopped; the live fleet was left as it was."""


@dataclass
class Reply:
    status: int
    body: Any = None


Http = Callable[[str, str, str], Reply]  # method, url, token
Run = Callable[[Sequence[str], Path], "subprocess.CompletedProcess[str]"]


def http(method: str, url: str, token: str) -> Reply:
    """One request to a Worker of this fleet, with its token."""
    request = urllib.request.Request(
        url,
        data=b"" if method == "POST" else None,
        method=method,
        headers={"Authorization": f"Bearer {token}", "User-Agent": "shipvoice-sdk"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as error:
        raw, status = error.read().decode(errors="replace"), error.code
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return Reply(0)
    try:
        return Reply(status, json.loads(raw))
    except ValueError:
        return Reply(status, raw)


def run(args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args), cwd=cwd, capture_output=True, text=True, check=False
    )


def read_config(folder: Path) -> dict[str, Any]:
    """wrangler.jsonc, without its comments."""
    path = folder / "wrangler.jsonc"
    if not path.is_file():
        raise SwitchError(
            f"No wrangler.jsonc in {folder}. Run this in the cloudflare folder that"
            " 'shipvoice-sdk autoscale cloudflare' wrote."
        )
    text = re.sub(
        r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.MULTILINE
    )
    config: dict[str, Any] = json.loads(text)
    return config


def read_secrets(path: Path) -> dict[str, str]:
    """The secrets file wrangler takes: KEY=value lines, or a JSON object."""
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith("{"):
        return {str(k): str(v) for k, v in json.loads(text).items()}
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def other(live: str, base: str) -> str:
    return base + SUFFIX if live == base else base


def url_for(known: str, name: str) -> str:
    """The workers.dev address of Worker 'name', from the address of another of yours."""
    found = _URL.match(known)
    if not found:
        raise SwitchError(f"{known} is not a workers.dev address.")
    return f"https://{name}.{found.group(2)}.workers.dev"


@dataclass
class Switch:
    folder: Path
    secrets: Path
    live: str | None = None
    ready_timeout_s: float = 300.0
    delete_old: bool = False
    drain_timeout_s: float = 2 * 60 * 60
    poll_s: float = 5.0
    http: Http = http
    run: Run = run
    sleep: Callable[[float], None] = time.sleep
    say: Callable[[str], None] = print
    clock: Callable[[], float] = time.monotonic
    _state: dict[str, str] = field(default_factory=dict)
    _config: dict[str, Any] = field(default_factory=dict)

    def __call__(self) -> str:
        """Switch, and return the Worker now live."""
        config = read_config(self.folder)
        self._config = config
        base = str(config["name"])
        if len(base) + len(SUFFIX) > _MAX_NAME:
            raise SwitchError(
                f"{base!r} is too long to add {SUFFIX!r}: 61 characters at most."
            )
        if "GET /fleet" not in (self.folder / "index.ts").read_text(encoding="utf-8"):
            raise SwitchError(
                "This index.ts predates switch: it can't show an old fleet finishing. Write a"
                " fresh folder with 'shipvoice-sdk autoscale cloudflare' and copy its index.ts here."
            )
        spare = int(config.get("vars", {}).get("SHIPVOICE_AUTOSCALE_MIN_SPARE", "2"))
        secrets = read_secrets(self.secrets)
        self.token = secrets.get("SHIPVOICE_AUTOSCALE_TOKEN") or os.environ.get(
            "SHIPVOICE_AUTOSCALE_TOKEN", ""
        )
        if not self.token:
            raise SwitchError(f"No SHIPVOICE_AUTOSCALE_TOKEN in {self.secrets}.")
        self._state = self._load()
        live = self.live or self._state.get("live") or base
        if live not in (base, base + SUFFIX):
            raise SwitchError(f"{live!r} is not {base!r} or {base + SUFFIX!r}.")
        target = other(live, base)
        self._check_target(target)

        self.say(f"Deploying {target} (live now: {live}).")
        target_url = self._deploy(target)
        live_url = url_for(target_url, live)
        self._up(target_url)
        try:
            ready = self._wait_ready(target_url, spare)
        except SwitchError:
            self.http("POST", f"{target_url}/fleet/down", self.token)
            raise
        self.say(f"{target}: {ready} spare workers registered.")

        old = self.http("POST", f"{live_url}/fleet/down", self.token)
        if old.status == 200 and isinstance(old.body, dict):
            workers = old.body.get("workers", [])
            self.say(
                f"{live}: stopped; {len(workers)} workers take no new call and finish the ones"
                " they have."
            )
        else:
            self.say(f"{live}: not running (HTTP {old.status}), nothing to stop.")
        self._save({"live": target, "url": target_url})

        if self.delete_old:
            self._delete_after_drain(live, live_url)
        else:
            self.say(
                f"Live: {target}. When {live_url}/fleet shows no worker running, delete the old"
                f" one: npx wrangler delete --name {live}, then its container apps"
                " (npx wrangler containers list)."
            )
        return target

    # the steps

    def _load(self) -> dict[str, str]:
        path = self.folder / STATE
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}

    def _save(self, state: dict[str, str]) -> None:
        (self.folder / STATE).write_text(
            json.dumps(state, indent=2) + "\n", encoding="utf-8"
        )

    def _check_target(self, target: str) -> None:
        """Never deploy over a Worker that still serves calls: that is what cuts them."""
        known = self._state.get("url")
        if known:
            status = self.http("GET", f"{url_for(known, target)}/fleet", self.token)
            if status.status == 200 and isinstance(status.body, dict):
                if not status.body.get("down"):
                    raise SwitchError(
                        f"{target} is up too: stop it first, or pass --live {target}."
                    )
                running = [
                    w for w in status.body.get("workers", []) if w.get("running")
                ]
                if running:
                    raise SwitchError(
                        f"{target} still has {len(running)} workers finishing calls. Wait until"
                        f" {url_for(known, target)}/fleet shows none running, then switch."
                    )
            return
        if self.live:
            return  # you said which one is live: the other is yours to deploy over
        listed = self.run(
            ["npx", "wrangler", "deployments", "list", "--name", target], self.folder
        )
        if listed.returncode == 0:
            raise SwitchError(
                f"{target} exists and this folder has no {STATE} to tell whether it serves calls."
                f" Delete it (npx wrangler delete --name {target}), or pass --live with the one"
                " live now."
            )

    def _config_file(self, name: str) -> Path:
        """wrangler.jsonc as Worker 'name', in the same folder so its paths still hold.

        'wrangler deploy --name' renames the Worker but not everything of its containers,
        so the other Worker gets a config of its own, with its container apps named for it.
        """
        config = json.loads(json.dumps(self._config))
        config["name"] = name
        for app in config.get("containers", []):
            app["name"] = f"{name}-{str(app['class_name']).lower()}"
        path = self.folder / f".switch-{name}.jsonc"
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        return path

    def _wrangler(self, name: str, *args: str) -> subprocess.CompletedProcess[str]:
        path = self._config_file(name)
        try:
            return self.run(["npx", "wrangler", *args, "-c", path.name], self.folder)
        finally:
            path.unlink(missing_ok=True)

    def _deploy(self, target: str) -> str:
        for _ in range(3):
            done = self._wrangler(target, "deploy", "--secrets-file", str(self.secrets))
            output = done.stdout + done.stderr
            # the Worker is up but its containers' settings are not: wrangler asks for a rerun
            if (
                done.returncode == 0
                or "Re-run the same `wrangler deploy`" not in output
            ):
                break
            self.say(
                f"{target}: wrangler asks to deploy again to finish the containers."
            )
        if done.returncode != 0:
            raise SwitchError(
                f"wrangler deploy failed; {target} is not live:\n{output[-2000:]}"
            )
        for found in _URL.finditer(output):
            if found.group(1) == target:
                return found.group(0)
        raise SwitchError(
            f"Deployed {target}, but wrangler printed no workers.dev address for it: switch needs"
            " workers_dev on."
        )

    def _up(self, url: str) -> None:
        """A brand-new Worker's address can answer 404 (Cloudflare error 1042) for a while."""
        deadline = self.clock() + 120
        while True:
            reply = self.http("POST", f"{url}/fleet/up", self.token)
            if reply.status == 200:
                return
            if self.clock() > deadline:
                raise SwitchError(f"{url}/fleet/up kept answering HTTP {reply.status}.")
            self.sleep(self.poll_s)

    def _wait_ready(self, url: str, spare: int) -> int:
        deadline = self.clock() + self.ready_timeout_s
        ready = 0
        while True:
            reply = self.http("GET", f"{url}/autoscale/fleet", self.token)
            if reply.status == 200 and isinstance(reply.body, dict):
                ready = sum(
                    1 for w in reply.body.get("workers", []) if not w.get("booting")
                )
                if ready >= spare:
                    return ready
            if self.clock() > deadline:
                raise SwitchError(
                    f"Only {ready} of {spare} spare workers registered in"
                    f" {self.ready_timeout_s:.0f} s: stopped the new fleet and left the live one"
                    " as it was."
                )
            self.sleep(self.poll_s)

    def _delete_after_drain(self, old: str, url: str) -> None:
        deadline = self.clock() + self.drain_timeout_s
        while True:
            reply = self.http("GET", f"{url}/fleet", self.token)
            if reply.status != 200 or not isinstance(reply.body, dict):
                self.say(
                    f"{old} can't show its workers (HTTP {reply.status}), so it is not deleted."
                    f" Delete it once its calls are over: npx wrangler delete --name {old}"
                )
                return
            running = [
                w["id"] for w in reply.body.get("workers", []) if w.get("running")
            ]
            if not running:
                break
            if self.clock() > deadline:
                self.say(
                    f"{old} still has {len(running)} workers running; not deleted."
                )
                return
            self.sleep(max(self.poll_s, 15.0))
        gone = self._wrangler(old, "delete", "--force")
        if gone.returncode != 0:
            self.say(f"Could not delete {old}:\n{(gone.stdout + gone.stderr)[-1000:]}")
            return
        if self.live:
            return  # you said which one is live: the other is yours to deploy over
        listed = self.run(
            ["npx", "wrangler", "containers", "list", "--json"], self.folder
        )
        apps = []
        if listed.returncode == 0:
            try:
                names = {f"{old}-agentworker", f"{old}-backend"}
                apps = [
                    a["id"] for a in json.loads(listed.stdout) if a.get("name") in names
                ]
            except ValueError:
                apps = []
        for app in apps:
            self.run(["npx", "wrangler", "containers", "delete", app], self.folder)
        self.say(f"Deleted {old} and {len(apps)} container apps.")

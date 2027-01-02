"""'shipvoice-sdk autoscale cloudflare switch': the other Worker goes live, the old fleet
finishes its calls, and a live fleet is never deployed over."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shipvoice.sdk.autoscale_switch import (
    STATE,
    Reply,
    Switch,
    SwitchError,
    read_secrets,
)
from shipvoice.sdk.cli import main

SUB = "you"


def url(name: str) -> str:
    return f"https://{name}.{SUB}.workers.dev"


class Cloud:
    """Workers as the switch sees them: wrangler in a shell, and their HTTP routes."""

    def __init__(self) -> None:
        self.deployed: set[str] = set()
        self.up: dict[str, bool] = {}
        self.ready: dict[str, list[int]] = {}  # replies of /autoscale/fleet, in turn
        self.finishing: dict[
            str, list[list[bool]]
        ] = {}  # replies of GET /fleet, in turn
        self.calls: list[tuple[str, str]] = []
        self.commands: list[list[str]] = []
        self.up_fails: int = 0
        self.configs: list[dict[str, object]] = []
        self.deleted: list[str] = []
        self.apps = [
            {"id": "a1", "name": "desk-autoscale-agentworker"},
            {"id": "a2", "name": "desk-autoscale-backend"},
            {"id": "b1", "name": "desk-autoscale-b-agentworker"},
        ]

    def run(self, args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        args = list(args)
        self.commands.append(args)
        out, code = "", 0
        if args[:3] == ["npx", "wrangler", "deploy"]:
            config = json.loads((cwd / args[args.index("-c") + 1]).read_text())
            name = config["name"]
            self.configs.append(config)
            self.deployed.add(name)
            out = f"Uploaded {name}\nDeployed {name} triggers\n  {url(name)}\n"
        elif args[:4] == ["npx", "wrangler", "deployments", "list"]:
            code = 0 if args[-1] in self.deployed else 1
        elif args[:3] == ["npx", "wrangler", "delete"]:
            config = json.loads((cwd / args[args.index("-c") + 1]).read_text())
            self.deleted.append(config["name"])
            self.deployed.discard(config["name"])
        elif args[:4] == ["npx", "wrangler", "containers", "list"]:
            out = json.dumps(self.apps)
        return subprocess.CompletedProcess(args, code, out, "")

    def http(self, method: str, address: str, token: str) -> Reply:
        assert token == "tok"
        self.calls.append((method, address))
        name = address.removeprefix("https://").split(".")[0]
        path = "/" + address.split("/", 3)[3]
        if name not in self.deployed:
            return Reply(404, "error code: 1042")
        if (method, path) == ("POST", "/fleet/up"):
            if self.up_fails:
                self.up_fails -= 1
                return Reply(404, "error code: 1042")
            self.up[name] = True
            return Reply(200, {"started": True})
        if (method, path) == ("POST", "/fleet/down"):
            was = self.up.get(name, False)
            self.up[name] = False
            return Reply(
                200, {"backend": "stopping", "workers": ["w-1"] if was else []}
            )
        if (method, path) == ("GET", "/autoscale/fleet"):
            if not self.up.get(name):
                return Reply(503, "the fleet is down")
            turns = self.ready.get(name, [2])
            n = turns.pop(0) if len(turns) > 1 else turns[0]
            workers = [{"id": f"w{i}", "booting": i >= n} for i in range(2)]
            return Reply(200, {"workers": workers})
        if (method, path) == ("GET", "/fleet"):
            turns = self.finishing.get(name, [[]])
            running = turns.pop(0) if len(turns) > 1 else turns[0]
            return Reply(
                200,
                {
                    "down": not self.up.get(name, False),
                    "workers": [
                        {"id": f"w{i}", "running": r} for i, r in enumerate(running)
                    ],
                },
            )
        return Reply(404, "not found")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    home = tmp_path / "cloudflare"
    home.mkdir()
    (home / "wrangler.jsonc").write_text(
        '{\n  // the Worker\n  "name": "desk-autoscale",\n'
        '  "vars": { "SHIPVOICE_AUTOSCALE_MIN_SPARE": "2" },\n'
        '  "containers": [{ "class_name": "AgentWorker" }, { "class_name": "Backend" }]\n}\n'
    )
    (home / "index.ts").write_text("//   GET /fleet   whether the fleet is down\n")
    (tmp_path / ".env.local").write_text(
        'LIVEKIT_URL=wss://x\nSHIPVOICE_AUTOSCALE_TOKEN="tok"\n'
    )
    return home


@pytest.fixture
def cloud() -> Cloud:
    made = Cloud()
    made.deployed.add("desk-autoscale")  # the first 'npx wrangler deploy'
    made.up["desk-autoscale"] = True
    return made


def switch(folder: Path, cloud: Cloud, **kw: object) -> Switch:
    told: list[str] = []
    made = Switch(
        folder=folder,
        secrets=folder.parent / ".env.local",
        http=cloud.http,
        run=cloud.run,
        sleep=lambda _s: None,
        say=told.append,
        **kw,  # type: ignore[arg-type]
    )
    made.told = told  # type: ignore[attr-defined]
    return made


def state(folder: Path) -> dict[str, str]:
    data: dict[str, str] = json.loads((folder / STATE).read_text())
    return data


def test_first_switch_goes_to_b_and_stops_the_old_fleet_after_the_new_is_ready(
    folder: Path, cloud: Cloud
) -> None:
    assert switch(folder, cloud)() == "desk-autoscale-b"
    deploy = [c for c in cloud.commands if c[:3] == ["npx", "wrangler", "deploy"]]
    assert deploy == [
        [
            "npx",
            "wrangler",
            "deploy",
            "--secrets-file",
            str(folder.parent / ".env.local"),
            "-c",
            ".switch-desk-autoscale-b.jsonc",
        ]
    ]
    # its own name, and container apps of its own, not the live Worker's
    assert cloud.configs[0]["name"] == "desk-autoscale-b"
    assert cloud.configs[0]["containers"] == [
        {"class_name": "AgentWorker", "name": "desk-autoscale-b-agentworker"},
        {"class_name": "Backend", "name": "desk-autoscale-b-backend"},
    ]
    assert not list(folder.glob(".switch-*.jsonc"))  # cleaned up
    # the new one is ready before the old one is asked to stop
    order = [c for c in cloud.calls if c[0] == "POST" or "autoscale/fleet" in c[1]]
    assert order[0] == ("POST", f"{url('desk-autoscale-b')}/fleet/up")
    assert order[1] == ("GET", f"{url('desk-autoscale-b')}/autoscale/fleet")
    assert order[-1] == ("POST", f"{url('desk-autoscale')}/fleet/down")
    assert cloud.up == {"desk-autoscale": False, "desk-autoscale-b": True}
    assert state(folder) == {"live": "desk-autoscale-b", "url": url("desk-autoscale-b")}


def test_the_next_switch_goes_back(folder: Path, cloud: Cloud) -> None:
    switch(folder, cloud)()
    assert switch(folder, cloud)() == "desk-autoscale"
    assert cloud.up == {"desk-autoscale": True, "desk-autoscale-b": False}
    assert state(folder)["live"] == "desk-autoscale"


def test_a_new_worker_address_that_is_not_there_yet_is_retried(
    folder: Path, cloud: Cloud
) -> None:
    cloud.up_fails = 3
    assert switch(folder, cloud)() == "desk-autoscale-b"
    ups = [
        c for c in cloud.calls if c == ("POST", f"{url('desk-autoscale-b')}/fleet/up")
    ]
    assert len(ups) == 4


def test_it_waits_for_every_spare(folder: Path, cloud: Cloud) -> None:
    cloud.ready["desk-autoscale-b"] = [0, 1, 1, 2]
    switch(folder, cloud)()
    polls = [
        c for c in cloud.calls if c[1].endswith("-b.you.workers.dev/autoscale/fleet")
    ]
    assert len(polls) == 4


def test_spares_that_never_come_stop_the_new_fleet_and_leave_the_live_one(
    folder: Path, cloud: Cloud
) -> None:
    cloud.ready["desk-autoscale-b"] = [1]
    ticks = iter(range(0, 10_000, 10))
    made = switch(folder, cloud, ready_timeout_s=60)
    made.clock = lambda: float(next(ticks))
    with pytest.raises(SwitchError, match="Only 1 of 2"):
        made()
    assert cloud.up == {"desk-autoscale": True, "desk-autoscale-b": False}
    assert ("POST", f"{url('desk-autoscale')}/fleet/down") not in cloud.calls
    assert not (folder / STATE).exists()


def test_a_failed_deploy_changes_nothing(folder: Path, cloud: Cloud) -> None:
    def failing(args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        if list(args)[:3] == ["npx", "wrangler", "deploy"]:
            return subprocess.CompletedProcess(args, 1, "", "build failed")
        return cloud.run(args, cwd)

    made = switch(folder, cloud)
    made.run = failing
    with pytest.raises(SwitchError, match="build failed"):
        made()
    assert cloud.up == {"desk-autoscale": True}
    assert not any(c[0] == "POST" for c in cloud.calls)


def test_a_deploy_wrangler_asks_to_rerun_is_run_again(
    folder: Path, cloud: Cloud
) -> None:
    tries: list[int] = []

    def half_done(args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        if list(args)[:3] == ["npx", "wrangler", "deploy"] and not tries:
            tries.append(1)
            return subprocess.CompletedProcess(
                args,
                1,
                "",
                "The Worker version was deployed, but its Durable Object-managed Container"
                " application settings were not fully applied. Re-run the same `wrangler"
                " deploy` command to retry and finish deployment.",
            )
        return cloud.run(args, cwd)

    made = switch(folder, cloud)
    made.run = half_done
    assert made() == "desk-autoscale-b"
    assert tries == [1]


def test_never_deploys_over_a_fleet_still_finishing_calls(
    folder: Path, cloud: Cloud
) -> None:
    switch(folder, cloud)()  # b live, the first one finishing
    cloud.finishing["desk-autoscale"] = [[True, False]]
    before = len(cloud.commands)
    with pytest.raises(SwitchError, match="1 workers finishing calls"):
        switch(folder, cloud)()
    assert not any(
        c[:3] == ["npx", "wrangler", "deploy"] for c in cloud.commands[before:]
    )


def test_never_deploys_over_a_fleet_that_is_up(folder: Path, cloud: Cloud) -> None:
    switch(folder, cloud)()
    cloud.up["desk-autoscale"] = True  # someone started it again
    with pytest.raises(SwitchError, match="is up too"):
        switch(folder, cloud)()


def test_without_state_an_existing_b_is_not_deployed_over(
    folder: Path, cloud: Cloud
) -> None:
    cloud.deployed.add("desk-autoscale-b")
    with pytest.raises(SwitchError, match="exists"):
        switch(folder, cloud)()
    assert switch(folder, cloud, live="desk-autoscale-b")() == "desk-autoscale"


def test_delete_old_after_waits_for_the_last_call(folder: Path, cloud: Cloud) -> None:
    cloud.finishing["desk-autoscale"] = [[True], [True], [False]]
    made = switch(folder, cloud, delete_old=True)
    made()
    checks = [c for c in cloud.calls if c == ("GET", f"{url('desk-autoscale')}/fleet")]
    assert len(checks) == 3
    assert cloud.deleted == ["desk-autoscale"]
    deleted = [
        c[-1]
        for c in cloud.commands
        if c[:4] == ["npx", "wrangler", "containers", "delete"]
    ]
    assert deleted == ["a1", "a2"]  # not the new Worker's


def test_delete_old_after_keeps_a_worker_that_cannot_show_its_fleet(
    folder: Path, cloud: Cloud
) -> None:
    def old_template(method: str, address: str, token: str) -> Reply:
        if method == "GET" and address == f"{url('desk-autoscale')}/fleet":
            return Reply(404, "not found")
        return cloud.http(method, address, token)

    made = switch(folder, cloud, delete_old=True)
    made.http = old_template
    made()
    assert not any(c[:3] == ["npx", "wrangler", "delete"] for c in cloud.commands)
    assert any("not deleted" in line for line in made.told)  # type: ignore[attr-defined]


def test_an_old_index_ts_is_refused(folder: Path, cloud: Cloud) -> None:
    (folder / "index.ts").write_text("// no status route\n")
    with pytest.raises(SwitchError, match="predates switch"):
        switch(folder, cloud)()
    assert cloud.commands == []


def test_secrets_files_of_both_kinds(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# keys\nexport A=1\nB='two'\n\nC=\"x=y\"\n")
    assert read_secrets(env) == {"A": "1", "B": "two", "C": "x=y"}
    js = tmp_path / "s.json"
    js.write_text('{"A": "1"}')
    assert read_secrets(js) == {"A": "1"}


def test_the_command_reports_a_refusal(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (folder / "index.ts").write_text("// old\n")
    monkeypatch.chdir(folder.parent)
    code = main(["autoscale", "cloudflare", "switch", "--secrets-file", ".env.local"])
    assert code == 1
    assert "predates switch" in capsys.readouterr().err


def test_the_template_answers_get_fleet() -> None:
    index = Path(__file__).parents[2] / "src/shipvoice/autoscale/_cloudflare/index.ts"
    text = index.read_text()
    assert 'request.method === "GET" && kind === "fleet"' in text
    assert "GET /fleet" in text  # what switch checks for

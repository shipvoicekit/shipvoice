"""'shipvoice-sdk autoscale cloudflare': the folder it writes beside a LiveKit agent."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shipvoice.autoscale.cloudflare import backend
from shipvoice.sdk.cli import main


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "agent.py").write_text("print('hi')\n")
    (tmp_path / "requirements.txt").write_text("shipvoice[autoscale]==0.33.0\n")
    (tmp_path / ".env.local").write_text("LIVEKIT_API_SECRET=not-for-the-image\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(*args: str) -> int:
    return main(["autoscale", "cloudflare", *args])


def config(project: Path) -> dict[str, object]:
    text = (project / "cloudflare" / "wrangler.jsonc").read_text()
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE))


def test_writes_one_folder_and_touches_nothing_else(project: Path) -> None:
    before = {p.name: p.read_text() for p in project.iterdir()}
    assert run("agent.py", "--name", "front-desk", "--seats", "3") == 0
    assert {p.name: p.read_text() for p in project.iterdir() if p.is_file()} == before
    written = {p.name for p in (project / "cloudflare").iterdir()}
    assert written == {
        ".gitignore",
        "Dockerfile",
        "index.ts",
        "package-lock.json",
        "package.json",
        "wrangler.jsonc",
    }
    for path in (project / "cloudflare").iterdir():
        assert "@@" not in path.read_text(), path.name


def test_settings_follow_the_agent(project: Path) -> None:
    assert run("agent.py", "--name", "front-desk", "--seats", "6") == 0
    written = config(project)
    assert written["name"] == "front-desk-autoscale"
    variables = written["vars"]
    assert isinstance(variables, dict)
    assert variables["AUTOSCALE_AGENT_NAME"] == "front-desk"
    assert variables["SHIPVOICE_AUTOSCALE_SEATS"] == "6"
    # half a GiB and 410 MiB a seat, rounded up
    assert int(variables["AUTOSCALE_WORKER_MEMORY_MIB"]) >= 512 + 6 * 410


def test_three_seats_get_the_measured_size(project: Path) -> None:
    assert run("agent.py", "--name", "front-desk") == 0
    variables = config(project)["vars"]
    assert isinstance(variables, dict)
    assert variables["SHIPVOICE_AUTOSCALE_SEATS"] == "3"
    assert variables["AUTOSCALE_WORKER_MEMORY_MIB"] == "2048"


def test_keys_stay_out_of_the_image(project: Path) -> None:
    assert run("agent.py", "--name", "front-desk") == 0
    dockerfile = (project / "cloudflare" / "Dockerfile").read_text()
    copies = [line for line in dockerfile.splitlines() if line.startswith("COPY")]
    assert copies[0] == "COPY requirements.txt ./"
    assert "--exclude=**/.env*" in copies[1]


def test_an_agent_in_a_subfolder_with_a_uv_lock(project: Path) -> None:
    (project / "src").mkdir()
    (project / "src" / "agent.py").write_text("")
    (project / "pyproject.toml").write_text(
        'dependencies = ["shipvoice[autoscale]>=0.33.0"]\n'
    )
    (project / "uv.lock").write_text("version = 1\n")
    assert run("src/agent.py", "--name", "front-desk") == 0
    dockerfile = (project / "cloudflare" / "Dockerfile").read_text()
    assert "uv sync --locked" in dockerfile
    assert '"shipvoice.autoscale.cloudflare", "src/agent.py"]' in dockerfile


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (["missing.py", "--name", "front-desk"], "No missing.py here"),
        (["../agent.py", "--name", "front-desk"], "No ../agent.py here"),
        (["agent.py", "--name", "Front Desk"], "can't name a Cloudflare Worker"),
        (["agent.py", "--name", "front-desk", "--seats", "0"], "at least 1 seat"),
    ],
)
def test_says_what_is_wrong(
    project: Path, capsys: pytest.CaptureFixture[str], args: list[str], says: str
) -> None:
    assert run(*args) == 1
    assert says in capsys.readouterr().err
    assert not (project / "cloudflare").exists()


def test_asks_for_the_package(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "requirements.txt").write_text("livekit-agents\n")
    assert run("agent.py", "--name", "front-desk") == 1
    assert "add shipvoice[autoscale] to requirements.txt" in capsys.readouterr().err
    (project / "requirements.txt").unlink()
    assert run("agent.py", "--name", "front-desk") == 1
    assert "No requirements.txt or uv.lock here" in capsys.readouterr().err


def test_never_writes_over_a_folder(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "cloudflare").mkdir()
    assert run("agent.py", "--name", "front-desk") == 1
    assert "cloudflare folder here already" in capsys.readouterr().err


def test_the_backend_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSCALE_AGENT_NAME", "front-desk")
    monkeypatch.setenv("SHIPVOICE_AUTOSCALE_TOKEN", "t")
    monkeypatch.delenv("SHIPVOICE_AUTOSCALE_PROVIDER", raising=False)
    with TestClient(backend()) as http:
        assert http.get("/health").json() == {"ok": True}
        assert http.get("/autoscale/fleet").status_code == 401
        fleet = http.get("/autoscale/fleet", headers={"Authorization": "Bearer t"})
        assert fleet.status_code == 200

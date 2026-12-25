"""``cloudflare.run_app``'s two modes: which one runs, and what each refuses."""

import itertools
import os
import subprocess
import sys

import pytest
from livekit.agents import AgentServer

from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import mode as modes
from shipvoice.anysfu.transports.cloudflare import realtimekit
from shipvoice.anysfu.transports.cloudflare import server as call_server

KEYS = list(modes.MEETING_KEYS)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in (*KEYS, "CF_MODE", "CF_APP_ID", "CF_APP_SECRET", "RTK_ENGINE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "argv", ["agent.py"])


@pytest.fixture
def ran(monkeypatch):
    """Which mode started, instead of starting it."""
    seen = []
    monkeypatch.setattr(call_server, "serve", lambda *a, **k: seen.append(("call", k)))
    monkeypatch.setattr(
        realtimekit, "run_app", lambda server, **k: seen.append(("meeting", k))
    )
    monkeypatch.setenv("CF_APP_ID", "app")
    monkeypatch.setenv("CF_APP_SECRET", "secret")
    return seen


@pytest.mark.parametrize(
    ("argument", "env", "expected"),
    [
        (None, None, "call"),
        (None, "", "call"),
        ("call", None, "call"),
        ("meeting", None, "meeting"),
        (None, "meeting", "meeting"),
        ("call", "meeting", "call"),
        ("meeting", "call", "meeting"),
    ],
)
def test_the_mode_is_the_argument_then_cf_mode_then_call(
    ran, monkeypatch, argument, env, expected
):
    if env is not None:
        monkeypatch.setenv("CF_MODE", env)
    cloudflare.run_app(AgentServer(), mode=argument)
    assert [name for name, _ in ran] == [expected]


def test_a_plain_call_keeps_its_defaults(ran):
    cloudflare.run_app(AgentServer())
    ((_, options),) = ran
    assert (options["host"], options["port"], options["tunnel"]) == (
        "0.0.0.0",
        8080,
        True,
    )


def test_an_unknown_mode_is_refused():
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode="meet")
    assert str(e.value) == 'mode must be "call" or "meeting", got "meet"'


@pytest.mark.parametrize(("option", "belongs_to"), modes.OPTIONS.items())
def test_each_mode_refuses_the_others_options(option, belongs_to):
    other = "meeting" if belongs_to == "call" else "call"
    # False and 0 count as given too
    for value in ("x", False, 0):
        with pytest.raises(SystemExit) as e:
            cloudflare.run_app(AgentServer(), mode=other, **{option: value})
        assert str(e.value) == (
            f'{option}= only applies to mode="{belongs_to}". '
            f'Remove it, or pass mode="{belongs_to}".'
        )


def test_misplaced_options_are_listed_together():
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), engine="node", meeting_id="m")
    assert str(e.value) == (
        'engine= and meeting_id= only apply to mode="meeting". '
        'Remove them, or pass mode="meeting".'
    )


def test_the_other_modes_keys_bring_a_hint(monkeypatch):
    monkeypatch.setenv("CF_APP_ID", "x")
    monkeypatch.setenv("CF_API_TOKEN", "x")
    with pytest.raises(SystemExit, match=r'Did you mean mode="call"\?$'):
        cloudflare.run_app(AgentServer(), mode="meeting")
    monkeypatch.setenv("RTK_APP_ID", "x")
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode="meeting")
    assert "Did you mean" not in str(e.value)
    monkeypatch.delenv("CF_APP_ID")
    with pytest.raises(SystemExit, match=r'Did you mean mode="meeting"\?$'):
        cloudflare.run_app(AgentServer())


def test_every_option_of_run_app_belongs_to_a_mode():
    import inspect

    options = set(inspect.signature(cloudflare.run_app).parameters)
    assert options - {"server", "mode"} == set(modes.OPTIONS)


@pytest.mark.parametrize(("command", "belongs_to"), modes.COMMANDS.items())
def test_each_mode_refuses_the_others_commands(monkeypatch, command, belongs_to):
    monkeypatch.setattr(sys, "argv", ["agent.py", command])
    other = "meeting" if belongs_to == "call" else "call"
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode=other)
    assert str(e.value) == (
        f'{command} only applies to mode="{belongs_to}". '
        f'Pass mode="{belongs_to}" to run_app.'
    )


@pytest.mark.parametrize(
    "missing",
    [c for n in range(1, len(KEYS) + 1) for c in itertools.combinations(KEYS, n)],
    ids="+".join,
)
def test_every_missing_meeting_key_is_named_at_once(monkeypatch, missing):
    for name in KEYS:
        if name not in missing:
            monkeypatch.setenv(name, "x")
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode="meeting")
    message = str(e.value)
    assert [n for n in KEYS if n in message] == list(missing)
    assert "CF_APP_ID" not in message and "CF_APP_SECRET" not in message


def test_the_missing_keys_message_reads_well(monkeypatch):
    monkeypatch.setenv("CF_ACCOUNT_ID", "x")
    monkeypatch.setenv("RTK_APP_ID", "x")
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode="meeting")
    assert str(e.value) == (
        'mode="meeting" is missing CF_API_TOKEN and RTK_MEETING_ID. Create a token with '
        "Realtime Admin at dash.cloudflare.com, and copy the meeting id from your "
        "RealtimeKit app."
    )


def test_call_mode_never_asks_for_meeting_keys():
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer())
    assert str(e.value) == (
        "missing CF_APP_ID, CF_APP_SECRET (Cloudflare Realtime SFU app)"
    )


def test_the_meeting_id_argument_fills_its_key(monkeypatch):
    for name in KEYS[:-1]:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("RTK_PARTS_DIR", "/nowhere")
    monkeypatch.delenv("RTK_APP_ID")
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(
            AgentServer(), mode="meeting", rtk_app_id="a", meeting_id="m"
        )
    assert "is missing" not in str(e.value)


def test_an_unknown_engine_is_refused():
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(AgentServer(), mode="meeting", engine="firefox")
    assert str(e.value) == 'engine must be "chrome" or "node", got "firefox"'


@pytest.mark.parametrize("mode", modes.MODES)
def test_help_is_the_modes_own(monkeypatch, capsys, mode):
    monkeypatch.setattr(sys, "argv", ["agent.py", "--help"])
    cloudflare.run_app(AgentServer(), mode=mode)
    text = capsys.readouterr().out
    assert ("phone-setup" in text) == (mode == "call")
    assert ("meeting-setup" in text) == (mode == "meeting")


def test_calls_never_load_the_meeting_code_or_need_node():
    code = (
        "import sys; from shipvoice.anysfu.transports import cloudflare; "
        "print([m for m in sys.modules if 'realtimekit' in m])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PATH": ""},
    )
    assert out.stdout.strip() == "[]"

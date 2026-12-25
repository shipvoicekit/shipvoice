"""What ``run_app`` accepts in each mode. ``mode="call"`` (the default) answers browser and
phone calls on Realtime SFU; ``mode="meeting"`` joins one RealtimeKit meeting."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MODES = ("call", "meeting")

# every option or command that belongs to one mode; the rest work in both
OPTIONS = {
    "app_id": "call",
    "app_secret": "call",
    "public_url": "call",
    "box_url": "call",
    "host": "call",
    "port": "call",
    "tunnel": "call",
    "playground": "call",
    "engine": "meeting",
    "rtk_app_id": "meeting",
    "meeting_id": "meeting",
    "agent_name": "meeting",
}
COMMANDS = {"phone-setup": "call", "dial": "call", "meeting-setup": "meeting"}

# what meeting mode needs from the environment, and where each one comes from
MEETING_KEYS = {
    "CF_ACCOUNT_ID": "copy the account id from dash.cloudflare.com",
    "CF_API_TOKEN": "create a token with Realtime Admin at dash.cloudflare.com",
    "RTK_APP_ID": "copy the app id from Realtime > RealtimeKit",
    "RTK_MEETING_ID": "copy the meeting id from your RealtimeKit app",
}


def pick_mode(mode: str | None, environ: Mapping[str, str]) -> str:
    """The mode asked for: the argument, or CF_MODE, or ``"call"``."""
    mode = mode if mode is not None else environ.get("CF_MODE") or "call"
    if mode not in MODES:
        raise SystemExit(f'mode must be "call" or "meeting", got "{mode}"')
    return mode


def check_options(mode: str, given: Mapping[str, Any], command: str = "") -> None:
    """Stop if any option in ``given`` (those not None), or the command, is the other
    mode's."""
    other = "call" if mode == "meeting" else "meeting"
    wrong = [
        f"{name}="
        for name, value in given.items()
        if value is not None and OPTIONS[name] == other
    ]
    if wrong:
        verb, them = ("applies", "it") if len(wrong) == 1 else ("apply", "them")
        raise SystemExit(
            f'{_listed(wrong)} only {verb} to mode="{other}". '
            f'Remove {them}, or pass mode="{other}".'
        )
    other = COMMANDS.get(command, mode)
    if other != mode:
        raise SystemExit(
            f'{command} only applies to mode="{other}". Pass mode="{other}" to run_app.'
        )


def hint(mode: str, environ: Mapping[str, str]) -> str:
    """For a missing-keys message: the other mode, if only its keys are set."""
    # not CF_ACCOUNT_ID or CF_API_TOKEN: other Cloudflare work sets those too
    meeting = any(environ.get(n) for n in ("RTK_APP_ID", "RTK_MEETING_ID"))
    call = any(environ.get(n) for n in ("CF_APP_ID", "CF_APP_SECRET"))
    other = "call" if mode == "meeting" else "meeting"
    only_other = call and not meeting if other == "call" else meeting and not call
    return f' Did you mean mode="{other}"?' if only_other else ""


def check_meeting_keys(values: Mapping[str, str], environ: Mapping[str, str]) -> None:
    """Stop with every missing key at once, and where to get each."""
    missing = [name for name in MEETING_KEYS if not values.get(name)]
    if not missing:
        return
    steps = ", and ".join(MEETING_KEYS[name] for name in missing)
    raise SystemExit(
        f'mode="meeting" is missing {_listed(missing)}. {steps[0].upper()}{steps[1:]}.'
        + hint("meeting", {**environ, **values})
    )


def _listed(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"

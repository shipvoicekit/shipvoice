"""Photon for ShipVoice: agents answer iMessage, SMS, WhatsApp, Telegram and
email, and message the caller during a call, from the client's own Photon.

ShipVoice reaches Photon through the capability on 'chats' (Chats); this
package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

import shipvoice.plugins.photon._extra  # noqa: F401  (first: names the extra)
from shipvoice.plugins.photon.api import PhotonApi
from shipvoice.plugins.photon.chats import PhotonChats
from shipvoice.sdk.plugins import ChatsRefused, Field, Integration, Outcome, Reach
from shipvoice.sdk.version import __version__

CHATS = PhotonChats()

# Each channel a line can carry, and what fails without it.
CHANNELS = (
    ("imessage", "iMessage", "Agents cannot answer or send iMessages."),
    ("sms", "SMS", "Agents cannot answer or send texts from a Photon number."),
    ("whatsapp_business", "WhatsApp Business", "Agents cannot answer WhatsApp."),
    ("telegram", "Telegram", "Agents cannot answer the Telegram bot."),
    ("email", "Email", "Agents cannot answer or send email through Photon."),
    ("pstn_voice", "Phone calls", "Photon numbers cannot ring an agent."),
)


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The project, read with its key, then each channel it has a line on.

    A shared iMessage line is not one of the project's own lines, so iMessage
    is also read from the project's iMessage settings.
    """
    project = (values.get("project_id") or "").strip()
    if not project.startswith("pho_prj_"):
        return Outcome(False, "The project ID starts with pho_prj_.")
    photon = PhotonApi(client, project_id=project, api_key=values.get("api_key") or "")
    try:
        found = await photon.project()
    except ChatsRefused as refused:
        if refused.status == 0:
            return Outcome(
                False,
                "Could not reach Photon. Check the address and that this server"
                " can reach the internet, then test again.",
            )
        fix = (
            "Make a project API key (pho_sk_...) for this project in Photon "
            "and paste it whole."
            if refused.status in (401, 403, 404)
            else "Try again in a moment."
        )
        said = str(refused).rstrip(".")
        return Outcome(
            False, f"Photon refused these details ({refused.status}): {said}. {fix}"
        )
    reaches: list[Reach] = []
    lines = None
    try:
        lines = await photon.resources()
    except ChatsRefused as refused:
        if refused.status in (401, 403):
            return Outcome(
                False,
                "This key reads the project but not its channels. Give it "
                "platforms:read in Photon, then test again.",
            )
    shared = None
    try:
        shared = await photon.imessage_mode()
    except ChatsRefused:
        shared = None
    for ability, name, note in CHANNELS:
        if lines is None:
            reaches.append(Reach(name, None))
            continue
        count = sum(1 for line in lines if ability in line.abilities)
        if ability == "imessage" and shared == "shared" and not count:
            reaches.append(Reach("iMessage (shared line)", True))
            continue
        shown = f"{name} ({count})" if count > 1 else name
        reaches.append(
            Reach(
                shown,
                count > 0,
                f"Not connected in Photon. {note}" if not count else "",
            )
        )
    on = [r.name for r in reaches if r.ok]
    title = found.name or found.slug or "this project"
    message = (
        f"Photon knows this key for {title}. Connected: {', '.join(on)}."
        if on
        else f"Photon knows this key for {title}, but no channel is connected "
        "yet. Connect one in Photon, then test again."
    )
    return Outcome(True, message, f"{len(on)} channels", tuple(reaches))


plugin = Integration(
    id="photon",
    name="Photon",
    category="Messaging",
    source="Photon's dashboard, in the project's Settings",
    sign_in="Project API key",
    does="Agents answer iMessage, SMS, WhatsApp, Telegram and email, and "
    "message the caller during a call, from the client's own Photon.",
    fields=(
        Field(
            "project_id",
            "Project ID",
            placeholder="pho_prj_...",
            hint="In the Photon dashboard, the project's Settings.",
        ),
        Field(
            "api_key",
            "API key",
            secret=True,
            placeholder="pho_sk_...",
            hint="A project API key with project:read, project:write "
            "and platforms:read. The test lists the channels it reaches.",
        ),
    ),
    test=test,
    chats=CHATS,
)

__all__ = ["CHATS", "PhotonChats", "__version__", "plugin"]

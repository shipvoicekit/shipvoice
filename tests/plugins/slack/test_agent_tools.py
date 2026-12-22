"""Slack's take_message tool in a plain LiveKit Agents agent, with no
ShipVoice: a bot token and channel, Slack stood in for by a local server."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import Any

from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.slack import plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.slack.test_slack import GOOD_TOKEN, _alerts, slack  # noqa: F401


def test_a_livekit_agent_leaves_the_team_a_message_in_a_slack_channel(slack):  # noqa: F811
    standing_in = dataclasses.replace(plugin, alerts=_alerts(slack))
    (tool,) = tools(standing_in, {"bot_token": GOOD_TOKEN, "channel": "#front-desk"})

    async def go() -> Any:
        args, kwargs = prepare_function_arguments(
            fnc=tool,
            json_arguments=json.dumps(
                {"caller_name": "Ada", "callback_number": "+14165550142"}
            ),
        )
        return await tool(*args, **kwargs)

    assert asyncio.run(go()).startswith("The message is with the team.")
    assert slack.posted[0]["channel"] == "front-desk"
    assert "Name: Ada" in slack.posted[0]["text"]

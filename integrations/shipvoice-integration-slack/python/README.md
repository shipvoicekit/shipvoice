# shipvoice-integration-slack

Slack for ShipVoice Pro. A team hears its alerts in a Slack channel: the agency makes its own Slack app and pastes the bot token, or pastes one incoming webhook URL.

The package uses Slack's own SDK (slack_sdk, MIT): auth.test checks a token, conversations.list lists its channels, chat.postMessage posts, and a webhook is checked without posting. ShipVoice keeps the connection sealed and decides what is posted and when.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-slack[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.slack import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_SLACK_WEBHOOK`, or `SHIPVOICE_SLACK_BOT_TOKEN` and `SHIPVOICE_SLACK_CHANNEL`. The agent gets one tool, `take_message`: it posts the caller's name, number and reason for the team, at most three times a call.

MIT.

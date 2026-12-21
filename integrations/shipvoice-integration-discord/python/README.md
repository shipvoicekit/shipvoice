# shipvoice-integration-discord

Discord for ShipVoice Pro. A team hears its alerts in a Discord channel: the agency makes a webhook on the channel (Server Settings, Integrations, Webhooks) and pastes its URL.

The package reaches the webhook over httpx: a GET checks it without posting, a POST posts one message with mentions turned off. ShipVoice keeps the webhook sealed and decides what is posted and when.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-discord[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.discord import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_DISCORD_WEBHOOK` to the channel's webhook URL. The agent gets one tool, `take_message`: it posts the caller's name, number and reason for the team, at most three times a call.

MIT.

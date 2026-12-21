# shipvoice-integration-teams

Microsoft Teams for ShipVoice Pro. A team hears its alerts in a Teams channel: the agency adds Teams' own workflow "Post to a channel when a webhook request is received" and pastes the URL it gives.

A Teams workflow is one HTTP endpoint with no SDK, so the package posts an Adaptive Card to it over httpx. It cannot be asked about without posting, so only the address is checked before a test message. ShipVoice keeps the webhook sealed and decides what is posted and when.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-teams[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.teams import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_TEAMS_WEBHOOK` to the workflow's URL. The agent gets one tool, `take_message`: it posts the caller's name, number and reason for the team, at most three times a call.

MIT.

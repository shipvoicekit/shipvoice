# shipvoice-integration-photon

Photon for ShipVoice Pro. A client's agents answer iMessage, SMS, WhatsApp, Telegram and email from the client's own Photon project, and message the caller during a call.

This package reaches Photon through Photon's own Python SDK (photonhq-api, Apache-2.0): users and conversations, sending and reading messages, typing, the webhook subscription and the check of each signed event. ShipVoice keeps the conversations, who may be messaged, and the agent that answers.

The client pastes the project ID (pho_prj_...) and a project API key (pho_sk_...) with project:read, project:write and platforms:read.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-photon[livekit]"   # or [pipecat]
```

```python
from shipvoice_sdk.livekit import tools          # or shipvoice_sdk.pipecat
from shipvoice_integrations.photon import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_PHOTON_PROJECT_ID` and `SHIPVOICE_PHOTON_API_KEY`. Build the tools once per call: one call sends at most three messages, to two people.

<details>
<summary>The tools</summary>

- `send_message`: texts the caller, or a number or address they give.
- `get_recent_messages`: what the caller wrote lately.
- `check_message`: whether a sent message arrived.

On its own, nothing checks a do-not-contact list; keep your own.

</details>

MIT.

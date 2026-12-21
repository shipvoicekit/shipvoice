# shipvoice-integration-gmail

Gmail for ShipVoice Pro. Each person on a client's team connects their own mailbox; what arrives is read forward and filed on contacts, and they reply from it in the same conversation.

The package reads Gmail's REST API over httpx: the first read takes the last 30 days, then Gmail's history since the saved position. It fetches one message, lists the mailbox's send-as addresses, fetches an inline image, and sends a message given whole. ShipVoice signs each person in with Google, keeps the token fresh, and does the filing, threading and sending limits.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-gmail[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.gmail import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_GMAIL_ACCESS_TOKEN` to an access token from your own Google sign-in with the Gmail send scope.

- `send_email`: emails the caller from that mailbox once they agree, at most three emails to two addresses a call.

MIT.

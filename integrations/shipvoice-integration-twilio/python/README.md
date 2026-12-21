# shipvoice-integration-twilio

Twilio for ShipVoice Pro: the carrier behind a client's numbers, on the client's own Twilio account. It lists, searches, quotes and buys numbers, reads how each number's calls are trusted (Trust Hub and Messaging, never written), and reads how outbound calls were signed. On the same account it also does Lookup, WhatsApp templates, a message's status, a SIP trunk's recording and its recordings, and Verify.

It signs in with an API key (a Standard key does everything here) or the Auth token. ShipVoice keeps the sealed values, the LiveKit trunk the numbers ride on, and which agent answers each number.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-twilio[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.twilio import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_TWILIO_ACCOUNT_SID`, an API key (`SHIPVOICE_TWILIO_API_KEY_SID` and `SHIPVOICE_TWILIO_API_KEY_SECRET`) or `SHIPVOICE_TWILIO_AUTH_TOKEN`, and `SHIPVOICE_TWILIO_FROM_NUMBER`, one of the account's numbers that texts.

- `send_sms`: texts the caller, or a number they give, at most three texts to two numbers a call.
- `get_message_status`: whether a text this agent sent arrived.

MIT.

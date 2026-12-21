# shipvoice-integration-google-calendar

Google Calendar for ShipVoice Pro. Each person on a client's team connects their own calendar; agents book on the calendar of the person the caller asks for, and the console shows and changes each person's events.

The package reads and writes the Calendar API v3 over httpx. ShipVoice signs each person in with Google and passes the access token in; the package never sees the sign-in.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-google-calendar[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.google_calendar import plugin

agent = Agent(
    instructions="...",
    tools=tools(plugin, {"access_token": token}, zone="America/Toronto"),
)
```

The token is a Google access token with the Calendar scope from your own sign-in; it books on that person's primary calendar.

<details>
<summary>The tools</summary>

- `list_people`: the one calendar there is.
- `find_free_slots`: open times on a weekday, around busy ones.
- `book_appointment`, `move_appointment`, `cancel_appointment`: the caller's booking.
- `find_appointment`: bookings this agent made, by the caller's number or name.

</details>

MIT.

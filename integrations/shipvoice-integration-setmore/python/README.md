# shipvoice-integration-setmore

Setmore for ShipVoice Pro. Agents book, move and cancel the caller's appointment with one staff member's free service, and send the paid consult's page; each staff member's calendar shows as a team member's own calendar.

The package reads and writes Setmore's v2 API over httpx. The client pastes the refresh token Setmore emails the account owner, and picks the staff member and the service; the test lists both with their keys.

Setmore has no webhooks, so bookings made on Setmore's own page are read by polling.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-setmore[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.setmore import plugin

agent = Agent(instructions="...", tools=tools(plugin, zone="America/Toronto"))
```

Set `SHIPVOICE_SETMORE_REFRESH_TOKEN`, `SHIPVOICE_SETMORE_STAFF_ID` and `SHIPVOICE_SETMORE_SERVICE_ID`.

<details>
<summary>The tools</summary>

- `list_people`: the one calendar there is.
- `find_free_slots`: open times on a day.
- `book_appointment`, `move_appointment`, `cancel_appointment`: the caller's booking.
- `find_appointment`: bookings this agent made, by the caller's number or name.

</details>

MIT.

# setmore: `shipvoice[setmore]`

Setmore for ShipVoice Pro. Agents book, move and cancel the caller's appointment with one staff member's free service, and send the paid consult's page; each staff member's calendar shows as a team member's own calendar.

The package reads and writes Setmore's v2 API over httpx. The client pastes the refresh token Setmore emails the account owner. Settings then lists each staff member's free consults by name, to pick the one agents book, and takes the address of the paid consult's page.

Setmore has no webhooks, so bookings made on Setmore's own page are read by polling.

## In a LiveKit agent

```
pip install "shipvoice[setmore,livekit]"
```

```python
from shipvoice.sdk.livekit import tools
from shipvoice.plugins.setmore import plugin

agent = Agent(instructions="...", tools=tools(plugin, zone="America/Toronto"))
```

Set `SHIPVOICE_SETMORE_REFRESH_TOKEN`, `SHIPVOICE_SETMORE_STAFF_ID` and `SHIPVOICE_SETMORE_SERVICE_ID`. Setmore's `/staff` and `/services` list the IDs.

<details>
<summary>The tools</summary>

- `list_people`: the one calendar there is.
- `find_free_slots`: open times on a day.
- `book_appointment`, `cancel_appointment`: the caller's booking.
- `move_appointment`: to a time that is open for that staff member.
- `find_appointment`: bookings this agent made, by the caller's number or name.

</details>

MIT.

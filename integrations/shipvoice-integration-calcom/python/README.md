# shipvoice-integration-calcom

Cal.com booking for voice agents. Your agent offers the caller open times on a Cal.com event type, books the one they pick, and moves or cancels it.

## In a LiveKit agent

```
pip install "shipvoice-integration-calcom[livekit]"
```

```python
from shipvoice.sdk.livekit import tools
from shipvoice.integrations.calcom import plugin

agent = Agent(instructions="You book appointments.", tools=tools(plugin))
```

Set `SHIPVOICE_CALCOM_API_KEY` (Cal.com, Settings, Developer, API keys) and `SHIPVOICE_CALCOM_EVENT_TYPE_ID` (the number in the event's address). A whole agent is in [examples/livekit_calcom.py](https://github.com/shipvoicekit/shipvoice-plugins/blob/main/examples/livekit_calcom.py).

## In a Pipecat bot

```
pip install "shipvoice-integration-calcom[pipecat]"
```

```python
from shipvoice.sdk.pipecat import tools
from shipvoice.integrations.calcom import plugin

context = LLMContext(messages, tools=tools(plugin))
```

Same two variables. Pipecat registers the handlers itself. See [examples/pipecat_calcom.py](https://github.com/shipvoicekit/shipvoice-plugins/blob/main/examples/pipecat_calcom.py).

<details>
<summary>The tools</summary>

- `list_people`: who can be booked.
- `find_free_slots`: open times on a day.
- `book_appointment`: books the time the caller agreed.
- `find_appointment`: the caller's upcoming bookings.
- `move_appointment`: moves one.
- `cancel_appointment`: cancels one, once the caller said yes.

Times are said in `zone` (`tools(plugin, zone="America/Toronto")`). Run on its own, `find_appointment` finds the bookings this agent made since it started.

</details>

<details>
<summary>In ShipVoice Pro</summary>

The client pastes the same two values on the Cal.com page. The tools answer the same way, every booking lands in Records, and after a booking ends ShipVoice asks whether it was kept, cancelled or a no-show.

</details>

MIT.

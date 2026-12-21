# shipvoice-integration-attio

Attio for ShipVoice. Once a client connects it:

- every call is kept as a note on the caller's person in Attio;
- the agent knows a caller's name before it speaks;
- one Attio list on people, with a status attribute, stays in step both ways with a ShipVoice board: its statuses are the board's columns and each entry is a card;
- people's names, emails, numbers and tags stay in step both ways, and a person's company is found or made from their email's domain.

## Connecting

The client makes an access token in Attio, under Workspace settings, Developers, with read and write access to records, lists, list entries, notes, object configuration and webhooks, and pastes it here.

Changes made in Attio come back by webhook, which needs the install's public address.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-attio[livekit]"   # or [pipecat]
```

```python
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat
from shipvoice.integrations.attio import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_ATTIO_TOKEN`, and `SHIPVOICE_ATTIO_PIPELINE` to the id of a list on people with a status attribute: its entries are the deals.

<details>
<summary>The tools</summary>

- `find_deal`: the caller's own entries, by the number they call from.
- `create_deal`: a new entry at the list's first status.
- `move_deal`: one of their entries to another status.
- `update_contact`: the name and email they gave, on their person.

On a LiveKit phone call the caller's number comes from the SIP participant. Elsewhere pass it: `tools(plugin, call=lambda ctx: Call(caller="+14165550142"))`.

</details>

MIT.

# shipvoice-integration-attio

Attio for ShipVoice. Once a client connects it:

- every call is kept as a note on the caller's person in Attio;
- the agent knows a caller's name before it speaks;
- one Attio list on people, with a status attribute, stays in step both ways with a ShipVoice board: its statuses are the board's columns and each entry is a card;
- people's names, emails, numbers and tags stay in step both ways, and a person's company is found or made from their email's domain.

## Connecting

The client makes an access token in Attio, under Workspace settings, Developers, with read and write access to records, lists, list entries, notes, object configuration and webhooks, and pastes it here.

Changes made in Attio come back by webhook, which needs the install's public address.

MIT.

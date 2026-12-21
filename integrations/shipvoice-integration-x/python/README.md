# shipvoice-integration-x

X for ShipVoice Pro. A client's X account posts, replies and answers direct messages, and X sends the account's mentions, replies and messages to ShipVoice's webhook. It runs on xdk, X's official Python SDK.

ShipVoice keeps the sign-in with X and its refresh, the account's spend cap, and what is said: an agent drafts and a person approves. The package checks each webhook event's signature and answers X's CRC check with the app's client secret.

MIT.

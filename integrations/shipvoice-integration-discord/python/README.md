# shipvoice-integration-discord

Discord for ShipVoice Pro. A team hears its alerts in a Discord channel: the agency makes a webhook on the channel (Server Settings, Integrations, Webhooks) and pastes its URL.

The package reaches the webhook over httpx: a GET checks it without posting, a POST posts one message with mentions turned off. ShipVoice keeps the webhook sealed and decides what is posted and when.

MIT.

# shipvoice-integration-teams

Microsoft Teams for ShipVoice Pro. A team hears its alerts in a Teams channel: the agency adds Teams' own workflow "Post to a channel when a webhook request is received" and pastes the URL it gives.

A Teams workflow is one HTTP endpoint with no SDK, so the package posts an Adaptive Card to it over httpx. It cannot be asked about without posting, so only the address is checked before a test message. ShipVoice keeps the webhook sealed and decides what is posted and when.

MIT.

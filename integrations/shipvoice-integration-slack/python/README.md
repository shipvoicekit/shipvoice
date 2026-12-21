# shipvoice-integration-slack

Slack for ShipVoice Pro. A team hears its alerts in a Slack channel: the agency makes its own Slack app and pastes the bot token, or pastes one incoming webhook URL.

The package uses Slack's own SDK (slack_sdk, MIT): auth.test checks a token, conversations.list lists its channels, chat.postMessage posts, and a webhook is checked without posting. ShipVoice keeps the connection sealed and decides what is posted and when.

MIT.

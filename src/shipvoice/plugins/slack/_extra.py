"""Slack's own packages come with its extra; this runs before they are imported."""

from shipvoice.sdk.extras import require

require("slack", "Slack", "slack_sdk", "aiohttp")

"""Imported first: names the extra when LiveKit Agents or redis is missing."""

from shipvoice.sdk.extras import require

require("autoscale", "Autoscale", "livekit.agents", "redis")

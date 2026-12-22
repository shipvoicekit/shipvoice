"""Photon's own packages come with its extra; this runs before they are imported."""

from shipvoice.sdk.extras import require

require("photon", "Photon", "photon_api")

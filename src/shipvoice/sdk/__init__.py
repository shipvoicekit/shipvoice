"""The ShipVoice plugin SDK: the contract a plugin fits, and the tools to build one."""

from shipvoice.sdk.contracts import PROTOCOLS, SLOTS, Caller, ToolSet
from shipvoice.sdk.errors import ConfigurationError
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.providers import DirectProvider
from shipvoice.sdk.secrets import reveal
from shipvoice.sdk.version import CONTRACT_VERSION, __version__

__all__ = [
    "CONTRACT_VERSION",
    "PROTOCOLS",
    "SLOTS",
    "Caller",
    "ConfigurationError",
    "DirectProvider",
    "Feature",
    "ToolSet",
    "__version__",
    "reveal",
]

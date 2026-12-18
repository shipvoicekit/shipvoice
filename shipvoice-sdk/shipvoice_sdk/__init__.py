"""The ShipVoice plugin SDK: the contract a plugin fits, and the tools to build one."""

from shipvoice_sdk.contracts import PROTOCOLS, SLOTS, Caller, ToolSet
from shipvoice_sdk.errors import ConfigurationError
from shipvoice_sdk.feature import Feature
from shipvoice_sdk.providers import DirectProvider
from shipvoice_sdk.secrets import reveal
from shipvoice_sdk.version import CONTRACT_VERSION, __version__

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

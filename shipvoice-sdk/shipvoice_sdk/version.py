"""The SDK's version, and the contract it carries.

The contract is the slots, their Protocols and the feature contracts. Its major
changes only when a plugin built on the old one would stop working; a host
refuses a plugin built for another major. The SDK's own major is the
contract's.
"""

__version__ = "1.0.0"

CONTRACT_VERSION = "1.0"


def contract_major(version: str) -> int:
    """The major of a contract or SDK version: '1.0' and '1.4.2' are both 1."""
    return int(version.split(".", 1)[0])

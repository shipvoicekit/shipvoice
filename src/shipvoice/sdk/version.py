"""The SDK's version, and the contract it carries.

The contract is the slots, their Protocols and the feature contracts. Its line
changes only when a plugin built on the old one would stop working, and a host
refuses a plugin built on another line. Before 1.0 the line is the minor
('0.1', '0.2'), as semantic versioning allows breaking changes there; from 1.0
it is the major. The package's releases move faster: many share one contract.
"""

__version__ = "0.6.0"

CONTRACT_VERSION = "0.5"


def contract_line(version: str) -> str:
    """The compatible line of a contract or SDK version.

    '0.1' and '0.1.4' are both '0.1'; '1.0' and '1.4.2' are both '1'.
    """
    parts = version.split(".")
    if parts[0] == "0" and len(parts) > 1:
        return f"0.{parts[1]}"
    return parts[0]

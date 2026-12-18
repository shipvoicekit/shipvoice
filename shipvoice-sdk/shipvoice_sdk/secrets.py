"""Opening a secret setting at the place it is used.

A secret setting is a pydantic SecretStr: it prints as stars, so it cannot leak
into a log or an error. 'reveal' is the one way to read its value.
"""

from __future__ import annotations

from typing import Any


def reveal(value: Any) -> str:
    """The value of a secret. Accepts a SecretStr, a plain string or None."""
    if value is None:
        return ""
    if hasattr(value, "get_secret_value"):
        return str(value.get_secret_value())
    return str(value)

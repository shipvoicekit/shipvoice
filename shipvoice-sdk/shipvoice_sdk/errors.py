"""The one shape every refusal takes: what is wrong, why, and the fix."""

from __future__ import annotations


class ConfigurationError(ValueError):
    """A plugin cannot run as configured. ShipVoice shows all three parts."""

    def __init__(self, *, problem: str, cause: str, fix: str) -> None:
        self.problem = problem
        self.cause = cause
        self.fix = fix
        super().__init__(f"Problem: {problem}\n  Cause: {cause}\n  Fix: {fix}")

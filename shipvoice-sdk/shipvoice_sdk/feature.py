"""A vendor behind a core feature, as a plugin."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Feature:
    """One vendor for one feature slot. 'credentials' are the env names it needs."""

    slot: str
    id: str
    factory: Callable[[Any], Any]
    credentials: tuple[str, ...] = ()

    def build(self, settings: Any) -> Any:
        return self.factory(settings)

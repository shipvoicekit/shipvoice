"""Redact: mask personal numbers, emails and names in a call transcript.

    from shipvoice.redact import Turn
    from shipvoice.redact.local import LocalRedactor

    redactor = LocalRedactor()                 # pip install "shipvoice[redact]"
    done = await redactor.redact(
        [Turn("agent", "What is your SIN?"), Turn("caller", "zero four six, four five four, two eight six")],
        names=["John Doe"],                    # the caller and contact from your CRM
    )
    done.turns[1].text                         # "[SIN]"
    done.counts                                # {"SIN": 1}

A redaction says where a mask went and what kind it is, never what it hid, so
the report is safe to log. To bring another redactor, write a
``shipvoice.redact.Redactor``: one ``redact`` call.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Turn:
    """One turn of the call: who spoke and what they said."""

    speaker: str
    text: str


@dataclass(frozen=True)
class Redaction:
    """Where a mask went: turn index, label such as SIN, and character offsets
    in that turn's original text."""

    turn: int
    label: str
    start: int
    end: int


@dataclass(frozen=True)
class Redacted:
    """The masked turns, every redaction and a count per label."""

    turns: list[Turn]
    redactions: list[Redaction] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def text(self) -> str:
        """The masked transcript as 'speaker: text' lines."""
        return "\n".join(f"{t.speaker}: {t.text}" for t in self.turns)


def name_list(names: Iterable[str] | str) -> list[str]:
    """names as a list, with one plain string read as one name, not letter by
    letter, and blanks left out."""
    if isinstance(names, str):
        names = [names]
    return [n for n in names if n and n.strip()]


class Redactor(ABC):
    @abstractmethod
    async def redact(
        self, turns: Sequence[Turn], *, names: Iterable[str] | str = ()
    ) -> Redacted:
        """Mask the turns. names are people to mask by name, such as the caller;
        a plain string is one name."""


__all__ = ["Redacted", "Redaction", "Redactor", "Turn", "name_list"]

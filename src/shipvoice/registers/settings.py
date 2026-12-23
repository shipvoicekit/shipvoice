"""The rules a register speaks by: plain sentences about how to speak.

A rule left empty is off. Moments are open: the six built in (upset, confused,
hurry, quiet, hard_news, wants_person) come with their own ways of being noticed,
and any other moment can bring its own phrases and a yes/no question for a
decision model.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Union

from pydantic import BaseModel, ConfigDict, Field

# The moments the engine knows how to notice by itself.
BUILT_IN = ("upset", "confused", "hurry", "quiet", "hard_news", "wants_person")


class Topic(BaseModel):
    """One thing a call can be about, and how to speak about it. ``id`` is what the
    model names in its marker; ``name`` is how the instructions describe it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    name: str
    sounds: str
    when: str = ""


class Moment(BaseModel):
    """One moment and how to speak while it lasts, for one reply.

    ``phrases``: words that mark it, matched as whole words, any case.
    ``ask``: a yes/no question a decision model answers about the caller's last turn,
    such as "The caller pushes back on price." The built-in moments have both already."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    sounds: str
    phrases: tuple[str, ...] = ()
    ask: str = ""


TopicsIn = Union[Mapping[str, Topic], Iterable[Topic]]  # noqa: UP007
MomentsIn = Union[Mapping[str, Union[str, Moment]], Iterable[Moment]]  # noqa: UP007


class Rules(BaseModel):
    """Every rule of one register, and who this call is with."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channel: str = ""
    caller: str = "first_time"
    channels: dict[str, str] = Field(default_factory=dict)
    callers: dict[str, str] = Field(default_factory=dict)
    topics: tuple[Topic, ...] = ()
    moments: tuple[Moment, ...] = ()

    @classmethod
    def build(
        cls,
        *,
        channel: str | None = None,
        caller: str | None = None,
        channels: Mapping[str, str] | None = None,
        callers: Mapping[str, str] | None = None,
        topics: TopicsIn | None = None,
        moments: MomentsIn | None = None,
    ) -> Rules:
        """The starter rules, with each argument given replacing its part."""
        start = STARTER
        return cls(
            channel=start.channel if channel is None else channel,
            caller=start.caller if caller is None else caller,
            channels=dict(start.channels if channels is None else channels),
            callers=dict(start.callers if callers is None else callers),
            topics=start.topics if topics is None else _topics(topics),
            moments=start.moments if moments is None else _moments(moments),
        )

    def moment(self, key: str) -> Moment | None:
        return next((m for m in self.moments if m.id == key), None)


def _topics(topics: TopicsIn) -> tuple[Topic, ...]:
    if isinstance(topics, Mapping):
        return tuple(topics.values())
    return tuple(topics)


def _moments(moments: MomentsIn) -> tuple[Moment, ...]:
    if isinstance(moments, Mapping):
        return tuple(
            m if isinstance(m, Moment) else Moment(id=key, sounds=m)
            for key, m in moments.items()
        )
    return tuple(moments)


# A small neutral starting point, used by Register(model) alone.
STARTER = Rules(
    caller="first_time",
    callers={
        "first_time": "Say who you are and what you can help with.",
        "returning": "Greet them as someone you know. Skip the introduction.",
    },
    moments=(
        Moment(id="upset", sounds="Slow down. Say what went wrong before you fix it."),
        Moment(id="confused", sounds="One step at a time, in plain words."),
        Moment(id="hurry", sounds="Short answers. Skip the small talk."),
        Moment(id="wants_person", sounds="Say you will pass them to a person."),
        Moment(
            id="hard_news", sounds="Say it plainly and kindly, then what comes next."
        ),
        Moment(id="quiet", sounds="Check in once, gently."),
    ),
)

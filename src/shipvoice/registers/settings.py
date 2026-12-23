"""Typed rules for the registers engine: callers, topics and moments.

Each rule is a plain sentence about how to speak, such as "Slow down and name what
went wrong." A rule left empty is off.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Callers(BaseModel):
    """How to speak to a first-time caller and to a regular."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    first_time: str = ""
    returning: str = ""


class Topic(BaseModel):
    """One thing a call can be about, and how to speak about it.

    ``id`` is what the model names in its marker; ``name`` is how the
    instructions describe the topic; ``when`` adds what it looks like."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    name: str
    sounds: str
    when: str = ""


class Moment(BaseModel):
    """One moment: whether it is on, and how to speak while it lasts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    on: bool = False
    sounds: str = ""


class Moments(BaseModel):
    """The moments a reply can be in. Each is off until turned on with a rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    upset: Moment = Moment()
    confused: Moment = Moment()
    hurry: Moment = Moment()
    quiet: Moment = Moment()
    hard_news: Moment = Moment()
    wants_person: Moment = Moment()


class Rules(BaseModel):
    """An agent's registers: by caller, by topic and by moment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    caller: Callers = Callers()
    topics: tuple[Topic, ...] = ()
    moments: Moments = Moments()

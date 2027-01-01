"""When the queue is open, and the numbers a callback may ring.

    Hours.weekdays("09:00", "17:00", timezone="America/Toronto", closed=["2026-12-25"])
    Hours({"mon": [("09:00", "12:00"), ("13:00", "17:00")], "sat": [("10:00", "14:00")]},
          timezone="Europe/London")

Times are "HH:MM" on the queue's own clock, an opening before its closing on the same
day ("24:00" closes at midnight). A day left out is closed all day, and so is a date in
``closed``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_LOOK_AHEAD = 15  # days: a queue that stays closed longer has no next opening


@dataclass(frozen=True)
class Hours:
    weekly: Mapping[str, Sequence[tuple[str, str]]]
    timezone: str = "UTC"
    closed: Sequence[str] = field(default=())

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"{self.timezone!r} is not a time zone.") from error
        tidy: dict[str, tuple[tuple[str, str], ...]] = {}
        for day, spans in self.weekly.items():
            if day not in DAYS:
                raise ValueError(f"{day!r} is not a day: use {', '.join(DAYS)}.")
            checked = []
            for opens, closes in spans:
                if not _TIME.match(opens) or not (
                    _TIME.match(closes) or closes == "24:00"
                ):
                    raise ValueError(f"Write times as HH:MM, not {opens!r}-{closes!r}.")
                if opens >= closes:
                    raise ValueError(f"On {day}, {opens} must come before {closes}.")
                checked.append((opens, closes))
            tidy[day] = tuple(sorted(checked))
        for when in self.closed:
            try:
                date.fromisoformat(when)
            except ValueError as error:
                raise ValueError(f"{when!r} is not a date like 2026-12-25.") from error
        object.__setattr__(self, "weekly", tidy)
        object.__setattr__(self, "closed", tuple(sorted(set(self.closed))))

    @classmethod
    def weekdays(
        cls,
        opens: str,
        closes: str,
        *,
        timezone: str = "UTC",
        closed: Iterable[str] = (),
    ) -> Hours:
        """The same hours Monday to Friday."""
        return cls(
            {d: [(opens, closes)] for d in DAYS[:5]},
            timezone=timezone,
            closed=tuple(closed),
        )

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def today(self, t: float) -> tuple[tuple[str, str], ...]:
        """The day's spans on the queue's clock: none on a closed day."""
        day = datetime.fromtimestamp(t, self.zone).date()
        return self._spans(day)

    def is_open(self, t: float) -> bool:
        local = datetime.fromtimestamp(t, self.zone)
        now = local.strftime("%H:%M")
        return any(o <= now < c for o, c in self._spans(local.date()))

    def next_change(self, t: float) -> float | None:
        """When it next opens, or closes when open now. None if not in two weeks."""
        now_open = self.is_open(t)
        first = datetime.fromtimestamp(t, self.zone).date()
        for n in range(_LOOK_AHEAD):
            day = first + timedelta(days=n)
            for opens, closes in self._spans(day):
                for edge in (self._at(day, opens), self._at(day, closes)):
                    if edge > t and self.is_open(edge) != now_open:
                        return edge
        return None

    def _spans(self, day: date) -> tuple[tuple[str, str], ...]:
        if day.isoformat() in self.closed:
            return ()
        return tuple(self.weekly.get(DAYS[day.weekday()], ()))

    def _at(self, day: date, hhmm: str) -> float:
        if hhmm == "24:00":
            day, hhmm = day + timedelta(days=1), "00:00"
        h, m = (int(x) for x in hhmm.split(":"))
        return datetime.combine(day, time(h, m), self.zone).timestamp()

    def json(self) -> dict[str, Any]:
        return {
            "timezone": self.timezone,
            "weekly": {d: [list(s) for s in spans] for d, spans in self.weekly.items()},
            "closed": list(self.closed),
        }

    @classmethod
    def from_json(cls, found: Mapping[str, Any]) -> Hours:
        weekly = {d: [tuple(s) for s in spans] for d, spans in found["weekly"].items()}
        return cls(
            weekly,
            timezone=found.get("timezone", "UTC"),
            closed=tuple(found.get("closed", ())),
        )


def spoken_time(t: float, timezone: str, now: float) -> str:
    """How the agent says an opening: "at 9 AM", "tomorrow at 9:30 AM", "on Monday at 9 AM"."""
    zone = ZoneInfo(timezone)
    when, today = datetime.fromtimestamp(t, zone), datetime.fromtimestamp(now, zone)
    hour = when.strftime("%I").lstrip("0")
    clock = f"{hour}{when.strftime(':%M') if when.minute else ''} {when.strftime('%p')}"
    days = (when.date() - today.date()).days
    if days == 0:
        return f"at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    if days <= 6:
        return f"on {when.strftime('%A')} at {clock}"
    # A week or more away: "Monday" alone would mean the wrong one.
    return f"on {when.strftime('%A, %B')} {when.day} at {clock}"


_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def e164(text: str, country_code: str = "1") -> str | None:
    """A number as E.164, or None. Keyed digits with no country code get ``country_code``:
    ten digits for North America, where a leading 1 is the country code too."""
    keep = text.strip()
    digits = re.sub(r"\D", "", keep)
    if keep.startswith("+") or (
        country_code == "1" and len(digits) == 11 and digits.startswith("1")
    ):
        found = "+" + digits
    elif country_code == "1" and len(digits) == 10:
        found = "+1" + digits
    elif keep.startswith("00"):
        found = "+" + digits[2:]
    else:
        found = f"+{country_code}{digits.lstrip('0')}"
    if found.startswith("+1") and len(found) != 12:
        return None  # North America: 1 and ten digits, nothing more or less
    return found if _E164.match(found) else None


def blocked(number: str, patterns: Iterable[str]) -> bool:
    """``number`` is one of ``patterns``: whole numbers, or prefixes ending in "*"."""
    for pattern in patterns:
        if pattern.endswith("*"):
            if number.startswith(pattern[:-1]):
                return True
        elif number == pattern:
            return True
    return False


def check_patterns(patterns: Iterable[str]) -> tuple[str, ...]:
    """Blocked numbers as the rules keep them: "+1..." whole, or "+1900*" prefixes."""
    checked = []
    for p in patterns:
        bare = p[:-1] if p.endswith("*") else p
        if not re.match(r"^\+\d{1,15}$", bare) or (
            not p.endswith("*") and not _E164.match(p)
        ):
            raise ValueError(
                f"{p!r}: block a number as +14165550100, or a prefix as +1900*."
            )
        checked.append(p)
    return tuple(checked)

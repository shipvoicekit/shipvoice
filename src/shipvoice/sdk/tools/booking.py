"""Booking on a calendar during a call: the six tools, the same for every
calendar (Cal.com, Setmore, Google Calendar and the rest).

Who can be booked, a person's open times, a booking, the caller's bookings
found, one moved, one cancelled. A calendar run on its own has one person, its
owner, whom list_people names 'owner'. Times are the caller's own (Call.zone).

The sentences are the ones ShipVoice Pro's agents hear, so an agent behaves
the same in Pro and in any framework. On its own, find_appointment finds the
bookings this agent made since it started; in Pro, every booking the client
has.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from shipvoice.sdk.plugins.booking import Booking, CalendarRefused
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.caller import caller_number

logger = logging.getLogger("shipvoice.tools.booking")

FURTHEST_DAYS = 60
# Bookings one set of tools makes: build the tools once per call.
BOOKINGS_PER_CALL = 2
MINUTES = 30
SHORTEST, LONGEST = 5, 480
OWNER = "owner"

_ADDRESS = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
NO_CALENDAR = "No calendar is connected. Offer to take a message instead."
ASK_PERSON = (
    "Ask the caller who they want to see, then use list_people for that person's id."
)
GIVE_DATE = "Give date as YYYY-MM-DD, for example 2026-12-14."
GIVE_START = "Give start as YYYY-MM-DDTHH:MM, for example 2026-12-14T14:30."
FIND_FIRST = "Find the booking with find_appointment first."
NOT_THEIRS = "That booking is not the caller's."
NO_NUMBER = (
    "Bookings cannot be found on this call: the caller's number is not shown."
    " Offer to take a message."
)


def _spoken(moment: datetime) -> str:
    hour = moment.strftime("%I").lstrip("0")
    return f"{hour}:{moment:%M %p}"


def _day_said(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B}"


def _when(moment: datetime, zone: ZoneInfo) -> str:
    local = moment.astimezone(zone)
    return f"{_day_said(local.date())} at {_spoken(local)}"


def _start(text: str, zone: ZoneInfo) -> datetime:
    """A start the agent gave, YYYY-MM-DDTHH:MM in the caller's own time.
    Raises ValueError."""
    moment = datetime.fromisoformat(text.strip())
    return moment if moment.tzinfo else moment.replace(tzinfo=zone)


def _length(minutes: Any) -> int | None:
    try:
        value = int(minutes)
    except (TypeError, ValueError):
        return None
    return value if SHORTEST <= value <= LONGEST else None


def _text(args: Mapping[str, Any], name: str) -> str:
    value = args.get(name)
    return value.strip() if isinstance(value, str) else ""


def _refused(error: Exception, otherwise: str) -> str:
    """The calendar's own words, safe for the caller, then what to do."""
    if isinstance(error, CalendarRefused) and str(error):
        return f"{str(error).rstrip()} {otherwise}"
    return otherwise


def _schema(
    properties: dict[str, Any], required: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required)}


def _string(does: str) -> dict[str, str]:
    return {"type": "string", "description": does}


@dataclass
class _Made:
    """A booking this agent made, so the caller can find it again."""

    external_id: str
    starts_at: datetime
    minutes: int
    name: str
    phone: str
    title: str
    # The number of the call that made it ('+<digits>'), or None when it was withheld.
    # Only a call from that number finds, moves or cancels it.
    owner: str | None = None


def booking_tools(booking: Booking, connection: Connection) -> list[AgentTool]:
    """list_people, find_free_slots, book_appointment, find_appointment,
    move_appointment and cancel_appointment, on this calendar."""
    owner = connection.values.get("owner_name") or connection.plugin.name
    made: dict[str, _Made] = {}
    booked_here = 0
    lock = asyncio.Lock()

    def bookable(at: datetime, zone: ZoneInfo) -> str | None:
        """Why a start cannot be booked, or None: not past, within FURTHEST_DAYS."""
        today = datetime.now(UTC).astimezone(zone).date()
        if at < datetime.now(UTC):
            return "That time has passed. Offer another time."
        if at.astimezone(zone).date() > today + timedelta(days=FURTHEST_DAYS):
            return f"Only the next {FURTHEST_DAYS} days can be booked. Ask for another day."
        return None

    def ready() -> bool:
        return bool(booking.ready(connection.values))

    async def session() -> Any:
        return await booking.open(connection.http(), connection.values)

    async def list_people(args: Mapping[str, Any], call: Call) -> str:
        if not ready():
            return NO_CALENDAR
        return f"One calendar, {owner}'s: use person '{OWNER}'."

    async def find_free_slots(args: Mapping[str, Any], call: Call) -> str:
        if not ready():
            return NO_CALENDAR
        if not _text(args, "person"):
            return ASK_PERSON
        if _length(args.get("duration_minutes", MINUTES)) is None:
            return f"A booking runs {SHORTEST} to {LONGEST} minutes."
        zone = call.zone
        today = datetime.now(UTC).astimezone(zone).date()
        asked = _text(args, "date")
        try:
            day = datetime.strptime(asked, "%Y-%m-%d").date() if asked else today
        except ValueError:
            return GIVE_DATE
        if not today <= day <= today + timedelta(days=FURTHEST_DAYS):
            return f"Only the next {FURTHEST_DAYS} days can be booked. Ask for another day."
        try:
            found = await booking.open_times(
                connection.http(), await session(), day, zone
            )
        except Exception as error:
            logger.exception("[find_free_slots] could not read the calendar")
            return _refused(error, "Offer to take a message instead.")
        if not found:
            return f"Nothing is open on {_day_said(day)}. Offer another day."
        said = ", ".join(
            f"{_spoken(t)} (start {t:%Y-%m-%dT%H:%M})"
            for t in (moment.astimezone(zone) for moment in found)
        )
        return f"Open on {_day_said(day)}: {said}. Never read the start aloud."

    async def book_appointment(args: Mapping[str, Any], call: Call) -> str:
        nonlocal booked_here
        if not ready():
            return NO_CALENDAR
        if not _text(args, "person"):
            return ASK_PERSON
        minutes = _length(args.get("duration_minutes", MINUTES))
        if minutes is None:
            return f"A booking runs {SHORTEST} to {LONGEST} minutes."
        address = _text(args, "email")
        if address and not _ADDRESS.match(address):
            return "That is not an email address. Ask the caller to spell it again."
        zone = call.zone
        try:
            at = _start(_text(args, "start"), zone)
        except ValueError:
            return GIVE_START
        why = bookable(at, zone)
        if why is not None:
            return why
        async with lock:
            if booked_here >= BOOKINGS_PER_CALL:
                return "This call has made all the bookings it may. Offer to take a message."
            booked_here += 1
        phone = _text(args, "phone") or (call.caller or "")
        try:
            booked = await booking.book(
                connection.http(),
                await session(),
                start=at,
                zone=zone,
                name=_text(args, "name"),
                email=address or None,
                phone=phone or None,
                title=_text(args, "note"),
            )
        except Exception as error:
            async with lock:
                booked_here -= 1
            logger.exception("[book_appointment] could not book")
            if isinstance(error, CalendarRefused) and "email" in str(error):
                return "This calendar needs the caller's email address. Ask for it, then book again."
            return _refused(error, "Offer another time, or take a message.")
        key = f"a{len(made) + 1}"
        made[key] = _Made(
            booked.external_id,
            booked.starts_at,
            booked.minutes or minutes,
            _text(args, "name"),
            phone,
            _text(args, "note"),
            caller_number(call.caller),
        )
        local = at.astimezone(zone)
        return (
            f"Booked for {_day_said(local.date())} at {_spoken(local)}. Tell the"
            " caller, and read the day and time back."
        )

    async def find_appointment(args: Mapping[str, Any], call: Call) -> str:
        if not ready():
            return NO_CALENDAR
        owner = caller_number(call.caller)
        if owner is None:
            return NO_NUMBER
        name = _text(args, "name").lower()
        now = datetime.now(UTC)
        found = [
            (key, m)
            for key, m in made.items()
            if m.starts_at >= now
            and m.owner == owner
            and (not name or name in m.name.lower())
        ]
        if not found:
            return (
                "No upcoming booking made from this number. Offer to book one, or"
                " to take a message for the team."
            )
        said = "; ".join(
            _when(m.starts_at, call.zone)
            + (f", {m.title}" if m.title else "")
            + f" (appointment_id {key})"
            for key, m in found
        )
        return f"Upcoming: {said}. Never read the appointment_id aloud."

    async def move_appointment(args: Mapping[str, Any], call: Call) -> str:
        if not ready():
            return NO_CALENDAR
        kept = made.get(_text(args, "appointment_id"))
        if kept is None:
            return FIND_FIRST
        if kept.owner is None or kept.owner != caller_number(call.caller):
            return NOT_THEIRS
        try:
            at = _start(_text(args, "start"), call.zone)
        except ValueError:
            return GIVE_START
        why = bookable(at, call.zone)
        if why is not None:
            return why
        try:
            moved = await booking.move(
                connection.http(),
                await session(),
                kept.external_id,
                start=at,
                zone=call.zone,
                minutes=kept.minutes,
            )
        except Exception as error:
            logger.exception("[move_appointment] not moved")
            return _refused(error, "Offer another time, or take a message.")
        kept.external_id, kept.starts_at = moved.external_id, moved.starts_at
        return (
            f"Moved to {_when(moved.starts_at, call.zone)}. Read the new day and"
            " time back to the caller."
        )

    async def cancel_appointment(args: Mapping[str, Any], call: Call) -> str:
        if not ready():
            return NO_CALENDAR
        key = _text(args, "appointment_id")
        kept = made.get(key)
        if kept is None:
            return FIND_FIRST
        if kept.owner is None or kept.owner != caller_number(call.caller):
            return NOT_THEIRS
        try:
            await booking.cancel(connection.http(), await session(), kept.external_id)
        except Exception as error:
            logger.exception("[cancel_appointment] not cancelled")
            return _refused(error, "Offer to take a message.")
        made.pop(key, None)
        return f"Cancelled the booking on {_when(kept.starts_at, call.zone)}. Tell the caller."

    person = _string("The id list_people gave for the person the caller wants.")
    start = _string(
        "A time find_free_slots offered, as YYYY-MM-DDTHH:MM in the caller's own time."
    )
    minutes = {"type": "integer", "description": "How long the booking runs."}
    return [
        AgentTool(
            "list_people",
            "The people whose calendars can be booked, each with the id the other"
            " calendar tools take as person. Ask the caller who they want to see."
            " Never read an id aloud.",
            _schema({}),
            list_people,
        ),
        AgentTool(
            "find_free_slots",
            "A person's open times on a day, in the caller's own time. Offer the"
            " caller two or three of the times.",
            _schema(
                {
                    "person": person,
                    "date": _string("YYYY-MM-DD; leave it empty for today."),
                    "duration_minutes": minutes,
                },
                ("person",),
            ),
            find_free_slots,
        ),
        AgentTool(
            "book_appointment",
            "Book the time the caller agreed, on that person's calendar. Then say"
            " what this tells you.",
            _schema(
                {
                    "person": person,
                    "start": start,
                    "name": _string("The caller's name."),
                    "duration_minutes": minutes,
                    "phone": _string("Only if they want another number used."),
                    "email": _string("Only once read back to them."),
                    "note": _string("A few words on what it is for."),
                },
                ("person", "start", "name"),
            ),
            book_appointment,
        ),
        AgentTool(
            "find_appointment",
            "The caller's upcoming bookings, made from the number they call from."
            " Use it before moving or cancelling one.",
            _schema(
                {
                    "name": _string("The name they booked under, to narrow it."),
                    "person": _string("From list_people: only that person's bookings."),
                }
            ),
            find_appointment,
        ),
        AgentTool(
            "move_appointment",
            "Move the caller's booking to a new time they agreed. Find the new time"
            " with find_free_slots first.",
            _schema(
                {
                    "appointment_id": _string("From find_appointment."),
                    "start": start,
                },
                ("appointment_id", "start"),
            ),
            move_appointment,
        ),
        AgentTool(
            "cancel_appointment",
            "Cancel the caller's booking. First read the booking's day and time to"
            " the caller and ask if they want it cancelled; call this only once they"
            " said yes.",
            _schema(
                {
                    "appointment_id": _string("From find_appointment."),
                    "reason": _string("Why, in the caller's words."),
                },
                ("appointment_id",),
            ),
            cancel_appointment,
        ),
    ]

"""Opening hours on the queue's own clock, and the numbers a callback may ring."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from shipvoice.queue import Hours, e164
from shipvoice.queue._hours import blocked, check_patterns, spoken_time

TORONTO = ZoneInfo("America/Toronto")


def at(text: str) -> float:
    """A wall-clock time in Toronto, as Unix seconds."""
    return datetime.fromisoformat(text).replace(tzinfo=TORONTO).timestamp()


WEEKDAYS = Hours.weekdays(
    "09:00", "17:00", timezone="America/Toronto", closed=["2026-12-25"]
)


def test_open_in_the_hours_and_closed_out_of_them():
    assert WEEKDAYS.is_open(at("2026-12-30T09:00"))  # a Wednesday
    assert WEEKDAYS.is_open(at("2026-12-30T16:59"))
    assert not WEEKDAYS.is_open(at("2026-12-30T17:00"))
    assert not WEEKDAYS.is_open(at("2026-12-30T08:59"))
    assert not WEEKDAYS.is_open(at("2027-01-02T12:00"))  # a Saturday
    assert not WEEKDAYS.is_open(at("2026-12-25T12:00"))  # a closed Friday


def test_the_next_change_skips_weekends_and_closed_days():
    assert WEEKDAYS.next_change(at("2026-12-30T12:00")) == at("2026-12-30T17:00")
    assert WEEKDAYS.next_change(at("2026-12-30T19:10")) == at("2026-12-31T09:00")
    assert WEEKDAYS.next_change(at("2026-12-24T18:00")) == at("2026-12-28T09:00")
    assert Hours({}).next_change(at("2026-12-30T12:00")) is None


def test_a_lunch_break_and_midnight():
    split = Hours(
        {"mon": [("13:00", "24:00"), ("09:00", "12:00")]}, timezone="America/Toronto"
    )
    monday = "2026-12-28"
    assert not split.is_open(at(f"{monday}T12:30"))
    assert split.next_change(at(f"{monday}T12:30")) == at(f"{monday}T13:00")
    assert split.is_open(at(f"{monday}T23:59"))
    assert split.next_change(at(f"{monday}T23:00")) == at("2026-12-29T00:00")
    assert split.today(at(f"{monday}T08:00")) == (
        ("09:00", "12:00"),
        ("13:00", "24:00"),
    )


def test_the_clock_change_keeps_opening_at_nine():
    # Clocks go forward on Sunday 8 March 2026 in Toronto.
    assert WEEKDAYS.next_change(at("2026-03-06T18:00")) == at("2026-03-09T09:00")
    assert WEEKDAYS.is_open(at("2026-03-09T09:00"))


def test_bad_hours_say_what_is_wrong():
    with pytest.raises(ValueError, match="day"):
        Hours({"monday": [("09:00", "17:00")]})
    with pytest.raises(ValueError, match="before"):
        Hours({"mon": [("17:00", "09:00")]})
    with pytest.raises(ValueError, match="HH:MM"):
        Hours({"mon": [("9", "17:00")]})
    with pytest.raises(ValueError, match="time zone"):
        Hours({}, timezone="Mars/Olympus")
    with pytest.raises(ValueError, match="date"):
        Hours({}, closed=["25 December"])


def test_hours_go_through_json_unchanged():
    assert Hours.from_json(WEEKDAYS.json()) == WEEKDAYS


def test_an_opening_is_said_the_way_a_person_says_it():
    now = at("2026-12-30T19:10")
    zone = "America/Toronto"
    assert spoken_time(at("2026-12-31T09:00"), zone, now) == "tomorrow at 9 AM"
    assert spoken_time(at("2027-01-04T09:30"), zone, now) == "on Monday at 9:30 AM"
    assert spoken_time(at("2026-12-30T21:00"), zone, now) == "at 9 PM"


@pytest.mark.parametrize(
    ("given", "wanted"),
    [
        ("+14165550101", "+14165550101"),
        ("4165550101", "+14165550101"),
        ("14165550101", "+14165550101"),
        ("(416) 555-0101", "+14165550101"),
        ("00442071838750", "+442071838750"),
        ("+44 20 7183 8750", "+442071838750"),
        ("555", None),
        ("", None),
        ("+0123456789", None),
        ("+1234567890123456", None),
    ],
)
def test_numbers_become_e164_or_nothing(given, wanted):
    assert e164(given) == wanted


def test_a_keyed_number_gets_the_country_code_given():
    assert e164("2071838750", country_code="44") == "+442071838750"
    assert e164("02071838750", country_code="44") == "+442071838750"


def test_blocked_numbers_are_whole_numbers_or_prefixes():
    patterns = check_patterns(["+18253603702", "+1900*"])
    assert blocked("+18253603702", patterns)
    assert blocked("+19005550100", patterns)
    assert not blocked("+14165550101", patterns)
    with pytest.raises(ValueError, match="prefix"):
        check_patterns(["900*"])
    with pytest.raises(ValueError, match="prefix"):
        check_patterns(["+1"])


@pytest.mark.parametrize(
    "given", ["442071234567", "1900555", "+1416555014", "+141655501422"]
)
def test_a_north_american_number_is_1_and_ten_digits(given):
    assert e164(given) is None


def test_an_opening_a_week_or_more_away_is_said_with_its_date():
    zone, now = "America/Toronto", at("2026-12-30T12:00")
    assert spoken_time(at("2027-01-05T09:00"), zone, now) == "on Tuesday at 9 AM"
    assert (
        spoken_time(at("2027-01-06T09:00"), zone, now)
        == "on Wednesday, January 6 at 9 AM"
    )

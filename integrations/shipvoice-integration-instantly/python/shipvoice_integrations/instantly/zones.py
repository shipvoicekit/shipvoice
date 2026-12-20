"""The time zones Instantly takes for a campaign's sending hours, from its
API v2 schema (api.instantly.ai/openapi/api_v2.json, read 2026-12-15). It
refuses any other name, UTC included, so ours is sent as the zone on this
list with the same hours through the year."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# GMT all year, for UTC and any name Instantly cannot place.
GMT = "Africa/Abidjan"

ZONES: tuple[str, ...] = (
    "Etc/GMT+12",
    "Etc/GMT+11",
    "Etc/GMT+10",
    "America/Anchorage",
    "America/Dawson",
    "America/Creston",
    "America/Chihuahua",
    "America/Boise",
    "America/Belize",
    "America/Chicago",
    "America/Bahia_Banderas",
    "America/Regina",
    "America/Bogota",
    "America/Detroit",
    "America/Indiana/Marengo",
    "America/Caracas",
    "America/Asuncion",
    "America/Glace_Bay",
    "America/Campo_Grande",
    "America/Anguilla",
    "America/Santiago",
    "America/St_Johns",
    "America/Sao_Paulo",
    "America/Argentina/La_Rioja",
    "America/Araguaina",
    "America/Godthab",
    "America/Montevideo",
    "America/Bahia",
    "America/Noronha",
    "America/Scoresbysund",
    "Atlantic/Cape_Verde",
    "Africa/Casablanca",
    "America/Danmarkshavn",
    "Europe/Isle_of_Man",
    "Atlantic/Canary",
    "Africa/Abidjan",
    "Arctic/Longyearbyen",
    "Europe/Belgrade",
    "Africa/Ceuta",
    "Europe/Sarajevo",
    "Africa/Algiers",
    "Africa/Windhoek",
    "Asia/Nicosia",
    "Asia/Beirut",
    "Africa/Cairo",
    "Asia/Damascus",
    "Europe/Bucharest",
    "Africa/Blantyre",
    "Europe/Helsinki",
    "Europe/Istanbul",
    "Asia/Jerusalem",
    "Africa/Tripoli",
    "Asia/Amman",
    "Asia/Baghdad",
    "Europe/Kaliningrad",
    "Asia/Aden",
    "Africa/Addis_Ababa",
    "Europe/Kirov",
    "Europe/Astrakhan",
    "Asia/Tehran",
    "Asia/Dubai",
    "Asia/Baku",
    "Indian/Mahe",
    "Asia/Tbilisi",
    "Asia/Yerevan",
    "Asia/Kabul",
    "Antarctica/Mawson",
    "Asia/Yekaterinburg",
    "Asia/Karachi",
    "Asia/Kolkata",
    "Asia/Colombo",
    "Asia/Kathmandu",
    "Antarctica/Vostok",
    "Asia/Dhaka",
    "Asia/Rangoon",
    "Antarctica/Davis",
    "Asia/Novokuznetsk",
    "Asia/Hong_Kong",
    "Asia/Krasnoyarsk",
    "Asia/Brunei",
    "Australia/Perth",
    "Asia/Taipei",
    "Asia/Choibalsan",
    "Asia/Irkutsk",
    "Asia/Dili",
    "Asia/Pyongyang",
    "Australia/Adelaide",
    "Australia/Darwin",
    "Australia/Brisbane",
    "Australia/Melbourne",
    "Antarctica/DumontDUrville",
    "Australia/Currie",
    "Asia/Chita",
    "Antarctica/Macquarie",
    "Asia/Sakhalin",
    "Pacific/Auckland",
    "Etc/GMT-12",
    "Pacific/Fiji",
    "Asia/Anadyr",
    "Asia/Kamchatka",
    "Etc/GMT-13",
    "Pacific/Apia",
)


def _offsets(name: str, year: int) -> tuple[timedelta, timedelta] | None:
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    winter = datetime(year, 1, 15, 12, tzinfo=zone).utcoffset()
    summer = datetime(year, 7, 15, 12, tzinfo=zone).utcoffset()
    if winter is None or summer is None:
        return None
    return winter, summer


def instantly_zone(name: str, *, year: int = 2026) -> str:
    """The zone Instantly takes for 'name': itself when listed, else a listed
    zone with the same winter and summer hours (one in the same region first,
    GMT for UTC), else the one with the nearest hours. An unknown name falls
    back to GMT."""
    if name in ZONES:
        return name
    wanted = _offsets(name, year)
    if wanted is None:
        return GMT
    known = [(z, _offsets(z, year)) for z in ZONES]
    same = [z for z, o in known if o == wanted]
    region = name.split("/", 1)[0] + "/" if "/" in name else ""
    if region in ("", "Etc/") and GMT in same:
        return GMT
    near = [z for z in same if region and z.startswith(region)]
    if near or same:
        return (near or same)[0]
    # Instantly lists no zone for some hours (Pacific time among them): the
    # nearest is an hour off rather than GMT's eight.
    placed = [(z, o) for z, o in known if o is not None]
    return min(
        placed,
        key=lambda zo: sum(
            abs((x - y).total_seconds()) for x, y in zip(zo[1], wanted, strict=True)
        ),
    )[0]

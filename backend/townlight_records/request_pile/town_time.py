"""Town-time helpers for the request pile.

A due date saved by the older Records screens is midnight UTC. Read in town
time that looks like the day before, so the due day has one rule:

    exactly 00:00:00 UTC -> that UTC date
    anything else        -> the date in town time

Every time sent to a clerk is written in town time, with the town's offset.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def town_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(str(name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo("UTC")


def town_iso(value: datetime | None, timezone: str | None) -> str | None:
    """ISO text in town time, with the town's offset."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(town_zone(timezone)).isoformat()


def due_day(value: datetime | None, timezone: str | None) -> date | None:
    """The day a due date falls on, by the one rule above."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    utc = value.astimezone(UTC)
    if (
        utc.hour == 0 and utc.minute == 0 and utc.second == 0 and utc.microsecond == 0
    ):
        return utc.date()
    return value.astimezone(town_zone(timezone)).date()

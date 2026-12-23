"""Count a due date for an open records request by a state law rule.

Every count is a pure function of the arrival time, the rule and the town
calendar. The same input always gives the same result, and the result comes
with plain words a clerk can check on a calendar.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_RULES_DIR = Path(__file__).with_name("rules")
_DEFAULT_OPEN_WEEKDAYS = frozenset({0, 1, 2, 3, 4})  # Monday = 0
_KNOWN_STATES = ("CO", "MA")
_OBSERVED_SUFFIX = " (observed)"
_WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
_DAY_KIND_WORDS = {
    "working_day": ("working day", "working days"),
    "business_day": ("business day", "business days"),
}
_REQUIRED_RULE_KEYS = (
    "id",
    "state",
    "title",
    "days",
    "day_kind",
    "day_one_words",
    "outside_limit_days",
    "outside_limit_words",
    "extension",
    "citation",
    "law_url",
    "checked_on",
    "notes",
)


class RuleError(ValueError):
    """A rule file is missing a field or holds a value the counter cannot use."""


@dataclass(frozen=True)
class DeadlineRule:
    """One law rule, loaded from a JSON file with a citation and a link."""

    rule_id: str
    state: str
    title: str
    days: int
    day_kind: str  # "working_day" or "business_day"
    day_one_words: str
    outside_limit_days: int | None
    outside_limit_words: str
    extension: str
    citation: str
    law_url: str
    rule_url: str | None
    checked_on: date
    notes: str


@dataclass(frozen=True)
class TownCalendar:
    """The town's own choices on top of the law rule."""

    timezone: str  # IANA name, for example "America/Denver"
    after_hours_cutoff: time | None = None
    count_only_open_weekdays: bool = False
    open_weekdays: frozenset[int] = frozenset({0, 1, 2, 3, 4})  # Monday = 0
    closed_dates: frozenset[date] = frozenset()  # unexpected closings
    extra_holidays: frozenset[date] = frozenset()


@dataclass(frozen=True)
class DueDate:
    """The counted due date and the words that explain the count."""

    rule_id: str
    received_on: date  # after the rule and the cutoff moved it
    day_one: date
    due_on: date
    outside_limit_on: date | None
    skipped: tuple[tuple[date, str], ...]  # each skipped day and why
    explanation: str  # short plain sentences


# ---------------------------------------------------------------------------
# Rule loading
# ---------------------------------------------------------------------------


def _require_text(raw: dict[str, Any], key: str, path: Path) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RuleError(f"{path.name}: '{key}' must be a non-empty string.")
    return value.strip()


def _optional_url(raw: dict[str, Any], key: str, path: Path) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip().startswith("https://"):
        raise RuleError(
            f"{path.name}: '{key}' must be null or a web address that starts with https://."
        )
    return value.strip()


def _parse_rule(path: Path, raw: Any) -> DeadlineRule:
    if not isinstance(raw, dict):
        raise RuleError(f"{path.name}: the rule file must hold one JSON object.")
    missing = [key for key in _REQUIRED_RULE_KEYS if key not in raw]
    if missing:
        raise RuleError(f"{path.name}: missing required field(s): {', '.join(missing)}.")

    rule_id = _require_text(raw, "id", path)
    if path.stem != rule_id:
        raise RuleError(
            f"{path.name}: 'id' is '{rule_id}' but the file name says '{path.stem}'. "
            "They must match."
        )

    state = _require_text(raw, "state", path).upper()
    if state not in _KNOWN_STATES:
        raise RuleError(
            f"{path.name}: 'state' must be one of {', '.join(_KNOWN_STATES)}, not '{state}'."
        )

    days = raw.get("days")
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise RuleError(f"{path.name}: 'days' must be a whole number of at least 1.")

    day_kind = _require_text(raw, "day_kind", path)
    if day_kind not in _DAY_KIND_WORDS:
        raise RuleError(
            f"{path.name}: 'day_kind' must be 'working_day' or 'business_day', not '{day_kind}'."
        )

    outside_limit_days = raw.get("outside_limit_days")
    if outside_limit_days is not None:
        if isinstance(outside_limit_days, bool) or not isinstance(outside_limit_days, int):
            raise RuleError(f"{path.name}: 'outside_limit_days' must be null or a whole number.")
        if outside_limit_days <= days:
            raise RuleError(
                f"{path.name}: 'outside_limit_days' ({outside_limit_days}) must be larger than 'days' ({days})."
            )

    outside_limit_words = raw.get("outside_limit_words")
    if not isinstance(outside_limit_words, str):
        raise RuleError(f"{path.name}: 'outside_limit_words' must be a string.")
    if outside_limit_days is not None and not outside_limit_words.strip():
        raise RuleError(
            f"{path.name}: 'outside_limit_words' must say what the outside limit means when there is one."
        )

    law_url = _require_text(raw, "law_url", path)
    if not law_url.startswith("https://"):
        raise RuleError(f"{path.name}: 'law_url' must be a web address that starts with https://.")
    rule_url = _optional_url(raw, "rule_url", path)

    checked_text = _require_text(raw, "checked_on", path)
    try:
        checked_on = date.fromisoformat(checked_text)
    except ValueError as exc:
        raise RuleError(
            f"{path.name}: 'checked_on' must be a date like 2026-12-22, not '{checked_text}'."
        ) from exc

    return DeadlineRule(
        rule_id=rule_id,
        state=state,
        title=_require_text(raw, "title", path),
        days=days,
        day_kind=day_kind,
        day_one_words=_require_text(raw, "day_one_words", path),
        outside_limit_days=outside_limit_days,
        outside_limit_words=outside_limit_words.strip(),
        extension=_require_text(raw, "extension", path),
        citation=_require_text(raw, "citation", path),
        law_url=law_url,
        rule_url=rule_url,
        checked_on=checked_on,
        notes=_require_text(raw, "notes", path),
    )


def load_rules(rules_dir: Path | None = None) -> dict[str, DeadlineRule]:
    """Load every rule JSON file and check each one. Raise RuleError with a clear reason."""
    directory = Path(rules_dir) if rules_dir is not None else _RULES_DIR
    if not directory.is_dir():
        raise RuleError(f"Rules folder not found: {directory}")
    files = sorted(directory.glob("*.json"))
    if not files:
        raise RuleError(f"No rule JSON files found in {directory}")

    rules: dict[str, DeadlineRule] = {}
    for path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuleError(f"{path.name}: cannot read the rule JSON: {exc}") from exc
        rule = _parse_rule(path, raw)
        if rule.rule_id in rules:
            raise RuleError(f"{path.name}: rule id '{rule.rule_id}' is used by more than one file.")
        rules[rule.rule_id] = rule
    return rules


# ---------------------------------------------------------------------------
# Legal holidays
# ---------------------------------------------------------------------------


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


@cache
def _holiday_items(state: str, year: int) -> tuple[tuple[date, str], ...]:
    items: list[tuple[date, str]] = [
        (date(year, 1, 1), "New Year's Day"),
        (_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day"),
        (_nth_weekday(year, 2, 0, 3), "Presidents' Day"),
        (_last_weekday(year, 5, 0), "Memorial Day"),
        (date(year, 6, 19), "Juneteenth"),
        (date(year, 7, 4), "Independence Day"),
        (_nth_weekday(year, 9, 0, 1), "Labor Day"),
        (date(year, 11, 11), "Veterans Day"),
        (_nth_weekday(year, 11, 3, 4), "Thanksgiving Day"),
        (date(year, 12, 25), "Christmas Day"),
    ]
    if state == "CO":
        items.append((_nth_weekday(year, 10, 0, 1), "Frances Xavier Cabrini Day"))
    elif state == "MA":
        items.append((_nth_weekday(year, 4, 0, 3), "Patriots' Day"))
        items.append((_nth_weekday(year, 10, 0, 2), "Columbus Day"))

    # A holiday on a Sunday moves to Monday. A holiday on a Saturday does not move.
    observed = [
        (day + timedelta(days=1), name + _OBSERVED_SUFFIX)
        for day, name in items
        if day.weekday() == 6
    ]
    return tuple(sorted(items + observed))


def legal_holidays(state: str, year: int) -> dict[date, str]:
    """Return {date: holiday name} for one state and year, including Monday moves."""
    if not isinstance(state, str):
        raise TypeError("state must be a string: 'CO' or 'MA'.")
    key = state.strip().upper()
    if key not in _KNOWN_STATES:
        raise ValueError(f"Unknown state {state!r}. Supported states are CO and MA.")
    if isinstance(year, bool) or not isinstance(year, int) or not 1 <= year <= 9999:
        raise ValueError(f"year must be a whole number from 1 to 9999, not {year!r}.")
    return dict(_holiday_items(key, year))


# ---------------------------------------------------------------------------
# Counting
# ---------------------------------------------------------------------------


def _long_date(day: date) -> str:
    return f"{day.strftime('%A, %B')} {day.day}"


def _arrival_date(day: date) -> str:
    return f"{_long_date(day)}, {day.year}"


def _short_date(day: date) -> str:
    return f"{day.strftime('%B')} {day.day}"


def _clock(value: time) -> str:
    hour12 = value.hour % 12 or 12
    marker = "AM" if value.hour < 12 else "PM"
    return f"{hour12}:{value.minute:02d} {marker}"


def _town_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValueError(
            f"Town calendar timezone {name!r} is not a known IANA time zone name, "
            "for example 'America/Denver'."
        ) from exc


def _validate_calendar(calendar: TownCalendar) -> None:
    for weekday in calendar.open_weekdays:
        if isinstance(weekday, bool) or not isinstance(weekday, int) or not 0 <= weekday <= 6:
            raise ValueError(
                f"open_weekdays holds {weekday!r}, which is not a weekday number "
                "from 0 (Monday) to 6 (Sunday)."
            )
    if calendar.count_only_open_weekdays and not calendar.open_weekdays:
        raise ValueError(
            "count_only_open_weekdays is on but open_weekdays is empty. "
            "Add at least one open weekday (Monday = 0) or turn the setting off."
        )
    cutoff = calendar.after_hours_cutoff
    if cutoff is not None and cutoff.tzinfo is not None:
        raise ValueError(
            "after_hours_cutoff must be a local time without a timezone. "
            "The town calendar timezone sets the zone."
        )


def _validate_rule(rule: DeadlineRule) -> None:
    if rule.day_kind not in _DAY_KIND_WORDS:
        raise ValueError(
            f"Rule {rule.rule_id!r} has an unknown day kind {rule.day_kind!r}. "
            "Use 'working_day' or 'business_day'."
        )
    if isinstance(rule.days, bool) or not isinstance(rule.days, int) or rule.days < 1:
        raise ValueError(f"Rule {rule.rule_id!r} must count at least 1 day.")
    if rule.outside_limit_days is not None and rule.outside_limit_days <= rule.days:
        raise ValueError(
            f"Rule {rule.rule_id!r}: the outside limit ({rule.outside_limit_days}) "
            f"must be larger than the due days ({rule.days})."
        )


def _make_skip_reason(rule: DeadlineRule, calendar: TownCalendar):
    """Return a function that says why a day is skipped, or None if it is counted."""
    if calendar.count_only_open_weekdays:
        open_weekdays = calendar.open_weekdays
    else:
        open_weekdays = _DEFAULT_OPEN_WEEKDAYS
    holidays_by_year: dict[int, dict[date, str]] = {}

    def skip_reason(day: date) -> str | None:
        weekday = day.weekday()
        if weekday not in open_weekdays:
            return "weekend" if weekday >= 5 else "closed weekday"
        if day in calendar.closed_dates:
            return "office closed"
        if day in calendar.extra_holidays:
            return "town holiday"
        year_holidays = holidays_by_year.get(day.year)
        if year_holidays is None:
            year_holidays = legal_holidays(rule.state, day.year)
            holidays_by_year[day.year] = year_holidays
        return year_holidays.get(day)

    return skip_reason


def _next_counted_after(day: date, skip_reason, limit: int) -> date:
    current = day + timedelta(days=1)
    for _ in range(limit):
        if skip_reason(current) is None:
            return current
        current += timedelta(days=1)
    raise ValueError(
        "Could not find a counted day within the search limit. "
        "Check closed_dates, extra_holidays and open_weekdays."
    )


def _counted_day(day_one: date, number: int, skip_reason, limit: int) -> date:
    """Return the day that is counted day number `number`, with day_one as day 1."""
    counted = 0
    current = day_one
    for _ in range(limit + 1):
        if skip_reason(current) is None:
            counted += 1
            if counted == number:
                return current
        current += timedelta(days=1)
    raise ValueError(
        "Could not count the due date within the search limit. "
        "Check closed_dates, extra_holidays and open_weekdays."
    )


def _skipped_sentence(skipped: tuple[tuple[date, str], ...]) -> str:
    if not skipped:
        return "No days were skipped."
    labels: list[str] = []
    if any(reason == "weekend" for _, reason in skipped):
        labels.append("weekends")
    closed_weekday_numbers = sorted(
        {day.weekday() for day, reason in skipped if reason == "closed weekday"}
    )
    if closed_weekday_numbers:
        names = ", ".join(_WEEKDAY_NAMES[n] for n in closed_weekday_numbers)
        labels.append(f"closed weekdays ({names})")
    for day, reason in skipped:
        if reason in ("weekend", "closed weekday"):
            continue
        if reason.endswith(_OBSERVED_SUFFIX):
            name = reason[: -len(_OBSERVED_SUFFIX)]
            labels.append(f"{name} (observed {_short_date(day)})")
        elif reason == "office closed":
            labels.append(f"office closed ({_short_date(day)})")
        elif reason == "town holiday":
            labels.append(f"town holiday ({_short_date(day)})")
        else:
            labels.append(f"{reason} ({_short_date(day)})")
    return "Skipped: " + ", ".join(labels) + "."


def _build_explanation(
    rule: DeadlineRule,
    calendar: TownCalendar,
    arrival: date,
    local_clock: time,
    received_on: date,
    day_one: date,
    due_on: date,
    moved_by_cutoff: bool,
    skipped: tuple[tuple[date, str], ...],
) -> str:
    parts: list[str] = []
    cutoff = calendar.after_hours_cutoff
    if moved_by_cutoff and cutoff is not None:
        parts.append(
            f"Received {_arrival_date(arrival)} at {_clock(local_clock)}, after the "
            f"{_clock(cutoff)} cutoff, so it counts as received on {_long_date(received_on)}."
        )
    elif received_on != arrival:
        parts.append(
            f"Received {_arrival_date(arrival)}, so it counts as received on "
            f"{_long_date(received_on)}."
        )
    else:
        parts.append(f"Received {_arrival_date(arrival)}.")
    parts.append(f"Day 1 is {_long_date(day_one)}.")
    single, plural = _DAY_KIND_WORDS[rule.day_kind]
    word = single if rule.days == 1 else plural
    verb = "ends" if rule.days == 1 else "end"
    parts.append(f"{rule.days} {word} {verb} on {_long_date(due_on)}.")
    parts.append(_skipped_sentence(skipped))
    return " ".join(parts)


def count_due_date(
    received_at: datetime,
    rule: DeadlineRule,
    calendar: TownCalendar,
) -> DueDate:
    """Count the due date for one request.

    `received_at` must include a timezone. It is converted to town time first.
    A request after `after_hours_cutoff` counts as received on the next counted
    day. For a business-day rule, a request that lands on a day the office is
    closed counts as received on the next counted day. Day 1 is the first
    counted day after the received date. The due date is always a counted day.
    """
    if received_at.tzinfo is None or received_at.utcoffset() is None:
        raise ValueError(
            "received_at must include a timezone offset, for example "
            "2027-08-21T10:00:00-06:00. A time without a timezone cannot be placed in the town's day."
        )
    _validate_calendar(calendar)
    _validate_rule(rule)
    zone = _town_zone(calendar.timezone)

    local = received_at.astimezone(zone)
    arrival = local.date()
    local_clock = local.time()

    skip_reason = _make_skip_reason(rule, calendar)
    limit = 3660 + rule.days * 14 + len(calendar.closed_dates) + len(calendar.extra_holidays)

    cursor = arrival
    moved_by_cutoff = False
    cutoff = calendar.after_hours_cutoff
    if cutoff is not None and local_clock > cutoff:
        cursor = _next_counted_after(cursor, skip_reason, limit)
        moved_by_cutoff = True

    if rule.day_kind == "business_day" and skip_reason(cursor) is not None:
        cursor = _next_counted_after(cursor, skip_reason, limit)

    received_on = cursor
    day_one = _next_counted_after(received_on, skip_reason, limit)
    due_on = _counted_day(day_one, rule.days, skip_reason, limit)
    if rule.outside_limit_days is None:
        outside_limit_on = None
    else:
        outside_limit_on = _counted_day(day_one, rule.outside_limit_days, skip_reason, limit)

    skipped_list: list[tuple[date, str]] = []
    current = arrival
    while current <= due_on:
        reason = skip_reason(current)
        if reason is not None:
            skipped_list.append((current, reason))
        current += timedelta(days=1)
    skipped = tuple(skipped_list)

    explanation = _build_explanation(
        rule=rule,
        calendar=calendar,
        arrival=arrival,
        local_clock=local_clock,
        received_on=received_on,
        day_one=day_one,
        due_on=due_on,
        moved_by_cutoff=moved_by_cutoff,
        skipped=skipped,
    )

    return DueDate(
        rule_id=rule.rule_id,
        received_on=received_on,
        day_one=day_one,
        due_on=due_on,
        outside_limit_on=outside_limit_on,
        skipped=skipped,
        explanation=explanation,
    )

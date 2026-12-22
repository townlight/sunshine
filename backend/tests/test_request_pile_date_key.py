"""Dates worked out by hand by someone who did not see the code must equal the code."""
import json
from datetime import date, datetime, time
from pathlib import Path

import pytest

from townlight_records.request_pile.deadlines import TownCalendar, count_due_date, load_rules

KEY = json.loads((Path(__file__).parent / "data/request_pile_due_dates.json").read_text("utf-8"))


@pytest.mark.parametrize("entry", KEY, ids=lambda entry: entry["id"])
def test_hand_counted_date(entry):
    cutoff, closed = entry["after_hours_cutoff"], entry["closed_dates"]
    calendar = TownCalendar(
        entry["timezone"], time.fromisoformat(cutoff) if cutoff else None,
        entry["count_only_open_weekdays"], frozenset(entry["open_weekdays"]),
        frozenset(date.fromisoformat(day) for day in closed))
    due = count_due_date(datetime.fromisoformat(entry["received_at"]), load_rules()[entry["rule"]], calendar)
    for name in ("received_on", "day_one", "due_on", "outside_limit_on"):
        assert getattr(due, name) == (date.fromisoformat(entry[name]) if entry[name] else None)

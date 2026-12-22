# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Assign request receipt times and the guaranteed special receipt conditions."""

from __future__ import annotations

from datetime import date, datetime

from request_helpers import _general_datetime, _random_window_date


def assign_times(profile: dict, set_name: str, specs: list[dict], rng) -> None:
    """Assign receipt times and the guaranteed special receipt conditions."""
    key = profile["key"]
    general = [s for s in specs if not s["special_time"]]
    for ordinal, spec in enumerate(general):
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
    cursor = 0

    def take_general() -> dict | None:
        nonlocal cursor
        while cursor < len(general):
            spec = general[cursor]
            cursor += 1
            if not spec["special_time"]:
                spec["special_time"] = True
                return spec
        return None

    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    for _ in range(4 if key == "big" else 3):
        spec = take_general()
        if spec:
            day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(15, 24), rng.randrange(60))
    for _ in range(4 if key == "big" else 3):
        spec = take_general()
        if spec:
            day = _random_window_date(profile, rng)
            while day.weekday() < 5:
                day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(8, 23), rng.randrange(60))
    for holiday in profile["holidays"]:
        spec = take_general()
        if spec:
            h = date.fromisoformat(holiday)
            spec["dt"] = datetime(h.year, h.month, h.day, rng.randrange(8, 20), rng.randrange(60))
    for fold in (0, 1):
        spec = take_general()
        if spec:
            spec["dt"] = datetime(2027, 11, 7, 1, 30)
            spec["fold"] = fold
            spec["dt_before_after"] = "dst"
    for day_value, hour in ((date(2027, 11, 6), 10), (date(2027, 11, 8), 10)):
        spec = take_general()
        if spec:
            spec["dt"] = datetime(day_value.year, day_value.month, day_value.day, hour, 15)
    if key == "small":
        open_days = [d for d in (date(2027, 7, 5), date(2027, 7, 12), date(2027, 7, 15),
                                 date(2027, 8, 2), date(2027, 8, 5), date(2027, 9, 13))
                     if start <= d <= end and d.isoformat() not in profile["holidays"]]
        for day in open_days[:4]:
            spec = take_general()
            if spec:
                hour = 9 if day.weekday() == 0 else 14
                spec["dt"] = datetime(day.year, day.month, day.day, hour, rng.randrange(60))


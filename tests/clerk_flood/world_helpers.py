# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Small date and naming helpers for the shared world."""

from __future__ import annotations

import re
from datetime import date, timedelta

from common import rng_for


def _fallback(profile: dict, name: str) -> str:
    prefixes = profile["prefixes"]
    if name in prefixes:
        return prefixes[name]
    return f"{name[:3].upper()}-{profile['key'][0].upper()}"


def _day(seed: str, start: date, end: date) -> date:
    rng = rng_for("world-day", seed)
    span = max(0, (end - start).days)
    return start + timedelta(days=rng.randrange(span + 1))


def _money_value(text: str) -> int:
    match = re.search(r"\$([\d,.]+)\s*(million)?", text)
    if not match:
        return 100000
    value = float(match.group(1).replace(",", ""))
    if match.group(2):
        value *= 1000000
    return int(value)


def _iso(d: date) -> str:
    return d.isoformat()


def _spread(start: date, end: date, count: int, *, jitter: str = "") -> list[date]:
    """Return count dates spread evenly across start..end, deterministic jitter."""
    if count <= 1:
        return [start]
    span = (end - start).days
    result = []
    for i in range(count):
        base = start + timedelta(days=round(span * i / (count - 1)))
        if jitter:
            rng = rng_for("spread", jitter, i)
            base += timedelta(days=rng.randrange(-12, 13))
        result.append(max(start, min(end, base)))
    return result


def _person_name(profile: dict, index: int) -> str:
    first = profile["first_names"][index % len(profile["first_names"])]
    last = profile["last_names"][(index * 7 + index // len(profile["first_names"])) % len(profile["last_names"])]
    return f"{first} {last}"



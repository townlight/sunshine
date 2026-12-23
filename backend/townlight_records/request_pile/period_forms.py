"""Common ways to write one period, read whole: "first six months of 2023", "9/1/2025 to 12/31/2025"."""
from __future__ import annotations

import calendar
import re
from datetime import date
from functools import cache
from itertools import pairwise

from .textbase import load_json, norm_text

_Y = r"(?P<{0}>(?:19|20)\d\d)"
_JOIN = r"(?:\s*(?:-|to|through|thru|until|and|al|a|hasta|y)\s*)"


@cache
def _month_words() -> dict[str, int]:
    return load_json("months.json")["months"]


@cache
def _patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    m = "(?:" + "|".join(sorted(_month_words(), key=lambda w: (-len(w), w))) + r")\b\.?"
    y1, y2 = _Y.format("y1"), _Y.format("y2")
    six = r"(?:six|6|seis)\s+(?:months|meses)"
    raw = (
        # 2026-01-01 to 2026-03-31, 09/01/2025 - 12/31/2025
        ("iso", r"\b(\d{4})-(\d\d)-(\d\d)" + _JOIN + r"(\d{4})-(\d\d)-(\d\d)\b"),
        ("us", r"\b(\d{1,2})/(\d{1,2})/(\d{4})" + _JOIN + r"(\d{1,2})/(\d{1,2})/(\d{4})\b"),
        # del 1 de marzo al 31 de mayo de 2025
        ("dmdm", (rf"\b(?P<d1>\d{{1,2}})\s+de\s+(?P<m1>{m})(?:\s+(?:de|del)\s+{y1})?\s+(?:al|a|hasta)"
                 rf"\s+(?:el\s+)?(?P<d2>\d{{1,2}})\s+de\s+(?P<m2>{m})\s+(?:de|del)\s+{y2}\b")),
        # the first six months of 2023, los ultimos seis meses de 2024
        ("half", (rf"\b(?P<h>first|last|second|primeros|ultimos|segundos)\s+{six}\s+"
                 rf"(?:of|in|de|del)\s+(?:the\s+year\s+|calendar\s+year\s+|ano\s+)?{y1}\b")),
        # May, June and July of 2026; January and February 2026; enero y febrero de 2026
        ("list", (rf"\b(?P<m1>{m})(?:\s*,\s*{m}){{0,10}}\s*,?\s*(?:and|y|&)\s*(?P<m2>{m})\s*,?\s*"
                 rf"(?:of\s+|de\s+|del\s+)?{y2}\b")),
        # march 2026 in small letters
        ("month", rf"\b(?P<m1>may|march)\s*,?\s*(?:of\s+)?{y2}\b"),
        # March of this year (2026)
        ("month", rf"\b(?P<m1>{m})\s+(?:of|de)\s+(?:this|last|este)\s+(?:year|ano)\s*,?\s*\(?\s*{y2}\b"),
        # summer 2025 (June 1 to Sept 1): the year stands before the range
        ("after", (rf"\b{y1}\s*[,:(]\s*\(?(?P<m1>{m})\s+(?P<d1>\d{{1,2}})" + _JOIN
                   + rf"(?P<m2>{m})\s+(?P<d2>\d{{1,2}})\b(?!\s*,?\s*(?:19|20)\d\d)")),
        # winter 2025-26
        ("season", (r"\b(?:winter(?:\s+season)?|school\s+year|fiscal\s+year|invierno)\s+(?:of\s+)?"
                    rf"{y1}\s*[-/]\s*(?:20)?(?P<yy>\d\d)\b(?![-/\d])")),
        # the 2025 to 2026 winter
        ("season", (rf"\b{y1}\s*(?:-|/|to)\s*(?:20)?(?P<yy>\d\d)\s+"
                    r"(?:winter|school\s+year|fiscal\s+year)\b")),
        # 8/14/26
        ("day", r"(?<![\w/])(\d{1,2})/(\d{1,2})/(\d\d)(?![\w/])"),
    )
    # A long run of spaces must not make the search slow, so every gap has a limit.
    return tuple((name, re.compile(text.replace(r"\s*", r"\s{0,3}").replace(r"\s+", r"\s{1,3}"),
                                   re.IGNORECASE)) for name, text in raw)


def _month(word: str) -> int:
    month = _month_words().get(word.lower().rstrip("."))
    if month is None:  # A letter such as the dotless i can match, and still not be a month.
        raise ValueError(word)
    return month


def _end_of(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _span(name: str, hit: re.Match[str]) -> tuple[date, date]:
    if name == "iso":
        v = [int(x) for x in hit.groups()]
        return date(v[0], v[1], v[2]), date(v[3], v[4], v[5])
    if name == "us":
        v = [int(x) for x in hit.groups()]
        return date(v[2], v[0], v[1]), date(v[5], v[3], v[4])
    if name == "day":
        month, day, short = (int(x) for x in hit.groups())
        return date(2000 + short, month, day), date(2000 + short, month, day)
    if name == "season":
        year = int(hit["y1"])
        if int(hit["yy"]) != (year + 1) % 100:
            raise ValueError("not two years in a row")
        if re.search("winter|invierno", hit.group(0), re.IGNORECASE):
            return date(year, 12, 1), _end_of(year + 1, 2)
        return date(year, 7, 1), date(year + 1, 6, 30)
    if name == "after":
        year = int(hit["y1"])
        return (date(year, _month(hit["m1"]), int(hit["d1"])),
                date(year, _month(hit["m2"]), int(hit["d2"])))
    if name == "half":
        year = int(hit["y1"])
        if hit["h"].lower() in ("first", "primeros"):
            return date(year, 1, 1), date(year, 6, 30)
        return date(year, 7, 1), date(year, 12, 31)
    year = int(hit["y2"])
    if name == "dmdm":
        return (date(int(hit["y1"] or year), _month(hit["m1"]), int(hit["d1"])),
                date(year, _month(hit["m2"]), int(hit["d2"])))
    if name == "list":
        return date(year, _month(hit["m1"]), 1), _end_of(year, _month(hit["m2"]))
    return date(year, _month(hit["m1"]), 1), _end_of(year, _month(hit["m1"]))


def whole_forms(original: str) -> list[tuple[int, int, date, date, str]]:
    """Every whole form in the text: start and end place, first and last day, and the form."""
    text = norm_text(original)
    if len(text) != len(original):
        return []
    found: list[tuple[int, int, date, date, str]] = []
    for name, pattern in _patterns():
        for hit in pattern.finditer(text):
            if any(hit.start() < end and hit.end() > start for start, end, *_ in found):
                continue
            try:
                first, last = _span(name, hit)
            except ValueError:
                continue
            if first <= last:
                found.append((hit.start(), hit.end(), first, last, name))
    return sorted(found)


def month_gaps(original: str) -> frozenset[tuple[int, ...]]:
    """Month lists with a hole, such as "January and March 2026": not the same as all three."""
    pattern = next(pattern for name, pattern in _patterns() if name == "list")
    found = set()
    text = norm_text(original).lower()
    for hit in pattern.finditer(text):
        if re.search(r"\b(?:between|entre)\s{1,3}$", text[max(0, hit.start() - 12):hit.start()]):
            continue
        words = re.findall(r"[a-z]+", hit.group(0))
        months = tuple(_month_words()[word] for word in words if word in _month_words())
        if any(right - left != 1 for left, right in pairwise(months)):
            found.add(months)
    return frozenset(found)


@cache
def _day_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    m = "(?:" + "|".join(sorted(_month_words(), key=lambda w: (-len(w), w))) + r")\b\.?"
    return (
        ("ymd", re.compile(r"(?<![\w-])(\d{4})-(\d\d)-(\d\d)(?![\w-])")),
        ("mdy", re.compile(r"(?<![\w/])(\d{1,2})/(\d{1,2})/(\d{4}|\d\d)(?![\w/])")),
        ("Mdy", re.compile(rf"\b({m})\s{{1,3}}(\d{{1,2}})(?:st|nd|rd|th)?\s{{0,3}},?\s{{1,3}}(\d{{4}})\b")),
        ("dMy", re.compile(rf"\b(\d{{1,2}})\s{{1,3}}(?:de\s{{1,3}})?({m})\s{{1,3}}(?:del?\s{{1,3}})?(\d{{4}})\b")),
    )


def single_days(text: str) -> set[date]:
    """Every full day written in the text."""
    plain = norm_text(text)
    days: set[date] = set()
    for name, pattern in _day_patterns():
        for a, b, c in pattern.findall(plain):
            try:
                if name == "ymd":
                    days.add(date(int(a), int(b), int(c)))
                elif name == "mdy":
                    days.add(date(int(c) + (2000 if len(c) == 2 else 0), int(a), int(b)))
                elif name == "Mdy":
                    days.add(date(int(c), _month(a), int(b)))
                else:
                    days.add(date(int(c), _month(b), int(a)))
            except ValueError:
                continue
    return days

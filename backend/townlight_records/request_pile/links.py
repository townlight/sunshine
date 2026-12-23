"""Learn from the town's own records that a code and an address are the same place.

"Parcel AC-0204" and "300 Alder Street" can be one thing. The request texts often do not say so,
but a permit or a meter card does. A link counts only when the records agree on one address.
If the address has more codes of the same kind, the day of the event must match as well.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from .entities import CASE_CODE_RE, extract_addresses, id_parts
from .period_forms import single_days
from .textbase import tokenize

NEAR = 220
AGREE = 0.8
MOST_SPOTS = 5


@dataclass(frozen=True)
class Link:
    """One code that stands for one address in the town's records."""

    code: str
    address: str
    source: str
    days: frozenset[date] = frozenset()
    alone: bool = True


def code_key(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


def code_kind(key: str) -> str:
    letters = "".join(part for part in id_parts(key) if part.isalpha())
    return letters[:4] or "number"


def _addresses(text: str) -> set[str]:
    return {found.value for found in extract_addresses(tokenize(text), text, set())[0]}


def _codes(text: str, kinds: set[str]) -> dict[str, list[int]]:
    """Where each code of the wanted kinds stands in the text."""
    places: dict[str, list[int]] = defaultdict(list)
    for hit in CASE_CODE_RE.finditer(text):
        code = code_key(hit.group(0))
        if code_kind(code) in kinds:
            places[code].append(hit.start())
    return places


def _window(text: str, place: int, rivals: Sequence[int]) -> str:
    """The text near a code, cut half way to the next code of the same kind."""
    start, end = max(0, place - NEAR), min(len(text), place + NEAR)
    for other in rivals:
        middle = (place + other) // 2
        if other < place:
            start = max(start, middle)
        else:
            end = min(end, middle)
    return text[start:end]


def learn_links(records: Iterable[tuple[str, str]], wanted: set[str]) -> tuple[Link, ...]:
    """Links for the wanted codes, from (record name, text) pairs. Order does not matter."""
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    source: dict[tuple[str, str], str] = {}
    days: dict[str, Counter[date]] = defaultdict(Counter)
    kinds = {code_kind(code) for code in wanted}
    for name, text in records:
        places = _codes(text, kinds)
        for code, spots in places.items():
            kind = code_kind(code)
            rivals = [spot for other, more in places.items()
                      if other != code and code_kind(other) == kind for spot in more]
            near: set[str] = set()
            seen: set[date] = set()
            for spot in spots[:MOST_SPOTS]:
                window = _window(text, spot, rivals)
                near |= _addresses(window)
                seen |= single_days(window)
            days[code].update(seen)
            if len(near) == 1:
                address = next(iter(near))
                votes[code][address] += 1
                source[code, address] = min(name, source.get((code, address), name))
    best: dict[str, str] = {}
    for code, count in votes.items():
        address, top = min(count.items(), key=lambda item: (-item[1], item[0]))
        if top >= AGREE * sum(count.values()):
            best[code] = address
    shared = Counter((address, code_kind(code)) for code, address in best.items())
    links = []
    for code in sorted(wanted & best.keys()):
        address = best[code]
        links.append(Link(
            code=code, address=address, source=source[code, address],
            days=frozenset(days[code]), alone=shared[address, code_kind(code)] == 1,
        ))
    return tuple(links)

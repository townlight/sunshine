"""Learn from the town's own records that a code and an address are the same place.

"Parcel AC-0204" and "300 Alder Street" can be one thing. The request texts often do not say so,
but a permit or a meter card does. A link counts only when the records agree on one address.
If the address has more codes of the same kind, the day of the event must match as well.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from .entities import CASE_CODE_RE, extract_addresses, id_parts
from .period_forms import single_days
from .reading import RequestText, read_ask
from .textbase import tokenize

logger = logging.getLogger(__name__)

NEAR = 220
AGREE = 0.8
MOST_SPOTS = 5
_END_RE = re.compile(r"\n|;|\.\s")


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


def named_things(items: Sequence[RequestText]) -> tuple[dict[str, str], set[str]]:
    """Every code in the requests (key and first spelling), and the start of every address."""
    codes: dict[str, str] = {}
    starts: set[str] = set()
    for item in sorted(items, key=lambda one: one.key):
        ask = read_ask(item)
        for found in ask.case_numbers:
            if not CASE_CODE_RE.fullmatch(found.value):
                continue  # "3" from "page 3" stands in nearly every record.
            codes.setdefault(code_key(found.value), found.value)
        # "300 alder street" is also written "300 Alder St", so the street type is left out.
        starts |= {" ".join(found.value.split()[:-1]) + " " for found in ask.addresses}
    return codes, starts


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
    """The text near a code, cut before the line or sentence of the next code of its kind."""
    start, end = max(0, place - NEAR), min(len(text), place + NEAR)
    for other in rivals:
        low, high = min(place, other), max(place, other)
        ends = [hit.end() for hit in _END_RE.finditer(text, low, high)]
        cut = ends[-1] if ends else (low + high) // 2
        if other < place:
            start = max(start, cut)
        else:
            end = min(end, cut)
    return text[start:end]


def _near_code(text: str, code: str, places: dict[str, list[int]]) -> tuple[set[str], set[date]]:
    """The addresses and the days that stand near one code."""
    rivals = [spot for other, more in places.items()
              if other != code and code_kind(other) == code_kind(code) for spot in more]
    near: set[str] = set()
    seen: set[date] = set()
    for spot in places[code][:MOST_SPOTS]:
        window = _window(text, spot, rivals)
        near |= _addresses(window)
        seen |= single_days(window)
    return near, seen


def learn_links(records: Iterable[tuple[str | None, str]], wanted: set[str]) -> tuple[Link, ...]:
    """Links for the wanted codes, from (record name, text) pairs. Order does not matter.

    A record without a name makes no link. It can only stop one.
    """
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    source: dict[tuple[str, str], str] = {}
    days: dict[str, Counter[date]] = defaultdict(Counter)
    unnamed: dict[str, set[str]] = defaultdict(set)
    at_address: dict[tuple[str, str], set[str]] = defaultdict(set)
    kinds = {code_kind(code) for code in wanted}
    blocked: set[str] = set()
    for name, text in records:
        places = _codes(text, kinds)
        try:
            found = {code: _near_code(text, code, places) for code in places}
        except Exception as error:  # noqa: BLE001
            # A text that cannot be read could speak against a link. So its codes get none.
            # The words of an error can hold record text, so only its kind is logged.
            logger.warning("A record text could not be read for links (%s)", type(error).__name__)
            blocked |= places.keys()
            continue
        for code in places:
            kind = code_kind(code)
            near, seen = found[code]
            for address in near:
                at_address[address, kind].add(code)
            if name is None:
                unnamed[code] |= near if len(near) == 1 else set()
                continue
            days[code].update(seen)
            if len(near) == 1:
                address = next(iter(near))
                votes[code][address] += 1
                source[code, address] = min(name, source.get((code, address), name))
    best: dict[str, str] = {}
    for code, count in votes.items():
        address, top = min(count.items(), key=lambda item: (-item[1], item[0]))
        if top >= AGREE * sum(count.values()) and unnamed[code] <= {address}:
            best[code] = address
    links = []
    for code in sorted((wanted & best.keys()) - blocked):
        address = best[code]
        links.append(Link(
            code=code, address=address, source=source[code, address],
            days=frozenset(days[code]), alone=not blocked and at_address[address, code_kind(code)] == {code},
        ))
    return tuple(links)

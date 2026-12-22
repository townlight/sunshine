"""Suggest piles of requests that ask about the same request or the same subject."""
from __future__ import annotations

import calendar
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from math import isqrt

from .reading import Ask, RequestText, _forbidden_tokens, _street_data, _tokenize, read_ask


@dataclass(frozen=True)
class Pile:
    relation: str
    member_keys: tuple[str, ...]
    label: str
    reasons: dict[str, str]


_LABELS = {
    "address": "Same address",
    "project": "Same project",
    "case": "Same case number",
    "name": "Same name",
    "street": "Same street",
    "board": "Same board",
    "token": "Same name",
}
_STRENGTH = {"address": 5, "street": 4, "project": 3, "case": 3, "name": 3, "token": 1}
_SMALL = {"of", "the", "and", "de", "del", "la", "las", "los", "y"}
_UNC = {"correspondence", "information", "minutes"}
_MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December"]


def _fmt_date(day: date) -> str:
    return f"{_MONTH_NAMES[day.month]} {day.day}, {day.year}"


def describe_period(start: date | None, end: date | None) -> str:
    """Turn a start and end date into short plain words."""
    if start is None and end is None:
        return "no dates"
    if start is None and end is not None:
        return f"through {_fmt_date(end)}"
    if end is None and start is not None:
        return f"from {_fmt_date(start)}"
    if start == end:
        return _fmt_date(start)
    if start == date(start.year, 1, 1) and end == date(end.year, 12, 31):
        return str(start.year) if start.year == end.year else f"{start.year} through {end.year}"
    if (start.year == end.year and start.day == 1
            and end.day == calendar.monthrange(end.year, end.month)[1]):
        if start.month == end.month:
            return f"{_MONTH_NAMES[start.month]} {start.year}"
        return f"{_MONTH_NAMES[start.month]} through {_MONTH_NAMES[end.month]} {end.year}"
    return f"{_fmt_date(start)} through {_fmt_date(end)}"


def _one_word(word: str, keep_upper: bool) -> str:
    if keep_upper and word.isupper() and any(ch.isalpha() for ch in word):
        return word
    return word[:1].upper() + word[1:]


def _display(value: str) -> str:
    keep_upper = "-" in value and any(ch.isalpha() for ch in value)
    return " ".join(
        word if (index > 0 and word in _SMALL) else _one_word(word, keep_upper)
        for index, word in enumerate(value.split())
    )


def _plural(word: str) -> str:
    if word.endswith("s") or word in _UNC:
        return word
    if word.endswith(("x", "z", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def _records_text(records: Sequence[str]) -> str:
    if not records:
        return "records not named"
    return ", ".join(_plural(record) for record in sorted(records))


def _street_core(value: str) -> str:
    types = _street_data()[0]
    parts = value.split()
    if len(parts) > 1 and parts[-1] in types:
        parts = parts[:-1]
    return " ".join(parts)


def _period_text(ask: Ask) -> str:
    return describe_period(ask.period_start, ask.period_end)


def _clean(text: str) -> str:
    return " ".join(text.split())


def proper_tokens(text: str) -> tuple[str, ...]:
    """Return rare-name candidates: capitalized words not in the word lists."""
    forbidden, found = _forbidden_tokens(), set()
    for norm, start, _ in _tokenize(text):
        if (len(norm) >= 3 and norm.isalpha() and norm not in forbidden
                and start < len(text) and text[start].isupper()):
            found.add(norm)
    return tuple(sorted(found))


@dataclass(frozen=True)
class _Item:
    key: str
    ask: Ask
    records: tuple[str, ...]
    targets: tuple[tuple[str, str], ...]
    addresses: frozenset[str]
    cases: frozenset[str]
    projects: frozenset[str]
    names: frozenset[str]
    boards: frozenset[str]
    street_cores: frozenset[str]
    raw_anchors: frozenset[tuple[str, str]]
    proper: frozenset[str]


@dataclass(frozen=True)
class _Unit:
    item_idxs: tuple[int, ...]
    addresses: frozenset[str]
    cases: frozenset[str]
    projects: frozenset[str]
    names: frozenset[str]
    anchors: frozenset[tuple[str, str]]


class _RequestCluster:
    def __init__(self, index: int, item: _Item) -> None:
        self.idxs = [index]
        self.boards: set[frozenset[str]] = {item.boards} if item.boards else set()
        self.names: set[frozenset[str]] = {item.names} if item.names else set()

    def accepts(self, item: _Item) -> bool:
        if item.boards and self.boards and item.boards not in self.boards:
            return False
        bad_names = item.names and self.names and not all(
            item.names & other for other in self.names)
        return not bad_names

    def add(self, index: int, item: _Item) -> None:
        self.idxs.append(index)
        if item.boards:
            self.boards.add(item.boards)
        if item.names:
            self.names.add(item.names)

class _Cluster:
    def __init__(self, uid: int, unit: _Unit) -> None:
        self.units = [unit]
        self.uids = [uid]
        self.addresses = unit.addresses
        self.cases = unit.cases
        self.projects = set(unit.projects)
        self.names: set[frozenset[str]] = {unit.names} if unit.names else set()

    def accepts(self, unit: _Unit) -> bool:
        if unit.addresses != self.addresses or unit.cases != self.cases:
            return False
        if self.projects and unit.projects and self.projects != set(unit.projects):
            return False
        if unit.names and self.names:
            wanted = frozenset(unit.names)
            if not all(wanted & existing for existing in self.names):
                return False
        return True

    def add(self, uid: int, unit: _Unit) -> None:
        self.units.append(unit)
        self.uids.append(uid)
        self.projects.update(unit.projects)
        if unit.names:
            self.names.add(frozenset(unit.names))


def _target_values(ask: Ask, kind: str) -> list[str]:
    if kind == "address":
        return [found.value for found in ask.addresses]
    if kind == "project":
        return [found.value for found in ask.projects]
    if kind == "case":
        return [found.value for found in ask.case_numbers]
    if kind == "name":
        return [found.value for found in ask.people]
    if kind == "street":
        return [found.value for found in ask.streets]
    if kind == "board":
        return [found.value for found in ask.boards]
    return []


def _build_items(items: Sequence[RequestText]) -> list[_Item]:
    ordered = sorted(
        items,
        key=lambda item: (item.key, item.text or "",
                          item.received_on.isoformat() if item.received_on else ""),
    )
    result: list[_Item] = []
    for item in ordered:
        ask = read_ask(item)
        targets: set[tuple[str, str]] = set()
        raw_anchors: set[tuple[str, str]] = set()
        for kind in ("address", "project", "case", "name", "street", "board"):
            for value in _target_values(ask, kind):
                targets.add((kind, value))
                if kind == "street":
                    raw_anchors.add(("street", _street_core(value)))
                elif kind != "board":
                    raw_anchors.add((kind, value))
        found_words = [
            found.words
            for group in (ask.record_kinds, ask.addresses, ask.streets, ask.projects,
                          ask.case_numbers, ask.people, ask.boards)
            for found in group
        ]
        excluded = {tok for text in found_words for tok, _, _ in _tokenize(text)}
        tokens = frozenset(
            token for token in proper_tokens(item.text or "") if token not in excluded)
        for token in tokens:
            raw_anchors.add(("token", token))
        result.append(_Item(
            key=item.key,
            ask=ask,
            records=tuple(sorted({found.value for found in ask.record_kinds})),
            targets=tuple(sorted(targets)),
            addresses=frozenset(found.value for found in ask.addresses),
            cases=frozenset(found.value for found in ask.case_numbers),
            projects=frozenset(found.value for found in ask.projects),
            names=frozenset(found.value for found in ask.people),
            boards=frozenset(found.value for found in ask.boards),
            street_cores=frozenset(_street_core(found.value) for found in ask.streets),
            raw_anchors=frozenset(raw_anchors),
            proper=tokens,
        ))
    return result


def _anchor_sentence(kind: str, key: str) -> str:
    label = _LABELS.get(kind, "Same name")
    return f"{label}: {_display(key)}."


def _same_request_pile(members: list[_Item]) -> Pile:
    first = members[0]
    thing = "No place or name named."
    primary = ""
    for kind in ("address", "project", "case", "name", "street", "board"):
        values = sorted(set(_target_values(first.ask, kind)))
        if values:
            thing = _anchor_sentence(kind, values[0]) if len(values) == 1 else (
                f"{_LABELS[kind]}: {', '.join(_display(value) for value in values)}.")
            primary = _display(values[0])
            break
    period = _period_text(first.ask)
    records = _records_text(first.records)
    if not primary:
        primary = records
    label = f"{primary}, {period}" if first.ask.period_start or first.ask.period_end else primary
    reason = f"{thing} Same period: {period}. Same records: {records}."
    keys = tuple(sorted(item.key for item in members))
    return Pile("same_request", keys, label[:90], {key: reason for key in keys})


def _anchor_display(anchor: tuple[str, str], members: list[_Item]) -> str:
    kind, key = anchor
    if kind == "street":
        values = [found.value for item in members for found in item.ask.streets
                  if _street_core(found.value) == key]
        if values:
            return _display(max(values, key=lambda value: (len(value), value)))
    return _display(key)


def _subject_pile(anchor: tuple[str, str], members: list[_Item]) -> Pile:
    kind, _ = anchor
    display = _anchor_display(anchor, members)
    sentence = f"{_LABELS.get(kind, 'Same name')}: {display}."
    keys = tuple(sorted(item.key for item in members))
    reasons = {}
    for item in sorted(members, key=lambda m: m.key):
        detail = (f"This request asks for {_records_text(item.records)}; "
                  f"{_period_text(item.ask)}.")
        reasons[item.key] = f"{sentence} {detail}"
    return Pile("same_subject", keys, display[:90], reasons)


def suggest_piles(items: Sequence[RequestText]) -> list[Pile]:
    """Suggest same-request and same-subject piles. Input order does not matter."""
    if not items:
        return []
    parsed = _build_items(items)
    if len(parsed) < 2:
        return []

    count = len(parsed)
    rare_limit = max(3, isqrt(count))
    anchor_df: Counter[tuple[str, str]] = Counter()
    for item in parsed:
        anchor_df.update(item.raw_anchors)

    allowed = {"address", "project", "case", "name"}
    item_anchors: list[frozenset[tuple[str, str]]] = []
    for item in parsed:
        anchors = set()
        for anchor in item.raw_anchors:
            degree = anchor_df[anchor]
            if anchor[0] in allowed or 2 <= degree <= rare_limit:
                anchors.add(anchor)
        item_anchors.append(frozenset(anchors))

    # A same-request pile needs the same records, period, place and thing.
    buckets: dict[tuple, list[int]] = {}
    for index, item in enumerate(parsed):
        if not item.records:
            continue
        signature = (item.records, item.ask.period_start, item.ask.period_end,
                     item.addresses, item.cases, item.projects, item.street_cores)
        buckets.setdefault(signature, []).append(index)
    request_groups: list[list[int]] = []
    piles: list[Pile] = []
    for signature in sorted(buckets, key=lambda sig: repr(sig)):
        clusters: list[_RequestCluster] = []
        for index in buckets[signature]:
            item = parsed[index]
            for cluster in clusters:
                if cluster.accepts(item):
                    cluster.add(index, item)
                    break
            else:
                clusters.append(_RequestCluster(index, item))
        for cluster in clusters:
            if len(cluster.idxs) < 2:
                continue
            idxs = sorted(cluster.idxs)
            request_groups.append(idxs)
            piles.append(_same_request_pile([parsed[index] for index in idxs]))

    # Units are same-request groups (kept together) or single requests.
    in_group: dict[int, list[int]] = {}
    for group in request_groups:
        for index in group:
            in_group[index] = group
    seen: set[int] = set()
    units: list[_Unit] = []
    for index in range(count):
        if index in seen:
            continue
        group = in_group.get(index, [index])
        seen.update(group)
        first = parsed[group[0]]
        anchors = frozenset.intersection(*(item_anchors[idx] for idx in group))
        units.append(_Unit(
            item_idxs=tuple(group),
            addresses=first.addresses,
            cases=first.cases,
            projects=first.projects,
            names=first.names,
            anchors=anchors,
        ))

    anchor_units: dict[tuple[str, str], list[int]] = {}
    for unit_idx, unit in enumerate(units):
        for anchor in unit.anchors:
            anchor_units.setdefault(anchor, []).append(unit_idx)
    order = sorted(anchor_units, key=lambda a: (-_STRENGTH.get(a[0], 0), a[0], a[1]))
    assigned: set[int] = set()
    for anchor in order:
        candidates = sorted(uid for uid in anchor_units[anchor] if uid not in assigned)
        if len(candidates) < 2:
            continue
        clusters: list[_Cluster] = []
        for uid in candidates:
            unit = units[uid]
            for cluster in clusters:
                if cluster.accepts(unit):
                    cluster.add(uid, unit)
                    break
            else:
                clusters.append(_Cluster(uid, unit))
        for cluster in clusters:
            if len(cluster.units) < 2:
                continue
            member_idxs = sorted(idx for unit in cluster.units for idx in unit.item_idxs)
            assigned.update(cluster.uids)
            piles.append(_subject_pile(anchor, [parsed[idx] for idx in member_idxs]))

    piles.sort(key=lambda pile: (pile.relation, pile.label, pile.member_keys))
    return piles

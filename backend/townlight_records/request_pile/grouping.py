"""Suggest piles of requests that ask about the same request or the same subject."""
from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from .entities import project_key
from .links import Link
from .matching import (
    Thing,
    asked_first,
    asked_kinds,
    clean_names,
    content_words,
    group_same,
    numbered,
    weigh,
)
from .period_forms import single_days
from .reading import Ask, RequestText, learn_vocabulary, read_ask_with_names
from .spelling import repair_texts
from .textbase import load_json, phrase_tokens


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
_STRENGTH = {"address": 6, "case": 5, "name": 5, "street": 4, "project": 3}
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


def _family_labels() -> dict[str, str]:
    return {family: info["label"]
            for family, info in load_json("families.json")["families"].items()}


def _item_records_text(item: _Item) -> str:
    if item.ask.record_kinds:
        return _records_text([found.value for found in item.ask.record_kinds])
    labels = _family_labels()
    names = [labels.get(family, family) for family in sorted(item.families)]
    return ", ".join(names) if names else "records not named"


def _street_types() -> set[str]:
    raw = load_json("street_types.json")
    return {tok for names in raw["street_types"].values()
            for name in names for tok in phrase_tokens(name)}


def _street_core(value: str) -> str:
    parts = value.split()
    types = _street_types()
    if len(parts) > 1 and parts[-1] in types:
        parts = parts[:-1]
    return " ".join(parts)


def _case_anchor(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


def _name_anchor(value: str) -> str:
    tokens = phrase_tokens(value)
    return " ".join(sorted(tokens)) if tokens else value


@dataclass
class _Item:
    key: str
    ask: Ask
    families: frozenset[str]
    ids: frozenset[str]
    boards: frozenset[str]
    addresses: frozenset[str]
    streets: frozenset[str]
    cases: frozenset[str]
    names: frozenset[str]
    projects: frozenset[str]
    project_sigs: tuple[tuple[str, frozenset[str]], ...]


@dataclass(frozen=True)
class _Unit:
    idxs: tuple[int, ...]
    families: frozenset[str]
    addresses: frozenset[str]
    streets: frozenset[str]
    cases: frozenset[str]
    names: frozenset[str]
    projects: frozenset[str]
    project_sigs: tuple[tuple[str, frozenset[str]], ...]


def _in_order(items: Sequence[RequestText]) -> list[RequestText]:
    return sorted(
        items,
        key=lambda item: (item.key, item.text or "",
                          item.received_on.isoformat() if item.received_on else ""),
    )


def _things(ordered: Sequence[RequestText], parsed: Sequence[_Item],
            links: Sequence[Link]) -> list[Thing]:
    """The same requests, in the form the matcher compares."""
    skips = []
    for item in parsed:
        skip = {tok for values in (item.addresses, item.streets, item.names, item.projects)
                for value in values for tok in value.split()}
        skips.append(skip)
    words = weigh([content_words(source.text or "", skip)
                   for source, skip in zip(ordered, skips, strict=True)])
    return [
        Thing(
            key=item.key,
            period=(item.ask.period_start, item.ask.period_end),
            addresses=item.addresses,
            codes=item.cases,
            names=clean_names(sorted(item.names)),
            projects=tuple(sig for _key, sig in item.project_sigs if len(sig) >= 2),
            streets=item.streets,
            boards=item.boards,
            families=item.families,
            main=main & item.families,
            first=first if first in item.families else "",
            kinds=asked_kinds(source.text or ""),
            numbers=numbered(source.text or ""),
            days=frozenset(single_days(source.text or "")),
            words=weight,
            links=tuple(link for link in links if link.code in item.cases),
        )
        for source, item, weight in zip(ordered, parsed, words, strict=True)
        for main, first in [asked_first(source.text or "")]
    ]


def _build_items(items: Sequence[RequestText]) -> list[_Item]:
    ordered = _in_order(items)
    learned_names, learned_projects, town = learn_vocabulary(ordered)
    result: list[_Item] = []
    street_types = _street_types()
    for item in ordered:
        ask = read_ask_with_names(item, learned_names, learned_projects, town)
        addresses = {found.value for found in ask.addresses}
        streets: set[str] = set()
        for found in ask.streets:
            streets.add(_street_core(found.value))
        cases = {_case_anchor(found.value) for found in ask.case_numbers}
        names = {_name_anchor(found.value) for found in ask.people}
        projects = {project_key(found.value) for found in ask.projects}
        street_tokens: set[str] = set()
        for core in streets:
            street_tokens.update(core.split())
        sigs: list[tuple[str, frozenset[str]]] = []
        for pkey in sorted(projects):
            tokens = [tok for tok in pkey.split()
                      if tok not in street_tokens and tok not in street_types]
            sigs.append((pkey, frozenset(tokens or pkey.split())))
        result.append(_Item(
            key=item.key,
            ask=ask,
            families=frozenset(found.value for found in ask.families),
            ids=frozenset(found.value for found in ask.identifiers),
            boards=frozenset(found.value for found in ask.boards),
            addresses=frozenset(addresses),
            streets=frozenset(streets),
            cases=frozenset(cases),
            names=frozenset(names),
            projects=frozenset(projects),
            project_sigs=tuple(sigs),
        ))
    return result


def _project_sets_compatible(left: tuple[tuple[str, frozenset[str]], ...],
                             right: tuple[tuple[str, frozenset[str]], ...]) -> bool:
    if not left or not right:
        return True
    for _lk, lsig in left:
        for _rk, rsig in right:
            if not lsig or not rsig or lsig <= rsig or rsig <= lsig:
                return True
    return False


class _ReqCluster:
    def __init__(self, index: int, item: _Item) -> None:
        self.idxs = [index]
        self.boards: list[frozenset[str]] = [item.boards] if item.boards else []
        self.project_sigs: list[tuple[tuple[str, frozenset[str]], ...]] = (
            [item.project_sigs] if item.projects else [])

    def accepts(self, item: _Item) -> bool:
        if item.boards and self.boards and not any(item.boards & other for other in self.boards):
            return False
        if item.projects:
            for other in self.project_sigs:
                if not _project_sets_compatible(item.project_sigs, other):
                    return False
        return True

    def add(self, index: int, item: _Item) -> None:
        self.idxs.append(index)
        if item.boards:
            self.boards.append(item.boards)
        if item.projects:
            self.project_sigs.append(item.project_sigs)


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, a: int) -> int:
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb

    def union_all(self, members: list[int]) -> None:
        for other in members[1:]:
            self.union(members[0], other)


def _same_request_pile(members: list[_Item]) -> Pile:
    first = members[0]
    thing = "No place or name named."
    primary = ""
    for kind in ("address", "project", "case", "name", "street", "board"):
        if kind == "address":
            values = sorted({found.value for found in first.ask.addresses})
        elif kind == "project":
            values = sorted({found.value for found in first.ask.projects})
        elif kind == "case":
            values = sorted({found.value for found in first.ask.case_numbers})
        elif kind == "name":
            values = sorted({found.value for found in first.ask.people})
        elif kind == "street":
            values = sorted({found.value for found in first.ask.streets})
        else:
            values = sorted({found.value for found in first.ask.boards})
        if values:
            thing = (f"{_LABELS[kind]}: {_display(values[0])}." if len(values) == 1
                     else f"{_LABELS[kind]}: {', '.join(_display(v) for v in values)}.")
            primary = _display(values[0])
            break
    period = describe_period(first.ask.period_start, first.ask.period_end)
    records = _item_records_text(first)
    if not primary:
        primary = records
    label = f"{primary}, {period}" if (first.ask.period_start or first.ask.period_end) else primary
    reason = f"{thing} Same period: {period}. Same records: {records}."
    keys = tuple(sorted(item.key for item in members))
    return Pile("same_request", keys, label[:90], {key: reason for key in keys})


def _anchor_value(kind: str, key: str, members: list[_Item]) -> str:
    if kind == "address":
        return _display(key)
    if kind == "case":
        for item in members:
            for found in item.ask.case_numbers:
                if _case_anchor(found.value) == key:
                    return found.value
        return key.upper()
    if kind == "name":
        values = [found.value for item in members for found in item.ask.people
                  if _name_anchor(found.value) == key]
        return _display(max(values, key=lambda v: (len(v), v))) if values else _display(key)
    if kind == "project":
        values = [found.value for item in members for found in item.ask.projects
                  if project_key(found.value) == key]
        return _display(max(values, key=lambda v: (len(v), v))) if values else _display(key)
    values = [found.value for item in members for found in item.ask.streets
              if _street_core(found.value) == key]
    return _display(max(values, key=lambda v: (len(v), v))) if values else _display(key)


def _subject_pile(kind: str, key: str, members: list[_Item]) -> Pile:
    display = _anchor_value(kind, key, members)
    sentence = f"{_LABELS.get(kind, 'Same name')}: {display}."
    keys = tuple(sorted(item.key for item in members))
    reasons = {}
    for item in members:
        detail = (f"This request asks for {_item_records_text(item)}; "
                  f"{describe_period(item.ask.period_start, item.ask.period_end)}.")
        reasons[item.key] = f"{sentence} {detail}"
    return Pile("same_subject", keys, display[:90], reasons)


def _unit_anchors(unit: _Unit) -> set[tuple[str, str]]:
    anchors: set[tuple[str, str]] = set()
    anchors.update(("address", key) for key in unit.addresses)
    anchors.update(("case", key) for key in unit.cases)
    anchors.update(("name", key) for key in unit.names)
    anchors.update(("project", key) for key in unit.projects)
    anchors.update(("street", key) for key in unit.streets)
    return anchors


def _street_clusters(uidxs: list[int], units: list[_Unit]) -> list[list[int]]:
    named = [uid for uid in uidxs if units[uid].projects]
    empty = [uid for uid in uidxs if not units[uid].projects]
    groups: list[list[int]] = []
    if named:
        local = _UnionFind(len(named))
        key_groups: dict[str, list[int]] = defaultdict(list)
        for pos, uid in enumerate(named):
            for pkey in units[uid].projects:
                key_groups[pkey].append(pos)
        for positions in key_groups.values():
            local.union_all(positions)
        keys = sorted(key_groups)
        for a in range(len(keys)):
            rep_a = key_groups[keys[a]][0]
            sigs_a = units[named[rep_a]].project_sigs
            for b in range(a + 1, len(keys)):
                rep_b = key_groups[keys[b]][0]
                sigs_b = units[named[rep_b]].project_sigs
                if _project_sets_compatible(sigs_a, sigs_b):
                    local.union(rep_a, rep_b)
        named_groups: dict[int, list[int]] = defaultdict(list)
        for pos, uid in enumerate(named):
            named_groups[local.find(pos)].append(uid)
        roots = sorted(named_groups.values(), key=lambda g: min(g))
        if empty:
            if len(roots) == 1:
                group_families: set[str] = set()
                for uid in roots[0]:
                    group_families.update(units[uid].families)
                attach = [uid for uid in empty if units[uid].families & group_families]
                rest = [uid for uid in empty if uid not in set(attach)]
                if attach:
                    roots[0] = roots[0] + attach
                if rest:
                    groups.extend(_empty_family_groups(rest, units))
            else:
                groups.extend(_empty_family_groups(empty, units))
        groups.extend(roots)
    else:
        groups.extend(_empty_family_groups(empty, units))
    return sorted((sorted(group) for group in groups), key=lambda g: (min(g), len(g)))


def _empty_family_groups(group: list[int], units: list[_Unit]) -> list[list[int]]:
    local = _UnionFind(len(group))
    family_owner: dict[str, int] = {}
    for pos, uid in enumerate(group):
        for family in units[uid].families:
            if family in family_owner:
                local.union(pos, family_owner[family])
            else:
                family_owner[family] = pos
    clusters: dict[int, list[int]] = defaultdict(list)
    for pos, uid in enumerate(group):
        clusters[local.find(pos)].append(uid)
    return [sorted(members) for members in clusters.values()]


def suggest_piles(items: Sequence[RequestText], links: Sequence[Link] = ()) -> list[Pile]:
    """Suggest same-request and same-subject piles. Input order does not matter."""
    if not items:
        return []
    ordered = _in_order(items)
    fixed = repair_texts([item.text or "" for item in ordered])
    ordered = [replace(item, text=text) for item, text in zip(ordered, fixed, strict=True)]
    parsed = _build_items(ordered)
    if len(parsed) < 2:
        return []

    request_groups = group_same(_things(ordered, parsed, links))
    piles = [_same_request_pile([parsed[index] for index in group]) for group in request_groups]

    in_group: dict[int, list[int]] = {}
    for group in request_groups:
        for index in group:
            in_group[index] = group
    seen: set[int] = set()
    units: list[_Unit] = []
    for index in range(len(parsed)):
        if index in seen:
            continue
        group = in_group.get(index, [index])
        seen.update(group)
        group_items = [parsed[idx] for idx in group]
        first = group_items[0]
        units.append(_Unit(
            idxs=tuple(group),
            families=first.families,
            addresses=frozenset.intersection(*(item.addresses for item in group_items)),
            streets=frozenset.intersection(*(item.streets for item in group_items)),
            cases=frozenset.intersection(*(item.cases for item in group_items)),
            names=frozenset.intersection(*(item.names for item in group_items)),
            projects=frozenset.intersection(*(item.projects for item in group_items)),
            project_sigs=first.project_sigs,
        ))

    candidates: list[tuple[str, str, list[int]]] = []
    flat_anchors: dict[tuple[str, str], list[int]] = defaultdict(list)
    for uid, unit in enumerate(units):
        for anchor in _unit_anchors(unit):
            if anchor[0] != "street":
                flat_anchors[anchor].append(uid)
    for (kind, key), members in flat_anchors.items():
        candidates.append((kind, key, sorted(set(members))))
    street_groups: dict[str, list[int]] = defaultdict(list)
    for uid, unit in enumerate(units):
        for core in unit.streets:
            street_groups[core].append(uid)
    for core, members in street_groups.items():
        for cluster in _street_clusters(sorted(set(members)), units):
            candidates.append(("street", core, cluster))
    candidates.sort(key=lambda item: (-_STRENGTH.get(item[0], 0), item[0], item[1],
                                      item[2][0] if item[2] else 0))
    assigned: set[int] = set()
    for kind, key, members in candidates:
        remaining = [uid for uid in members if uid not in assigned]
        if len(remaining) < 2:
            continue
        assigned.update(remaining)
        member_idxs = sorted(idx for uid in remaining for idx in units[uid].idxs)
        piles.append(_subject_pile(kind, key, [parsed[idx] for idx in member_idxs]))

    piles.sort(key=lambda pile: (pile.relation, pile.label, pile.member_keys))
    return piles

"""Suggest piles of requests that ask about the same request or the same subject."""
from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from .asides import without_asides
from .entities import project_key
from .links import Link
from .matching import (
    Thing,
    all_stems,
    asked_first,
    asked_kinds,
    clean_names,
    content_words,
    event_codes,
    extra_words,
    group_same,
    in_spanish,
    listed_kinds,
    lone_names,
    numbered,
    same_request,
    shared_link,
    sorts_of,
    topic_words,
    weigh,
)
from .period_forms import month_gaps, single_days
from .reading import Ask, RequestText, learn_vocabulary, read_ask_with_names
from .spelling import repair_texts
from .steps import step
from .textbase import load_json, phrase_tokens


@dataclass(frozen=True)
class Pile:
    relation: str
    member_keys: tuple[str, ...]
    label: str
    reasons: dict[str, str]


AI_REASON = "The local AI suggests this pile. Read the requests before you confirm it."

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
MOST_PROJECTS = 1_000
MOST_LINKED = 200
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
    boards: frozenset[str]
    addresses: frozenset[str]
    streets: frozenset[str]
    cases: frozenset[str]
    names: frozenset[str]
    projects: frozenset[str]
    project_sigs: tuple[tuple[str, frozenset[str]], ...]
    town: frozenset[str] = frozenset()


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
    """The same requests, in the form the matcher compares. The same text is read only once."""
    places = [(source.text or "", source.received_on) for source in ordered]
    first = {place: index for index, place in reversed(list(enumerate(places)))}
    skips, counts = {}, {}
    for place, index in first.items():
        step()
        item = parsed[index]
        skip = {tok for values in (item.addresses, item.streets, item.names, item.projects)
                for value in values for tok in value.split()}
        skips[place] = skip
        counts[place] = content_words(
            without_asides(place[0]), skip - lone_names(place[0], item.town))
    # Each request counts here, so a word that many copies use weighs little.
    words = weigh([counts[place] for place in places])
    done = {}
    for place, index in first.items():
        step()
        done[place] = _thing(place[0], parsed[index], words[index], skips[place], counts[place], links)
    return [replace(done[place], key=source.key)
            for source, place in zip(ordered, places, strict=True)]


def _thing(text: str, item: _Item, weight: dict[str, float], skip: set[str], count: Counter[str],
           links: Sequence[Link]) -> Thing:
    plain = without_asides(text)
    main, first = asked_first(plain)
    return Thing(
        key=item.key,
        period=(item.ask.period_start, item.ask.period_end),
        addresses=item.addresses,
        codes=item.cases,
        names=clean_names(sorted(item.names)),
        projects=tuple(sig for _key, sig in item.project_sigs if sig),
        streets=item.streets,
        boards=item.boards,
        families=item.families,
        main=main & item.families,
        first=first if first in item.families else "",
        kinds=asked_kinds(plain) or asked_kinds(text),
        sorts=sorts_of(plain, skip),
        numbers=numbered(text),
        days=frozenset(single_days(text)),
        words=weight,
        spelled=item.ask.case_numbers,
        lone_names=lone_names(plain, item.town),
        joined=item.ask.periods_joined,
        events=event_codes(text, [(_case_anchor(found.value), found.value)
                                  for found in item.ask.case_numbers]),
        gaps=month_gaps(text),
        listed=listed_kinds(plain),
        spanish=in_spanish(text),
        topic=topic_words(plain, skip | {tok for board in item.boards
                                         for tok in phrase_tokens(board)}),
        said=all_stems(text),
        extra=extra_words(list(count)),
        links=tuple(link for link in links if link.code in item.cases),
        crowded=item.ask.crowded,
    )


def _build_items(items: Sequence[RequestText]) -> list[_Item]:
    ordered = _in_order(items)
    learned_names, learned_projects, town = learn_vocabulary(ordered)
    result: list[_Item] = []
    street_types = _street_types()
    same: dict[tuple[str, date | None], _Item] = {}
    for item in ordered:
        step()
        if (known := same.get((item.text, item.received_on))) is not None:
            result.append(replace(known, key=item.key))
            continue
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
            boards=frozenset(found.value for found in ask.boards),
            addresses=frozenset(addresses),
            streets=frozenset(streets),
            cases=frozenset(cases),
            names=frozenset(names),
            projects=frozenset(projects),
            project_sigs=tuple(sigs),
            town=town,
        ))
        same[item.text, item.received_on] = result[-1]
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


def _named_values(item: _Item) -> dict[tuple[str, str], str]:
    """Each named thing under the key that the matcher compares, with the spelling used here."""
    ask = item.ask
    return {(kind, key(found.value)): found.value for kind, values, key in (
        ("address", ask.addresses, str), ("project", ask.projects, project_key),
        ("case", ask.case_numbers, _case_anchor), ("name", ask.people, _name_anchor),
        ("street", ask.streets, _street_core), ("board", ask.boards, str),
    ) for found in values}


def _link_text(thing: Thing, others: Sequence[Thing]) -> str:
    """The town record that ties this request to another one in the pile."""
    for other in others:
        link = shared_link(thing, other) if other.key != thing.key else None
        if link is not None:
            code = next((found.value for owner in others for found in owner.spelled
                         if _case_anchor(found.value) == link.code), link.code.upper())
            return (f'The town record "{link.source[:120]}" gives {_display(link.address)} '
                    f"for {code}.")
    return ""


def _period_words(period: tuple, thing: Thing) -> str:
    """The period in words. "January and March 2026" must not read as three months."""
    if thing.gaps:
        months = sorted({month for gap in thing.gaps for month in gap})
        return f"{' and '.join(_MONTH_NAMES[month] for month in months)} {period[1].year}"
    if thing.joined:
        return " and ".join(sorted(describe_period(*one) for one in thing.joined))
    return describe_period(*period)


def _same_request_pile(members: list[_Item], things: list[Thing]) -> Pile:
    """One pile. Each reason says only what is true for that request."""
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for item in members:
        step()
        for value in _named_values(item):
            counts[value] += 1
    order = {kind: place for place, kind in enumerate(_LABELS)}
    shared = {value for value, count in counts.items() if count >= 2}
    best = min(shared, key=lambda v: (-counts[v], order[v[0]], v[1]), default=None)
    periods = [(item.ask.period_start, item.ask.period_end) for item in members]
    period = max(set(periods), key=lambda p: (any(p), str(p)))
    words = _period_words(period, things[0])
    primary = (next(_display(named[best]) for item in members
                    if best in (named := _named_values(item)))
               if best else _item_records_text(members[0]))
    label = f"{primary}, {words}" if any(period) else primary
    records = [_item_records_text(item) for item in members]
    same_period, same_records = Counter(periods), Counter(records)
    different: dict[tuple, Thing] = {}
    for thing in things:
        different.setdefault((thing.addresses, thing.codes, thing.days, thing.links), thing)
    linked = list(different.values())[:MOST_LINKED]
    reasons = {}
    for item, thing, asked in zip(members, things, records, strict=True):
        named = _named_values(item)
        own = [value for value in named if value in shared]
        parts = []
        if own:
            kind = min(own, key=lambda v: order[v[0]])[0]
            values = sorted({_display(named[value]) for value in own if value[0] == kind})
            parts.append(f"{_LABELS[kind]}: {', '.join(values)}.")
        if best not in own and (link := _link_text(thing, linked)):
            parts.append(link)
        if not parts:
            parts.append("No place or name named." if not named else
                         f"This request names {', '.join(sorted(map(_display, named.values())))}.")
        mine = (item.ask.period_start, item.ask.period_end)
        parts.append("No request here gives dates." if not any(period) else
                     f"Same period: {words}." if mine == period and same_period[mine] > 1
                     else f"This request gives {describe_period(*mine)}.")
        parts.append(f"Same records: {asked}." if same_records[asked] > 1
                     else f"This request asks for: {asked}.")
        reasons[item.key] = " ".join(parts)
    return Pile("same_request", tuple(sorted(reasons)), label[:90], reasons)


def _held_by_most(values: Sequence[frozenset]) -> frozenset:
    """Values that at least half of the members name."""
    counts: dict = defaultdict(int)
    for one in values:
        for value in one:
            counts[value] += 1
    return frozenset(value for value, count in counts.items() if count * 2 >= len(values))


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


def _unit_anchors(unit: _Unit | _Item) -> set[tuple[str, str]]:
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
        # With more projects on one street, only the same project joins.
        for a in range(len(keys) if len(keys) <= MOST_PROJECTS else 0):
            step()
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
                rest = [uid for uid in empty if not units[uid].families & group_families]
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


@dataclass(frozen=True)
class Reading:
    """What the rules read in a set of requests, and which ones they join."""

    parsed: list[_Item]
    things: list[Thing]
    groups: list[list[int]]

    def rule_groups(self) -> list[list[str]]:
        return [[self.things[index].key for index in group] for group in self.groups]


def _read(items: Sequence[RequestText],
          links: Sequence[Link] = ()) -> tuple[list[_Item], list[Thing]]:
    ordered = _in_order(items)
    fixed = repair_texts([item.text or "" for item in ordered])
    ordered = [replace(item, text=text) for item, text in zip(ordered, fixed, strict=True)]
    parsed = _build_items(ordered)
    return parsed, _things(ordered, parsed, links)


def read_requests(items: Sequence[RequestText], links: Sequence[Link] = ()) -> Reading:
    """Read all requests once. Input order does not matter."""
    parsed, things = _read(items, links)
    return Reading(parsed, things, group_same(things))


def same_requests(new: RequestText, others: Sequence[RequestText]) -> dict[str, str]:
    """The keys of the other requests that ask for the same as the new one, each with the reason.

    One against many, with the rules and the words of a same-request pile. Every other request is
    compared with the new one only. The same subject is never enough.
    """
    parsed, things = _read([new, *others])
    place = next(index for index, thing in enumerate(things) if thing.key == new.key)
    found = {}
    for index, thing in enumerate(things):
        if index != place and same_request(things[place], thing):
            pile = _same_request_pile([parsed[place], parsed[index]], [things[place], thing])
            found[thing.key] = pile.reasons[new.key]
    return found


def suggest_piles(items: Sequence[RequestText], links: Sequence[Link] = ()) -> list[Pile]:
    """Suggest same-request and same-subject piles. Input order does not matter."""
    return build_piles(read_requests(items, links)) if len(items) > 1 else []


def build_piles(reading: Reading, found: Sequence[Sequence[str]] | None = None) -> list[Pile]:
    """Piles with their reasons. `found` holds the groups of the local AI, when it is on."""
    parsed, things, request_groups = reading.parsed, reading.things, reading.groups
    if len(parsed) < 2:
        return []
    by_rules = {tuple(sorted(group)) for group in request_groups}
    if found is not None:
        place = {thing.key: index for index, thing in enumerate(things)}
        request_groups = [sorted(place[key] for key in group) for group in found]
    piles = [_same_request_pile([parsed[index] for index in group],
                                [things[index] for index in group]) for group in request_groups]
    piles = [pile if tuple(group) in by_rules else replace(
                 pile, reasons={key: f"{AI_REASON} {why}" for key, why in pile.reasons.items()})
             for group, pile in zip(request_groups, piles, strict=True)]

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
        if any(item.ask.crowded for item in group_items):
            continue  # Its names were not compared, so it gets no pile of the same subject.
        units.append(_Unit(
            idxs=tuple(group),
            families=frozenset().union(*(item.families for item in group_items)),
            addresses=_held_by_most([item.addresses for item in group_items]),
            streets=_held_by_most([item.streets for item in group_items]),
            cases=_held_by_most([item.cases for item in group_items]),
            names=_held_by_most([item.names for item in group_items]),
            projects=_held_by_most([item.projects for item in group_items]),
            project_sigs=next((item.project_sigs for item in group_items if item.projects), ()),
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
        pile = _subject_pile(kind, key, [parsed[idx] for idx in member_idxs])
        # A request that does not name this subject itself can be here only by the local AI.
        by_ai = {parsed[idx].key for idx in member_idxs
                 if tuple(in_group.get(idx, [idx])) not in by_rules
                 and (kind, key) not in _unit_anchors(parsed[idx])}
        piles.append(replace(pile, reasons={
            one: f"{AI_REASON} {why}" if one in by_ai else why
            for one, why in pile.reasons.items()}))

    piles.sort(key=lambda pile: (pile.relation, pile.label, pile.member_keys))
    return piles

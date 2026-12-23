"""Suggest piles of requests that ask about the same request or the same subject."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from .entities import distinctive_tokens, is_name_subset, name_key
from .reading import (
    Pile,
    RequestText,
    _build_items,
    _Item,
    _same_request_pile,
    _subject_pile,
)


@dataclass
class _Unit:
    idxs: tuple[int, ...]
    families: frozenset[str]
    main_families: frozenset[str]
    anchors: set[tuple[str, str]]
    anchor_tokens: dict[tuple[str, str], frozenset[str]]
    projects: set[str]
    project_tokens: dict[str, frozenset[str]]
    addresses: set[str]
    house_numbers: set[str]
    code_forms: dict[str, set[str]]
    boards: set[str]
    streets: set[str]


def _codes_conflict(left: _Item, right: _Item) -> bool:
    if not left.code_forms or not right.code_forms:
        return False
    forms = set(left.code_forms) & set(right.code_forms)
    for form in forms:
        if left.code_forms[form] != right.code_forms[form]:
            return True
    return False


def _same_period(left: _Item, right: _Item) -> bool:
    both_none = (left.period_start is None and left.period_end is None
                 and right.period_start is None and right.period_end is None)
    if both_none:
        return bool((left.codes & right.codes) or (left.addresses & right.addresses))
    return (left.period_start == right.period_start
            and left.period_end == right.period_end)


def _records_same(left: _Item, right: _Item) -> bool:
    left_all = left.kinds | left.ordinary
    right_all = right.kinds | right.ordinary
    if len(left_all) >= 4 or len(right_all) >= 4:
        return left.kinds == right.kinds and left.ordinary == right.ordinary
    if left.families == right.families:
        if left.families:
            return True
        return left.kinds == right.kinds and left.ordinary == right.ordinary
    return False


def _contradicts(left: _Item, right: _Item) -> bool:
    if left.boards and right.boards and not (left.boards & right.boards):
        return True
    if left.projects and right.projects and not (left.projects & right.projects):
        return True
    if left.addresses and right.addresses:
        if (left.house_numbers and right.house_numbers
                and left.house_numbers != right.house_numbers):
            return True
        if not (left.addresses & right.addresses):
            return True
    return _codes_conflict(left, right)


def _names_fit(left: _Item, right: _Item) -> bool:
    shared = left.name_tokens & right.name_tokens
    if not shared:
        return False
    left_over = left.name_tokens - right.name_tokens
    right_over = right.name_tokens - left.name_tokens
    return not (left_over and right_over)


def _same_thing(left: _Item, right: _Item) -> bool:
    left_strong = bool(left.codes or left.addresses)
    right_strong = bool(right.codes or right.addresses)
    if left_strong or right_strong:
        return bool((left.codes & right.codes) or (left.addresses & right.addresses))
    if left.name_tokens or right.name_tokens:
        return _names_fit(left, right)
    return left.boards == right.boards


def _can_join(left: _Item, right: _Item) -> bool:
    if not _same_period(left, right):
        return False
    if _contradicts(left, right):
        return False
    if not _records_same(left, right):
        return False
    return _same_thing(left, right)


class _RequestCluster:
    def __init__(self, index: int) -> None:
        self.idxs = [index]

    def accepts(self, item: _Item, parsed: list[_Item]) -> bool:
        return all(_can_join(parsed[other], item) for other in self.idxs)

    def add(self, index: int) -> None:
        self.idxs.append(index)


def _same_request_groups(parsed: list[_Item]) -> list[list[int]]:
    clusters: list[_RequestCluster] = []
    by_period: dict[tuple, list[int]] = defaultdict(list)
    for index, item in enumerate(parsed):
        by_period[(item.period_start, item.period_end)].append(index)
    for period, members in sorted(by_period.items(), key=lambda pair: repr(pair[0])):
        local_clusters: list[_RequestCluster] = []
        local_owner: dict[int, int] = {}
        local_indices: dict[tuple, list[int]] = defaultdict(list)
        for index in members:
            item = parsed[index]
            candidate_clusters: set[int] = set()
            if item.period_start is None and item.period_end is None and not (
                    item.codes or item.addresses):
                pass
            elif item.codes or item.addresses:
                keys = [("code", key) for key in item.codes]
                keys += [("addr", key) for key in item.addresses]
                for key in keys:
                    for other in local_indices.get(key, ()):
                        candidate_clusters.add(local_owner[other])
            elif item.name_tokens:
                for token in item.name_tokens:
                    for other in local_indices.get(("name", token), ()):
                        candidate_clusters.add(local_owner[other])
            else:
                key = ("plain", tuple(sorted(item.boards)),
                       tuple(sorted(item.families)))
                for other in local_indices.get(key, ()):
                    candidate_clusters.add(local_owner[other])
            chosen = None
            for cid in sorted(candidate_clusters):
                cluster = local_clusters[cid]
                if cluster.accepts(item, parsed):
                    chosen = cid
                    break
            if chosen is None:
                chosen = len(local_clusters)
                local_clusters.append(_RequestCluster(index))
            else:
                local_clusters[chosen].add(index)
            local_owner[index] = chosen
            if item.codes or item.addresses:
                for key in [("code", key) for key in item.codes]:
                    local_indices[key].append(index)
                for key in [("addr", key) for key in item.addresses]:
                    local_indices[key].append(index)
            elif item.name_tokens:
                for token in item.name_tokens:
                    local_indices[("name", token)].append(index)
            else:
                local_indices[("plain", tuple(sorted(item.boards)),
                               tuple(sorted(item.families)))].append(index)
        for cluster in local_clusters:
            if len(cluster.idxs) >= 2:
                clusters.append(cluster)
    return [sorted(cluster.idxs) for cluster in clusters]


def _project_compatible(left: _Item, right: _Item) -> bool:
    if not left.projects or not right.projects:
        return True
    for lp in left.projects:
        lt = left.project_tokens.get(lp, frozenset(lp.split()))
        for rp in right.projects:
            if lp == rp:
                return True
            rt = right.project_tokens.get(rp, frozenset(rp.split()))
            if is_name_subset(lt, rt):
                return True
    return False


def _units_from_groups(parsed: list[_Item], groups: list[list[int]]) -> list[_Unit]:
    seen: set[int] = set()
    units: list[_Unit] = []
    for group in groups + [[i] for i in range(len(parsed))]:
        if any(index in seen for index in group):
            continue
        seen.update(group)
        members = [parsed[index] for index in group]
        anchors: set[tuple[str, str]] = set()
        anchor_tokens: dict[tuple[str, str], frozenset[str]] = {}
        for item in members:
            for address in item.addresses:
                anchors.add(("address", address))
            for code in item.codes:
                anchors.add(("case", code))
            for person in item.people:
                anchor = ("name", person)
                anchors.add(anchor)
                anchor_tokens[anchor] = frozenset(person.split())
            for pkey in item.projects:
                anchor = ("project", pkey)
                anchors.add(anchor)
                anchor_tokens[anchor] = item.project_tokens.get(
                    pkey, frozenset(pkey.split()))
            for core in item.streets:
                anchor = ("street", core)
                anchors.add(anchor)
                anchor_tokens[anchor] = frozenset(core.split())
            for board in item.boards:
                anchors.add(("board", board))
            covered = {tok for person in item.people for tok in person.split()}
            for word in item.name_words - covered:
                anchor = ("name", word)
                anchors.add(anchor)
                anchor_tokens[anchor] = frozenset((word,))
        units.append(_Unit(
            idxs=tuple(sorted(group)),
            families=frozenset().union(*(item.families for item in members)),
            main_families=frozenset().union(*(item.main_families for item in members)),
            anchors=anchors,
            anchor_tokens=anchor_tokens,
            projects={pkey for item in members for pkey in item.projects},
            project_tokens={pkey: tok for item in members
                            for pkey, tok in item.project_tokens.items()},
            addresses={address for item in members for address in item.addresses},
            house_numbers={number for item in members for number in item.house_numbers},
            code_forms={form: set(values) for item in members
                        for form, values in item.code_forms.items()},
            boards={board for item in members for board in item.boards},
            streets={street for item in members for street in item.streets},
        ))
    return units


class _SubjectUnion:
    def __init__(self, units: list[_Unit]) -> None:
        self.units = units
        self.parent = list(range(len(units)))
        self.projects = [set(unit.projects) for unit in units]
        self.project_tokens = [dict(unit.project_tokens) for unit in units]
        self.addresses = [set(unit.addresses) for unit in units]
        self.house_numbers = [set(unit.house_numbers) for unit in units]
        self.code_forms = [{form: set(values) for form, values in unit.code_forms.items()}
                           for unit in units]
        self.families = [set(unit.families) for unit in units]
        self.main_families = [set(unit.main_families) for unit in units]
        self.streets = [set(unit.streets) for unit in units]
        self.boards = [set(unit.boards) for unit in units]
        self.sizes = [len(unit.idxs) for unit in units]

    def find(self, index: int) -> int:
        while self.parent[index] != index:
            self.parent[index] = self.parent[self.parent[index]]
            index = self.parent[index]
        return index

    def _projects_compatible(self, a: int, b: int) -> bool:
        pa, pb = self.projects[a], self.projects[b]
        if not pa or not pb:
            return True
        for lp in pa:
            lt = self.project_tokens[a].get(lp, frozenset(lp.split()))
            for rp in pb:
                if lp == rp:
                    return True
                rt = self.project_tokens[b].get(rp, frozenset(rp.split()))
                if is_name_subset(lt, rt):
                    return True
        return False

    def _codes_conflict(self, a: int, b: int) -> bool:
        ca, cb = self.code_forms[a], self.code_forms[b]
        if not ca or not cb:
            return False
        for form in set(ca) & set(cb):
            if ca[form] != cb[form]:
                return True
        return False

    def compatible(self, a: int, b: int) -> bool:
        a, b = self.find(a), self.find(b)
        if a == b:
            return True
        if not self._projects_compatible(a, b):
            return False
        if self.addresses[a] and self.addresses[b] and not (
                self.addresses[a] & self.addresses[b]):
            return False
        if self.house_numbers[a] and self.house_numbers[b] and (
                self.house_numbers[a] != self.house_numbers[b]
                and not (self.addresses[a] & self.addresses[b])):
            return False
        return not self._codes_conflict(a, b)

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if not self.compatible(ra, rb):
            return False
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.projects[ra] |= self.projects[rb]
        self.project_tokens[ra].update(self.project_tokens[rb])
        self.addresses[ra] |= self.addresses[rb]
        self.house_numbers[ra] |= self.house_numbers[rb]
        for form, values in self.code_forms[rb].items():
            self.code_forms[ra].setdefault(form, set()).update(values)
        self.families[ra] |= self.families[rb]
        self.main_families[ra] |= self.main_families[rb]
        self.streets[ra] |= self.streets[rb]
        self.boards[ra] |= self.boards[rb]
        self.sizes[ra] += self.sizes[rb]
        return True

    def groups(self) -> dict[int, list[int]]:
        result: dict[int, list[int]] = defaultdict(list)
        for index in range(len(self.units)):
            result[self.find(index)].append(index)
        return dict(result)


def _merge_anchor_groups(
    union: _SubjectUnion,
    units: list[_Unit],
    anchor_units: dict[tuple[str, str], set[int]],
    kinds: set[str],
) -> None:
    for (kind, _key), members in sorted(anchor_units.items()):
        if kind not in kinds:
            continue
        ordered = sorted(members)
        for other in ordered[1:]:
            union.union(ordered[0], other)


def _merge_alias_anchors(
    union: _SubjectUnion,
    units: list[_Unit],
    anchor_units: dict[tuple[str, str], set[int]],
    anchor_tokens: dict[tuple[str, str], frozenset[str]],
) -> None:
    project_anchors = sorted(key for key in anchor_units if key[0] == "project")
    for left in range(len(project_anchors)):
        for right in range(left + 1, len(project_anchors)):
            a, b = project_anchors[left], project_anchors[right]
            ta, tb = anchor_tokens.get(a, frozenset()), anchor_tokens.get(b, frozenset())
            if is_name_subset(ta, tb):
                for ua in sorted(anchor_units[a]):
                    for ub in sorted(anchor_units[b]):
                        union.union(ua, ub)
    name_anchors = sorted(key for key in anchor_units if key[0] == "name")
    for left in range(len(name_anchors)):
        for right in range(left + 1, len(name_anchors)):
            a, b = name_anchors[left], name_anchors[right]
            ta, tb = anchor_tokens.get(a, frozenset()), anchor_tokens.get(b, frozenset())
            if not is_name_subset(ta, tb):
                continue
            for ua in sorted(anchor_units[a]):
                for ub in sorted(anchor_units[b]):
                    union.union(ua, ub)
    token_owners: dict[str, list[tuple[str, str]]] = defaultdict(list)
    street_anchors = sorted(key for key in anchor_units if key[0] == "street")
    for anchor in name_anchors + project_anchors + street_anchors:
        for token in distinctive_tokens(anchor_tokens.get(anchor, frozenset())):
            if anchor not in token_owners[token]:
                token_owners[token].append(anchor)
    for owners in token_owners.values():
        if len(owners) != 2:
            continue
        if {owners[0][0], owners[1][0]} not in ({"name", "project"}, {"name", "street"}):
            continue
        for ua in sorted(anchor_units[owners[0]]):
            for ub in sorted(anchor_units[owners[1]]):
                union.union(ua, ub)


def _root_families(union: _SubjectUnion, root: int) -> set[str]:
    return union.main_families[root] or union.families[root]


def _unit_families(union: _SubjectUnion, uid: int) -> set[str]:
    return union.main_families[uid] or union.families[uid]


def _attach_streets(
    union: _SubjectUnion,
    units: list[_Unit],
    street_units: dict[str, set[int]],
) -> None:
    for street, member_set in sorted(street_units.items()):
        members = sorted(member_set)
        if len(members) < 2:
            continue
        strong: list[int] = []
        weak: list[int] = []
        for uid in members:
            roots_anchors = units[uid].anchors
            has_strong = any(kind in ("address", "case", "name", "project")
                             for kind, _ in roots_anchors)
            if has_strong and union.find(uid) not in {union.find(x) for x in strong}:
                strong.append(uid)
            elif not has_strong:
                weak.append(uid)
        common = len(members) > max(4, len(units) // 20)
        if not strong:
            if common:
                for index, uid in enumerate(weak):
                    for other in weak[index + 1:]:
                        if _unit_families(union, uid) & _unit_families(union, other):
                            union.union(uid, other)
            else:
                for other in weak[1:]:
                    union.union(weak[0], other)
            continue
        pending = list(weak)
        for _ in range(2):
            still: list[int] = []
            for uid in pending:
                roots = sorted({union.find(s) for s in strong})
                candidates = [root for root in roots if union.compatible(uid, root)]
                if len(candidates) > 1:
                    by_family = [root for root in candidates
                                 if _unit_families(union, uid)
                                 & _root_families(union, root)]
                    candidates = by_family if len(by_family) == 1 else []
                if len(candidates) == 1 and (
                        not common or _unit_families(union, uid) & _root_families(
                            union, candidates[0]) or len(roots) == 1):
                    union.union(uid, candidates[0])
                    continue
                still.append(uid)
            pending = still
            if not pending:
                break
        if not pending:
            continue
        for index, uid in enumerate(pending):
            for other in pending[index + 1:]:
                if common:
                    if _unit_families(union, uid) & _unit_families(union, other):
                        union.union(uid, other)
                else:
                    union.union(uid, other)


def _attach_boards(
    union: _SubjectUnion,
    units: list[_Unit],
    board_units: dict[str, set[int]],
) -> None:
    strong_kinds = {"address", "case", "name", "project"}
    weak = [uid for uid, unit in enumerate(units)
            if not any(kind in strong_kinds for kind, _ in unit.anchors)]
    weak_set = set(weak)
    for members in board_units.values():
        eligible = sorted(uid for uid in members if uid in weak_set)
        for index, uid in enumerate(eligible):
            for other in eligible[index + 1:]:
                if units[uid].streets and units[other].streets and not (
                        units[uid].streets & units[other].streets):
                    continue
                root_a, root_b = union.find(uid), union.find(other)
                if not (_unit_families(union, root_a) & _unit_families(union, root_b)):
                    continue
                union.union(root_a, root_b)


def _best_anchor(
    members: list[_Item],
    units: list[_Unit],
    comp_units: list[int],
) -> tuple[str, str]:
    anchors: set[tuple[str, str]] = set()
    for uid in comp_units:
        anchors |= units[uid].anchors
    for kind in ("address", "case", "name", "street", "project", "board"):
        values = sorted(key for anchor_kind, key in anchors if anchor_kind == kind)
        if values:
            if kind == "name":
                for value in values:
                    if any(name_key(found.value) == value for item in members
                           for found in item.ask.people):
                        return kind, value
            return kind, values[0]
    return "token", members[0].key


def suggest_piles(items: Sequence[RequestText]) -> list[Pile]:
    """Suggest same-request and same-subject piles. Input order does not matter."""
    if not items:
        return []
    parsed = _build_items(items)
    if len(parsed) < 2:
        return []
    piles: list[Pile] = []
    request_groups = _same_request_groups(parsed)
    for group in request_groups:
        piles.append(_same_request_pile([parsed[index] for index in group]))
    units = _units_from_groups(parsed, request_groups)
    anchor_units: dict[tuple[str, str], set[int]] = defaultdict(set)
    anchor_tokens: dict[tuple[str, str], frozenset[str]] = {}
    street_units: dict[str, set[int]] = defaultdict(set)
    board_units: dict[str, set[int]] = defaultdict(set)
    def bridge_safe(unit: _Unit) -> bool:
        counts: dict[str, int] = defaultdict(int)
        for anchor_kind, _key in unit.anchors:
            if anchor_kind in ("address", "case", "project"):
                counts[anchor_kind] += 1
        return all(count <= 1 for count in counts.values())

    for uid, unit in enumerate(units):
        if not bridge_safe(unit):
            continue
        for anchor in unit.anchors:
            anchor_units[anchor].add(uid)
            if anchor in unit.anchor_tokens:
                anchor_tokens[anchor] = unit.anchor_tokens[anchor]
            if anchor[0] == "street":
                street_units[anchor[1]].add(uid)
            elif anchor[0] == "board":
                board_units[anchor[1]].add(uid)
    union = _SubjectUnion(units)
    _merge_anchor_groups(union, units, anchor_units, {"address", "case", "project", "name"})
    _merge_alias_anchors(union, units, anchor_units, anchor_tokens)
    _attach_streets(union, units, street_units)
    _attach_boards(union, units, board_units)
    groups = union.groups()
    for root, comp_units in sorted(groups.items()):
        member_idxs = sorted(index for uid in comp_units for index in units[uid].idxs)
        if len(member_idxs) < 2:
            continue
        members = [parsed[index] for index in member_idxs]
        kind, key = _best_anchor(members, units, comp_units)
        piles.append(_subject_pile(kind, key, members))
    piles.sort(key=lambda pile: (pile.relation, pile.label, pile.member_keys))
    return piles

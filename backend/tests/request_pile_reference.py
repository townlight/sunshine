"""The grouping rules as they were before equal requests counted as one. The tests compare with it."""
from collections import defaultdict
from collections.abc import Sequence

from townlight_records.request_pile.matching import COPY_WORDS, Thing, conflict, likeness


def _pairs(things: Sequence[Thing]) -> set[tuple[int, int]]:
    """Only pairs that share a period, a code or all words can join, so only those are compared."""
    shelves: dict[tuple, list[int]] = defaultdict(list)
    for index, thing in enumerate(things):
        marks: list[tuple] = [("code", code) for code in thing.codes]
        if len(thing.words) >= COPY_WORDS:
            marks.append(("text", frozenset(thing.words)))
        if any(thing.period) or thing.strong:
            base = ("period", *thing.period)
            marks += [(*base, "a", v) for v in thing.addresses]
            marks += [(*base, "a", link.address) for link in thing.links
                      if link.address not in thing.addresses]
            marks += [(*base, "n", tok) for name in thing.names for tok in name]
            marks += [(*base, "p", tok) for name in thing.projects for tok in name]
            marks += [(*base, "s", v) for v in thing.streets]
            marks += [(*base, "b", v) for v in thing.boards]
            if not thing.strong and not thing.weak:
                marks += [(*base, "f", v) for v in thing.families]
        for mark in marks:
            shelves[mark].append(index)
    return {(left, right) for shelf in shelves.values()
            for pos, left in enumerate(shelf) for right in shelf[pos + 1:]}


def group_same(things: Sequence[Thing]) -> list[list[int]]:
    """Groups of places in `things`. Surest pairs join first; no group holds a conflict."""
    scores = {pair: value for pair in _pairs(things)
              if (value := likeness(things[pair[0]], things[pair[1]])) > 0}
    owner = list(range(len(things)))
    refused: set[tuple[int, int, int, int]] = set()
    groups: dict[int, list[int]] = {index: [index] for index in range(len(things))}
    order = sorted(scores, key=lambda pair: (-scores[pair], things[pair[0]].key,
                                             things[pair[1]].key))
    for left, right in order:
        a, b = owner[left], owner[right]
        if a == b:
            continue
        try_now = (min(a, b), max(a, b), len(groups[a]), len(groups[b]))
        if try_now in refused:
            continue
        size = len(groups[a]) * len(groups[b])
        if (any(conflict(things[i], things[j]) for i in groups[a] for j in groups[b])
                or sum((min(i, j), max(i, j)) in scores
                       for i in groups[a] for j in groups[b]) * 2 < size):
            refused.add(try_now)
            continue
        for index in groups[b]:
            owner[index] = a
        groups[a] += groups.pop(b)
    return sorted(sorted(group) for group in groups.values() if len(group) > 1)

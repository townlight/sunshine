"""Decide which requests ask for the same records about the same thing in the same period.

Two requests join when they share the thing and the period, their records overlap, and
nothing conflicts. A conflict (another house number, code, person, board or project)
always wins, because a wrong join can lead to a wrong answer.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise

from .entities import Found
from .links import Link, code_kind
from .textbase import asked_index, families_index, known_vocab, load_json, match_phrases, prepare

OVERLAP = 0.5
WORDS_WITH_THING = 0.06
WORDS_NO_FAMILY = 0.22
WORDS_SURE = 0.08
WORDS_SAME = 0.20
SAME_RECORDS = 0.5
WORDS_WEAK = 0.30
WORDS_NOTHING = 0.38
JACCARD_WEAK = 0.5
BROAD_FAMILIES = 5
BROAD_JACCARD = 0.8
FIRST_JACCARD = 0.5
KINDS_NAMED = 0.5
KINDS_FULL = 3
KINDS_OPEN = 0.4

_OFFICE = frozenset({
    "board", "bureau", "chief", "city", "clerk", "clerks", "commission", "committee", "council",
    "county", "department", "director", "district", "division", "fire", "inspector", "manager",
    "mayor", "member", "office", "officer", "planning", "police", "public", "school", "state",
    "superintendent", "town", "village", "zoning", "court", "jail", "registry",
    "agency",
})


_LAW = frozenset({
    "act", "law", "statute", "cora", "foia", "ley", "records",
})


@dataclass(frozen=True)
class Thing:
    """What one request is about, in a form that two requests can be compared on."""

    key: str
    period: tuple[date | None, date | None]
    addresses: frozenset[str]
    codes: frozenset[str]
    names: tuple[frozenset[str], ...]
    projects: tuple[frozenset[str], ...]
    streets: frozenset[str]
    boards: frozenset[str]
    families: frozenset[str]
    main: frozenset[str]
    first: str
    kinds: frozenset[str]
    numbers: frozenset[str]
    sorts: dict[str, frozenset[str]] = field(hash=False, compare=False)
    days: frozenset[date]
    words: dict[str, float] = field(hash=False, compare=False)
    links: tuple[Link, ...] = ()
    spelled: tuple[Found, ...] = ()

    @property
    def broad(self) -> bool:
        """A long list of different records or places, often written by a tool."""
        return len(self.families) >= BROAD_FAMILIES or len(self.addresses) >= 3

    @property
    def strong(self) -> bool:
        return bool(self.addresses or self.codes or self.names or self.projects)

    @property
    def pinned(self) -> bool:
        return bool(self.addresses or self.codes or self.names)

    @property
    def weak(self) -> bool:
        return bool(self.streets or self.boards)


def _stem(word: str) -> str:
    for end in ("ings", "ing", "ies", "es", "ed", "s"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[:-len(end)] + ("y" if end == "ies" else "")
    return word


def clean_names(values: Sequence[str]) -> tuple[frozenset[str], ...]:
    """Full names only. One capital word alone is too often just the start of a sentence."""
    vocab = known_vocab()
    kept: set[frozenset[str]] = set()
    for value in values:
        if _LAW & set(value.split()):
            continue
        tokens = frozenset(tok for tok in value.split() if tok not in _OFFICE)
        if len(tokens) >= 2 and any(tok not in vocab for tok in tokens):
            kept.add(tokens)
    return tuple(sorted(kept, key=sorted))


def content_words(text: str, skip: set[str]) -> Counter[str]:
    stop = set(load_json("common_words.json")["stop_words"])
    return Counter(
        _stem(tok) for tok, _start, _end in prepare(text).tokens
        if tok.isalpha() and len(tok) > 2 and tok not in stop and tok not in skip
    )


def weigh(counts: Sequence[Counter[str]]) -> list[dict[str, float]]:
    """Rare words count more than words that everybody uses. Each result has length 1."""
    seen: Counter[str] = Counter()
    for item in counts:
        seen.update(item.keys())
    total = len(counts)
    out: list[dict[str, float]] = []
    for item in counts:
        raw = {word: math.log(1 + total / (1 + seen[word])) for word in item}
        size = math.sqrt(sum(value * value for value in raw.values())) or 1.0
        out.append({word: value / size for word, value in raw.items()})
    return out


def word_likeness(left: dict[str, float], right: dict[str, float]) -> float:
    if len(left) > len(right):
        left, right = right, left
    return sum(value * right.get(word, 0.0) for word, value in left.items())


_CONTEXT = frozenset({
    "for", "who", "that", "tied", "involving", "mention", "mentions", "mentioning", "about",
    "concerning", "regarding", "related", "relating", "pertaining", "para", "sobre", "respecto",
    "relacionados", "relacionadas",
})
_SIDE = frozenset({
    "including", "include", "plus", "incluyendo", "incluidos", "incluidas", "mas", "because",
    "since", "so", "porque",
})
_STOP_BEFORE = frozenset({"and", "or", "the", "a", "for", "of", "any", "all", "y", "de", "send"})
_NUMBERED = frozenset({
    "phase", "precinct", "ward", "well", "station", "unit", "route", "zone", "district",
    "number", "no", "lote", "fase", "recinto", "question", "measure", "article", "ordinance",
    "resolution", "bid",
})


def asked_first(text: str) -> tuple[frozenset[str], str]:
    """The records a request asks for before any side remark, and the very first of them."""
    tokens = list(prepare(text).tokens)
    main: list[str] = []
    marks = [i for i, tok in enumerate(tokens) if tok[0] in _CONTEXT | _SIDE]
    for start, _end, family, _words in match_phrases(tokens, text, families_index()):
        if main and any(mark < start for mark in marks):
            break
        main.append(family)
    return frozenset(main), main[0] if main else ""


def _phrase_ends(text: str) -> list[tuple[int, int, str]]:
    tokens = list(prepare(text).tokens)
    return [(s, e, kind) for s, e, kind, _w in match_phrases(tokens, text, asked_index())]


def asked_kinds(text: str) -> frozenset[str]:
    """Single kinds of paper, such as "bill" or "survey". A star means everything."""
    sorts = sorts_of(text, set())
    return frozenset(kind for _s, _e, kind in _phrase_ends(text)
                     if kind != "report" or sorts.get("report"))


def sorts_of(text: str, skip: set[str]) -> dict[str, frozenset[str]]:
    """The words just before a paper: "food truck" permit, "road salt" contract."""
    raw = load_json("asked_things.json")
    plain = set(raw["plain_words"]) | skip | set(load_json("common_words.json")["stop_words"])
    tokens = list(prepare(text).tokens)
    out: dict[str, set[str]] = defaultdict(set)
    for start, _end, kind in _phrase_ends(text):
        if kind not in raw["split_by_word_before"]:
            continue
        for index in range(start - 1, max(-1, start - 4), -1):
            word = tokens[index][0]
            between = text[tokens[index][2]:tokens[index + 1][1]]
            if not word.isalpha() or between.strip() or word in _STOP_BEFORE:
                break
            if word not in plain:
                out[kind].add(_stem(word))
    return {kind: frozenset(words) for kind, words in out.items()}


def _sorts_conflict(a: dict[str, frozenset[str]], b: dict[str, frozenset[str]]) -> bool:
    return any(a[kind] - b[kind] and b[kind] - a[kind] for kind in a.keys() & b.keys())


def kinds_agree(left: frozenset[str], right: frozenset[str], both_named: bool) -> bool:
    """Same papers? Two requests that name one exact thing need less in common."""
    if not left or not right:
        return True
    a, b = left - {"*"}, right - {"*"}
    if left != a or right != b:
        if a and b and len(a & b) / len(a | b) >= KINDS_NAMED:
            return True
        return (left != a and right != b) or len(b if left != a else a) >= KINDS_FULL
    return len(left & right) / len(left | right) >= (KINDS_NAMED if both_named else KINDS_OPEN)


def numbered(text: str) -> frozenset[str]:
    """Numbered parts such as "phase 2" and "precinct 4"."""
    toks = [tok for tok, _s, _e in prepare(text).tokens]
    return frozenset(f"{a} {b}" for a, b in pairwise(toks)
                     if a in _NUMBERED and b.isdigit() and len(b) <= 3)


def _numbers_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    kinds = {v.split()[0] for v in left} & {v.split()[0] for v in right}
    return any(not {v for v in left if v.startswith(kind + " ")}
               & {v for v in right if v.startswith(kind + " ")} for kind in kinds)


def _names_touch(left: frozenset[str], right: frozenset[str]) -> bool:
    return left <= right or right <= left


def _names_conflict(left: Sequence[frozenset[str]], right: Sequence[frozenset[str]]) -> bool:
    """Both sides name somebody that the other side does not name."""
    return (any(not any(_names_touch(a, b) for b in right) for a in left)
            and any(not any(_names_touch(a, b) for a in left) for b in right))


def _any_touch(left: Sequence[frozenset[str]], right: Sequence[frozenset[str]]) -> bool:
    return any(_names_touch(a, b) for a in left for b in right)


def _streets_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    return bool(left and right) and not any(
        set(a.split()) <= set(b.split()) or set(b.split()) <= set(a.split())
        for a in left for b in right)


def codes_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    if not left or not right or left & right:
        return False
    return bool({code_kind(c) for c in left} & {code_kind(c) for c in right})


def conflict(a: Thing, b: Thing) -> bool:
    if a.addresses and b.addresses and not a.addresses & b.addresses:
        return True
    if _streets_conflict(a.streets, b.streets) or codes_conflict(a.codes, b.codes):
        return True
    if a.boards and b.boards and not a.boards & b.boards:
        return True
    if a.names and b.names and _names_conflict(a.names, b.names):
        return True
    if _numbers_conflict(a.numbers, b.numbers) or _sorts_conflict(a.sorts, b.sorts):
        return True
    return bool(a.projects and b.projects and not _any_touch(a.projects, b.projects))


def shared_link(a: Thing, b: Thing) -> Link | None:
    """A town record that says the code in one request is the address in the other."""
    for one, other in ((a, b), (b, a)):
        if one.addresses and not one.addresses & other.addresses:
            continue
        for link in one.links:
            if (link.address in other.addresses and link.code not in other.codes
                    and (link.alone or other.days & link.days)):
                return link
    return None


def _same_project(a: Thing, b: Thing) -> bool:
    """One word such as "sidewalk" is a project only together with its street."""
    return any(_names_touch(x, y) and (len(x & y) >= 2 or a.streets & b.streets)
               for x in a.projects for y in b.projects)


def shares_thing(a: Thing, b: Thing) -> bool:
    return bool(shared_link(a, b) or a.addresses & b.addresses or a.codes & b.codes
                or (a.names and b.names and _any_touch(a.names, b.names))
                or _same_project(a, b))


def likeness(a: Thing, b: Thing) -> float:
    """0 means: do not join. A higher number means a surer join."""
    if conflict(a, b):
        return 0.0
    if a.period != b.period and not (a.codes & b.codes and (not any(a.period)
                                                             or not any(b.period))):
        return 0.0
    both = a.families & b.families
    words = word_likeness(a.words, b.words)
    if a.main and b.main:
        both_main = len(a.main & b.main) / len(a.main | b.main)
    else:
        both_main = 0.0
    if a.families and b.families:
        overlap = len(both) / min(len(a.families), len(b.families))
        jaccard = max(both_main, len(both) / len(a.families | b.families))
    else:
        overlap = jaccard = -1.0
    if a.broad or b.broad:
        same = (a.addresses == b.addresses and a.codes == b.codes
                and len(a.names) == len(b.names))
        alike = len(both) / max(1, len(a.families | b.families))
        return 1.0 + words if same and alike >= BROAD_JACCARD else 0.0
    if a.first and b.first and a.first != b.first and jaccard < FIRST_JACCARD:
        return 0.0
    if a.main and b.main and not (a.main & b.families and b.main & a.families):
        return 0.0
    named = shares_thing(a, b)
    # Only one side names a person or business, and nothing exact ties the two together.
    if bool(a.names) != bool(b.names) and not (
            a.addresses & b.addresses or a.codes & b.codes or shared_link(a, b)):
        return 0.0
    # One paper against two sorts of records is a part of a request, not the same request.
    if a.kinds != b.kinds and min(len(a.kinds), len(b.kinds)) == 1 and a.main != b.main:
        return 0.0
    if not kinds_agree(a.kinds, b.kinds, named):
        return 0.0
    if named:
        if overlap >= 0:
            fits = overlap >= OVERLAP and (words >= WORDS_WITH_THING or jaccard >= SAME_RECORDS)
        else:
            sure = bool(a.codes & b.codes or (a.addresses & b.addresses and a.days & b.days))
            fits = words >= (WORDS_SURE if sure else WORDS_NO_FAMILY)
        return 2.0 + words + max(jaccard, 0.0) if fits else 0.0
    if a.pinned or b.pinned or not any(a.period):
        return 0.0
    if (a.projects or b.projects) and not a.streets & b.streets:
        return 0.0
    if a.streets & b.streets or (not a.streets and not b.streets and a.boards & b.boards):
        least = WORDS_SAME if jaccard == 1.0 else WORDS_WEAK
        if jaccard == 1.0 and a.kinds and a.kinds == b.kinds and a.streets == b.streets:
            least = 0.0
        fits = words >= least and (overlap < 0 or jaccard >= JACCARD_WEAK)
        return 1.0 + words + max(jaccard, 0.0) if fits else 0.0
    if a.weak or b.weak:
        return 0.0
    least = WORDS_SAME if jaccard == 1.0 else WORDS_NOTHING
    fits = words >= least and jaccard >= JACCARD_WEAK
    return words + jaccard if fits else 0.0


def _pairs(things: Sequence[Thing]) -> set[tuple[int, int]]:
    """Only pairs that share a period or a code can join, so only those are compared."""
    shelves: dict[tuple, list[int]] = defaultdict(list)
    for index, thing in enumerate(things):
        marks: list[tuple] = [("code", code) for code in thing.codes]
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
    groups: dict[int, list[int]] = {index: [index] for index in range(len(things))}
    order = sorted(scores, key=lambda pair: (-scores[pair], things[pair[0]].key,
                                             things[pair[1]].key))
    for left, right in order:
        a, b = owner[left], owner[right]
        if a == b:
            continue
        cross = [(min(i, j), max(i, j)) for i in groups[a] for j in groups[b]]
        if any(conflict(things[i], things[j]) for i, j in cross):
            continue
        if sum(pair in scores for pair in cross) * 2 < len(cross):
            continue
        for index in groups[b]:
            owner[index] = a
        groups[a] += groups.pop(b)
    return sorted(sorted(group) for group in groups.values() if len(group) > 1)

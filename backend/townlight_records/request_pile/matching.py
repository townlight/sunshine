"""Decide which requests ask for the same records about the same thing in the same period.

Two requests join when they share the thing and the period, their records overlap, and
nothing conflicts. A conflict (another house number, code, person, board or project)
always wins, because a wrong join can lead to a wrong answer.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import date
from functools import cache
from itertools import pairwise

from .entities import Found
from .links import Link, code_kind
from .steps import step
from .textbase import (
    asked_index,
    families_index,
    known_vocab,
    load_json,
    match_phrases,
    phrase_tokens,
    prepare,
)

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
COPY_WORDS = 8
COPY_OTHER_WORDS = 4
_OWN = {"my", "our", "mi", "mis", "nuestro", "nuestra"}
KINDS_OPEN = 0.4

# A flood must not stop the work. Up to these numbers every pair is compared. Above them some pairs
# are not, and what is not compared gets no pile. It never gets a wrong one.
MOST_ON_SHELF = 500
WINDOW = 200
MOST_PARTNERS = 1_000
MOST_JOIN_STEPS = 5_000_000
MOST_LETTERS = 5
MOST_LONE_COPIES = 20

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
    lone_names: frozenset[str] = frozenset()
    topic: frozenset[str] = frozenset()
    said: frozenset[str] = frozenset()
    extra: frozenset[str] = frozenset()
    spanish: bool = False
    listed: frozenset[str] = frozenset()
    gaps: frozenset[tuple[int, ...]] = frozenset()
    joined: frozenset[tuple[date | None, date | None]] = frozenset()
    events: frozenset[str] = frozenset()
    # More names than Townlight compares, so only the same text again is the same request.
    crowded: bool = False
    # Stands for many letters that differ only in free words. `said` and `extra` are what all share.
    many: bool = False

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


_TITLED_RE = re.compile(
    r"\b(?:[Oo]fficer|[Ss]ergeant|[Ss]gt|[Ll]ieutenant|[Ll]t|[Cc]aptain|[Cc]apt|[Dd]etective|"
    r"[Dd]eputy|[Cc]hief|[Mm]ayor|[Ii]nspector|[Mm]anager|[Cc]ouncil(?:member|man|woman)|[Mm]rs?|"
    r"[Mm]s|[Dd]r|[Ff]rom|[Tt]o|[Bb]y|[Ww]ith|[Bb]etween|[Ff]or|[Oo]f|[Aa]nd)\b\.?\s{1,3}"
    r"([^\W\d_a-z][^\W\d_]{2,30})\b(?!\s{1,3}[^\W\d_a-z])")


def lone_names(text: str, town: frozenset[str] = frozenset()) -> frozenset[str]:
    """Names of one word, such as "Officer Brandt". They keep requests apart, never join them."""
    skip = known_vocab() | _OFFICE | _LAW | town | load_json("months.json")["months"].keys()
    skip |= set(load_json("common_words.json")["stop_words"])
    return frozenset(tok for hit in _TITLED_RE.finditer(text) if not hit.group(1).isupper()
                     for tok in phrase_tokens(hit.group(1)) if tok not in skip)


_SPANISH = frozenset({"solicito", "pido", "quiero", "necesito", "copias", "todos", "todas", "los",
                      "las", "del", "sobre", "por", "favor", "para"})


def in_spanish(text: str) -> bool:
    return len(_SPANISH & set(phrase_tokens(text))) >= 2


def content_words(text: str, skip: set[str]) -> Counter[str]:
    stop = set(load_json("common_words.json")["stop_words"])
    return Counter(
        _stem(tok) for tok, _start, _end in prepare(text).tokens
        if tok.isalpha() and len(tok) > 2 and tok not in stop and tok not in skip
    )


_TOPIC_CUES = frozenset({
    "about", "regarding", "concerning", "mention", "mentions", "mentioning", "relating",
    "related", "pertaining", "sobre", "respecto", "relacionados", "relacionadas",
})
_COMPANY = frozenset({"llc", "inc", "ltd", "corp", "company"})
_NO_TOPIC = frozenset({"issue", "matter", "topic", "subject", "decision", "happen", "thing",
                       "question", "address", "property", "place", "street", "tema", "asunto"})
_TOPIC_END = frozenset({"covering", "dated", "during", "calendar", "fiscal", "year", "years", "period"})
_TOPIC_WORDS = 8


def topic_words(text: str, skip: set[str]) -> frozenset[str]:
    """The words after "about": the gravel pit, the cell tower."""
    raw = load_json("common_words.json")["stop_words"]
    stop = set(raw) | skip | set(load_json("asked_things.json")["plain_words"])
    months = load_json("months.json")["months"]
    tokens = list(prepare(text).tokens)
    out = set()
    for index, (cue, _start, end) in enumerate(tokens):
        if cue not in _TOPIC_CUES:
            continue
        for tok, start, stop_at in tokens[index + 1:index + 1 + _TOPIC_WORDS]:
            if re.search(r"[.;?!\n]", text[end:start]) or tok in months or tok in _TOPIC_END or tok.isdigit():
                break
            end = stop_at
            if len(tok) > 2 and tok not in stop and _stem(tok) not in _NO_TOPIC:
                out.add(_stem(tok))
    return frozenset(out)


def all_stems(text: str) -> frozenset[str]:
    return frozenset(_stem(tok) for tok, _start, _end in prepare(text).tokens)


@cache
def _paper_words() -> frozenset[str]:
    """Words that name papers. They say nothing about the subject."""
    raw = load_json("asked_things.json")
    phrases = list(raw["plain_words"]) + list(raw["everything"])
    phrases += [name for names in raw["asked"].values() for name in names]
    for info in load_json("families.json")["families"].values():
        phrases += [name for names in info.values() if isinstance(names, list) for name in names]
    return frozenset(_stem(tok) for phrase in phrases for tok in phrase_tokens(phrase))


def extra_words(words: Sequence[str]) -> frozenset[str]:
    months = {_stem(word) for word in load_json("months.json")["months"]}
    return frozenset(words) - _paper_words() - _COMPANY - months


def _split_topics(a: Thing, b: Thing) -> bool:
    """Each request says something about its subject that the other does not: main and rates."""
    return bool(a.topic - b.said and b.topic - a.said and a.spanish == b.spanish)


def _other_topic(a: Thing, b: Thing) -> bool:
    """One request says what it is about, and the other never uses those words."""
    return bool(a.topic and a.spanish == b.spanish and not a.topic & b.said)


def weigh(counts: Sequence[Counter[str]]) -> list[dict[str, float]]:
    """Rare words count more than words that everybody uses. Each result has length 1."""
    seen: Counter[str] = Counter()
    for item in counts:
        seen.update(item.keys())
    total = len(counts)
    done: dict[int, dict[str, float]] = {}
    for item in counts:
        if id(item) in done:
            continue
        step()
        raw = {word: math.log(1 + total / (1 + seen[word])) for word in item}
        size = math.sqrt(sum(value * value for value in raw.values())) or 1.0
        done[id(item)] = {word: value / size for word, value in raw.items()}
    return [done[id(item)] for item in counts]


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
_LIST_JOIN = frozenset({"and", "or", "plus", "also", "as", "y", "e", "o"})
_LIST_FILL = frozenset({"the", "all", "any", "copies", "copy", "of", "related", "associated", "relevant",
                        "every", "los", "las", "todos", "todas"})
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


def listed_kinds(text: str) -> frozenset[str]:
    """Papers asked for one after the other: "the invoices and the purchase orders"."""
    tokens = list(prepare(text).tokens)
    ends = _phrase_ends(text)
    out = set()
    for start, _end, kind in ends[1:]:
        index = start - 1
        while index > 0 and tokens[index][0] in _LIST_FILL:
            index -= 1
        between = text[tokens[index][2]:tokens[index + 1][1]] if index >= 0 else ""
        if index >= 0 and (tokens[index][0] in _LIST_JOIN or re.search(r"[,;&/\n]", between)):
            out.add(kind)
    return frozenset(out | {ends[0][2]}) if out else frozenset()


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


def _one_sided_sort(a: Thing, b: Thing) -> bool:
    """All food truck permits are only a part of all permits."""
    return a.spanish == b.spanish and any(
        a.sorts.get(kind) and not b.sorts.get(kind) and not a.sorts[kind] & b.said
        for kind in a.kinds & b.kinds)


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


def numbers_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    kinds = {v.split()[0] for v in left} & {v.split()[0] for v in right}
    return any(not {v for v in left if v.startswith(kind + " ")}
               & {v for v in right if v.startswith(kind + " ")} for kind in kinds)


def _names_touch(left: frozenset[str], right: frozenset[str]) -> bool:
    return left <= right or right <= left


def _names_conflict(left: Sequence[frozenset[str]], right: Sequence[frozenset[str]]) -> bool:
    """Both sides name somebody that the other side does not name."""
    return (any(not any(_names_touch(a, b) for b in right) for a in left)
            and any(not any(_names_touch(a, b) for a in left) for b in right))


def names_touch_any(left: Sequence[frozenset[str]], right: Sequence[frozenset[str]]) -> bool:
    return any(_names_touch(a, b) for a in left for b in right)


def _streets_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    return bool(left and right) and not any(
        set(a.split()) <= set(b.split()) or set(b.split()) <= set(a.split())
        for a in left for b in right)


def codes_conflict(left: frozenset[str], right: frozenset[str]) -> bool:
    """For each kind of code that both sides name, the codes must be the same."""
    kinds = {code_kind(c) for c in left} & {code_kind(c) for c in right}
    return any({c for c in left if code_kind(c) == kind}
               != {c for c in right if code_kind(c) == kind} for kind in kinds)


_EVENT_KEYS = ("inc", "case", "ce", "pd", "cfs")
_EVENT_WORDS = (r"\b(?:incident|case|report|complaint|citation|caso|incidente)\b\W{0,3}"
                r"(?:number|numero|num|no)?\W{0,4}")


def event_codes(text: str, codes: Sequence[tuple[str, str]]) -> frozenset[str]:
    """Numbers of one event, from (key, spelling) pairs. An account or a contract is no event."""
    return frozenset(key for key, value in codes if any(ch.isdigit() for ch in key) and (
        key.startswith(_EVENT_KEYS)
        or re.search(_EVENT_WORDS + re.escape(value), text, re.IGNORECASE)))


def _one_event(a: Thing, b: Thing) -> bool:
    """A shared incident number is one event, so a request may leave out the date.

    An account or a parcel goes on for years: all its bills are not the bills of 2024.
    """
    return bool(a.codes & b.codes & (a.events | b.events))


def conflict(a: Thing, b: Thing) -> bool:
    if a.addresses and b.addresses and a.addresses != b.addresses:
        return True
    if a.gaps != b.gaps or a.joined != b.joined or (any(a.period) and any(b.period) and a.period != b.period):
        return True
    if _split_topics(a, b):
        return True
    one, two = (thing.lone_names | {tok for name in thing.names for tok in name}
                for thing in (a, b))
    if (a.lone_names or b.lone_names) and one and two and not one & two:
        return True
    if _streets_conflict(a.streets, b.streets) or codes_conflict(a.codes, b.codes):
        return True
    if a.boards and b.boards and not a.boards & b.boards:
        return True
    if a.names and b.names and _names_conflict(a.names, b.names):
        return True
    if numbers_conflict(a.numbers, b.numbers) or _sorts_conflict(a.sorts, b.sorts):
        return True
    return bool(a.projects and b.projects and not names_touch_any(a.projects, b.projects))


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
                or (a.names and b.names and names_touch_any(a.names, b.names))
                or _same_project(a, b))


def _no_extra_shared(a: Thing, b: Thing) -> bool:
    return bool(a.extra and b.extra and a.spanish == b.spanish and not a.extra & b.extra)


def _same_text(a: Thing, b: Thing) -> bool:
    """A form letter that two people sent, maybe with another name below it.

    "My file" can be another file each time. Without a date, "the last report" can be another one.
    """
    return (not a.many and not b.many and len(a.words) >= COPY_WORDS and a.words.keys() == b.words.keys()
            and any(a.period) and len(a.said ^ b.said) <= COPY_OTHER_WORDS
            # "Truck 12" and "Building A" are other things than "truck 14" and "Building B".
            and all(word.isalpha() and len(word) > 1 for word in a.said ^ b.said)
            and not (a.said | b.said) & _OWN and _named(a) == _named(b))


def _named(thing: Thing) -> tuple:
    return (thing.addresses, thing.codes, thing.names, thing.projects, thing.streets,
            thing.boards, thing.numbers, thing.lone_names)


def likeness(a: Thing, b: Thing) -> float:
    """0 means: do not join. A higher number means a surer join."""
    if conflict(a, b):
        return 0.0
    if a.period != b.period and not _one_event(a, b):
        return 0.0
    if _same_text(a, b):
        return 3.0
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
    exact = bool(a.addresses & b.addresses or a.codes & b.codes or shared_link(a, b))
    if not exact and (_other_topic(a, b) or _other_topic(b, a)
                      or bool(a.lone_names) != bool(b.lone_names) and not named
                      or (a.lone_names and b.lone_names and a.lone_names != b.lone_names)
                      or (not _same_project(a, b) and _no_extra_shared(a, b))):
        return 0.0
    if not a.codes & b.codes and (_one_sided_sort(a, b) or _one_sided_sort(b, a)):
        return 0.0
    # One paper against two sorts of records is a part of a request, not the same request.
    if a.kinds and b.kinds and "*" not in a.kinds | b.kinds and (
            a.listed - b.kinds or b.listed - a.kinds):
        return 0.0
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


def _shelf_marks(thing: Thing) -> list[tuple]:
    """Only things that share a period, a code or all words can join, so only those are compared."""
    if thing.crowded:
        return []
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
    return marks


def _shelves(things: Sequence[Thing]) -> list[list[int]]:
    shelves: dict[tuple, dict[int, None]] = defaultdict(dict)
    for index, thing in enumerate(things):
        step()
        for mark in _shelf_marks(thing):
            shelves[mark][index] = None
    return [list(shelf) for shelf in shelves.values() if len(shelf) > 1]


def _pairs(things: Sequence[Thing]) -> Iterator[tuple[int, int]]:
    """Each pair to compare, once. On a shelf with very many, only near neighbours are compared."""
    partners: list[set[int]] = [set() for _ in things]
    for shelf in sorted(_shelves(things), key=len):
        reach = len(shelf)
        if reach > MOST_ON_SHELF:
            shelf.sort(key=lambda index: (_order(things[index]), index))
            reach = WINDOW
        for pos, one in enumerate(shelf):
            step()
            for other in shelf[pos + 1:pos + 1 + reach]:
                if (other not in partners[one] and len(partners[one]) < MOST_PARTNERS
                        and len(partners[other]) < MOST_PARTNERS):
                    partners[one].add(other)
                    partners[other].add(one)
                    yield min(one, other), max(one, other)


def same_request(a: Thing, b: Thing) -> bool:
    """The rule of a pile for two requests alone: they can join, and nothing speaks against it."""
    return bool(group_same((a, b)))


# What two requests are compared on, but the free words.
_FACTS = tuple(one.name for one in fields(Thing)
               if one.name not in ("key", "words", "said", "extra", "spelled", "sorts"))


def _facts(thing: Thing) -> tuple:
    return (*(getattr(thing, name) for name in _FACTS), frozenset(thing.sorts.items()))


def _order(thing: Thing) -> str:
    """Requests about the same stand near each other in this order."""
    return repr([sorted(map(str, values)) for values in (
        thing.addresses, thing.codes, thing.streets, thing.boards,
        [sorted(name) for name in thing.names], [sorted(name) for name in thing.projects],
        thing.topic, thing.families, thing.kinds, thing.lone_names, thing.numbers)])


def _copies(things: Sequence[Thing]) -> list[list[int]]:
    """The places of equal requests together. Equal ones that the rules do not join stay apart."""
    same: dict[tuple, list[int]] = defaultdict(list)
    for index, thing in enumerate(things):
        step()
        same[(*_facts(thing), thing.said, thing.extra, frozenset(thing.words.items()))].append(index)
    out = []
    for group in same.values():
        if len(group) == 1 or likeness(things[group[0]], things[group[1]]) > 0:
            out.append(group)
        else:
            out += [[index] for index in group[:MOST_LONE_COPIES]]
    return out


def _letters(things: list[Thing], groups: list[list[int]]) -> tuple[list[Thing], list[list[int]]]:
    """On a shelf with very many: letters with the same facts and other free words together.

    The same facts can never be a conflict. The free words can: "about badgers" and "about herons".
    So a letter joins only when one free word is in all letters that have free words. `common`
    holds these words, and it is never empty again.
    """
    full = {index for shelf in _shelves(things) if len(shelf) > MOST_ON_SHELF for index in shelf}
    if not full:
        return things, groups
    first: dict[tuple, list[tuple[list[int], set[str]]]] = defaultdict(list)
    out: list[tuple[list[int], set[str]]] = []
    for index, thing in enumerate(things):
        step()
        if index not in full or not thing.topic <= thing.said:
            out.append(([index], set(thing.extra)))
            continue
        letters = first[_facts(thing)]
        for letter, common in letters[:MOST_LETTERS]:
            if (common and thing.extra and not common & thing.extra) or (
                    likeness(things[letter[0]], thing) <= 0):
                continue
            letter.append(index)
            if common and thing.extra:
                common &= thing.extra
            else:
                common |= thing.extra
            break
        else:
            letters.append(([index], set(thing.extra)))
            out.append(letters[-1])
    return [things[letter[0]] if len(letter) == 1 else replace(
                things[letter[0]], many=True,
                said=frozenset.intersection(*(things[index].said for index in letter)),
                extra=frozenset(common))
            for letter, common in out], [
                [one for index in letter for one in groups[index]] for letter, _common in out]


def group_same(things: Sequence[Thing]) -> list[list[int]]:
    """Groups of places in `things`. Surest pairs join first; no group holds a conflict.

    Equal requests count as one with the weight of all, so a flood of one letter costs one
    comparison and gives the same groups.
    """
    places = _copies(things)
    ones, places = _letters([things[group[0]] for group in places], places)
    weight = [len(group) for group in places]
    scores: dict[tuple[int, int], float] = {}
    near: list[list[int]] = [[] for _ in ones]
    for left, right in _pairs(ones):
        if (value := likeness(ones[left], ones[right])) > 0:
            scores[left, right] = value
            near[left].append(right)
            near[right].append(left)
    owner = list(range(len(ones)))
    refused: set[tuple[int, int, int, int]] = set()
    groups: dict[int, list[int]] = {index: [index] for index in owner}
    size = dict(enumerate(weight))
    steps = 0
    for left, right in sorted(scores, key=lambda pair: (
            -scores[pair], ones[pair[0]].key, ones[pair[1]].key)):
        step()
        a, b = owner[left], owner[right]
        if a == b:
            continue
        try_now = (min(a, b), max(a, b), size[a], size[b])
        if try_now in refused:
            continue
        few, other = (a, b) if len(groups[a]) <= len(groups[b]) else (b, a)
        steps += sum(len(near[i]) for i in groups[few]) + len(groups[a]) * len(groups[b])
        if steps > MOST_JOIN_STEPS:
            break
        votes = sum(weight[i] * weight[j] for i in groups[few] for j in near[i]
                    if owner[j] == other)
        if votes * 2 < size[a] * size[b] or any(
                conflict(ones[i], ones[j]) for i in groups[a] for j in groups[b]):
            refused.add(try_now)
            continue
        for index in groups[b]:
            owner[index] = a
        groups[a] += groups.pop(b)
        size[a] += size.pop(b)
    return sorted(sorted(place for index in group for place in places[index])
                  for one, group in groups.items() if size[one] > 1)

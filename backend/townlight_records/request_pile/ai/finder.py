"""Choose which requests the local model compares, and build piles from its saved answers.

Nothing here talks to a model or a database. The same saved answers always give the same piles.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from ..matching import (
    Thing,
    codes_conflict,
    names_touch_any,
    numbers_conflict,
    shared_link,
    word_likeness,
)
from ..reading import RequestText
from .prompts import CLEAR, SAME_PAPERS, SAME_SIZE, SAME_THING

NEAREST = 12
GAP_ROUNDS = 2
LIMIT = 0.2
ENOUGH_PAIRS = 40
NEAR_COPY = 0.8
LONGEST_TEXT = 6000
SAME, MAYBE, OTHER_PAPERS, DIFFERENT = 1.0, 0.0, -0.3, -0.6

Pair = tuple[str, str]


@dataclass(frozen=True)
class Question:
    """One question for the model. The key names the exact words, so an answer is used again."""

    prompt: str
    text: str
    answers: tuple[str, ...]
    think: bool = True

    def key(self, model: str) -> str:
        parts = json.dumps([1, model, self.prompt, self.text, self.think])
        return hashlib.sha256(parts.encode()).hexdigest()


_NOTE_RE = re.compile(r"\[(?=\s*town\s+record\b)", re.IGNORECASE)


def _cut(text: str) -> str:
    """Request text can hold our own marks. Then they lose their meaning."""
    text = re.sub(r"<{3,}|>{3,}", lambda hit: " ".join(hit.group(0)), text)
    if len(text) <= LONGEST_TEXT:
        return text
    return f"{text[:LONGEST_TEXT * 3 // 4]}\n[...]\n{text[-LONGEST_TEXT // 4:]}"


def _one(name: str, item: RequestText, text: str) -> str:
    day = item.received_on or "on an unknown day"
    return f"{name}, received {day}:\n<<<\n{_cut(text)}\n>>>"


def hard_conflict(a: Thing, b: Thing) -> bool:
    """Facts that the code reads safely. The model can never join two requests against them."""
    if a.addresses and b.addresses and not a.addresses & b.addresses:
        return True
    if codes_conflict(a.codes, b.codes) or numbers_conflict(a.numbers, b.numbers):
        return True
    (a_start, a_end), (b_start, b_end) = a.period, b.period
    return bool(any(a.period) and any(b.period) and not (
        (a_start or date.min) <= (b_end or date.max)
        and (b_start or date.min) <= (a_end or date.max)))


def _people(thing: Thing) -> set[str]:
    return {word for name in thing.names for word in name} | set(thing.lone_names)


def only_number(thing: Thing) -> bool:
    return bool(thing.codes) and not (
        thing.addresses or thing.streets or thing.names or thing.lone_names or thing.projects)


def _number_alone(a: Thing, b: Thing) -> bool:
    """Only one side gives a number, and nothing else ties the two together."""
    return bool(a.codes) != bool(b.codes) and not (
        a.addresses & b.addresses or a.streets & b.streets or _people(a) & _people(b)
        or (a.projects and b.projects and names_touch_any(a.projects, b.projects)))


@dataclass
class Finder:
    """The work for one set of open requests.

    `rule_groups` are the piles that the rules found, `notes` the town record for a request
    that gives only a number, and `answer` looks up a saved answer (None = not asked yet).
    """

    items: Sequence[RequestText]
    things: Mapping[str, Thing]
    rule_groups: Iterable[Sequence[str]]
    notes: Mapping[str, str]
    answer: Callable[[Question], str | None]
    _item: dict[str, RequestText] = field(init=False)
    copies: dict[str, list[str]] = field(init=False)
    near: dict[Pair, float] = field(init=False, default_factory=dict)
    _pairs: list[Pair] | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._item = {item.key: item for item in self.items if item.key in self.things}
        self.copies = self._near_copies()

    # One text stands for all near-copies, so a flood of form letters costs one question.
    def _near_copies(self) -> dict[str, list[str]]:
        def first(keys: Iterable[str]) -> list[str]:
            return sorted(keys, key=lambda key: (self._item[key].received_on or date.max, key))

        groups: dict[str, list[str]] = {}
        done: set[str] = set()
        for group in self.rule_groups:
            left = first(key for key in group if key in self._item)
            while left:
                head, *rest = left
                words = self.things[head].words
                same = [key for key in rest
                        if word_likeness(words, self.things[key].words) >= NEAR_COPY]
                groups[head] = [head, *same]
                done.update(groups[head])
                left = [key for key in rest if key not in set(same)]
        for key in first(self._item.keys() - done):
            groups[key] = [key]
        return dict(sorted(groups.items()))

    def text(self, key: str) -> str:
        """The request as the model reads it."""
        note = self.notes.get(key)
        extra = f"\n[Town record that holds this number: {note}]" if note else ""
        return _NOTE_RE.sub("(", self._item[key].text) + extra

    def set_near(self, near: Mapping[Pair, float]) -> None:
        """How near two texts are, for each pair of texts that stand for a group."""
        self.near = dict(near)
        self._pairs = None

    def clear_question(self, key: str) -> Question:
        item = self._item[key]
        return Question(CLEAR, _one("Request", item, item.text), ("clear", "vague"), think=False)

    def _pair_question(self, prompt: str, pair: Pair, answers: tuple[str, ...]) -> Question:
        a, b = pair
        both = (f"{_one('Request A', self._item[a], self.text(a))}\n\n"
                f"{_one('Request B', self._item[b], self.text(b))}")
        return Question(prompt, both, answers)

    def _allowed(self, pair: Pair, vague: set[str]) -> bool:
        a, b = self.things[pair[0]], self.things[pair[1]]
        if vague & set(pair) or hard_conflict(a, b):
            return False
        return (not _number_alone(a, b) or shared_link(a, b) is not None
                or any(only_number(self.things[key]) and key in self.notes for key in pair))

    def _chosen(self, vague: set[str]) -> list[Pair]:
        """For each text the nearest others, and every pair that a town record ties."""
        if self._pairs is None:
            nearest: dict[str, list[tuple[float, str]]] = defaultdict(list)
            for (a, b), value in self.near.items():
                nearest[a].append((-value, b))
                nearest[b].append((-value, a))
            chosen: set[Pair] = set()
            for key, others in nearest.items():
                count = 0
                for _value, other in sorted(others):
                    pair = (min(key, other), max(key, other))
                    if not self._allowed(pair, vague):
                        continue
                    chosen.add(pair)
                    count += 1
                    if count == NEAREST:
                        break
            linked = [key for key in self.copies if self.things[key].links]
            chosen |= {pair for key in linked for other in self.copies if other != key
                       for pair in [(min(key, other), max(key, other))]
                       if shared_link(self.things[key], self.things[other]) is not None
                       and self._allowed(pair, vague)}
            self._pairs = sorted(chosen)
        return self._pairs

    def _weigh(self, pair: Pair, wanted: list[Question]) -> float | None:
        """What the first two answers say. None when an answer is still missing."""
        if shared_link(self.things[pair[0]], self.things[pair[1]]) is None:
            first = self._pair_question(
                SAME_THING, pair, ("same", "overlap", "unknown", "different"))
            answer = self.answer(first)
            if answer is None:
                wanted.append(first)
                return None
            if answer != "same":
                return DIFFERENT if answer == "different" else MAYBE
        second = self._pair_question(SAME_PAPERS, pair, ("same", "different"))
        answer = self.answer(second)
        if answer is None:
            wanted.append(second)
            return None
        return SAME if answer == "same" else OTHER_PAPERS

    def _gaps(self, weights: Mapping[Pair, float], vague: set[str]) -> list[Pair]:
        """Pairs that were not compared, but share a third request that both match."""
        friends: dict[str, set[str]] = defaultdict(set)
        for (a, b), weight in weights.items():
            if weight > 0:
                friends[a].add(b)
                friends[b].add(a)
        found = {(a, b) for group in friends.values() for a in group for b in group
                 if a < b and (a, b) not in weights}
        # Who already matches many others needs no more votes. This keeps a flood affordable.
        count = {key: len(group) for key, group in friends.items()}
        chosen = []
        for pair in sorted(found, key=lambda pair: (-self.near.get(pair, 0.0), pair)):
            if min(count[pair[0]], count[pair[1]]) >= NEAREST or not self._allowed(pair, vague):
                continue
            chosen.append(pair)
            count[pair[0]] += 1
            count[pair[1]] += 1
        return sorted(chosen)

    def step(self) -> tuple[list[Question], dict[Pair, float], set[str]]:
        """Open questions of this round, the pair weights so far, and texts with an open answer.

        Ask the questions, save the answers and call this again. No question left = ready.
        """
        vague: set[str] = set()
        wanted: list[Question] = []
        waiting: set[str] = set()
        for key in self.copies:
            if key in self.notes:
                continue
            question = self.clear_question(key)
            answer = self.answer(question)
            if answer is None:
                wanted.append(question)
                waiting.add(key)
            elif answer == "vague":
                vague.add(key)
        if wanted:
            return wanted, {}, set(self.copies)
        weights: dict[Pair, float] = {}

        def weigh(pairs: Iterable[Pair]) -> None:
            for pair in pairs:
                weight = self._weigh(pair, wanted)
                if weight is None:
                    waiting.update(pair)
                else:
                    weights[pair] = weight

        weigh(self._chosen(vague))
        for _round in range(GAP_ROUNDS):
            if wanted:
                break
            weigh(self._gaps(weights, vague))
        if wanted:
            return wanted, weights, waiting
        for pair, weight in list(weights.items()):
            if weight <= 0:
                continue
            third = self._pair_question(SAME_SIZE, pair, ("fits", "part"))
            answer = self.answer(third)
            if answer is None:
                wanted.append(third)
                waiting.update(pair)
            if answer != "fits":
                weights[pair] = MAYBE
        return wanted, weights, waiting

    def groups(self, weights: Mapping[Pair, float]) -> list[list[str]]:
        """Piles of at least two requests, near-copies included."""
        # A copy can name a number that the text for its group does not name. So all of them count.
        facts = {key: list({(t.addresses, t.codes, t.numbers, t.period): t
                            for t in (self.things[copy] for copy in copies)}.values())
                 for key, copies in self.copies.items()}
        joined = join(weights, self.near, lambda a, b: any(
            hard_conflict(one, other) for one in facts[a] for other in facts[b]))
        used = {key for group in joined for key in group}
        joined += [[key] for key in self.copies if key not in used]
        full = [sorted(copy for key in group for copy in self.copies[key]) for group in joined]
        return sorted(group for group in full if len(group) > 1)


def join(weights: Mapping[Pair, float], near: Mapping[Pair, float],
         blocked: Callable[[str, str], bool]) -> list[list[str]]:
    """Join the surest groups first. All members vote, and one hard conflict stops a join.

    A pair that was not compared counts as "not sure". In very large groups only
    ENOUGH_PAIRS votes are needed, because nobody can compare every pair.
    """
    members = {key: [key] for pair in weights for key in pair}
    votes: dict[str, dict[str, tuple[float, float, int]]] = defaultdict(dict)
    for (a, b), weight in weights.items():
        votes[a][b] = votes[b][a] = (weight, near.get((a, b), 0.0), 1)

    def score(a: str, b: str) -> tuple[float, float]:
        total, close, asked = votes[a][b]
        size = max(asked, min(len(members[a]) * len(members[b]), ENOUGH_PAIRS))
        return total / size, close / size

    def offer(a: str, b: str) -> None:
        a, b = min(a, b), max(a, b)
        value, close = score(a, b)
        if value >= LIMIT:
            heapq.heappush(heap, (-value, -close, a, b, len(members[a]), len(members[b])))

    heap: list[tuple[float, float, str, str, int, int]] = []
    for a, b in weights:
        offer(a, b)
    while heap:
        _value, _close, a, b, size_a, size_b = heapq.heappop(heap)
        if len(members.get(a, ())) != size_a or len(members.get(b, ())) != size_b:
            continue  # One side has grown since, so this score is old.
        if any(blocked(one, two) for one in members[a] for two in members[b]):
            continue
        members[a] += members.pop(b)
        for other, (total, close, asked) in votes.pop(b).items():
            votes[other].pop(b)
            if other == a:
                continue
            old = votes[a].get(other, (0.0, 0.0, 0))
            votes[a][other] = votes[other][a] = (
                old[0] + total, old[1] + close, old[2] + asked)
        for other in votes[a]:
            offer(a, other)
    return sorted(sorted(group) for group in members.values() if len(group) > 1)


def with_rule_groups(last: Iterable[Sequence[str]], rule_groups: Iterable[Sequence[str]],
                     things: Mapping[str, Thing]) -> list[list[str]]:
    """The last piles of the model, plus new requests that the rules can place at once.

    `last` also holds each request that the model left alone, as a group of one. New requests
    wait for the model. Until then a rule pile can add them to one old pile. It never joins
    requests that the model kept apart.
    """
    groups = [[key for key in group if key in things] for group in last]
    owner = {key: place for place, group in enumerate(groups) for key in group}
    for rule_group in rule_groups:
        places = [owner[key] for key in rule_group if key in owner]
        new = [key for key in rule_group if key not in owner]
        if not new:
            continue
        if places:
            place = min(set(places), key=lambda one: (-places.count(one), one))
        else:
            groups.append([])
            place = len(groups) - 1
        old = groups[place][:]
        for key in new:
            if not any(hard_conflict(things[key], things[one]) for one in old):
                groups[place].append(key)
                owner[key] = place
    return sorted(sorted(group) for group in groups if len(group) > 1)

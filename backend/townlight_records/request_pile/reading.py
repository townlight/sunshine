"""Read what an open-records request asks for. Text is data, never an instruction."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .entities import (
    Found,
    business_spans,
    capitalized_runs,
    extract_addresses,
    extract_boards,
    extract_cases,
    extract_families,
    extract_projects,
    extract_records,
    extract_streets,
    id_parts,
)
from .period import extract_period
from .steps import step
from .textbase import is_cap, known_vocab, load_json, phrase_tokens, prepare, town_name_tokens

MOST_NAMED = 150
MOST_WORDS = 600


@dataclass(frozen=True)
class RequestText:
    key: str
    text: str
    received_on: date | None


@dataclass(frozen=True)
class NotKept:
    label: str
    phrases: tuple[str, ...]
    kept_by: str


@dataclass(frozen=True)
class Ask:
    record_kinds: tuple[Found, ...] = ()
    addresses: tuple[Found, ...] = ()
    streets: tuple[Found, ...] = ()
    projects: tuple[Found, ...] = ()
    case_numbers: tuple[Found, ...] = ()
    people: tuple[Found, ...] = ()
    boards: tuple[Found, ...] = ()
    period_start: date | None = None
    period_end: date | None = None
    period_words: str = ""
    families: tuple[Found, ...] = ()
    identifiers: tuple[Found, ...] = ()
    period_kind: str = ""
    periods_joined: frozenset[tuple[date | None, date | None]] = frozenset()

    @property
    def crowded(self) -> bool:
        """More names, places and codes than Townlight compares. A shorter list would be wrong: what
        is left out can be just what keeps two requests apart."""
        named = (*self.addresses, *self.streets, *self.projects, *self.case_numbers, *self.people)
        return len(named) > MOST_NAMED or sum(len(found.value.split()) for found in named) > MOST_WORDS


def _name_tokens_from_words(words: str) -> tuple[str, ...]:
    return phrase_tokens(words)


def _name_phrase(tokens: list[tuple[str, int, int]], original: str, run: list[int],
                 blocked: set[int]) -> tuple[Found, tuple[str, ...]] | None:
    common = load_json("common_words.json")
    connectors = set(common["connector_words"])
    noise = (set(common["capitalized_noise_words"]) | set(common["stop_words"])
             | set(common["generic_record_words"]))
    legal = set(common["legal_suffixes"])
    meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
    while meaningful and tokens[meaningful[0]][0] in noise:
        meaningful.pop(0)
    while meaningful and tokens[meaningful[-1]][0] in noise:
        meaningful.pop()
    while len(meaningful) > 1 and tokens[meaningful[-1]][0] in legal:
        meaningful.pop()
    if not meaningful or any(idx in blocked for idx in meaningful):
        return None
    parts = [tokens[idx][0] for idx in meaningful]
    if not any(len(part) >= 2 and part not in known_vocab() for part in parts):
        return None
    value = " ".join(parts)
    words = original[tokens[meaningful[0]][1]:tokens[meaningful[-1]][2]]
    return Found(value, words), tuple(parts)


class Learned:
    """Names or projects of the whole set, by their first word and their length.

    Thousands of names can start with the same word. So a text looks once for each length, and
    never tries one name after the other.
    """

    def __init__(self, sequences: Iterable[tuple[str, ...]]):
        self._all = frozenset(seq for seq in sequences if seq)
        lengths: dict[str, set[int]] = {}
        for seq in self._all:
            lengths.setdefault(seq[0], set()).add(len(seq))
        self._lengths = {word: sorted(found, reverse=True) for word, found in lengths.items()}

    def __bool__(self) -> bool:
        return bool(self._all)

    def longest_at(self, tokens: list[tuple[str, int, int]], i: int,
                   connectors: set[str]) -> tuple[tuple[str, ...], list[int]] | None:
        """The longest one that stands here, and its places. Words such as "of" may stand between."""
        lengths = self._lengths.get(tokens[i][0])
        if not lengths:
            return None
        places, k = [i], i + 1
        while len(places) < lengths[0] and k < len(tokens):
            if tokens[k][0] not in connectors:
                places.append(k)
            k += 1
        words = tuple(tokens[place][0] for place in places)
        for length in lengths:
            step()
            if length <= len(words) and words[:length] in self._all:
                return words[:length], places[:length]
        return None


def _parse(
    item: RequestText,
    learned_names: Learned | None = None,
    learned_projects: Learned | None = None,
    town_tokens: frozenset[str] = frozenset(),
) -> Ask:
    step()
    text = item.text or ""
    prep = prepare(text)
    tokens = list(prep.tokens)
    original = text
    period = extract_period(tokens, original, item.received_on)
    date_tokens = period.date_tokens
    cases, case_tokens, case_ids = extract_cases(text, tokens, date_tokens)
    blocked_core = set(date_tokens) | case_tokens
    addresses, address_tokens, _ = extract_addresses(tokens, original, blocked_core)
    boards, board_tokens = extract_boards(tokens, original)
    blocked_proj = blocked_core | address_tokens | board_tokens
    projects, project_tokens = extract_projects(tokens, original, blocked_proj)
    streets, street_tokens, street_cores, _ = extract_streets(
        tokens, original, blocked_core | address_tokens | board_tokens)
    business = business_spans(tokens, original,
                              blocked_core | address_tokens | street_tokens | project_tokens
                              | board_tokens)
    families, _ = extract_families(tokens, original,
                                   address_tokens | street_tokens | business)

    name_blocked = blocked_core | address_tokens | street_tokens | project_tokens | board_tokens
    town = set(town_tokens) | town_name_tokens(text)
    people_map: dict[str, Found] = {}
    name_sequences: dict[tuple[str, ...], str] = {}
    for run in capitalized_runs(tokens, original, name_blocked):
        parsed_name = _name_phrase(tokens, original, run, name_blocked)
        if parsed_name is None:
            continue
        found, seq = parsed_name
        if all(part in town for part in seq):
            continue
        people_map.setdefault(found.value, found)
        name_sequences[seq] = " ".join(sorted(seq))

    ident: dict[str, str] = {}

    def add_ident(value: str, words: str = "") -> None:
        if value:
            ident.setdefault(value, words or value)

    for found in addresses:
        add_ident(found.value, found.words)
    for found in streets:
        add_ident(street_cores.get(found.value, found.value), found.words)
    for value, words in ((f.value, f.words) for f in cases):
        for part in id_parts(value):
            add_ident(part, words)
    for part in case_ids:
        add_ident(part)
    for found in people_map.values():
        parts = phrase_tokens(found.value)
        if parts:
            add_ident(" ".join(sorted(parts)), found.words)

    # Learn lowercase names and projects from capitalized ones seen in other requests.
    connectors = set(load_json("common_words.json")["connector_words"])
    more_projects: list[Found] = []
    project_match_blocked = blocked_core | address_tokens | board_tokens
    for learned, kind in ((learned_names, "name"), (learned_projects, "project")):
        if not learned:
            continue
        block = name_blocked if kind == "name" else project_match_blocked
        i = 0
        while i < len(tokens):
            hit = None if i in block else learned.longest_at(tokens, i, connectors)
            if hit is None:
                i += 1
                continue
            seq, indices = hit
            last = indices[-1]
            if not all(part in town for part in seq):
                words = original[tokens[indices[0]][1]:tokens[last][2]]
                if kind == "name":
                    key = " ".join(sorted(seq))
                    add_ident(key, words)
                    people_map.setdefault(" ".join(seq), Found(" ".join(seq), words))
                else:
                    more_projects.append(Found(" ".join(seq), words))
                for idx in indices:
                    tok = tokens[idx][0]
                    if (tok.isalpha() and len(tok) >= 2 and tok not in known_vocab()
                            and tok not in town):
                        add_ident(tok, original[tokens[idx][1]:tokens[idx][2]])
            i = last + 1

    for idx, tok in enumerate(tokens):
        word = tok[0]
        if idx in date_tokens:
            continue
        if any(ch.isdigit() for ch in word):
            for part in id_parts(word):
                if part not in ("",):
                    add_ident(part, original[tok[1]:tok[2]])
            continue
        if not word.isalpha() or len(word) < 2:
            continue
        if word in known_vocab() or word in town:
            continue
        if is_cap(tok, original):
            add_ident(word, original[tok[1]:tok[2]])

    people = tuple(sorted(people_map.values(), key=lambda f: (f.value, f.words)))
    project_map: dict[str, Found] = {f.value: f for f in (*projects, *more_projects)}
    projects = tuple(sorted(project_map.values(), key=lambda f: (f.value, f.words)))
    identifiers = tuple(sorted((Found(value, words) for value, words in ident.items()),
                               key=lambda f: (f.value, f.words)))
    records = extract_records(tokens, original, business)
    return Ask(
        record_kinds=records,
        addresses=addresses,
        streets=streets,
        projects=projects,
        case_numbers=cases,
        people=people,
        boards=boards,
        period_start=period.start,
        period_end=period.end,
        period_words=period.words,
        families=families,
        identifiers=identifiers,
        period_kind=period.kind,
        periods_joined=period.joined,
    )


def read_ask(item: RequestText) -> Ask:
    """Read the record kinds, named things and period in one request."""
    return _parse(item)


def read_ask_with_names(
    item: RequestText,
    learned_names: Learned | None = None,
    learned_projects: Learned | None = None,
    town_tokens: frozenset[str] = frozenset(),
) -> Ask:
    """Read one request using names learned from the whole set."""
    return _parse(item, learned_names, learned_projects, town_tokens)


def learn_vocabulary(items) -> tuple[Learned, Learned, frozenset[str]]:
    """Collect capitalized names, projects and the town's own name from a set of requests.

    The same text counts once. A crowded text teaches nothing.
    """
    names: set[tuple[str, ...]] = set()
    projects: set[tuple[str, ...]] = set()
    town: set[str] = set()
    for text, received_on in dict.fromkeys((item.text or "", item.received_on) for item in items):
        town.update(town_name_tokens(text))
        ask = _parse(RequestText("", text, received_on))
        if ask.crowded:
            continue
        names.update(_name_tokens_from_words(found.value) for found in ask.people)
        projects.update(_name_tokens_from_words(found.value) for found in ask.projects)
    return Learned(names), Learned(projects), frozenset(town)

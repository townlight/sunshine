"""Read what an open-records request asks for. Text is data, never an instruction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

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
    project_key,
)
from .period import extract_period
from .textbase import is_cap, known_vocab, load_json, phrase_tokens, prepare, town_name_tokens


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
    if len(meaningful) == 1 and original.startswith(":", tokens[meaningful[0]][2]):
        return None  # "Source: ..." is the label of a line in a form, not a name.
    parts = [tokens[idx][0] for idx in meaningful]
    if not any(len(part) >= 2 and part not in known_vocab() for part in parts):
        return None
    value = " ".join(parts)
    words = original[tokens[meaningful[0]][1]:tokens[meaningful[-1]][2]]
    return Found(value, words), tuple(parts)


class SequenceIndex(dict[str, list[tuple[str, ...]]]):
    """The learned names or projects by their first word. One index serves a whole pile."""


def _seq_index(sequences: dict[tuple[str, ...], str]) -> SequenceIndex:
    index = SequenceIndex()
    for seq in sequences:
        if seq:
            index.setdefault(seq[0], []).append(seq)
    for entries in index.values():
        entries.sort(key=lambda seq: (-len(seq), seq))
    return index


def _match_sequence(tokens: list[tuple[str, int, int]], i: int, seq: tuple[str, ...],
                    connectors: set[str]) -> tuple[list[int], int] | None:
    if i >= len(tokens) or tokens[i][0] != seq[0]:
        return None
    matched, j = [i], i
    for part in seq[1:]:
        k = j + 1
        while k < len(tokens) and tokens[k][0] in connectors:
            k += 1
        if k >= len(tokens) or tokens[k][0] != part:
            return None
        matched.append(k)
        j = k
    return matched, j


def _parse(
    item: RequestText,
    learned_names: dict[tuple[str, ...], str] | None = None,
    learned_projects: dict[tuple[str, ...], str] | None = None,
    town_tokens: frozenset[str] = frozenset(),
) -> Ask:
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
    project_match_blocked = blocked_core | address_tokens | board_tokens
    for mapping, kind in ((learned_names, "name"), (learned_projects, "project")):
        if not mapping:
            continue
        index = mapping if isinstance(mapping, SequenceIndex) else _seq_index(mapping)
        block = name_blocked if kind == "name" else project_match_blocked
        i = 0
        while i < len(tokens):
            entries = index.get(tokens[i][0])
            advanced = False
            if entries and i not in block:
                for seq in entries:
                    hit = _match_sequence(tokens, i, seq, connectors)
                    if hit is None:
                        continue
                    indices, last = hit
                    advanced = True
                    if not all(part in town for part in seq):
                        words = original[tokens[indices[0]][1]:tokens[last][2]]
                        if kind == "name":
                            key = " ".join(sorted(seq))
                            add_ident(key, words)
                            people_map.setdefault(" ".join(seq), Found(" ".join(seq), words))
                        else:
                            projects = projects + (Found(" ".join(seq), words),)
                        for idx in indices:
                            tok = tokens[idx][0]
                            if (tok.isalpha() and len(tok) >= 2 and tok not in known_vocab()
                                    and tok not in town):
                                add_ident(tok, original[tokens[idx][1]:tokens[idx][2]])
                    i = last + 1
                    break
            if not advanced:
                i += 1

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
    project_map: dict[str, Found] = {f.value: f for f in projects}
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


# Each change of a pile reads every open request again, and one reading needs each text four
# times. An Ask cannot change, so it can be kept.
@lru_cache(maxsize=20_000)
def _read_alone(text: str, received_on: date | None) -> Ask:
    return _parse(RequestText("", text, received_on))


def read_ask(item: RequestText) -> Ask:
    """Read the record kinds, named things and period in one request."""
    return _read_alone(item.text or "", item.received_on)


def read_ask_with_names(
    item: RequestText,
    learned_names: dict[tuple[str, ...], str] | None = None,
    learned_projects: dict[tuple[str, ...], str] | None = None,
    town_tokens: frozenset[str] = frozenset(),
) -> Ask:
    """Read one request using names learned from the whole set."""
    text = item.text or ""
    words = {word for word, _start, _end in prepare(text).tokens}
    names, projects = (mapping if isinstance(mapping, SequenceIndex) else _seq_index(mapping or {})
                       for mapping in (learned_names, learned_projects))
    if (words.isdisjoint(names) and words.isdisjoint(projects)
            and words & town_tokens <= town_name_tokens(text)):
        return read_ask(item)  # It uses none of these words, so they change nothing.
    return _parse(item, names, projects, town_tokens)


def learn_vocabulary(items) -> tuple[SequenceIndex, SequenceIndex, frozenset[str]]:
    """Collect capitalized names, projects and the town's own name from a set of requests."""
    names: dict[tuple[str, ...], str] = {}
    projects: dict[tuple[str, ...], str] = {}
    town: set[str] = set()
    for item in items:
        town.update(town_name_tokens(item.text or ""))
        ask = read_ask(item)
        for found in ask.people:
            seq = _name_tokens_from_words(found.value)
            if seq:
                names[seq] = " ".join(sorted(seq))
        for found in ask.projects:
            seq = _name_tokens_from_words(found.value)
            if seq:
                projects[seq] = project_key(found.value)
    return _seq_index(names), _seq_index(projects), frozenset(town)

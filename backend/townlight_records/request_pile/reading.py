"""Read what an open-records request asks for. Text is data, never an instruction."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from .entities import (
    Found,
    business_spans,
    capitalized_runs,
    code_form,
    code_key,
    extract_addresses,
    extract_boards,
    extract_cases,
    extract_families,
    extract_projects,
    extract_records,
    extract_streets,
    kind_family_map,
    name_key,
    project_key,
)
from .period import extract_period
from .textbase import (
    describe_period,
    display_value,
    family_labels,
    is_cap,
    known_vocab,
    load_json,
    phrase_tokens,
    prepare,
    records_text,
    scope_text,
    street_core,
    town_name_tokens,
)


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
    name_words: tuple[str, ...] = ()
    ordinary_records: tuple[str, ...] = ()


def _name_tokens_from_words(words: str) -> tuple[str, ...]:
    return phrase_tokens(words)


def _sentence_start(original: str, position: int) -> bool:
    index = position - 1
    while index >= 0 and original[index] in " \t\r":
        index -= 1
    return index < 0 or original[index] in ".!?\n"


def _name_phrase(tokens: list[tuple[str, int, int]], original: str, run: list[int],
                 blocked: set[int]) -> tuple[Found, tuple[str, ...]] | None:
    common = load_json("common_words.json")
    connectors = set(common["connector_words"])
    noise = (set(common["capitalized_noise_words"]) | set(common["stop_words"])
             | set(common["generic_record_words"]))
    legal = set(common["legal_suffixes"]) | {"partners", "partner"}
    meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
    while meaningful and tokens[meaningful[0]][0] in noise:
        meaningful.pop(0)
    while meaningful and tokens[meaningful[-1]][0] in noise:
        meaningful.pop()
    while len(meaningful) > 1 and tokens[meaningful[-1]][0] in legal:
        meaningful.pop()
    if not meaningful or any(idx in blocked for idx in meaningful):
        return None
    if not all(tokens[idx][0].isalpha() for idx in meaningful):
        return None
    parts = [tokens[idx][0] for idx in meaningful]
    if not any(len(part) >= 2 and part not in known_vocab() for part in parts):
        return None
    value = " ".join(parts)
    words = original[tokens[meaningful[0]][1]:tokens[meaningful[-1]][2]]
    return Found(value, words), tuple(parts)


def _seq_index(sequences: dict[tuple[str, ...], str]) -> dict[str, list[tuple[str, ...]]]:
    index: dict[str, list[tuple[str, ...]]] = {}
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
    ask_text, address_text = scope_text(text)
    prep = prepare(ask_text)
    tokens = list(prep.tokens)
    original = ask_text
    period = extract_period(tokens, original, item.received_on)
    date_tokens = period.date_tokens
    cases, case_tokens, _ = extract_cases(original, tokens, date_tokens)
    blocked_core = set(date_tokens) | case_tokens
    addresses_ask, address_tokens, _ = extract_addresses(tokens, original, blocked_core)
    prep_addr = prepare(address_text)
    addresses_bg, _, _ = extract_addresses(
        list(prep_addr.tokens), address_text, set())
    address_map = {found.value: found for found in addresses_ask}
    for found in addresses_bg:
        address_map.setdefault(found.value, found)
    addresses = tuple(sorted(address_map.values(), key=lambda f: (f.value, f.words)))
    boards, board_tokens = extract_boards(tokens, original)
    business = business_spans(
        tokens, original, blocked_core | address_tokens | board_tokens)
    blocked_proj = blocked_core | address_tokens | board_tokens | business
    streets, street_tokens, street_cores, _ = extract_streets(
        tokens, original, blocked_proj)
    projects, project_tokens = extract_projects(tokens, original, blocked_proj)

    connectors = set(load_json("common_words.json")["connector_words"])
    if learned_projects:
        index = _seq_index(learned_projects)
        i = 0
        while i < len(tokens):
            entries = index.get(tokens[i][0])
            if entries and i not in blocked_proj:
                hit_found = False
                for seq in entries:
                    hit = _match_sequence(tokens, i, seq, connectors)
                    if hit is None:
                        continue
                    indices, last = hit
                    if not all(part in town_tokens for part in seq):
                        words = original[tokens[indices[0]][1]:tokens[last][2]]
                        projects = projects + (Found(" ".join(seq), words),)
                        project_tokens.update(indices)
                    i = last + 1
                    hit_found = True
                    break
                if hit_found:
                    continue
            i += 1

    blocked_family = blocked_core | address_tokens | street_tokens | business | project_tokens
    families, _ = extract_families(tokens, original, blocked_family)
    records = extract_records(tokens, original, blocked_family)

    name_blocked = blocked_core | address_tokens | street_tokens | project_tokens | board_tokens
    town = set(town_tokens) | town_name_tokens(original)
    learned_words: set[str] = set()
    if learned_names:
        learned_words.update(word for seq, word in learned_names.items() if len(seq) == 1
                             for word in seq)
    name_word_map: dict[str, Found] = {}
    for idx, tok in enumerate(tokens):
        word = tok[0]
        if (idx in name_blocked or not word.isalpha() or len(word) < 2
                or word in known_vocab() or word in town):
            continue
        if learned_words:
            if word not in learned_words:
                continue
        elif not is_cap(tok, original) or _sentence_start(original, tok[1]):
            continue
        name_word_map.setdefault(word, Found(word, original[tok[1]:tok[2]]))

    people_map: dict[str, Found] = {}
    for run in capitalized_runs(tokens, original, name_blocked):
        parsed_name = _name_phrase(tokens, original, run, name_blocked)
        if parsed_name is None:
            continue
        found, seq = parsed_name
        if all(part in town for part in seq):
            continue
        if (len(seq) == 1 and _sentence_start(original, tokens[run[0]][1])
                and seq[0] not in learned_words):
            continue
        people_map.setdefault(name_key(found.value), found)

    if learned_names:
        index = _seq_index(learned_names)
        i = 0
        while i < len(tokens):
            entries = index.get(tokens[i][0])
            if entries and i not in name_blocked:
                hit_found = False
                for seq in entries:
                    if len(seq) < 2:
                        continue
                    hit = _match_sequence(tokens, i, seq, connectors)
                    if hit is None:
                        continue
                    indices, last = hit
                    if not all(part in town for part in seq):
                        words = original[tokens[indices[0]][1]:tokens[last][2]]
                        found = Found(" ".join(seq), words)
                        people_map.setdefault(name_key(found.value), found)
                    i = last + 1
                    hit_found = True
                    break
                if hit_found:
                    continue
            i += 1

    ident: dict[str, str] = {}

    def add_ident(value: str, words: str = "") -> None:
        if value:
            ident.setdefault(value, words or value)

    for found in cases:
        add_ident(found.value, found.words)
    for found in addresses:
        add_ident(found.value, found.words)
    for found in streets:
        add_ident(street_cores.get(found.value, found.value), found.words)
    for found in people_map.values():
        key = name_key(found.value)
        add_ident(key, found.words)
    for word, found in name_word_map.items():
        add_ident(word, found.words)

    ordinary_set = set(load_json("common_words.json").get("ordinary_record_words", []))
    record_words: set[str] = set()
    for found in tuple(records) + tuple(families):
        record_words.update(phrase_tokens(found.words))

    def in_known_record(word: str) -> bool:
        if word in record_words:
            return True
        if word.endswith("s") and word[:-1] in record_words:
            return True
        if word.endswith("es") and word[:-2] in record_words:
            return True
        return bool(word.endswith("ies") and word[:-3] + "y" in record_words)

    irregular = {"indices": "index", "syllabi": "syllabus", "curricula": "curriculum",
                 "censuses": "census", "checklists": "checklist"}

    def ordinary_lemma(word: str) -> str:
        if word in irregular:
            return irregular[word]
        if word.endswith("ies") and word[:-3] + "y" in ordinary_set:
            return word[:-3] + "y"
        if word.endswith("es") and word[:-2] in ordinary_set:
            return word[:-2]
        if word.endswith("s") and word[:-1] in ordinary_set:
            return word[:-1]
        return word

    ordinary = {
        ordinary_lemma(tok[0]) for idx, tok in enumerate(tokens)
        if idx not in blocked_family and tok[0] in ordinary_set
        and not in_known_record(tok[0])
    }

    people = tuple(sorted(people_map.values(), key=lambda f: (f.value, f.words)))
    project_map: dict[str, Found] = {name_key(f.value): f for f in projects}
    projects = tuple(sorted(project_map.values(), key=lambda f: (f.value, f.words)))
    identifiers = tuple(sorted((Found(value, words) for value, words in ident.items()),
                               key=lambda f: (f.value, f.words)))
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
        name_words=tuple(sorted(name_word_map)),
        ordinary_records=tuple(sorted(ordinary)),
    )


def read_ask(item: RequestText) -> Ask:
    """Read the record kinds, named things and period in one request."""
    return _parse(item)


def read_ask_with_names(
    item: RequestText,
    learned_names: dict[tuple[str, ...], str] | None = None,
    learned_projects: dict[tuple[str, ...], str] | None = None,
    town_tokens: frozenset[str] = frozenset(),
) -> Ask:
    """Read one request using names learned from the whole set."""
    return _parse(item, learned_names, learned_projects, town_tokens)


def learn_vocabulary(items) -> tuple[dict[tuple[str, ...], str], dict[tuple[str, ...], str],
                                     frozenset[str]]:
    """Learn mostly-capitalized name words, projects and the town's own name."""
    scoped = []
    town: set[str] = set()
    for item in items:
        ask_text, _address_text = scope_text(item.text or "")
        town.update(town_name_tokens(ask_text))
        scoped.append((item, ask_text))
    stats: dict[str, list[int]] = {}
    phrases: dict[tuple[str, ...], str] = {}
    projects: dict[tuple[str, ...], str] = {}
    vocab = known_vocab()
    for item, ask_text in scoped:
        tokens = list(prepare(ask_text).tokens)
        period = extract_period(tokens, ask_text, item.received_on)
        _cases, case_tokens, _ = extract_cases(ask_text, tokens, period.date_tokens)
        blocked_core = set(period.date_tokens) | case_tokens
        _addresses, address_tokens, _ = extract_addresses(tokens, ask_text, blocked_core)
        _boards, board_tokens = extract_boards(tokens, ask_text)
        business = business_spans(
            tokens, ask_text, blocked_core | address_tokens | board_tokens)
        blocked_proj = blocked_core | address_tokens | board_tokens | business
        _streets, street_tokens, _cores, _ids = extract_streets(
            tokens, ask_text, blocked_proj)
        item_projects, project_tokens = extract_projects(tokens, ask_text, blocked_proj)
        for found in item_projects:
            seq = _name_tokens_from_words(found.value)
            if seq:
                projects.setdefault(seq, project_key(found.value))
        name_blocked = blocked_core | address_tokens | street_tokens | board_tokens \
            | project_tokens
        for run in capitalized_runs(tokens, ask_text, name_blocked):
            parsed_name = _name_phrase(tokens, ask_text, run, name_blocked)
            if parsed_name is None:
                continue
            found, seq = parsed_name
            if all(part in town for part in seq):
                continue
            phrases.setdefault(seq, name_key(found.value))
        blocked_stats = name_blocked | set(period.date_tokens)
        for idx, tok in enumerate(tokens):
            if idx in blocked_stats:
                continue
            word = tok[0]
            if (not word.isalpha() or len(word) < 2 or word in vocab or word in town
                    or _sentence_start(ask_text, tok[1])):
                continue
            row = stats.setdefault(word, [0, 0])
            row[0] += 1
            if is_cap(tok, ask_text):
                row[1] += 1
    learned_words = {word for word, (inside, caps) in stats.items()
                     if inside > 0 and caps * 2 >= inside}
    names: dict[tuple[str, ...], str] = {(word,): word for word in learned_words}
    names.update(phrases)
    return names, projects, frozenset(town)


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


@dataclass
class _Item:
    key: str
    ask: Ask
    families: frozenset[str]
    kinds: frozenset[str]
    ordinary: frozenset[str]
    main_families: frozenset[str]
    codes: frozenset[str]
    code_forms: dict[str, frozenset[str]]
    addresses: frozenset[str]
    house_numbers: frozenset[str]
    streets: frozenset[str]
    projects: frozenset[str]
    project_tokens: dict[str, frozenset[str]]
    people: frozenset[str]
    name_words: frozenset[str]
    name_tokens: frozenset[str]
    boards: frozenset[str]
    period_start: date | None
    period_end: date | None


def _build_items(items: Sequence[RequestText]) -> list[_Item]:
    ordered = sorted(
        items,
        key=lambda item: (item.key, item.text or "",
                          item.received_on.isoformat() if item.received_on else ""),
    )
    learned_names, learned_projects, town = learn_vocabulary(ordered)
    result: list[_Item] = []
    kind_map = kind_family_map()
    for item in ordered:
        ask = read_ask_with_names(item, learned_names, learned_projects, town)
        addresses = {found.value for found in ask.addresses}
        house_numbers = {value.split()[0] for value in addresses
                         if value.split() and value.split()[0].isdigit()}
        streets = {street_core(found.value) for found in ask.streets}
        codes: set[str] = set()
        forms: dict[str, set[str]] = defaultdict(set)
        for found in ask.case_numbers:
            key = code_key(found.value)
            if not key:
                continue
            codes.add(key)
            forms[code_form(found.value)].add(key)
        projects: set[str] = set()
        p_tokens: dict[str, frozenset[str]] = {}
        for found in ask.projects:
            pkey = project_key(found.value)
            projects.add(pkey)
            p_tokens[pkey] = frozenset(pkey.split())
        people = {name_key(found.value) for found in ask.people}
        people.discard("")
        name_words = set(ask.name_words)
        name_tokens: set[str] = set(name_words)
        for key in people:
            name_tokens.update(key.split())
        for pkey in projects:
            name_tokens.update(pkey.split())
        for core in streets:
            name_tokens.update(core.split())
        kinds = frozenset(found.value for found in ask.record_kinds)
        main_families = frozenset().union(*(kind_map.get(kind, frozenset())
                                            for kind in kinds))
        result.append(_Item(
            key=item.key,
            ask=ask,
            families=frozenset(found.value for found in ask.families),
            kinds=kinds,
            ordinary=frozenset(ask.ordinary_records),
            main_families=main_families,
            codes=frozenset(codes),
            code_forms={form: frozenset(values) for form, values in forms.items()},
            addresses=frozenset(addresses),
            house_numbers=frozenset(house_numbers),
            streets=frozenset(streets),
            projects=frozenset(projects),
            project_tokens=p_tokens,
            people=frozenset(people),
            name_words=frozenset(name_words),
            name_tokens=frozenset(name_tokens),
            boards=frozenset(found.value for found in ask.boards),
            period_start=ask.period_start,
            period_end=ask.period_end,
        ))
    return result


def _item_records_text(item: _Item) -> str:
    if item.ask.record_kinds:
        return records_text([found.value for found in item.ask.record_kinds])
    labels = family_labels()
    names = [labels.get(family, family) for family in sorted(item.families)]
    return ", ".join(names) if names else "records not named"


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
            thing = (f"{_LABELS[kind]}: {display_value(values[0])}." if len(values) == 1
                     else f"{_LABELS[kind]}: "
                          f"{', '.join(display_value(v) for v in values)}.")
            primary = display_value(values[0])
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
        return display_value(key)
    if kind == "case":
        for item in members:
            for found in item.ask.case_numbers:
                if code_key(found.value) == key:
                    return found.value
        return key.upper()
    if kind == "name":
        for item in members:
            for found in item.ask.people:
                if name_key(found.value) == key:
                    return display_value(found.value)
            if key in item.name_words:
                return display_value(key)
        return display_value(key)
    if kind == "project":
        for item in members:
            for found in item.ask.projects:
                if project_key(found.value) == key:
                    return display_value(found.value)
        return display_value(key)
    if kind == "board":
        for item in members:
            for found in item.ask.boards:
                if found.value == key:
                    return found.value
        return display_value(key)
    values = [found.value for item in members for found in item.ask.streets
              if street_core(found.value) == key]
    if values:
        return display_value(max(values, key=lambda value: (len(value), value)))
    return display_value(key)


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

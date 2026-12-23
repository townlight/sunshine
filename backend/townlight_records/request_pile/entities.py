"""Pull named things out of request text: cases, addresses, streets, projects and families."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache

from .textbase import (
    boards_index,
    expand_phrase,
    families_index,
    gap,
    is_cap,
    known_vocab,
    load_json,
    match_phrases,
    phrase_tokens,
    records_index,
    tokenize,
)


@dataclass(frozen=True)
class Found:
    value: str
    words: str


_CASE_CODE_RE = re.compile(r"\b[A-Za-z]{1,4}-\d{2,}(?:-[A-Za-z0-9]+)?\b")
_CASE_KEYWORDS = (
    "parcel", "parcela", "case", "caso", "permit", "permiso", "application", "solicitud",
    "file", "expediente", "license", "licencia", "account", "cuenta", "invoice", "factura",
    "lot", "map", "page", "reference", "ref", "project", "proyecto", "contract", "contrato",
    "bid", "order", "ticket", "claim", "work order", "permit number",
)
_CASE_KEYWORD_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(word) for word in _CASE_KEYWORDS) + r")\b"
    r"\s*(number|num\.?|no\.?|nro\.?|#)?\s*([A-Za-z]{0,4}-?\d[\dA-Za-z-]*)",
    re.IGNORECASE)


def id_parts(token: str) -> list[str]:
    """Split a token at letter/digit edges so PC0412 and PC-0412 compare the same."""
    parts = re.findall(r"[a-z]+|\d+", token.lower())
    return [part for part in parts if part]


_COMPANY_ENDINGS = {
    "co", "company", "companies", "corp", "corporation", "inc", "incorporated", "llc",
    "ltd", "lp", "llp", "partners", "partner", "associates", "associate",
}


def name_key(value: str) -> str:
    """Order-free company or person key with legal endings and partners removed."""
    common = load_json("common_words.json")
    connectors = set(common["connector_words"])
    tokens = [tok for tok in phrase_tokens(value)
              if tok not in _COMPANY_ENDINGS and tok not in connectors]
    if not tokens:
        tokens = [tok for tok in phrase_tokens(value) if tok not in _COMPANY_ENDINGS]
    return " ".join(sorted(tokens)) if tokens else " ".join(phrase_tokens(value))


def _valid_code(value: str) -> bool:
    alnum = "".join(ch for ch in value if ch.isalnum())
    if not alnum or not any(ch.isdigit() for ch in alnum):
        return False
    digits = sum(ch.isdigit() for ch in alnum)
    if alnum.isdigit():
        if len(alnum) <= 2:
            return False
        return not (len(alnum) == 4 and 1800 <= int(alnum) <= 2099)
    if digits == 1 and len(alnum) <= 3:
        return False
    return digits >= 2 or len(alnum) >= 4


def code_key(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


def code_form(value: str) -> str:
    raw = value.strip().lower()
    match = re.match(r"[a-z]+", raw)
    if match is not None:
        return "a:" + match.group(0)
    groups = re.findall(r"\d+", raw)
    return "d:" + "-".join(str(len(group)) for group in groups)


def is_name_subset(left: frozenset[str], right: frozenset[str]) -> bool:
    if not left or not right:
        return False
    return left <= right or right <= left


def distinctive_tokens(tokens: frozenset[str]) -> frozenset[str]:
    common = load_json("common_words.json")
    noise = set(common["stop_words"]) | set(common["generic_record_words"])
    noise |= {"company", "co", "inc", "llc", "ltd", "corp", "corporation", "partners",
              "partner", "associates", "service", "services"}
    vocab = known_vocab()
    return frozenset(tok for tok in tokens if len(tok) >= 2 and tok not in noise
                     and tok not in vocab and not tok.isdigit())


@cache
def kind_family_map() -> dict[str, frozenset[str]]:
    raw = load_json("record_kinds.json")["record_kinds"]
    result: dict[str, frozenset[str]] = {}
    for kind in raw:
        found, _ = extract_families(tokenize(kind), kind, set())
        result[kind] = frozenset(item.value for item in found)
    return result


def project_key(value: str) -> str:
    """Order-free key for a project name with generic project words removed."""
    generic = {
        "project", "projects", "job", "jobs", "work", "replacement", "replacements",
        "repair", "repairs", "renovation", "renovations", "reconstruction", "installation",
        "installations", "upgrade", "upgrades", "expansion", "expansions", "demolition",
        "demolitions", "painting", "lighting", "widening", "extension", "extensions",
        "remodel", "remodels", "rebuilding", "proyecto", "proyectos", "trabajo", "trabajos",
        "obra", "obras", "reemplazo", "reparacion", "reparaciones", "remodelacion",
        "instalacion", "ampliacion", "demolicion", "iluminacion", "the", "of", "and", "de",
        "del", "la", "las", "los", "y",
    }
    tokens = [tok for tok in phrase_tokens(value) if tok not in generic]
    if not tokens:
        tokens = list(phrase_tokens(value))
    return " ".join(sorted(tokens))


def _token_span(tokens: list[tuple[str, int, int]], start: int, end: int) -> set[int]:
    return {idx for idx, tok in enumerate(tokens) if tok[1] < end and tok[2] > start}


def extract_cases(masked: str, tokens: list[tuple[str, int, int]],
                  date_tokens: frozenset[int]) -> tuple[tuple[Found, ...], set[int], set[str]]:
    found: dict[str, Found] = {}
    covered: set[int] = set()
    ids: set[str] = set()
    for regex in (_CASE_CODE_RE, _CASE_KEYWORD_RE):
        for match in regex.finditer(masked):
            if regex is _CASE_CODE_RE:
                value = match.group(0).upper().rstrip("-")
                start, end = match.start(), match.end()
                words = match.group(0).strip()
            else:
                marker = (match.group(1) or "").strip()
                value = match.group(2).upper().rstrip("-")
                start, end = match.start(), match.end()
                words = match.group(0).strip()
                if (value.isdigit() and len(value) == 4 and 1800 <= int(value) <= 2099
                        and marker == ""):
                    continue
                if not any(ch.isdigit() for ch in value):
                    continue
            if not value or not _valid_code(value):
                continue
            span_tokens = _token_span(tokens, start, end)
            if span_tokens and span_tokens <= date_tokens and value.isdigit() and len(value) == 4:
                continue
            found.setdefault(value, Found(value, words))
            covered.update(span_tokens)
            ids.add(value)
    return (tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered, ids)


@cache
def _street_tables() -> tuple[dict[str, str], set[str], set[str]]:
    raw = load_json("street_types.json")
    aliases = {tok: canon for canon, names in raw["street_types"].items()
               for name in names for tok in phrase_tokens(name)}
    return aliases, set(raw["type_first_words"]), set(raw["street_prepositions"])


@cache
def _name_stop() -> set[str]:
    common = load_json("common_words.json")
    stop = set(common["stop_words"]) | set(common["generic_record_words"])
    stop |= {"please", "send", "request", "requesting", "record", "records", "file", "files",
             "copy", "copies", "any", "all", "every", "each", "the", "a", "an", "of", "and",
             "to", "for", "from", "on", "in", "at", "by", "near", "along", "off", "my", "our",
             "your", "their", "this", "that", "these", "those", "same", "old", "new"}
    return stop


def extract_addresses(tokens: list[tuple[str, int, int]], original: str,
                      blocked: set[int]) -> tuple[tuple[Found, ...], set[int], set[str]]:
    aliases, type_first, _ = _street_tables()
    stop = _name_stop()
    n = len(tokens)
    found: dict[str, Found] = {}
    covered: set[int] = set()
    ids: set[str] = set()

    def add(number: str, names: list[int], type_idx: int, start: int, canon: str) -> None:
        core = " ".join(tokens[x][0] for x in names)
        clean_number = str(int(number)) if number.isdigit() else number
        value = f"{clean_number} {core} {canon}".strip()
        words = original[tokens[start][1]:tokens[type_idx][2]]
        found.setdefault(value, Found(value, words))
        covered.update(range(start, type_idx + 1))
        ids.add(value)

    i = 0
    while i < n:
        tok = tokens[i][0]
        if i in blocked:
            i += 1
            continue
        if tok.isdigit() and 1 <= len(tok) <= 5:
            j, names, type_idx = i + 1, [], None
            while j < n and j <= i + 5:
                if j in blocked:
                    break
                word = tokens[j][0]
                if word in aliases:
                    type_idx = j
                    break
                if not word.isalpha() or word in stop:
                    break
                names.append(j)
                j += 1
            if type_idx is not None and names:
                add(tok, names, type_idx, i, aliases[tokens[type_idx][0]])
                i = type_idx + 1
                continue
        if tok in type_first and i not in blocked:
            j, names = i + 1, []
            while (j < n and len(names) < 3 and j not in blocked
                   and tokens[j][0].isalpha() and tokens[j][0] not in stop):
                names.append(j)
                j += 1
            if (names and j < n and j not in blocked and tokens[j][0].isdigit()
                    and len(tokens[j][0]) <= 5):
                add(tokens[j][0], names, i, i, aliases.get(tok, tok))
                i = j + 1
                continue
        i += 1
    return (tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered, ids)


def extract_streets(tokens: list[tuple[str, int, int]], original: str,
                    blocked: set[int]) -> tuple[tuple[Found, ...], set[int], dict[str, str],
                                               set[str]]:
    aliases, type_first, preps = _street_tables()
    stop = _name_stop()
    n = len(tokens)
    found: dict[str, Found] = {}
    cores: dict[str, str] = {}
    covered: set[int] = set()
    ids: set[str] = set()
    for j in range(n):
        if tokens[j][0] not in aliases or j in blocked or j in covered:
            continue
        back: list[int] = []
        k = j - 1
        while (k >= 0 and len(back) < 3 and k not in blocked
               and tokens[k][0].isalpha() and tokens[k][0] not in stop):
            back.append(k)
            k -= 1
        if not back:
            continue
        start = min(back)
        if any(x in blocked for x in range(start, j + 1)):
            continue
        core = " ".join(tokens[x][0] for x in range(start, j))
        canon = aliases[tokens[j][0]]
        value = f"{core} {canon}"
        found.setdefault(value, Found(value, original[tokens[start][1]:tokens[j][2]]))
        cores[value] = core
        covered.update(range(start, j + 1))
        ids.add(core)
    for j in range(n):
        tok = tokens[j][0]
        if tok not in type_first or j in blocked or j in covered:
            continue
        j2, names = j + 1, []
        while (j2 < n and len(names) < 3 and j2 not in blocked
               and tokens[j2][0].isalpha() and tokens[j2][0] not in stop):
            names.append(j2)
            j2 += 1
        if names and not (j2 < n and tokens[j2][0].isdigit()):
            core = " ".join(tokens[x][0] for x in names)
            canon = aliases.get(tok, tok)
            value = f"{core} {canon}"
            found.setdefault(value, Found(value, original[tokens[j][1]:tokens[names[-1]][2]]))
            cores[value] = core
            covered.update(range(j, names[-1] + 1))
            ids.add(core)
    for i, tok in enumerate(tokens):
        if tok[0] not in preps or i + 1 >= n or i in blocked:
            continue
        j = i + 1
        if j in blocked or j in covered:
            continue
        nxt = tokens[j]
        if (not nxt[0].isalpha() or len(nxt[0]) < 3 or nxt[0] in stop
                or nxt[0] in aliases or (j + 1 < n and tokens[j + 1][0] in aliases)):
            continue
        if not is_cap(nxt, original) and nxt[0] in _known_words():
            continue
        found.setdefault(nxt[0], Found(nxt[0], original[nxt[1]:nxt[2]]))
        covered.add(j)
        ids.add(nxt[0])
    return (tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered, cores, ids)


_KNOWN: frozenset[str] | None = None


def _known_words() -> frozenset[str]:
    global _KNOWN
    if _KNOWN is None:
        from .textbase import known_vocab
        _KNOWN = known_vocab()
    return _KNOWN


def capitalized_runs(tokens: list[tuple[str, int, int]], original: str,
                     blocked: set[int] | None = None) -> list[list[int]]:
    connectors = set(load_json("common_words.json")["connector_words"])
    blocked = blocked or set()
    runs: list[list[int]] = []
    n, i = len(tokens), 0
    while i < n:
        if i in blocked or not is_cap(tokens[i], original):
            i += 1
            continue
        run, j = [i], i + 1
        while j < n:
            if j in blocked:
                break
            prev = tokens[run[-1]]
            between = gap(original, prev, tokens[j])
            if (any(ch in between for ch in ".!?;:\n")
                    and not (len(prev[0]) == 1 and is_cap(prev, original))):
                break
            if is_cap(tokens[j], original):
                run.append(j)
                j += 1
            elif (tokens[j][0] in connectors and j + 1 < n and j + 1 not in blocked
                  and is_cap(tokens[j + 1], original)):
                run.extend([j, j + 1])
                j += 2
            else:
                break
        runs.append(run)
        i = j
    return runs


@cache
def _project_words() -> set[str]:
    raw = load_json("project_words.json")
    words: set[str] = set()
    for word in raw["project_words"]:
        parts = phrase_tokens(word)
        if parts:
            for variant in expand_phrase(parts):
                words.add(variant[-1] if len(variant) == 1 else word)
    return words


@cache
def _project_extract_data() -> tuple[set[str], set[str], set[str]]:
    common = load_json("common_words.json")
    connectors = set(load_json("project_words.json")["connectors"]) | set(
        common["connector_words"])
    noise = set(common["capitalized_noise_words"]) - {
        "town", "public", "annual", "special", "meeting", "record", "records"}
    word_set = set(load_json("project_words.json")["project_words"])
    word_set.update(_project_words())
    return connectors, noise, word_set


def extract_projects(tokens: list[tuple[str, int, int]], original: str,
                     blocked: set[int]) -> tuple[tuple[Found, ...], set[int]]:
    connectors, noise, word_set = _project_extract_data()
    found: dict[str, Found] = {}
    covered: set[int] = set()
    for run in capitalized_runs(tokens, original, blocked):
        meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
        while meaningful and tokens[meaningful[0]][0] in noise:
            meaningful.pop(0)
        if not meaningful or tokens[meaningful[-1]][0] not in word_set:
            continue
        start, end = meaningful[0], meaningful[-1]
        parts = [tokens[x][0] for x in range(start, end + 1)
                 if tokens[x][0] not in connectors]
        generic = {"project", "projects", "job", "jobs", "work", "repair", "repairs",
                   "replacement", "replacements", "proyecto", "proyectos"}
        if all(part in generic for part in parts):
            continue
        value = " ".join(parts)
        found.setdefault(value, Found(value, original[tokens[start][1]:tokens[end][2]]))
        covered.update(range(start, end + 1))
    project_heads = {"project", "projects", "proyecto", "proyectos"}
    for i, tok in enumerate(tokens):
        if tok[0] not in project_heads or i in blocked or i in covered:
            continue
        back: list[int] = []
        k = i - 1
        while (k >= 0 and len(back) < 3 and k not in blocked and k not in covered
               and tokens[k][0].isalpha() and tokens[k][0] not in _name_stop()):
            back.append(k)
            k -= 1
        if not back:
            continue
        start = min(back)
        parts = [tokens[x][0] for x in sorted(back)]
        if not any(part in word_set for part in parts):
            continue
        value = " ".join(parts + [tok[0]])
        found.setdefault(value, Found(value, original[tokens[start][1]:tok[2]]))
        covered.update(range(start, i + 1))
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered


def extract_boards(tokens: list[tuple[str, int, int]], original: str) -> tuple[
        tuple[Found, ...], set[int]]:
    matches = match_phrases(tokens, original, boards_index())
    by_canon = {m[2]: Found(m[2], m[3]) for m in matches}
    covered = {k for start, end, _, _ in matches for k in range(start, end)}
    return tuple(sorted(by_canon.values(), key=lambda f: (f.value, f.words))), covered


def business_spans(tokens: list[tuple[str, int, int]], original: str,
                   blocked: set[int]) -> set[int]:
    common = load_json("common_words.json")
    business = set(common["business_words"])
    legal = set(common["legal_suffixes"])
    connectors = set(common["connector_words"])
    spans: set[int] = set()
    for run in capitalized_runs(tokens, original, blocked):
        meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
        if len(meaningful) < 2:
            continue
        stripped = list(meaningful)
        while stripped and tokens[stripped[-1]][0] in legal:
            stripped.pop()
        if not stripped:
            continue
        has_suffix = len(stripped) < len(meaningful)
        if tokens[stripped[-1]][0] in business or has_suffix:
            spans.update(range(run[0], run[-1] + 1))
    return spans


def extract_families(tokens: list[tuple[str, int, int]], original: str,
                     blocked: set[int]) -> tuple[tuple[Found, ...], set[int]]:
    raw = load_json("record_kinds.json")
    modifiers = set(raw["permit_modifiers"])
    heads = set(raw["permit_heads"])
    matches = match_phrases(tokens, original, families_index(), blocked)
    found: dict[str, Found] = {}
    verb_next = {"changes", "change", "follows", "states", "asks", "says", "requests",
                 "is", "was", "reads", "said"}
    for start, end, family, words in matches:
        if family == "email" and tokens[start][0] in ("letter", "letters"):
            prev = tokens[start - 1][0] if start > 0 else ""
            nxt = tokens[end][0] if end < len(tokens) else ""
            if prev in ("this", "my") or (prev == "the" and nxt in verb_next):
                continue
        found.setdefault(family, Found(family, words))
    building_mods = {"building", "wiring", "plumbing", "electrical", "demolition", "solar",
                     "mechanical", "fire", "construction"}
    n = len(tokens)
    i = 0
    while i < n:
        if i in blocked:
            i += 1
            continue
        if tokens[i][0] in modifiers and i not in blocked:
            positions, j = [i], i + 1
            while j < n:
                k = j + 1 if tokens[j][0] in ("and", "y") else j
                if k < n and k not in blocked and tokens[k][0] in modifiers:
                    positions.append(k)
                    j = k + 1
                    continue
                break
            if j < n and j not in blocked and tokens[j][0] in heads:
                phrase = original[tokens[positions[0]][1]:tokens[j][2]]
                if any(tokens[p][0] in building_mods for p in positions):
                    found.setdefault("building_permits", Found("building_permits", phrase))
                if any(tokens[p][0] == "septic" for p in positions):
                    found.setdefault("health_septic", Found("health_septic", phrase))
                i = j + 1
                continue
        i += 1
    return (tuple(sorted(found.values(), key=lambda f: (f.value, f.words))),
            {k for start, end, _, _ in matches for k in range(start, end)})


def extract_records(tokens: list[tuple[str, int, int]], original: str,
                    blocked: set[int]) -> tuple[Found, ...]:
    raw = load_json("record_kinds.json")
    index = records_index()
    modifiers, heads = set(raw["permit_modifiers"]), set(raw["permit_heads"])
    n, i = len(tokens), 0
    covered: set[int] = set(blocked)
    finds: list[tuple[int, int, str, str]] = []
    while i < n:
        if i not in covered and tokens[i][0] in modifiers:
            mod_positions, j = [i], i + 1
            while j < n:
                k = j + 1 if tokens[j][0] in ("and", "y") else j
                if k < n and k not in covered and tokens[k][0] in modifiers:
                    mod_positions.append(k)
                    j = k + 1
                    continue
                break
            if j < n and j not in covered and tokens[j][0] in heads:
                start, end = mod_positions[0], j
                phrase = original[tokens[start][1]:tokens[end][2]]
                finds.extend((start, end, f"{tokens[mp][0]} permit", phrase)
                             for mp in mod_positions)
                covered.update(range(start, end + 1))
                i = end + 1
                continue
        i += 1
    finds.extend(match_phrases(tokens, original, index, covered))
    by_canon: dict[str, Found] = {}
    for start, end, canonical, words in sorted(finds, key=lambda m: (m[0], m[1], m[2])):
        by_canon.setdefault(canonical, Found(canonical, words))
    return tuple(sorted(by_canon.values(), key=lambda f: (f.value, f.words)))

"""Shared text helpers: word-list loading, tokenizing and noise removal."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path

_WORDS_DIR = Path(__file__).with_name("words")


@dataclass(frozen=True)
class Prepared:
    text: str
    tokens: tuple[tuple[str, int, int], ...]


@cache
def load_json(name: str) -> dict:
    return json.loads((_WORDS_DIR / name).read_text(encoding="utf-8"))


def base_char(ch: str) -> str:
    low = ch.lower()
    if low.isascii():
        return low
    for c in unicodedata.normalize("NFKD", low):
        if not unicodedata.combining(c):
            return c
    return low


class _BaseChars(dict):
    """Each letter is looked up once. Each request is read many times, and a pile has thousands."""

    def __missing__(self, code: int) -> str:
        found = self[code] = base_char(chr(code))
        return found


_BASE_CHARS = _BaseChars()


def norm_text(text: str) -> str:
    return text.translate(_BASE_CHARS)


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[tuple[str, int, int]]:
    norm = norm_text(text)
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(norm)]


def phrase_tokens(text: str) -> tuple[str, ...]:
    return tuple(m.group(0) for m in _TOKEN_RE.finditer(norm_text(text)))


def _plural_variants(word: str) -> list[str]:
    out = {word}
    if word.endswith("ies") and len(word) > 3:
        out.add(word[:-3] + "y")
    elif word.endswith("es") and len(word) > 2:
        out.add(word[:-2])
        out.add(word[:-1])
    elif word.endswith("s") and len(word) > 1:
        out.add(word[:-1])
    else:
        out.add(word + "s")
        if word.endswith(("x", "z", "ch", "sh")):
            out.add(word + "es")
        elif word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
            out.add(word[:-1] + "ies")
    return sorted(out)


def expand_phrase(phrase: tuple[str, ...]) -> list[tuple[str, ...]]:
    if not phrase:
        return []
    last = phrase[-1]
    return [phrase[:-1] + (variant,) for variant in _plural_variants(last)]


def build_index(mapping: dict[str, list[str]]) -> dict:
    index: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for canonical, aliases in mapping.items():
        for alias in aliases:
            parts = phrase_tokens(alias)
            if not parts:
                continue
            for variant in expand_phrase(parts):
                index.setdefault(variant[0], []).append((variant, canonical))
    for entries in index.values():
        entries.sort(key=lambda item: (-len(item[0]), item[1]))
    return index


def build_phrase_index(phrases: list[tuple[str, str]]) -> dict:
    index: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for phrase, canonical in phrases:
        parts = phrase_tokens(phrase)
        if not parts:
            continue
        for variant in expand_phrase(parts):
            index.setdefault(variant[0], []).append((variant, canonical))
    for entries in index.values():
        entries.sort(key=lambda item: (-len(item[0]), item[1]))
    return index


def match_phrases(
    tokens: list[tuple[str, int, int]],
    original: str,
    index: dict,
    blocked: set[int] | None = None,
) -> list[tuple[int, int, str, str]]:
    matches: list[tuple[int, int, str, str]] = []
    covered: set[int] = set(blocked or ())
    n, i = len(tokens), 0
    while i < n:
        if i not in covered:
            best: tuple[int, str] | None = None
            for parts, canonical in index.get(tokens[i][0], ()):
                length = len(parts)
                if (i + length <= n
                        and not any((i + k) in covered for k in range(length))
                        and all(tokens[i + k][0] == parts[k] for k in range(length))):
                    best = (length, canonical)
                    break
            if best is not None:
                length, canonical = best
                matches.append((i, i + length, canonical,
                                original[tokens[i][1]:tokens[i + length - 1][2]]))
                covered.update(range(i, i + length))
                i += length
                continue
        i += 1
    return matches


def is_cap(tok: tuple[str, int, int], original: str) -> bool:
    return tok[1] < len(original) and original[tok[1]].isupper()


def gap(original: str, a: tuple[str, int, int], b: tuple[str, int, int]) -> str:
    return original[a[2]:b[1]]


@cache
def _common() -> dict:
    return load_json("common_words.json")


@cache
def _streets() -> tuple[dict[str, str], set[str], set[str]]:
    raw = load_json("street_types.json")
    aliases = {tok: canon for canon, names in raw["street_types"].items()
               for name in names for tok in phrase_tokens(name)}
    return aliases, set(raw["type_first_words"]), set(raw["street_prepositions"])


@cache
def _projects() -> tuple[set[str], set[str]]:
    raw = load_json("project_words.json")
    return set(raw["project_words"]), set(raw["connectors"])


@cache
def _months() -> dict:
    return load_json("months.json")


@cache
def _records_raw() -> dict:
    return load_json("record_kinds.json")


@cache
def _families_raw() -> dict:
    return load_json("families.json")


@cache
def _boards_raw() -> dict:
    return load_json("boards.json")


@cache
def families_index() -> dict:
    phrases = [(word, family)
               for family, info in _families_raw()["families"].items()
               for word in info["strong"]]
    return build_phrase_index(phrases)


@cache
def asked_index() -> dict:
    """Phrases for single kinds of paper, such as an invoice or a survey."""
    raw = load_json("asked_things.json")
    phrases = [(word, kind) for kind, words in raw["asked"].items() for word in words]
    return build_phrase_index(phrases + [(word, "*") for word in raw["everything"]])


@cache
def family_labels() -> dict[str, str]:
    return {family: info["label"] for family, info in _families_raw()["families"].items()}


@cache
def known_vocab() -> frozenset[str]:
    common = _common()
    words: set[str] = set()
    for key in ("stop_words", "generic_record_words", "capitalized_noise_words",
                "business_words", "legal_suffixes", "connector_words", "name_context_words"):
        words.update(common.get(key, []))
    for key in ("weak_words",):
        words.update(_families_raw().get(key, []))
    for info in _families_raw()["families"].values():
        for phrase in info["strong"]:
            words.update(phrase_tokens(phrase))
    for aliases in _records_raw()["record_kinds"].values():
        for alias in aliases:
            words.update(phrase_tokens(alias))
    words.update(_records_raw()["permit_modifiers"] + _records_raw()["permit_heads"])
    for aliases in _boards_raw()["boards"].values():
        for alias in aliases:
            words.update(phrase_tokens(alias))
    proj_words, proj_conn = _projects()
    words.update(proj_words | proj_conn)
    streets, type_first, preps = _streets()
    words.update(set(streets) | type_first | preps)
    months = _months()
    for key in ("months", "ambiguous_month_words", "seasons", "ordinal_words", "count_words"):
        words.update(months[key])
    for key in ("range_words", "from_words", "through_words", "half_words", "quarter_words",
                "month_words", "year_words", "week_words", "day_words"):
        words.update(months[key])
    words.update({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
                  "sunday", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado",
                  "domingo", "fy", "fiscal"})
    return frozenset(words)


_HEADER_RE = re.compile(
    r"^(?:from|to|date|subject|mime-version|content-type|content-transfer-encoding|name|"
    r"phone|tel|telephone|email|e-mail|contact|department|form|submitted_at|watermark|"
    r"attention|attn)\s*:", re.IGNORECASE)
_WALKIN_RE = re.compile(r"^(?:walk[- ]?in note|public records request|request form)\b", re.IGNORECASE)
_CLOSING_RE = re.compile(
    r"^(sincerely|respectfully|regards|best regards|kind regards|warm regards|best|thanks|"
    r"thank you|many thanks|yours truly|yours|cheers|with thanks|sent from)\b"
    r"[,!.\s]*(.*)$", re.IGNORECASE)
_NAME_TAIL_RE = re.compile(r"^[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,3}[.!]?$")
_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]{1,100}@[\w.-]{1,255}\.\w{1,30}")
_URL_RE = re.compile(r"https?://\S+")
_SELF_NAME_RE = re.compile(
    r"(?i:\b(?:my name is|name is|i am|i'm|im|this is|signed|cordially)\s+)"
    r"([A-Z][A-Za-z'\u2019-]*(?:\s+[A-Z][A-Za-z'\u2019-]*){0,3})")
_SIGNED_INLINE_RE = re.compile(
    r"(?i:\b(?:sincerely|respectfully|regards|thank you|thanks|atentamente|gracias)[,.!]?\s+)"
    r"([A-Z][A-Za-z'\u2019-]+(?:\s+[A-Z][A-Za-z'\u2019-]+){1,3})[.!]?\s*$", re.MULTILINE)
_CALLER_RE = re.compile(
    r"(?i:\b(?:caller|resident|requester|visitor)\s+)"
    r"([A-Z][A-Za-z'\u2019-]+(?:\s+[A-Z][A-Za-z'\u2019-]+){1,2})")
_TOWN_OF_RE = re.compile(
    r"(?i:\b(?:town|city|village|borough|municipality)\s+of\s+)"
    r"((?:[A-Z][A-Za-z'\u2019-]*\s*){1,3})")
_NEIGHBOR_RE = re.compile(r"(?:neighbou?ring|other|adjoining|nearby|next|another|surrounding)\s*$",
                          re.IGNORECASE)


def _line_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    offset = 0
    skip_rest = False
    for line in text.splitlines(keepends=True):
        end = offset + len(line)
        stripped = line.strip()
        low = stripped.lower()
        skip = skip_rest
        if not skip:
            if _WALKIN_RE.match(stripped) or _HEADER_RE.match(stripped) or "not a real municipal record" in low or "synthetic test data" in low or stripped.isupper() and "RECORD" in stripped and len(stripped) > 30:
                skip = True
            else:
                match = _CLOSING_RE.match(stripped)
                if match is not None:
                    tail = match.group(2).strip()
                    if not tail or _NAME_TAIL_RE.match(tail):
                        skip = True
                        skip_rest = True
        if skip:
            spans.append((offset, end))
        offset = end
    return spans


def _inline_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for regex in (_EMAIL_RE, _URL_RE):
        for match in regex.finditer(text):
            spans.append((match.start(), match.end()))
    noise = known_vocab()
    for regex in (_SIGNED_INLINE_RE, _CALLER_RE):
        spans += [(match.start(1), match.end(1)) for match in regex.finditer(text)]
    for match in _SELF_NAME_RE.finditer(text):
        captured = match.group(1)
        tokens = phrase_tokens(captured)
        while tokens and tokens[0] in noise:
            tokens = tokens[1:]
        while tokens and tokens[-1] in noise:
            tokens = tokens[:-1]
        if tokens:
            spans.append((match.start(1), match.end(1)))
    for match in _TOWN_OF_RE.finditer(text):
        before = text[max(0, match.start() - 25):match.start()]
        if _NEIGHBOR_RE.search(before):
            continue
        spans.append((match.start(1), match.end(1)))
    return spans


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted((max(0, s), e) for s, e in spans if e > s)
    merged: list[tuple[int, int]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# One reading asks for the same text more than ten times.
@lru_cache(maxsize=64)
def prepare(text: str) -> Prepared:
    """Return tokens from the request text with headers, signatures and watermarks cut."""
    text = text or ""
    spans = _merge(_line_spans(text) + _inline_spans(text))
    if not spans:
        masked = text
    else:
        chars = list(text)
        for start, end in spans:
            for index in range(start, min(end, len(chars))):
                if chars[index] not in "\r\n":
                    chars[index] = " "
        masked = "".join(chars)
    tokens = tokenize(masked)
    return Prepared(text=text, tokens=tuple(tokens))


def town_name_tokens(text: str) -> set[str]:
    """Words of the town's own name from phrases like 'Town of X'."""
    found: set[str] = set()
    for match in _TOWN_OF_RE.finditer(text or ""):
        before = (text or "")[max(0, match.start() - 25):match.start()]
        if _NEIGHBOR_RE.search(before):
            continue
        found.update(phrase_tokens(match.group(1)))
    return found


def forbidden_tokens() -> frozenset[str]:
    return known_vocab()

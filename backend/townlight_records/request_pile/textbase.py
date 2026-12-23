"""Shared text helpers: word-list loading, tokenizing and noise removal."""
from __future__ import annotations

import calendar
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

_WORDS_DIR = Path(__file__).with_name("words")


@dataclass(frozen=True)
class Prepared:
    text: str
    tokens: tuple[tuple[str, int, int], ...]
    masked: str = ""


@cache
def load_json(name: str) -> dict:
    return json.loads((_WORDS_DIR / name).read_text(encoding="utf-8"))


_SMALL = {"of", "the", "and", "de", "del", "la", "las", "los", "y"}
_UNC = {"correspondence", "information", "minutes"}
_MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December"]


def _fmt_date(day: date) -> str:
    return f"{_MONTH_NAMES[day.month]} {day.day}, {day.year}"


def describe_period(start: date | None, end: date | None) -> str:
    """Turn a start and end date into short plain words."""
    if start is None and end is None:
        return "no dates"
    if start is None and end is not None:
        return f"through {_fmt_date(end)}"
    if end is None and start is not None:
        return f"from {_fmt_date(start)}"
    if start == end:
        return _fmt_date(start)
    if start == date(start.year, 1, 1) and end == date(end.year, 12, 31):
        return str(start.year) if start.year == end.year else f"{start.year} through {end.year}"
    if (start.year == end.year and start.day == 1
            and end.day == calendar.monthrange(end.year, end.month)[1]):
        if start.month == end.month:
            return f"{_MONTH_NAMES[start.month]} {start.year}"
        return f"{_MONTH_NAMES[start.month]} through {_MONTH_NAMES[end.month]} {end.year}"
    return f"{_fmt_date(start)} through {_fmt_date(end)}"


def display_value(value: str) -> str:
    """Show a lower-case key as short title words."""
    keep_upper = "-" in value and any(ch.isalpha() for ch in value)
    return " ".join(
        word if (index > 0 and word in _SMALL) else _one_word(word, keep_upper)
        for index, word in enumerate(value.split())
    )


def _one_word(word: str, keep_upper: bool) -> str:
    if keep_upper and word.isupper() and any(ch.isalpha() for ch in word):
        return word
    return word[:1].upper() + word[1:]


def plural_word(word: str) -> str:
    if word.endswith("s") or word in _UNC:
        return word
    if word.endswith(("x", "z", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def records_text(records: Sequence[str]) -> str:
    if not records:
        return "records not named"
    return ", ".join(plural_word(record) for record in sorted(records))


@cache
def family_labels() -> dict[str, str]:
    return {family: info["label"]
            for family, info in load_json("families.json")["families"].items()}


@cache
def street_types() -> frozenset[str]:
    raw = load_json("street_types.json")
    return frozenset(tok for names in raw["street_types"].values()
                     for name in names for tok in phrase_tokens(name))


def street_core(value: str) -> str:
    parts = value.split()
    types = street_types()
    if len(parts) > 1 and parts[-1] in types:
        parts = parts[:-1]
    return " ".join(parts)


def base_char(ch: str) -> str:
    low = ch.lower()
    if low.isascii():
        return low
    for c in unicodedata.normalize("NFKD", low):
        if not unicodedata.combining(c):
            return c
    return low


def norm_text(text: str) -> str:
    return "".join(base_char(c) for c in text)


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
def records_index() -> dict:
    return build_index(_records_raw()["record_kinds"])


@cache
def boards_index() -> dict:
    return build_index(_boards_raw()["boards"])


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
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")
_URL_RE = re.compile(r"https?://\S+")
_SELF_NAME_RE = re.compile(
    r"(?i:\b(?:my name is|name is|i am|i'm|im|this is|signed|cordially)\s+)"
    r"([A-Z][A-Za-z'\u2019-]*(?:\s+[A-Z][A-Za-z'\u2019-]*){0,3})")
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
    return Prepared(text=text, tokens=tuple(tokens), masked=masked)


_GREETING_RE = re.compile(
    r"^\s*(?:(?:hi|hello|hey)\b[\s,;:!-]*|dear\b[^,.:;!\n]{0,60}[,;:-]*)")
_CLOSING_RE = re.compile(
    r"^\s*(?:thanks|thank you|many thanks|sincerely|regards|respectfully|yours truly|"
    r"cheers|sent from)\b.*$")
_REQUEST_CUE_RE = re.compile(
    r"\b(?:please\s+)?(?:send|provide|produce|give|supply|seek|seeking|request(?:ing|ed)?)\b"
    r"|\b(?:can|could)\s+you\s+(?:send|provide|produce|give|email|mail|get)\b"
    r"|\bcan\s+i\s+get\b"
    r"|\bask(?:ing)?\s+for\b"
    r"|\b(?:i|we)\s+(?:need|want|would\s+like)\s+"
    r"(?!to\s+(?:see|know|understand|find\s+out|learn|check)\b)"
    r"|\brecords?\s+(?:sought|requested)\b"
)
_BACKGROUND_RE = re.compile(
    r"^\s*(?:i\s+(?:have|had|use|used|lost|spoke|live|work|am|was|need\s+to\s+know|"
    r"want\s+to\s+see)|i'm\b|our\b.*\bfailed\b|"
    r"my\b.*\b(?:failed|cloudy|lost|broken|blocked)\b|as\s+(?:a|an|the)\b|"
    r"the\s+office\b|we\s+(?:have|had|use|lost|spoke)\b)"
)
_REASON_RE = re.compile(
    r"\bbecause\b|\bporque\b|\bya\s+que\b"
    r"|\bsince\s+(?:i|we|he|she|they|it|this|that|my|our)\b"
    r"|\b(?:i|we)\s+(?:want|need|would\s+like)\s+to\s+"
    r"(?:see|know|understand|find\s+out|learn|check)\b"
    r"|\b(?:i\s+am|i'm|we\s+are|we're)\s+(?:helping|trying\s+to|researching|buying|"
    r"selling|curious|concerned|worried|interested|looking\s+to)\b"
    r"|\bit\s+is\s+(?:about|for)\b|\bthis\s+is\s+(?:about|for)\b"
    r"|\bso\s+(?:that|i\s+can|we\s+can)\b|\bin\s+order\s+to\b"
    r"|\bto\s+see\s+(?:who|how|what|if|when)\b"
    r"|\bpara\s+ver\b|\bestoy\s+ayudando\b"
)
_DELIVERY_RE = re.compile(
    r"\b(?:if|when)\s+(?:that|it|this)\s+is\s+(?:easier|possible|convenient)\b"
    r"|\bif\s+(?:easier|possible|convenient)\b"
    r"|\belectronic\s+cop(?:y|ies)\b|\bpaper\s+cop(?:y|ies)\b"
    r"|\b(?:by|via)\s+email\b|\bemail\s+is\s+(?:fine|ok|okay|good|best)\b"
    r"|\b(?:you\s+)?can\s+email\b|\bemail\s+(?:them|it|those|these)\b"
    r"|\bprefer\s+(?:electronic|email|digital|paper|mail|copies)\b"
    r"|\bprefiero\s+copias\b|\bcopias\s+electronicas\b"
    r"|\bsend\s+(?:them|it|those|these|the\s+(?:records?|copies|documents?))\s+"
    r"(?:by|via|electronically|online|email)\b"
    r"|\bin\s+person\b|\bpick\s+(?:them|it)?\s*up\b|\bno\s+need\s+to\s+mail\b"
    r"|\bwhatever\s+is\s+easiest\b|\bdeliver\s+by\b|\bsend\s+electronically\b"
    r"|\bmail\s+(?:them|it|those|these)\b"
)
_CHUNK_RE = re.compile(r"[^.!?\r\n]+")


def _mask_chars(chars: list[str], start: int, end: int) -> None:
    for index in range(max(0, start), min(end, len(chars))):
        if chars[index] not in "\r\n":
            chars[index] = " "


def _clause_end(norm: str, start: int, first_request: int) -> int:
    comma = norm.find(",", start)
    if 0 <= comma < first_request:
        return comma + 1
    return len(norm)


def scope_text(text: str) -> tuple[str, str]:
    """Return the asking text and the text used for addresses.

    Reasons, greetings and delivery wishes are cut from both. Background chat is
    cut from the asking text so it adds no family, name or code, but an address
    in the first person note still stays for address reading.
    """
    text = text or ""
    base = prepare(text)
    masked = base.masked or text
    chars = list(masked)
    addr_chars = list(masked)
    for match in _CHUNK_RE.finditer(masked):
        start, end = match.start(), match.end()
        raw = masked[start:end]
        if not raw.strip():
            continue
        norm = norm_text(raw).lower()
        content_at = 0
        greeting = _GREETING_RE.match(norm)
        if greeting is not None:
            content_at = greeting.end()
            _mask_chars(chars, start, start + content_at)
            _mask_chars(addr_chars, start, start + content_at)
        content = norm[content_at:]
        if not content.strip():
            continue
        if _CLOSING_RE.match(content) is not None:
            _mask_chars(chars, start + content_at, end)
            _mask_chars(addr_chars, start + content_at, end)
            continue
        request_match = _REQUEST_CUE_RE.search(content)
        first_request = request_match.start() if request_match else len(content) + 1
        excluded = False
        reason_hit = _REASON_RE.search(content)
        if reason_hit is not None:
            if reason_hit.start() < first_request:
                cut_end = _clause_end(content, reason_hit.start(), first_request)
            else:
                cut_end = len(content)
            if cut_end >= len(content.rstrip()):
                excluded = True
            _mask_chars(chars, start + content_at + reason_hit.start(),
                        start + content_at + cut_end)
            _mask_chars(addr_chars, start + content_at + reason_hit.start(),
                        start + content_at + cut_end)
        for hit in _DELIVERY_RE.finditer(content):
            if reason_hit is not None and hit.start() >= reason_hit.start():
                continue
            _mask_chars(chars, start + content_at + hit.start(),
                        start + content_at + hit.end())
            _mask_chars(addr_chars, start + content_at + hit.start(),
                        start + content_at + hit.end())
        if excluded:
            continue
        if request_match is None and _BACKGROUND_RE.match(content) is not None:
            _mask_chars(chars, start + content_at, end)
    return "".join(chars), "".join(addr_chars)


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

"""Suggest marks: too vague, or a record kind the town does not keep."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .reading import NotKept, RequestText, read_ask
from .textbase import asked_index, match_phrases, norm_text, prepare

MAX_MORE_WORDS = 5
_MORE = " The request may ask for more: "
_OLD_PART = "Only part of this request is not kept: the town"


@dataclass(frozen=True)
class Mark:
    kind: str
    reason: str
    words: str
    # Facts for a letter. They come from the town's list and the missing parts, never from a
    # sentence that was saved before.
    label: str = ""
    kept_by: str = ""
    # Words of the request that may ask for other records. A guess: it only warns a person.
    more_words: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()


def _phrase_pattern(phrase: str) -> re.Pattern[str] | None:
    tokens = re.findall(r"[a-z0-9]+", norm_text(phrase))
    if not tokens:
        return None
    parts = []
    for index, token in enumerate(tokens):
        if index == len(tokens) - 1 and len(token) > 3:
            if token.endswith("s"):
                parts.append(re.escape(token[:-1]) + r"s?")
            else:
                parts.append(re.escape(token) + r"(?:s|es)?")
        elif index == len(tokens) - 1:
            parts.append(re.escape(token) + r"s?")
        else:
            parts.append(re.escape(token))
    return re.compile(r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(parts) + r"(?![a-z0-9])")


def _kept_sentence(label: str, kept_by: str) -> str:
    who = kept_by.strip().rstrip(".") or "Another office"
    them = "them" if label.strip().lower().endswith("s") else "it"
    return f"{who} keeps {them}."


def join_words(parts: Sequence[str]) -> str:
    """One, two or more parts as English words: a, a and b, a, b and c."""
    return " and ".join(filter(None, (", ".join(parts[:-1]), *parts[-1:])))


def _too_vague_mark(item: RequestText, ask) -> Mark | None:
    has_record = bool(ask.families or ask.record_kinds)
    has_thing = bool(
        ask.addresses or ask.streets or ask.projects or ask.case_numbers
        or ask.people or ask.identifiers
    )
    has_period = ask.period_start is not None or ask.period_end is not None
    if not ((not has_thing and not has_period) or (not has_record and not has_thing)):
        return None
    missing = []
    if not has_record:
        missing.append("which record")
    if not has_thing:
        missing.append("which place, project, case number or other thing")
    if not has_period:
        missing.append("which dates")
    if not missing:
        return None
    need = join_words(missing)
    reason = f"Too vague: the request does not say {need}. A clerk cannot start a search."
    text = item.text or ""
    stripped = text.strip()
    words = stripped[:200]
    return Mark("too_vague", reason, words, missing=tuple(missing))


def line_finds(line: NotKept, words: str) -> bool:
    """True when this line of the town's list finds exactly these words."""
    norm = norm_text(words)
    patterns = (_phrase_pattern(phrase) for phrase in line.phrases)
    return any(pattern is not None and pattern.fullmatch(norm) for pattern in patterns)


def kept_claim(reason: str) -> str:
    """The part of a mark that is a fact from the town's list, without the guess about more."""
    if reason.startswith(_OLD_PART):
        reason = "The town" + reason[len(_OLD_PART):]
    return reason.split(_MORE)[0]


def warns_of_more(reason: str) -> bool:
    """True when the saved mark says that the request may ask for more."""
    return reason.startswith(_OLD_PART) or _MORE in reason


def _more_words(item: RequestText, text: str, norm: str, lines: Sequence[NotKept]) -> tuple:
    """Words that may ask for records outside the words that the town's list finds.

    The found words are covered and the rest is read again for record kinds, record families and
    asked things. A person decides if they matter: "email me the reports" asks for no emails.
    """
    rest = list(text)
    for line in lines:
        for phrase in line.phrases:
            pattern = _phrase_pattern(phrase)
            for match in pattern.finditer(norm) if pattern is not None else ():
                # One long word, not a gap: the words on both sides must not join.
                rest[match.start():match.end()] = "x" * (match.end() - match.start())
    covered = "".join(rest)
    ask = read_ask(RequestText(item.key, covered, item.received_on))
    words = [found.words for found in (*ask.record_kinds, *ask.families)]
    words += [found for *_, found in match_phrases(
        list(prepare(covered).tokens), covered, asked_index())]
    spans = set()
    for found in words:
        place = re.search(rf"(?<![^\W_]){re.escape(found)}(?![^\W_])", covered)
        if place is not None:
            spans.add(place.span())
    result: dict[str, str] = {}
    for start, end in sorted(spans):
        if not any(a <= start and end <= b and (a, b) != (start, end) for a, b in spans):
            result.setdefault(text[start:end].lower(), text[start:end])
    return tuple(result.values())[:MAX_MORE_WORDS]


def suggest_marks(item: RequestText, not_kept: Sequence[NotKept]) -> list[Mark]:
    """Suggest marks for one request. Input order of the list does not matter."""
    ask = read_ask(item)
    marks: list[Mark] = []
    vague = _too_vague_mark(item, ask)
    if vague is not None:
        marks.append(vague)
    text = item.text or ""
    norm = norm_text(text)
    lines = sorted(not_kept, key=lambda line: (line.label, line.phrases, line.kept_by))
    hits: list[tuple[NotKept, re.Match[str]]] = []
    for line in lines:
        best: re.Match[str] | None = None
        for phrase in sorted(line.phrases):
            pattern = _phrase_pattern(phrase)
            if pattern is None:
                continue
            match = pattern.search(norm)
            if match is not None and (
                best is None or (match.start(), -(match.end() - match.start()))
                < (best.start(), -(best.end() - best.start()))
            ):
                best = match
        if best is None:
            continue
        hits.append((line, best))
    more = _more_words(item, text, norm, lines) if hits else ()
    warning = f"{_MORE}{', '.join(' '.join(words.split()) for words in more)}." if more else ""
    for line, match in hits:
        reason = f"The town does not keep {line.label}. {_kept_sentence(line.label, line.kept_by)}"
        marks.append(Mark(
            "not_kept", reason + warning, text[match.start():match.end()],
            label=line.label, kept_by=line.kept_by, more_words=more,
        ))
    return marks

"""Suggest marks: too vague, or a record kind the town does not keep."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .reading import NotKept, RequestText, read_ask
from .textbase import norm_text


@dataclass(frozen=True)
class Mark:
    kind: str
    reason: str
    words: str
    # Facts for a letter. They come from the town's list and the missing parts, never from a
    # sentence that was saved before.
    label: str = ""
    kept_by: str = ""
    partial: bool = False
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


def _asks_for_more(item: RequestText, text: str, norm: str, lines: Sequence[NotKept]) -> bool:
    """True when the request names records outside the words that the town's list finds.

    The found words are taken out and the rest is read again. A record kind or a record family
    in the rest is something that the town did not say it does not keep.
    """
    rest = list(text)
    for line in lines:
        for phrase in line.phrases:
            pattern = _phrase_pattern(phrase)
            for match in pattern.finditer(norm) if pattern is not None else ():
                rest[match.start():match.end()] = " " * (match.end() - match.start())
    ask = read_ask(RequestText(item.key, "".join(rest), item.received_on))
    return bool(ask.record_kinds or ask.families)


def suggest_marks(item: RequestText, not_kept: Sequence[NotKept]) -> list[Mark]:
    """Suggest marks for one request. Input order of the list does not matter."""
    ask = read_ask(item)
    marks: list[Mark] = []
    vague = _too_vague_mark(item, ask)
    if vague is not None:
        marks.append(vague)
    text = item.text or ""
    norm = norm_text(text)
    own_kinds = {found.value for found in ask.record_kinds}
    lines = sorted(not_kept, key=lambda line: (line.label, line.phrases, line.kept_by))
    hits: list[tuple[NotKept, re.Match[str], set[str]]] = []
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
        phrase_text = text[best.start():best.end()]
        phrase_kinds = {
            found.value
            for found in read_ask(RequestText("_phrase", phrase_text, None)).record_kinds
        }
        hits.append((line, best, phrase_kinds))
    covered = set().union(*(kinds for _, _, kinds in hits)) if hits else set()
    partial = bool(own_kinds - covered) or (
        bool(hits) and _asks_for_more(item, text, norm, lines))
    for line, match, _ in hits:
        who_sentence = _kept_sentence(line.label, line.kept_by)
        if partial:
            reason = (
                f"Only part of this request is not kept: the town does not keep "
                f"{line.label}. {who_sentence}"
            )
        else:
            reason = f"The town does not keep {line.label}. {who_sentence}"
        marks.append(Mark(
            "not_kept", reason, text[match.start():match.end()],
            label=line.label, kept_by=line.kept_by, partial=partial,
        ))
    return marks

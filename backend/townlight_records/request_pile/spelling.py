"""Repair small spelling errors for matching only. The clerk always sees the original text."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from functools import cache

from .textbase import known_vocab, tokenize

SHORTEST = 5
SEEN_OFTEN = 3
LONG = 6
WORD_FORMS = ("ed", "ing", "ly", "er")  # "filed" is a word form, not a slip of "field"


def _cuts(word: str) -> set[str]:
    return {word} | {word[:i] + word[i + 1:] for i in range(len(word))}


def _one_slip(a: str, b: str) -> bool:
    """One letter changed, missing, added, or two neighbours swapped."""
    if len(a) > len(b):
        a, b = b, a
    if len(b) - len(a) > 1:
        return False
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _shelves(words: set[str]) -> dict[str, list[str]]:
    shelves: dict[str, list[str]] = defaultdict(list)
    for word in sorted(words):
        for cut in _cuts(word):
            shelves[cut].append(word)
    return shelves


@cache
def _known_shelves() -> dict[str, list[str]]:
    return _shelves({word for word in known_vocab() if len(word) >= SHORTEST and word.isalpha()})


def _repair(word: str, shelves: dict[str, list[str]], other_letter: bool,
            used: Counter[str]) -> str | None:
    """The only close word. Of two close words, the one that other requests use more.

    With `other_letter` off, one letter may be missing, extra or swapped, but not replaced:
    "story" must not turn into "storm".
    """
    near = {other for cut in _cuts(word) for other in shelves.get(cut, ())
            if other[0] == word[0] and _one_slip(word, other)
            and (other_letter or len(other) != len(word) or sorted(other) == sorted(word))}
    stems: Counter[str] = Counter()
    for other in near:
        stems[other.rstrip("s")] += used[other]
    top = stems.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return min((other for other in near if other.rstrip("s") == top[0][0]),
               key=lambda other: (-used[other], abs(len(other) - len(word)), other))


def repair_texts(texts: Sequence[str]) -> list[str]:
    """Texts with slips repaired. A word somebody writes with a capital is a name and stays."""
    parsed = [tokenize(text) for text in texts]
    capital: Counter[str] = Counter()
    used = Counter(tok for tokens in parsed for tok, _start, _end in tokens)
    for text, tokens in zip(texts, parsed, strict=True):
        capital.update({tok for tok, start, _end in tokens if text[start].isupper()})
    vocab = known_vocab()
    names = _shelves({word for word, count in capital.items()
                      if count >= SEEN_OFTEN and len(word) >= SHORTEST and word.isalpha()
                      and word not in vocab})
    fixes: dict[str, str | None] = {}
    out = []
    for text, tokens in zip(texts, parsed, strict=True):
        parts, last = [], 0
        for tok, start, end in tokens:
            if len(tok) < SHORTEST or not tok.isalpha() or tok in vocab or text[start].isupper():
                continue
            if tok not in fixes:
                fixes[tok] = None if capital[tok] or tok.endswith(WORD_FORMS) else (
                    _repair(tok, _known_shelves(), False, used)
                    or _repair(tok, names, len(tok) >= LONG, used))
            if fixes[tok]:
                parts += [text[last:start], fixes[tok]]
                last = end
        out.append("".join(parts) + text[last:] if parts else text)
    return out

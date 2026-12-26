"""Repair small spelling errors for matching only. The clerk always sees the original text."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from functools import cache

from .steps import step
from .textbase import known_vocab, load_json, tokenize

SHORTEST = 5
LONGEST = 40  # No word of a language is longer, and each letter costs one more try.
SEEN_OFTEN = 3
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


@cache
def _street_words() -> frozenset[str]:
    raw = load_json("street_types.json")["street_types"]
    return frozenset(name for names in raw.values() for name in names)


def _repair(word: str, shelves: dict[str, list[str]], used: Counter[str]) -> str | None:
    """The only close word. Of two close words, the one that other requests use more.

    One letter may be missing, extra or swapped, but not replaced: "story" must not turn
    into "storm", and Burton Lane must not turn into Barton Lane.
    """
    near = {other for cut in _cuts(word) for other in shelves.get(cut, ())
            if other[0] == word[0] and _one_slip(word, other)
            and (len(other) != len(word) or sorted(other) == sorted(word))}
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
    parsed = []
    for text in texts:
        step()
        parsed.append(tokenize(text))
    capital: Counter[str] = Counter()
    used = Counter(tok for tokens in parsed for tok, _start, _end in tokens)
    for text, tokens in zip(texts, parsed, strict=True):
        capital.update({tok for tok, start, _end in tokens if text[start].isupper()})
    vocab = known_vocab()
    names = _shelves({word for word, count in capital.items()
                      if count >= SEEN_OFTEN and SHORTEST <= len(word) <= LONGEST and word.isalpha()
                      and word not in vocab})
    fixes: dict[str, str | None] = {}
    plain: set[str] = set()
    streets = _street_words()
    out = []
    for text, tokens in zip(texts, parsed, strict=True):
        step()
        parts, last = [], 0
        for place, (tok, start, end) in enumerate(tokens):
            if not SHORTEST <= len(tok) <= LONGEST or not tok.isalpha() or tok in vocab or text[start].isupper():
                continue
            if tok not in fixes:
                fixes[tok] = None if capital[tok] or tok.endswith(WORD_FORMS) else (
                    _repair(tok, _known_shelves(), used)
                    or _repair(tok, names, used))
                if fixes[tok] and fixes[tok] in vocab:
                    plain.add(tok)
            # Baron Lane and Barton Lane can both be real, so a street name stays as it is.
            before = tokens[place - 1][0] if place else ""
            after = tokens[place + 1][0] if place + 1 < len(tokens) else ""
            if tok not in plain and (before.isdigit() or after in streets):
                continue
            if fixes[tok]:
                parts += [text[last:start], fixes[tok]]
                last = end
        out.append("".join(parts) + text[last:] if parts else text)
    return out

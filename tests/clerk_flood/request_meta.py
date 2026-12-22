# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Shared helpers: thing aliases, clue resolution and request-text normalization."""

from __future__ import annotations

import re

MEETING_KINDS = {
    "council_minutes", "council_agenda", "council_packet",
    "board_minutes", "board_agenda", "board_packet",
    "selectboard_minutes", "selectboard_agenda",
    "town_meeting_minutes", "town_meeting_warrant",
}

REF_KEY_BY_POOL = {
    "address": "address", "incident": "incident", "account": "account",
    "vendor": "vendor", "project": "project", "person": "name", "case": "case",
    "year_range": None,
}

WATERMARK = "TOWNLIGHT SYNTHETIC TEST DATA \u2014 NOT A REAL MUNICIPAL RECORD"


def collapse_lower(text: str) -> str:
    return " ".join(str(text).split()).lower()


def project_aliases(name: str) -> list[str]:
    low = collapse_lower(name)
    aliases = {low}
    if " on " in low:
        before, street = low.rsplit(" on ", 1)
        aliases.add(f"{street} {before}")
    return sorted(aliases, key=lambda s: (-len(s), s))


def thing_aliases(ref_pool: str, value: str | None, world: dict) -> list[str]:
    if not value:
        return []
    aliases = {collapse_lower(value)}
    if ref_pool == "project":
        aliases.update(project_aliases(value))
        for proj in world.get("projects", []):
            if proj.get("name") == value and proj.get("street"):
                aliases.add(collapse_lower(proj["street"]))
    return sorted(aliases, key=lambda s: (-len(s), s))


def text_has_thing(text: str, ref_pool: str, value: str | None, world: dict) -> bool:
    if value is None:
        return True
    low = collapse_lower(text)
    return any(alias in low for alias in thing_aliases(ref_pool, value, world))


def doc_matches_thing(doc: dict, doc_text: str, ref_pool: str, value: str | None,
                      world: dict, asks: list[str], all_records: bool = False) -> bool:
    if value is None or ref_pool == "year_range":
        return True
    refs = doc.get("world_refs") or {}
    if refs.get(ref_pool) == value:
        return True
    if not text_has_thing(doc_text, ref_pool, value, world):
        return False
    if all_records:
        return True
    return bool(doc.get("kind") in MEETING_KINDS and any(k in MEETING_KINDS for k in asks))


def _project_named(clue: str, world: dict) -> list[str]:
    low = collapse_lower(clue)
    strict = []
    street_hits = []
    for proj in world.get("projects", []):
        name = proj.get("name", "")
        if any(alias in low for alias in project_aliases(name)):
            strict.append(name)
        elif proj.get("street") and collapse_lower(proj["street"]) in low:
            street_hits.append(name)
    return strict or street_hits


def resolve_thing_clue(clue: str | None, ref_pool: str, world: dict) -> list[str]:
    """World thing values that a clue phrase points to."""
    if not clue or ref_pool == "year_range":
        return []
    low = collapse_lower(clue)
    out: list[str] = []
    if ref_pool == "project":
        return _project_named(low, world)
    if ref_pool == "address":
        strict = []
        soft = []

        def contains_token(hay: str, needle: str) -> bool:
            if not needle:
                return False
            return re.search(r"(?<![a-z0-9-])" + re.escape(needle) + r"(?![a-z0-9-])", hay) is not None

        for addr in world.get("addresses", []):
            street = " ".join(addr.get("address", "").split()[1:])
            if (contains_token(low, collapse_lower(addr.get("address", "")))
                    or (addr.get("parcel") and contains_token(low, collapse_lower(addr["parcel"])))):
                strict.append(addr["address"])
            elif (addr.get("owner") and collapse_lower(addr["owner"]) in low
                    and street and collapse_lower(street) in low):
                soft.append(addr["address"])
        return strict or soft
    if ref_pool == "incident":
        for inc in world.get("incidents", []):
            number = collapse_lower(inc.get("number", ""))
            loc = collapse_lower(inc.get("location", ""))
            day = str(inc.get("date", ""))
            typ = collapse_lower(inc.get("type", ""))
            first = typ.split()[0] if typ.split() else ""
            if number and number in low or loc and loc in low and day and day in low and first and first in low:
                out.append(inc["number"])
        return out
    if ref_pool == "account":
        for acct in world.get("utility_accounts", []):
            number = collapse_lower(acct.get("number", ""))
            if number and number in low or (collapse_lower(acct.get("address", "")) in low
                  and collapse_lower(acct.get("holder", "")) in low):
                out.append(acct["number"])
        return out
    if ref_pool == "vendor":
        for vendor in world.get("vendors", []):
            name = collapse_lower(vendor.get("name", ""))
            if name and name in low:
                out.append(vendor["name"])
        return out
    if ref_pool == "case":
        for case in world.get("cases", []):
            number = collapse_lower(case.get("number", ""))
            if number and number in low or (collapse_lower(case.get("address", "")) in low
                  and str(case.get("opened", "")) in low):
                out.append(case["number"])
        return out
    if ref_pool == "person":
        for name in world.get("pools", {}).get("person", []) or world.get("person_pool", []):
            if collapse_lower(name) in low:
                out.append(name)
        return out
    return out


def find_exact_substring(body: str, phrase: str) -> str | None:
    """Find phrase in body ignoring whitespace differences; return the exact text."""
    if not phrase:
        return None
    words = phrase.split()
    if not words:
        return None
    pattern = r"\s+".join(re.escape(word) for word in words)
    match = re.search(pattern, body, flags=re.IGNORECASE)
    return match.group(0) if match else None


def find_thing_clue(body: str, ref_pool: str, value: str | None, world: dict,
                    phrases: list[str]) -> str | None:
    if value is None or ref_pool == "year_range":
        return None
    candidates = sorted({p for p in phrases if p}, key=lambda s: (-len(s), s))
    for phrase in candidates:
        exact = find_exact_substring(body, phrase)
        if not exact:
            continue
        matches = resolve_thing_clue(exact, ref_pool, world)
        if matches == [value]:
            return exact
    for alias in thing_aliases(ref_pool, value, world):
        exact = find_exact_substring(body, alias)
        if not exact:
            continue
        if resolve_thing_clue(exact, ref_pool, world) == [value]:
            return exact
    return None


_GREETING_RE = re.compile(
    r"^\s*(?:"
    r"(?:hi|hello|hey|greetings)\b[,!:\s]*"
    r"|(?:dear)\b[^\n,:.!?]{0,80}[,:]?\s*"
    r"|(?:good\s+(?:morning|afternoon|evening))\b[,!:\s]*"
    r"|to\s+whom\s+it\s+may\s+concern\b[,!:\s]*"
    r"|to\s+(?:the|both)\s+[^\n:]{1,80}:\s*"
    r"|members\s+of\s+[^\n:]{1,80}:\s*"
    r"|office\s+of\s+[^\n:]{1,80}:\s*"
    r")",
    re.IGNORECASE,
)


def normalize_request_text(text: str) -> str:
    """Subject and greeting block left out, whitespace collapsed, lower case."""
    lines = [line for line in str(text).splitlines() if WATERMARK not in line]
    body = "\n".join(lines).strip()
    while True:
        match = _GREETING_RE.match(body)
        if not match or not match.group(0):
            break
        body = body[match.end():].lstrip()
    return collapse_lower(body)

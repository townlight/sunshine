"""Read what an open-records request asks for. Text is data, never an instruction."""
import calendar
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from pathlib import Path

_WORDS_DIR = Path(__file__).with_name("words")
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
class Found:
    value: str
    words: str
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
@dataclass(frozen=True)
class _Cand:
    t0: int
    t1: int
    start: date | None
    end: date | None
    kind: str
    prio: int
    explicit: bool
@cache
def _load_json(name: str) -> dict:
    return json.loads((_WORDS_DIR / name).read_text(encoding="utf-8"))
def _base_char(ch: str) -> str:
    low = ch.lower()
    if low.isascii():
        return low
    for c in unicodedata.normalize("NFKD", low):
        if not unicodedata.combining(c):
            return c
    return low
def _norm_text(text: str) -> str:
    return "".join(_base_char(c) for c in text)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
def _tokenize(text: str) -> list[tuple[str, int, int]]:
    norm = _norm_text(text)
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(norm)]
def _norm_phrase(text: str) -> tuple[str, ...]:
    return tuple(m.group(0) for m in _TOKEN_RE.finditer(_norm_text(text)))
def _build_index(mapping: dict[str, list[str]]) -> dict:
    index: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for canonical, aliases in mapping.items():
        for alias in aliases:
            parts = _norm_phrase(alias)
            if parts:
                index.setdefault(parts[0], []).append((parts, canonical))
    for entries in index.values():
        entries.sort(key=lambda item: (-len(item[0]), item[1]))
    return index
@cache
def _record_data() -> tuple[dict, set[str], set[str]]:
    raw = _load_json("record_kinds.json")
    return _build_index(raw["record_kinds"]), set(raw["permit_modifiers"]), set(raw["permit_heads"])
@cache
def _board_index() -> dict:
    return _build_index(_load_json("boards.json")["boards"])
@cache
def _street_data() -> tuple[dict[str, str], set[str], set[str]]:
    raw = _load_json("street_types.json")
    aliases = {tok: canon for canon, names in raw["street_types"].items()
               for name in names for tok in _norm_phrase(name)}
    return aliases, set(raw["type_first_words"]), set(raw["street_prepositions"])
@cache
def _project_words() -> tuple[set[str], set[str]]:
    raw = _load_json("project_words.json")
    return set(raw["project_words"]), set(raw["connectors"])
@cache
def _forbidden_tokens() -> frozenset[str]:
    common, months = _load_json("common_words.json"), _load_json("months.json")
    streets, type_first, _ = _street_data()
    proj_words, proj_conn = _project_words()
    boards, rec_raw = _load_json("boards.json")["boards"], _load_json("record_kinds.json")
    words: set[str] = set()
    for key in ("stop_words", "generic_record_words", "capitalized_noise_words",
                "business_words", "legal_suffixes", "connector_words", "name_context_words"):
        words.update(common.get(key, []))
    for aliases in list(rec_raw["record_kinds"].values()) + list(boards.values()):
        for alias in aliases:
            words.update(_norm_phrase(alias))
    words.update(rec_raw["permit_modifiers"] + rec_raw["permit_heads"])
    words.update(proj_words | proj_conn | set(streets) | type_first)
    words.update(set(months["months"]) | set(months["ambiguous_month_words"]))
    for key in ("seasons", "ordinal_words", "count_words"):
        words.update(months[key])
    for key in ("range_words", "from_words", "through_words", "half_words", "quarter_words",
                "month_words", "year_words", "week_words", "day_words"):
        words.update(months[key])
    words.update({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
                  "lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"})
    return frozenset(words)
def _is_cap(tok: tuple[str, int, int], original: str) -> bool:
    return tok[1] < len(original) and original[tok[1]].isupper()
def _gap(original: str, a: tuple[str, int, int], b: tuple[str, int, int]) -> str:
    return original[a[2]:b[1]]
def _match_phrases(tokens: list[tuple[str, int, int]], original: str, index: dict,
                   blocked: set[int] | None = None) -> list[tuple[int, int, str, str]]:
    matches: list[tuple[int, int, str, str]] = []
    covered: set[int] = set(blocked or ())
    n, i = len(tokens), 0
    while i < n:
        if i not in covered:
            best: tuple[int, str] | None = None
            for parts, canonical in index.get(tokens[i][0], ()):
                length = len(parts)
                if (i + length <= n and not any((i + k) in covered for k in range(length))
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
def _extract_records(tokens: list[tuple[str, int, int]], original: str,
                     blocked: set[int]) -> tuple[tuple[Found, ...], set[int]]:
    index, modifiers, heads = _record_data()
    n, i = len(tokens), 0
    covered: set[int] = set(blocked)
    finds: list[tuple[int, int, str, str]] = []
    while i < n:
        if tokens[i][0] in modifiers:
            mod_positions, j = [i], i + 1
            while j < n:
                k = j + 1 if tokens[j][0] in ("and", "y") else j
                if k < n and tokens[k][0] in modifiers:
                    mod_positions.append(k)
                    j = k + 1
                    continue
                break
            if j < n and tokens[j][0] in heads:
                start, end = mod_positions[0], j
                phrase = original[tokens[start][1]:tokens[end][2]]
                finds.extend((start, end, f"{tokens[mp][0]} permit", phrase) for mp in mod_positions)
                covered.update(range(start, end + 1))
                i = end + 1
                continue
        i += 1
    finds.extend(_match_phrases(tokens, original, index, covered))
    by_canon: dict[str, Found] = {}
    for start, end, canonical, words in sorted(finds, key=lambda m: (m[0], m[1], m[2])):
        by_canon.setdefault(canonical, Found(canonical, words))
    return tuple(sorted(by_canon.values(), key=lambda f: (f.value, f.words))), covered
_CASE_CODE_RE = re.compile(r"\b[A-Za-z]{1,4}-\d{2,}(?:-[A-Za-z0-9]+)?\b")
_CASE_KEYWORD_RE = re.compile(
    r"\b(?:parcel|parcela|case|caso|permit|permiso|application|solicitud|file|expediente"
    r"|license|licencia)\b\s*(?:number|num\.?|no\.?|nro\.?|#)?\s*([A-Za-z]{0,4}-?\d[\dA-Za-z-]*)",
    re.IGNORECASE)
def _extract_cases(text: str, tokens: list[tuple[str, int, int]]) -> tuple[tuple[Found, ...], set[int]]:
    found: dict[str, Found] = {}
    spans: list[tuple[int, int]] = []
    for regex in (_CASE_CODE_RE, _CASE_KEYWORD_RE):
        for match in regex.finditer(text):
            value = match.group(match.lastindex or 0).upper().rstrip("-")
            if value:
                spans.append((match.start(), match.end()) if regex is _CASE_CODE_RE
                             else (match.start(1), match.end(1)))
                found.setdefault(value, Found(value, match.group(0).strip()))
    covered = {idx for idx, tok in enumerate(tokens)
               if any(tok[1] < e and tok[2] > s for s, e in spans)}
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered
def _extract_addresses(tokens: list[tuple[str, int, int]],
                       original: str) -> tuple[tuple[Found, ...], set[int]]:
    types, type_first, _ = _street_data()
    stop = set(_load_json("common_words.json")["stop_words"])
    stop |= {"for", "covering", "during", "from", "through", "to", "until", "on", "about",
             "the", "all", "any", "please", "send", "records", "record"}
    n, i, found, covered = len(tokens), 0, {}, set()
    while i < n:
        tok = tokens[i][0]
        if tok.isdigit() and 1 <= len(tok) <= 5:
            j, type_idx = i + 1, None
            while j < n and j <= i + 4:
                if tokens[j][0] in stop and type_idx is None:
                    break
                if tokens[j][0] in types:
                    type_idx = j
                elif type_idx is not None:
                    break
                j += 1
            if type_idx is not None:
                value = " ".join(tokens[k][0] for k in range(i, type_idx + 1))
                found.setdefault(value, Found(value, original[tokens[i][1]:tokens[type_idx][2]]))
                covered.update(range(i, type_idx + 1))
                i = type_idx + 1
                continue
        i += 1
    for i in range(n):  # Spanish style: Calle Mayor 12
        if tokens[i][0] in type_first:
            j = i + 1
            while (j < n and j <= i + 2 and _is_cap(tokens[j], original)
                   and tokens[j][0] not in stop):
                j += 1
            end = j if (j < n and tokens[j][0].isdigit() and len(tokens[j][0]) <= 5) else j - 1
            span = list(range(i, end + 1)) if end > i else []
            if span and not any(x in covered for x in span):
                value = " ".join(tokens[x][0] for x in span)
                found.setdefault(value, Found(value, original[tokens[i][1]:tokens[end][2]]))
                covered.update(span)
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), covered
def _extract_streets(tokens: list[tuple[str, int, int]], original: str,
                     address_tokens: set[int]) -> tuple[tuple[Found, ...], set[int]]:
    types, _, preps = _street_data()
    stop = set(_forbidden_tokens())
    n, found, used = len(tokens), {}, set()
    for j in range(n):
        if tokens[j][0] not in types or j in address_tokens:
            continue
        back, k = [], j - 1
        while k >= 0 and len(back) < 3 and _is_cap(tokens[k], original):
            if tokens[k][0].isdigit() or (tokens[k][0] in stop and tokens[k][0] not in types):
                break
            back.append(k)
            k -= 1
        if not back or any(x in address_tokens for x in range(min(back), j + 1)):
            continue
        start = min(back)
        if tokens[start][0] in stop:
            continue
        value = " ".join(tokens[x][0] for x in range(start, j + 1))
        found.setdefault(value, Found(value, original[tokens[start][1]:tokens[j][2]]))
        used.update(range(start, j + 1))
    for i, tok in enumerate(tokens):  # a bare name after on/along/near/at/off
        if tok[0] not in preps or i + 1 >= n or i + 1 in used or i + 1 in address_tokens:
            continue
        nxt = tokens[i + 1]
        if (not _is_cap(nxt, original) or not nxt[0].isalpha() or len(nxt[0]) < 3
                or nxt[0] in stop or nxt[0] in types
                or (i + 2 < n and tokens[i + 2][0] in types)):
            continue
        found.setdefault(nxt[0], Found(nxt[0], original[nxt[1]:nxt[2]]))
        used.add(i + 1)
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), used
def _capitalized_runs(tokens: list[tuple[str, int, int]], original: str) -> list[list[int]]:
    connectors = set(_load_json("common_words.json")["connector_words"])
    runs, n, i = [], len(tokens), 0
    while i < n:
        if not _is_cap(tokens[i], original):
            i += 1
            continue
        run, j = [i], i + 1
        while j < n:
            prev = tokens[run[-1]]
            gap = _gap(original, prev, tokens[j])
            if (any(ch in gap for ch in ".!?;:\n")
                    and not (len(prev[0]) == 1 and _is_cap(prev, original))):
                break
            if _is_cap(tokens[j], original):
                run.append(j)
                j += 1
            elif tokens[j][0] in connectors and j + 1 < n and _is_cap(tokens[j + 1], original):
                run.extend([j, j + 1])
                j += 2
            else:
                break
        runs.append(run)
        i = j
    return runs
def _extract_projects(tokens: list[tuple[str, int, int]],
                      original: str) -> tuple[tuple[Found, ...], set[int]]:
    proj_words, connectors = _project_words()
    noise = set(_load_json("common_words.json")["capitalized_noise_words"]) - {
        "town", "public", "annual", "special", "meeting", "record", "records"}
    found, used = {}, set()
    for run in _capitalized_runs(tokens, original):
        meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
        while meaningful and tokens[meaningful[0]][0] in noise:
            meaningful.pop(0)
        if not meaningful or tokens[meaningful[-1]][0] not in proj_words:
            continue
        start, end = meaningful[0], meaningful[-1]
        value = " ".join(tokens[x][0] for x in range(start, end + 1)
                         if tokens[x][0] not in connectors)
        found.setdefault(value, Found(value, original[tokens[start][1]:tokens[end][2]]))
        used.update(range(start, end + 1))
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), used
def _extract_names(tokens: list[tuple[str, int, int]], original: str, skip: set[int],
                   board_tokens: set[int]) -> tuple[tuple[Found, ...], set[int]]:
    common = _load_json("common_words.json")
    noise = set(common["capitalized_noise_words"]) | set(common["stop_words"])
    noise |= {"payments", "payment", "invoices", "invoice", "emails", "email",
              "contracts", "contract", "correspondence", "from", "to", "between"}
    business, legal = set(common["business_words"]), set(common["legal_suffixes"])
    connectors, forbidden = set(common["connector_words"]), _forbidden_tokens()
    found, used = {}, set()
    def add_name(run: list[int], require_clean: bool) -> None:
        meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
        while meaningful and tokens[meaningful[0]][0] in noise:
            tok0 = tokens[meaningful[0]]
            if len(tok0[0]) == 1 and _is_cap(tok0, original):
                break
            meaningful.pop(0)
        if not meaningful or any(idx in skip or idx in board_tokens for idx in meaningful):
            return
        if require_clean and any(len(tokens[idx][0]) >= 2 and tokens[idx][0] in forbidden
                                 for idx in meaningful):
            return
        start, end = meaningful[0], meaningful[-1]
        parts = [tokens[idx][0] for idx in meaningful]
        while len(parts) > 1 and parts[-1] in legal:
            parts.pop()
        value = " ".join(parts)
        if value:
            found.setdefault(value, Found(value, original[tokens[start][1]:tokens[end][2]]))
            used.update(range(start, end + 1))
    for run in _capitalized_runs(tokens, original):
        meaningful = [idx for idx in run if tokens[idx][0] not in connectors]
        if not meaningful:
            continue
        if (tokens[meaningful[-1]][0] in business
                and not any(idx in board_tokens for idx in meaningful)):
            add_name(run, require_clean=False)
            continue
        initials = [idx for idx in meaningful if len(tokens[idx][0]) == 1
                    and _is_cap(tokens[idx], original)]
        if len(initials) >= 2 and any(len(tokens[idx][0]) >= 2 for idx in meaningful):
            add_name(run, require_clean=True)
            continue
    return tuple(sorted(found.values(), key=lambda f: (f.value, f.words))), used
def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
def _month_days(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]
def _sub_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    month += 1
    return date(year, month, min(day.day, _month_days(year, month)))
def _extract_period(tokens: list[tuple[str, int, int]], original: str,
                    received_on: date | None,
                    skip: set[int]) -> tuple[date | None, date | None, str]:
    md = _load_json("months.json")
    month_map, ambiguous = md["months"], set(md["ambiguous_month_words"])
    range_words, through_words = set(md["range_words"]), set(md["through_words"])
    from_words, ordinals = set(md["from_words"]), md["ordinal_words"]
    half_words = set(md["half_words"])
    count_words, week_words = md["count_words"], set(md["week_words"])
    day_words = set(md["day_words"])
    w, norm, n = [t[0] for t in tokens], _norm_text(original), len(tokens)
    cands: list[_Cand] = []
    def is_year(s: str) -> bool:
        return len(s) == 4 and s.isdigit() and 1800 <= int(s) <= 2099
    def mon(i: int) -> int | None:
        if i >= n or w[i] not in month_map:
            return None
        if w[i] in ambiguous and not _is_cap(tokens[i], original):
            return None
        return month_map[w[i]]
    def add(t0: int, t1: int, start: date | None, end: date | None, kind: str,
            prio: int = 0, explicit: bool = True) -> None:
        bad = start is not None and end is not None and start > end
        if (start is not None or end is not None) and not bad:
            cands.append(_Cand(t0, t1, start, end, kind, prio, explicit))
    def mprefix(i: int) -> int:
        if i >= 2 and w[i - 2] in ("month", "mes") and w[i - 1] in ("of", "de", "del"):
            i -= 2
            if i >= 1 and w[i - 1] in ("the", "el"):
                i -= 1
        elif i >= 1 and w[i - 1] in ("month", "mes"):
            i -= 1
        return i
    def munit(i: int) -> tuple[int, int | None, int | None, int] | None:
        m = mon(i)
        if m is None:
            return None
        k, day, year = i + 1, None, None
        if k < n and re.fullmatch(r"\d{1,2}", w[k]) and 1 <= int(w[k]) <= 31:
            day, k = int(w[k]), k + 1
        if k < n and w[k] in ("of", "de", "del"):
            k += 1
        if k < n and is_year(w[k]):
            year, k = int(w[k]), k + 1
        return m, day, year, k
    def fyear(k: int) -> tuple[int | None, int]:
        for _ in range(5):
            if k >= n:
                break
            if is_year(w[k]):
                return int(w[k]), k
            if w[k] not in ("of", "de", "del", "the", "year", "ano", "anio", "el"):
                break
            k += 1
        return None, k
    for i in range(n):
        if i in skip:
            continue
        u1 = munit(i) if mon(i) is not None else None
        if u1 is not None:
            m1, d1, y1, k1 = u1
            j, connected = k1, False
            if j < n and w[j] in range_words:
                connected, j = True, j + 1
            elif j < n and mon(j) is not None:
                connected = _gap(original, tokens[k1 - 1], tokens[j]).strip() in (
                    "-", "\u2013", "\u2014", "/")
            elif j < n and w[j] in ("and", "y") and i > 0 and w[i - 1] == "between":
                connected, j = True, j + 1
            u2 = munit(j) if connected and j < n and mon(j) is not None else None
            if u2 is not None and (y1 is not None or u2[2] is not None):
                m2, d2, y2, k2 = u2
                if y1 is not None and y2 is not None:
                    sy, ey = y1, y2
                elif y2 is not None:
                    sy, ey = (y2 if m1 <= m2 else y2 - 1), y2
                else:
                    sy, ey = y1, (y1 if m1 <= m2 else y1 + 1)
                sd, ed = _safe_date(sy, m1, d1 or 1), _safe_date(ey, m2, d2 or _month_days(ey, m2))
                if sd is not None and ed is not None and sd <= ed:
                    t0 = i - 1 if i > 0 and w[i - 1] in (
                        "from", "since", "between", "de", "del", "desde") else i
                    add(t0, k2, sd, ed, "range", 100)
            if mon(i) is not None:
                k, day = i + 1, None
                if k < n and re.fullmatch(r"\d{1,2}", w[k]) and 1 <= int(w[k]) <= 31:
                    day, k = int(w[k]), k + 1
                if k < n and w[k] in ("of", "de", "del"):
                    k += 1
                if k < n and is_year(w[k]):
                    m, year = mon(i), int(w[k])
                    if day is not None:
                        dd = _safe_date(year, m, day)
                        if dd is not None:
                            add(mprefix(i), k + 1, dd, dd, "date", 85)
                    elif m is not None:
                        add(mprefix(i), k + 1, date(year, m, 1),
                            date(year, m, _month_days(year, m)), "month", 85)
        tok = w[i]
        if tok in ordinals:
            value = ordinals[tok]
            half = 1 if value == 1 else 2 if value in (2, -1) else None
            is_half = i + 1 < n and w[i + 1] in half_words
            is_six = (i + 2 < n and w[i + 1] in ("six", "seis")
                      and w[i + 2] in ("months", "month", "meses", "mes"))
            if is_half or is_six:
                year, y_idx = fyear(i + 2 if is_half else i + 3)
                t0 = i - 1 if i > 0 and w[i - 1] == "the" else i
                if year is not None and half is not None:
                    add(t0, y_idx + 1, date(year, 1 if half == 1 else 7, 1),
                        date(year, 6 if half == 1 else 12, 30 if half == 1 else 31), "half", 95)
        if is_year(tok) and i + 1 < n and i + 1 not in skip:
            j, second, t1 = i + 1, None, i + 2
            if is_year(w[j]):
                if _gap(original, tokens[i], tokens[j]).strip() in ("-", "\u2013", "\u2014", "/"):
                    second = int(w[j])
            elif (w[j] in range_words or (w[j] in ("and", "y") and i > 0
                  and w[i - 1] == "between")) and j + 1 < n and is_year(w[j + 1]):
                second, t1 = int(w[j + 1]), j + 2
            if second is not None and int(tok) <= second:
                t0 = i - 1 if i > 0 and w[i - 1] in ("from", "between", "since") else i
                add(t0, t1, date(int(tok), 1, 1), date(second, 12, 31), "range", 90)
        if is_year(tok):
            year, t0 = int(tok), i
            if i >= 2 and w[i - 2] == "calendar" and w[i - 1] == "year":
                t0 = i - 2
            elif i >= 1 and w[i - 1] in ("year", "ano", "anio"):
                t0 = i - 1
                if t0 >= 1 and w[t0 - 1] in ("the", "el"):
                    t0 -= 1
            elif i >= 2 and w[i - 2] == "all" and w[i - 1] == "of":
                t0 = i - 2
            elif i >= 3 and w[i - 3] == "all" and w[i - 2] == "of" and w[i - 1] == "the":
                t0 = i - 3
            add(t0, i + 1, date(year, 1, 1), date(year, 12, 31), "year", 40)
    if received_on is not None:
        rec = received_on
        def month_range(offset: int) -> tuple[date, date]:
            year, month = divmod(rec.year * 12 + rec.month - 1 + offset, 12)
            month += 1
            return date(year, month, 1), date(year, month, _month_days(year, month))
        for i in range(n):
            if i in skip:
                continue
            tok = w[i]
            if tok in ("this", "last", "next") and i + 1 < n:
                nxt, offset = w[i + 1], {"last": -1, "this": 0, "next": 1}[tok]
                pair = None
                if nxt in ("month", "months", "mes", "meses"):
                    pair = month_range(offset)
                elif nxt in ("year", "years", "ano", "anos", "anio", "anios"):
                    year = rec.year + offset
                    pair = (date(year, 1, 1), date(year, 12, 31))
                elif nxt in week_words:
                    monday = rec - timedelta(days=rec.weekday()) + timedelta(weeks=offset)
                    pair = (monday, monday + timedelta(days=6))
                if pair is not None:
                    add(i, i + 2, pair[0], pair[1], "relative", 30, explicit=False)
            if tok in ("past", "previous", "last", "ultimos", "ultimas"):
                k, count = i + 1, None
                if k < n and re.fullmatch(r"\d{1,2}", w[k]) and int(w[k]) > 0:
                    count, k = int(w[k]), k + 1
                elif k < n and w[k] in count_words:
                    count, k = count_words[w[k]], k + 1
                if count is not None and k < n and w[k] in ("of", "de"):
                    k += 1
                unit = None
                if k < n:
                    unit = ("year" if w[k] in ("year", "years", "ano", "anos", "anio", "anios")
                            else "month" if w[k] in ("month", "months", "mes", "meses")
                            else "week" if w[k] in week_words
                            else "day" if w[k] in day_words else None)
                if unit is not None:
                    if count is None:
                        if tok not in ("past", "previous"):
                            continue
                        count = 1
                    if unit == "year":
                        year = rec.year - count
                        sd = date(year, rec.month, min(rec.day, _month_days(year, rec.month)))
                    elif unit == "month":
                        sd = _sub_months(rec, count)
                    elif unit == "week":
                        sd = rec - timedelta(weeks=count)
                    else:
                        sd = rec - timedelta(days=count)
                    t0 = i - 1 if i > 0 and w[i - 1] in ("the", "over", "los", "las") else i
                    add(t0, k + 1, sd, rec, "relative", 35, explicit=False)
    for base in cands[:]:  # "through December 31, 2002", "since 2020", "from 2020"
        if base.kind not in ("year", "month", "date"):
            continue
        p = base.t0 - 1
        if p < 0:
            continue
        if w[p] in through_words or (w[p] == "to" and p > 0 and w[p - 1] == "up"):
            add(p - 1 if w[p] == "to" else p, base.t1, None, base.end, "partial", 110)
        elif w[p] in from_words or w[p] == "after":
            add(p, base.t1, base.start, None, "partial", 110)
    if not cands:
        return None, None, ""
    ordered = sorted(cands, key=lambda c: (-(c.t1 - c.t0), -c.prio, c.t0, c.kind))
    selected: list[_Cand] = []
    occupied: set[int] = set()
    for cand in ordered:
        span = set(range(cand.t0, cand.t1))
        if not span & occupied:
            selected.append(cand)
            occupied.update(span)
    selected.sort(key=lambda c: (c.t0, c.t1))
    old_cue = re.compile(
        r"(?:instead of|rather than|no longer|previously|originally|changed from|old period|"
        r"not|earlier(?: request| letter)?(?: for| was| asked for)?|"
        r"previous(?: request| letter)?(?: for)?|original(?: request| letter)?(?: for)?)\s*$")
    filtered = [c for c in selected
                if not old_cue.search(norm[max(0, tokens[c.t0][1] - 45):tokens[c.t0][1]])]
    filtered = filtered or selected
    if any(c.explicit for c in filtered) and any(not c.explicit for c in filtered):
        filtered = [c for c in filtered if c.explicit]
    chosen = filtered[-1]
    return (chosen.start, chosen.end,
            original[tokens[chosen.t0][1]:tokens[chosen.t1 - 1][2]])
def read_ask(item: RequestText) -> Ask:
    """Read the record kinds, named things and period in one request."""
    text = item.text or ""
    tokens = _tokenize(text)
    cases, case_tokens = _extract_cases(text, tokens)
    addresses, address_tokens = _extract_addresses(tokens, text)
    streets, street_tokens = _extract_streets(tokens, text, address_tokens)
    projects, project_tokens = _extract_projects(tokens, text)
    board_matches = _match_phrases(tokens, text, _board_index())
    boards = tuple(sorted({m[2]: Found(m[2], m[3]) for m in board_matches}.values(),
                          key=lambda f: (f.value, f.words)))
    board_tokens = {k for start, end, _, _ in board_matches for k in range(start, end)}
    people, name_tokens = _extract_names(
        tokens, text, address_tokens | street_tokens | project_tokens | case_tokens, board_tokens)
    records, _ = _extract_records(tokens, text, name_tokens)
    pstart, pend, pwords = _extract_period(
        tokens, text, item.received_on, address_tokens | case_tokens | project_tokens)
    return Ask(records, addresses, streets, projects, cases, people, boards, pstart, pend, pwords)

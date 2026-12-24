"""Read a period from request text: years, months, quarters, fiscal years and ranges."""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

from .period_forms import whole_forms
from .textbase import gap, is_cap, load_json, norm_text


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date | None
    words: str
    used: frozenset[int]
    date_tokens: frozenset[int]
    kind: str = ""
    joined: frozenset[tuple[date | None, date | None]] = frozenset()


@dataclass(frozen=True)
class _Cand:
    t0: int
    t1: int
    start: date | None
    end: date | None
    kind: str
    prio: int
    explicit: bool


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


def _month_span(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, _month_days(year, month))


def _quarter_span(year: int, quarter: int) -> tuple[date, date]:
    start_month = 3 * (quarter - 1) + 1
    end_month = start_month + 2
    return date(year, start_month, 1), date(year, end_month, _month_days(year, end_month))


def _fiscal_span(start_year: int) -> tuple[date, date]:
    return date(start_year, 7, 1), date(start_year + 1, 6, 30)


_AND_WORDS = frozenset({"and", "or", "also", "plus", "y", "o", "e"})
_OLD_CUE = re.compile(
    r"(?:instead of|rather than|no longer|previously|originally|changed from|old period|"
    r"not|earlier(?: request| letter)?(?: for| was| asked for)?|"
    r"previous(?: request| letter)?(?: for)?|original(?: request| letter)?(?: for)?)\s*$")


def extract_period(
    tokens: list[tuple[str, int, int]],
    original: str,
    received_on: date | None,
) -> Period:
    md = load_json("months.json")
    month_map = md["months"]
    ambiguous = set(md["ambiguous_month_words"])
    range_words = set(md["range_words"])
    from_words = set(md["from_words"])
    through_words = set(md["through_words"])
    ordinals = md["ordinal_words"]
    half_words = set(md["half_words"])
    quarter_words = set(md["quarter_words"])
    count_words = md["count_words"]
    week_words = set(md["week_words"])
    day_words = set(md["day_words"])
    month_words = set(md["month_words"])
    w = [t[0] for t in tokens]
    n = len(tokens)
    cands: list[_Cand] = []
    date_like: set[int] = set()

    def adjacent_code(i: int, year: int) -> bool:
        if i > 0:
            left = original[tokens[i - 1][2]:tokens[i][1]]
            if left in ("-", "/") and tokens[i - 1][0].isalnum():
                other = tokens[i - 1][0]
                if not (other.isdigit() and len(other) == 4 and 1800 <= int(other) <= 2099):
                    return True
        if i + 1 < n:
            right = original[tokens[i][2]:tokens[i + 1][1]]
            if right in ("-", "/") and tokens[i + 1][0].isalnum():
                other = tokens[i + 1][0]
                if not (other.isdigit() and len(other) == 4 and 1800 <= int(other) <= 2099):
                    return True
        return False

    def year_at(i: int) -> int | None:
        if i < 0 or i >= n:
            return None
        tok = w[i]
        if len(tok) == 4 and tok.isdigit() and 1800 <= int(tok) <= 2099:
            if adjacent_code(i, int(tok)):
                return None
            return int(tok)
        return None

    def is_year(i: int) -> bool:
        return year_at(i) is not None

    def mon(i: int) -> int | None:
        if i >= n or w[i] not in month_map:
            return None
        if w[i] in ambiguous and not is_cap(tokens[i], original):
            return None
        return month_map[w[i]]

    def add(t0: int, t1: int, start: date | None, end: date | None, kind: str,
            prio: int = 0, explicit: bool = True) -> None:
        if t0 < 0 or t1 > n or t0 >= t1:
            return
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
        if k < n and is_year(k):
            year, k = int(w[k]), k + 1
        return m, day, year, k

    def fyear(k: int) -> tuple[int | None, int]:
        for _ in range(5):
            if k >= n:
                break
            if is_year(k):
                return int(w[k]), k
            if w[k] not in ("of", "de", "del", "the", "year", "ano", "anio", "el",
                            "fiscal", "fy"):
                break
            k += 1
        return None, k

    def quarter_from_words(i: int) -> tuple[int, int, int, int] | None:
        value = None
        if w[i] in ordinals and isinstance(ordinals[w[i]], int) and 1 <= ordinals[w[i]] <= 4:
            if i + 1 < n and w[i + 1] in quarter_words:
                value, k = ordinals[w[i]], i + 2
            elif (i + 1 < n and w[i + 1] in ("the", "el") and i + 2 < n
                  and w[i + 2] in quarter_words):
                value, k = ordinals[w[i]], i + 3
        elif w[i] in quarter_words:
            if i + 1 < n:
                nxt = w[i + 1]
                if nxt in ("1", "2", "3", "4"):
                    value, k = int(nxt), i + 2
                elif nxt in ordinals and 1 <= ordinals[nxt] <= 4:
                    value, k = ordinals[nxt], i + 2
                elif (i + 2 < n and nxt == "the" and w[i + 2] in ("1", "2", "3", "4")):
                    value, k = int(w[i + 2]), i + 3
        else:
            return None
        if value is None:
            return None
        for extra in range(3):
            if k < n and w[k] in ("of", "de", "del", "the", "el"):
                k += 1
        year, y_idx = fyear(k)
        if year is None:
            return None
        return value, year, i, y_idx + 1

    for i in range(n):
        tok = w[i]
        if tok in month_map:
            date_like.add(i)
        if is_year(i):
            date_like.add(i)

    # Month and day ranges, month dates and day-first dates.
    for i in range(n):
        tok = w[i]
        u1 = munit(i) if mon(i) is not None else None
        if u1 is not None:
            m1, d1, y1, k1 = u1
            j, connected = k1, False
            if j < n and w[j] in range_words:
                connected, j = True, j + 1
            elif j < n and mon(j) is not None:
                connected = gap(original, tokens[k1 - 1], tokens[j]).strip() in (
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
                sd, ed = _safe_date(sy, m1, d1 or 1), _safe_date(
                    ey, m2, d2 or _month_days(ey, m2))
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
                if k < n and is_year(k):
                    m, year = mon(i), int(w[k])
                    if day is not None:
                        dd = _safe_date(year, m, day)
                        if dd is not None:
                            add(mprefix(i), k + 1, dd, dd, "date", 85)
                    else:
                        sd, ed = _month_span(year, m)
                        add(mprefix(i), k + 1, sd, ed, "month", 85)
        day_value = None
        if tok.isdigit() and 1 <= len(tok) <= 2 and 1 <= int(tok) <= 31:
            day_value = int(tok)
        else:
            match = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)", tok)
            if match and 1 <= int(match.group(1)) <= 31:
                day_value = int(match.group(1))
        if day_value is not None:
            k = i + 1
            if k < n and w[k] in ("of", "de", "del"):
                k += 1
            if k < n and mon(k) is not None:
                m = mon(k)
                k2 = k + 1
                if k2 < n and w[k2] in ("of", "de", "del"):
                    k2 += 1
                if k2 < n and is_year(k2):
                    dd = _safe_date(int(w[k2]), m, day_value)
                    if dd is not None:
                        add(min(i, mprefix(k)), k2 + 1, dd, dd, "date", 86)

    # Numeric dates like 3/15/2022 or 15.03.2022.
    for i in range(n - 2):
        a, b, c = w[i], w[i + 1], w[i + 2]
        if not (a.isdigit() and b.isdigit() and len(c) == 4 and c.isdigit()):
            continue
        g1 = original[tokens[i][2]:tokens[i + 1][1]]
        g2 = original[tokens[i + 1][2]:tokens[i + 2][1]]
        if not (g1 in ("/", ".", "-") and g2 in ("/", ".", "-")):
            continue
        year = int(c)
        if not (1800 <= year <= 2099):
            continue
        x, y = int(a), int(b)
        if x > 12 and 1 <= y <= 12:
            dd, m = x, y
        elif 1 <= x <= 12 and 1 <= y <= 31:
            m, dd = x, y
        else:
            continue
        day = _safe_date(year, m, dd)
        if day is not None:
            add(i, i + 3, day, day, "date", 84)

    # Quarters written with Q1 or with words.
    for i in range(n):
        tok = w[i]
        qmatch = re.fullmatch(r"q([1-4])", tok)
        if qmatch:
            q1 = int(qmatch.group(1))
            if i + 1 < n and re.fullmatch(r"q([1-4])", w[i + 1]):
                q2 = int(w[i + 1][1])
                year, y_idx = fyear(i + 2)
                if year is not None and q1 <= q2:
                    sd, _ = _quarter_span(year, q1)
                    _, ed = _quarter_span(year, q2)
                    add(i - 1 if i > 0 and w[i - 1] in ("from", "between") else i,
                        y_idx + 1, sd, ed, "quarter", 96)
            year = None
            y_idx = i
            if i > 0 and is_year(i - 1):
                year, y_idx = int(w[i - 1]), i - 1
            else:
                year, y_idx = fyear(i + 1)
            if year is not None:
                sd, ed = _quarter_span(year, q1)
                t0 = i - 1 if i > 0 and w[i - 1] in ("the", "in", "for") else i
                add(t0, y_idx + 1, sd, ed, "quarter", 96)
            continue
        q_words = quarter_from_words(i)
        if q_words is not None:
            value, year, t0, t1 = q_words
            sd, ed = _quarter_span(year, value)
            if t0 > 0 and w[t0 - 1] in ("the", "el"):
                t0 -= 1
            add(t0, t1, sd, ed, "quarter", 96)

    # Fiscal years (July 1 through June 30). "FY 2027" and "FY 2026-27" are the same year.
    def fiscal(first: int, k: int, year: int) -> None:
        both = (k + 1 < n and w[k + 1] in (str(year + 1), f"{(year + 1) % 100:02d}")
                and gap(original, tokens[k], tokens[k + 1]).strip() in ("-", "\u2013", "\u2014", "/"))
        sd, ed = _fiscal_span(year if both else year - 1)
        add(first, k + (2 if both else 1), sd, ed, "fiscal", 98)

    for i in range(n):
        tok = w[i]
        fmatch = re.fullmatch(r"fy(\d{2}|\d{4})", tok)
        if fmatch:
            raw = fmatch.group(1)
            fy = int(raw) if len(raw) == 4 else 2000 + int(raw)
            fiscal(i, i, fy)
            continue
        if tok == "fy" and i + 1 < n:
            nxt = w[i + 1]
            if is_year(i + 1):
                fy = int(nxt)
            elif nxt.isdigit() and len(nxt) in (2, 4):
                fy = int(nxt) if len(nxt) == 4 else 2000 + int(nxt)
            else:
                fy = None
            if fy is not None:
                fiscal(i, i + 1, fy)
            continue
        if tok in ("fiscal",) and i + 1 < n and w[i + 1] == "year":
            k = i + 2
            if k < n and is_year(k):
                y1 = int(w[k])
                dash_next = (k + 1 < n and is_year(k + 1)
                             and gap(original, tokens[k], tokens[k + 1]).strip() in (
                                 "-", "\u2013", "\u2014")
                             and int(w[k + 1]) == y1 + 1)
                through_next = (k + 2 < n and w[k + 1] in range_words and is_year(k + 2)
                                and int(w[k + 2]) == y1 + 1)
                if dash_next:
                    sd, ed = _fiscal_span(y1)
                    add(i, k + 2, sd, ed, "fiscal", 98)
                elif through_next:
                    sd, ed = _fiscal_span(y1)
                    add(i, k + 3, sd, ed, "fiscal", 98)
                else:
                    sd, ed = _fiscal_span(y1 - 1)
                    add(i, k + 1, sd, ed, "fiscal", 98)

    # Halves of a year.
    for i in range(n):
        tok = w[i]
        if tok in ordinals:
            value = ordinals[tok]
            half = 1 if value == 1 else 2 if value in (2, -1) else None
            is_half = i + 1 < n and w[i + 1] in half_words
            if is_half and half is not None:
                year, y_idx = fyear(i + 2)
                t0 = i - 1 if i > 0 and w[i - 1] == "the" else i
                if year is not None:
                    add(t0, y_idx + 1, date(year, 1 if half == 1 else 7, 1),
                        date(year, 6 if half == 1 else 12, 30 if half == 1 else 31),
                        "half", 95)

    # Year ranges and single years.
    for i in range(n):
        tok = w[i]
        if is_year(i) and i + 1 < n:
            j, second, t1 = i + 1, None, i + 2
            if is_year(j):
                if gap(original, tokens[i], tokens[j]).strip() in ("-", "\u2013", "\u2014", "/"):
                    second = int(w[j])
            elif ((w[j] in range_words or (w[j] in ("and", "y") and i > 0
                   and w[i - 1] == "between")) and j + 1 < n and is_year(j + 1)):
                second, t1 = int(w[j + 1]), j + 2
            if second is not None and int(tok) <= second:
                t0 = i - 1 if i > 0 and w[i - 1] in (
                    "from", "between", "since", "de", "del", "desde") else i
                add(t0, t1, date(int(tok), 1, 1), date(second, 12, 31), "range", 90)
    for i in range(n):
        if not is_year(i):
            continue
        year, t0 = int(w[i]), i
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

    # Relative periods counted from the day the request arrived.
    if received_on is not None:
        rec = received_on

        def month_range(offset: int) -> tuple[date, date]:
            year, month = divmod(rec.year * 12 + rec.month - 1 + offset, 12)
            month += 1
            return date(year, month, 1), date(year, month, _month_days(year, month))

        for i in range(n):
            tok = w[i]
            if tok in ("this", "last", "next") and i + 1 < n:
                nxt, offset = w[i + 1], {"last": -1, "this": 0, "next": 1}[tok]
                pair = None
                if nxt in month_words:
                    pair = month_range(offset)
                elif nxt in ("year", "years", "ano", "anos", "anio", "anios"):
                    year = rec.year + offset
                    pair = (date(year, 1, 1), date(year, 12, 31))
                elif nxt in week_words:
                    monday = rec - timedelta(days=rec.weekday()) + timedelta(weeks=offset)
                    pair = (monday, monday + timedelta(days=6))
                if pair is not None:
                    add(i, i + 2, pair[0], pair[1], "relative", 30, explicit=False)
            if tok in month_words and i + 1 < n and w[i + 1] in (
                    "pasado", "pasada", "anterior"):
                pair = month_range(-1)
                add(i - 1 if i > 0 and w[i - 1] in ("el", "the") else i, i + 2,
                    pair[0], pair[1], "relative", 30, explicit=False)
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
                            else "month" if w[k] in month_words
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

    for c0, c1, first, last, name in whole_forms(original):
        inside = [i for i, tok in enumerate(tokens) if tok[1] >= c0 and tok[2] <= c1]
        if inside:
            kind = {"month": "month", "half": "half", "day": "date"}.get(name, "range")
            add(inside[0], inside[-1] + 1, first, last, kind, 1 if name == "day" else 120)

    # "from X", "through X", "after X" modify the candidate that follows.
    for base in cands[:]:
        p = base.t0 - 1
        if p < 0:
            continue
        through_cue = w[p] in through_words or (w[p] == "to" and p > 0 and w[p - 1] == "up")
        from_cue = w[p] in from_words
        if through_cue and base.kind in ("year", "month", "date", "quarter", "half", "fiscal"):
            add(p - 1 if w[p] == "to" else p, base.t1, None, base.end, "partial", 110)
        elif from_cue and base.kind == "date":
            add(p, base.t1, base.start, None, "partial", 110)
        elif (w[p] == "after" and base.end is not None
              and base.kind in ("year", "month", "date", "quarter", "half", "fiscal")):
            add(p, base.t1, base.end + timedelta(days=1), None, "partial", 110)

    for cand in cands:
        date_like.update(range(cand.t0, cand.t1))
    if not cands:
        return Period(None, None, "", frozenset(), frozenset(date_like), "")
    ordered = sorted(cands, key=lambda c: (-(c.t1 - c.t0), -c.prio, c.t0, c.kind))
    selected: list[_Cand] = []
    occupied: set[int] = set()
    for cand in ordered:
        span = set(range(cand.t0, cand.t1))
        if not span & occupied:
            selected.append(cand)
            occupied.update(span)
    selected.sort(key=lambda c: (c.t0, c.t1))
    norm = norm_text(original)
    filtered = [c for c in selected
                if not _OLD_CUE.search(norm[max(0, tokens[c.t0][1] - 45):tokens[c.t0][1]])]
    filtered = filtered or selected
    if any(c.explicit for c in filtered) and any(not c.explicit for c in filtered):
        filtered = [c for c in filtered if c.explicit]
    chosen = filtered[-1]
    # "2023 and 2024" are two periods. One of them alone is another request.
    joined: set[tuple[date | None, date | None]] = set()
    for left, right in pairwise(filtered):
        between = {tok[0] for tok in tokens[left.t1:right.t0]}
        written = original[tokens[left.t1 - 1][2]:tokens[right.t0][1]]
        listed = between & _AND_WORDS or (not between and re.search(r"[,&/]", written))
        if listed and between <= _AND_WORDS | {"for", "the"} and (left.start, left.end) != (right.start, right.end):
            joined |= {(left.start, left.end), (right.start, right.end)}
    words = original[tokens[chosen.t0][1]:tokens[chosen.t1 - 1][2]]
    return Period(chosen.start, chosen.end, words,
                  frozenset(range(chosen.t0, chosen.t1)), frozenset(date_like), chosen.kind,
                  frozenset(joined))

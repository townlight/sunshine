"""Hand-counted tests for request pile due dates.

Every expected date below was worked out by hand from a printed calendar and
the day-by-day count is written in the comment next to it.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from townlight_records.request_pile.deadlines import (
    RuleError,
    TownCalendar,
    count_due_date,
    legal_holidays,
    load_rules,
)

RULES = load_rules()
CO = RULES["co_cora"]
CO_CJ = RULES["co_criminal_justice"]
MA = RULES["ma_public_records"]
DENVER = TownCalendar(timezone="America/Denver")
BOSTON = TownCalendar(timezone="America/New_York")


def at(
    year: int, month: int, day: int, hour: int = 12, minute: int = 0, tz: str = "America/Denver"
) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(tz))


def skip_text(result) -> str:
    return "; ".join(f"{day.isoformat()} {reason}" for day, reason in result.skipped)


def holidays(text: str) -> dict[date, str]:
    """Parse 'YYYY-MM-DD Name; ...' into a holiday dict for comparison."""
    out: dict[date, str] = {}
    for part in text.split("; "):
        day, name = part.split(" ", 1)
        out[date.fromisoformat(day)] = name
    return out


def _valid_rule(**overrides) -> dict:
    rule = json.loads(
        '{"id": "co_test", "state": "CO", "title": "Test rule", "days": 3, '
        '"day_kind": "working_day", "day_one_words": "First working day after receipt.", '
        '"outside_limit_days": null, "outside_limit_words": "", '
        '"extension": "No extension.", "citation": "C.R.S. test", '
        '"law_url": "https://example.invalid/law", "checked_on": "2026-12-22", '
        '"notes": "Test note."}'
    )
    rule.update(overrides)
    return rule


def _write_rule(folder: Path, name: str, data) -> Path:
    path = folder / f"{name}.json"
    text = data if isinstance(data, str) else json.dumps(data)
    path.write_text(text, encoding="utf-8")
    return path


def test_load_rules_has_three_rules_with_links():
    assert set(RULES) == {"co_cora", "co_criminal_justice", "ma_public_records"}
    assert CO.state == "CO" and CO.days == 3 and CO.day_kind == "working_day"
    assert CO_CJ.state == "CO" and CO_CJ.days == 3 and CO_CJ.day_kind == "working_day"
    assert MA.state == "MA" and MA.days == 10 and MA.day_kind == "business_day"
    assert CO.outside_limit_days is None and CO_CJ.outside_limit_days is None
    assert MA.outside_limit_days == 25
    assert CO.law_url == "https://colorado.public.law/statutes/crs_24-72-203"
    assert CO_CJ.law_url == "https://colorado.public.law/statutes/crs_24-72-303"
    assert (
        MA.law_url == "https://malegislature.gov/Laws/GeneralLaws/PartI/TitleX/Chapter66/Section10"
    )
    assert MA.rule_url == "https://www.law.cornell.edu/regulations/massachusetts/950-CMR-32-06"
    for rule in RULES.values():
        assert rule.checked_on == date(2026, 12, 22)
        assert rule.extension and rule.notes and rule.citation and rule.title


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({}, "missing required field"),
        ({"days": 0}, "at least 1"),
        ({"days": "3"}, "at least 1"),
        ({"state": "NY"}, "state"),
        ({"day_kind": "calendar_day"}, "day_kind"),
        ({"law_url": "http://example.invalid/law"}, "https://"),
        ({"rule_url": "ftp://example.invalid/rule"}, "https://"),
        ({"checked_on": "12/22/2026"}, "checked_on"),
        ({"outside_limit_days": 2}, "larger than 'days'"),
        ({"outside_limit_days": 25, "outside_limit_words": " "}, "outside_limit_words"),
        ({"title": ""}, "title"),
    ],
)
def test_rule_validation_errors_are_clear(tmp_path, overrides, message):
    data = _valid_rule(**overrides)
    if overrides == {}:
        del data["notes"]
    _write_rule(tmp_path, "co_test", data)
    with pytest.raises(RuleError) as caught:
        load_rules(tmp_path)
    assert message.lower() in str(caught.value).lower()


def test_rule_file_errors_are_clear_and_a_valid_rule_loads(tmp_path):
    _write_rule(tmp_path, "co_test", _valid_rule())
    rules = load_rules(tmp_path)
    assert list(rules) == ["co_test"] and rules["co_test"].days == 3
    _write_rule(tmp_path, "co_test", _valid_rule(id="other_id"))
    with pytest.raises(RuleError, match="must match"):
        load_rules(tmp_path)
    _write_rule(tmp_path, "co_test", "[1, 2, 3]")
    with pytest.raises(RuleError, match="JSON object"):
        load_rules(tmp_path)
    _write_rule(tmp_path, "co_test", "{not json")
    with pytest.raises(RuleError, match="cannot read"):
        load_rules(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuleError, match="No rule JSON files"):
        load_rules(empty)


def test_every_bad_rule_file_raises_rule_error(tmp_path):
    bad_files = [
        ("encoding", b'{"id": "\xff\xfe"}'),
        ("bad_json", b"{not json"),
        ("huge_number", b'{"days": ' + b"9" * 5000 + b"}"),
        ("deep_nesting", b"[" * 200000),
        ("list_top_level", b"[1, 2, 3]"),
        ("string_top_level", b'"just a string"'),
        ("missing_key", json.dumps({"id": "co_test"}).encode("utf-8")),
        ("wrong_field_type", json.dumps(_valid_rule(days="three")).encode("utf-8")),
    ]
    for index, (label, raw) in enumerate(bad_files):
        folder = tmp_path / f"{index}_{label}"
        folder.mkdir()
        (folder / "co_test.json").write_bytes(raw)
        with pytest.raises(RuleError):
            load_rules(folder)


def test_colorado_holidays_2027():
    # Jul 4 2027 is a Sunday, so it also appears on Monday Jul 5.
    # Jun 19 and Dec 25 are Saturdays and do not move.
    assert legal_holidays("CO", 2027) == holidays(
        "2027-01-01 New Year's Day; 2027-01-18 Martin Luther King Jr. Day; "
        "2027-02-15 Presidents' Day; 2027-05-31 Memorial Day; 2027-06-19 Juneteenth; "
        "2027-07-04 Independence Day; 2027-07-05 Independence Day (observed); "
        "2027-09-06 Labor Day; 2027-10-04 Frances Xavier Cabrini Day; "
        "2027-11-11 Veterans Day; 2027-11-25 Thanksgiving Day; 2027-12-25 Christmas Day"
    )


def test_massachusetts_holidays_2027():
    assert legal_holidays("MA", 2027) == holidays(
        "2027-01-01 New Year's Day; 2027-01-18 Martin Luther King Jr. Day; "
        "2027-02-15 Presidents' Day; 2027-04-19 Patriots' Day; 2027-05-31 Memorial Day; "
        "2027-06-19 Juneteenth; 2027-07-04 Independence Day; "
        "2027-07-05 Independence Day (observed); 2027-09-06 Labor Day; "
        "2027-10-11 Columbus Day; 2027-11-11 Veterans Day; "
        "2027-11-25 Thanksgiving Day; 2027-12-25 Christmas Day"
    )


def test_colorado_holidays_2026_saturday_july_4_does_not_move():
    result = legal_holidays("CO", 2026)
    assert result == holidays(
        "2026-01-01 New Year's Day; 2026-01-19 Martin Luther King Jr. Day; "
        "2026-02-16 Presidents' Day; 2026-05-25 Memorial Day; 2026-06-19 Juneteenth; "
        "2026-07-04 Independence Day; 2026-09-07 Labor Day; "
        "2026-10-05 Frances Xavier Cabrini Day; 2026-11-11 Veterans Day; "
        "2026-11-26 Thanksgiving Day; 2026-12-25 Christmas Day"
    )
    assert date(2026, 7, 5) not in result


def test_colorado_holidays_2028_saturday_holidays_do_not_move():
    result = legal_holidays("CO", 2028)
    assert result[date(2028, 1, 1)] == "New Year's Day"  # Saturday
    assert date(2028, 1, 3) not in result
    assert result[date(2028, 11, 11)] == "Veterans Day"  # Saturday
    assert date(2028, 11, 13) not in result
    assert result[date(2028, 12, 25)] == "Christmas Day"  # Monday
    assert result[date(2028, 1, 17)] == "Martin Luther King Jr. Day"
    assert result[date(2028, 11, 23)] == "Thanksgiving Day"


def test_legal_holidays_accepts_lowercase_and_rejects_unknown_state():
    assert legal_holidays("ma", 2027) == legal_holidays("MA", 2027)
    with pytest.raises(ValueError, match="Unknown state"):
        legal_holidays("NY", 2027)
    with pytest.raises(ValueError, match="year"):
        legal_holidays("CO", 0)


def test_ma_brief_example_saturday_arrival():
    # Arrives Sat Aug 21 2027. MA moves receipt to Mon Aug 23. Day 1 = Tue Aug 24.
    # 1 Tue 24, 2 Wed 25, 3 Thu 26, 4 Fri 27, 5 Mon 30, 6 Tue 31, 7 Wed Sep 1,
    # 8 Thu 2, 9 Fri 3, (Sat 4, Sun 5), (Mon Sep 6 Labor Day), 10 Tue Sep 7.
    # Outside: 11 Wed 8, 12 Thu 9, 13 Fri 10, 14 Mon 13, 15 Tue 14, 16 Wed 15,
    # 17 Thu 16, 18 Fri 17, 19 Mon 20, 20 Tue 21, 21 Wed 22, 22 Thu 23,
    # 23 Fri 24, 24 Mon 27, 25 Tue Sep 28 -> outside limit Tue Sep 28 2027.
    result = count_due_date(at(2027, 8, 21, 10, 0, "America/New_York"), MA, BOSTON)
    assert result.rule_id == "ma_public_records"
    assert result.received_on == date(2027, 8, 23)
    assert result.day_one == date(2027, 8, 24)
    assert result.due_on == date(2027, 9, 7)
    assert result.outside_limit_on == date(2027, 9, 28)
    assert skip_text(result) == (
        "2027-08-21 weekend; 2027-08-22 weekend; 2027-08-28 weekend; 2027-08-29 weekend; "
        "2027-09-04 weekend; 2027-09-05 weekend; 2027-09-06 Labor Day"
    )
    assert result.explanation == (
        "Received Saturday, August 21, 2027, so it counts as received on Monday, August 23. "
        "Day 1 is Tuesday, August 24. 10 business days end on Tuesday, September 7. "
        "Skipped: weekends, Labor Day (September 6)."
    )


@pytest.mark.parametrize(
    ("day", "day_one", "due_on"),
    [
        # Week of Mon Aug 23 2027, no holidays in the way.
        (23, "2027-08-24", "2027-08-26"),  # 1 Tue 24, 2 Wed 25, 3 Thu 26
        (24, "2027-08-25", "2027-08-27"),  # 1 Wed 25, 2 Thu 26, 3 Fri 27
        (25, "2027-08-26", "2027-08-30"),  # 1 Thu 26, 2 Fri 27, 3 Mon 30
        (26, "2027-08-27", "2027-08-31"),  # 1 Fri 27, 2 Mon 30, 3 Tue 31
        (27, "2027-08-30", "2027-09-01"),  # 1 Mon 30, 2 Tue 31, 3 Wed Sep 1
    ],
)
def test_colorado_each_weekday_arrival(day, day_one, due_on):
    result = count_due_date(at(2027, 8, day), CO, DENVER)
    assert result.received_on == date(2027, 8, day)
    assert result.day_one.isoformat() == day_one and result.due_on.isoformat() == due_on
    assert result.outside_limit_on is None


@pytest.mark.parametrize(
    ("day", "day_one", "due_on"),
    [
        # Week of Mon Sep 13 2027, no holidays in the way.
        # Mon: 1 Tue 14, 2 Wed 15, 3 Thu 16, 4 Fri 17, 5 Mon 20, 6 Tue 21,
        # 7 Wed 22, 8 Thu 23, 9 Fri 24, 10 Mon 27.
        (13, "2027-09-14", "2027-09-27"),
        # Tue: 1 Wed 15, 2 Thu 16, 3 Fri 17, 4 Mon 20, 5 Tue 21, 6 Wed 22,
        # 7 Thu 23, 8 Fri 24, 9 Mon 27, 10 Tue 28.
        (14, "2027-09-15", "2027-09-28"),
        # Wed: 1 Thu 16, 2 Fri 17, 3 Mon 20, 4 Tue 21, 5 Wed 22, 6 Thu 23,
        # 7 Fri 24, 8 Mon 27, 9 Tue 28, 10 Wed 29.
        (15, "2027-09-16", "2027-09-29"),
        # Thu: 1 Fri 17, 2 Mon 20, 3 Tue 21, 4 Wed 22, 5 Thu 23, 6 Fri 24,
        # 7 Mon 27, 8 Tue 28, 9 Wed 29, 10 Thu 30.
        (16, "2027-09-17", "2027-09-30"),
        # Fri: 1 Mon 20, 2 Tue 21, 3 Wed 22, 4 Thu 23, 5 Fri 24, 6 Mon 27,
        # 7 Tue 28, 8 Wed 29, 9 Thu 30, 10 Fri Oct 1.
        (17, "2027-09-20", "2027-10-01"),
    ],
)
def test_massachusetts_each_weekday_arrival(day, day_one, due_on):
    result = count_due_date(at(2027, 9, day, 10, 0, "America/New_York"), MA, BOSTON)
    assert result.received_on == date(2027, 9, day)
    assert result.day_one.isoformat() == day_one and result.due_on.isoformat() == due_on


def test_saturday_and_sunday_arrivals():
    # CO received Sat Aug 21 2027. CO does not move the received date.
    # Day 1 is the first working day after it: 1 Mon 23, 2 Tue 24, 3 Wed 25 -> Aug 25.
    co_result = count_due_date(at(2027, 8, 21), CO, DENVER)
    assert co_result.received_on == date(2027, 8, 21)
    assert co_result.day_one == date(2027, 8, 23) and co_result.due_on == date(2027, 8, 25)
    assert skip_text(co_result) == "2027-08-21 weekend; 2027-08-22 weekend"
    assert co_result.explanation == (
        "Received Saturday, August 21, 2027. Day 1 is Monday, August 23. "
        "3 working days end on Wednesday, August 25. Skipped: weekends."
    )
    # MA received Sun Aug 22 2027 -> received Mon Aug 23, day 1 Tue Aug 24.
    # Same count as the brief example: 10 Tue Sep 7, outside 25 Tue Sep 28.
    ma_result = count_due_date(at(2027, 8, 22, 10, 0, "America/New_York"), MA, BOSTON)
    assert ma_result.received_on == date(2027, 8, 23)
    assert ma_result.day_one == date(2027, 8, 24)
    assert ma_result.due_on == date(2027, 9, 7) and ma_result.outside_limit_on == date(2027, 9, 28)
    assert ma_result.explanation.startswith(
        "Received Sunday, August 22, 2027, so it counts as received on Monday, August 23."
    )


def test_co_criminal_justice_rule_counts_three_working_days():
    # Mon Aug 23 2027: 1 Tue 24, 2 Wed 25, 3 Thu 26 -> due Aug 26.
    result = count_due_date(at(2027, 8, 23), CO_CJ, DENVER)
    assert result.rule_id == "co_criminal_justice" and result.due_on == date(2027, 8, 26)


def test_co_holiday_on_sunday_moves_to_monday():
    # Received Wed Jun 30 2027. Day 1 Thu Jul 1, day 2 Fri Jul 2.
    # Sat Jul 3 and Sun Jul 4 are the weekend. Jul 4 is Sunday, so the
    # Independence Day holiday moves to Mon Jul 5 and is skipped.
    # Day 3 is Tue Jul 6 -> due Jul 6.
    result = count_due_date(at(2027, 6, 30), CO, DENVER)
    assert result.day_one == date(2027, 7, 1) and result.due_on == date(2027, 7, 6)
    assert skip_text(result) == (
        "2027-07-03 weekend; 2027-07-04 weekend; 2027-07-05 Independence Day (observed)"
    )
    assert result.explanation.endswith("Skipped: weekends, Independence Day (observed July 5).")


def test_co_holiday_on_saturday_does_not_move():
    # Received Wed Dec 22 2027. Day 1 Thu 23, day 2 Fri 24.
    # Sat Dec 25 is Christmas Day on a Saturday: it does not move, so Fri 24
    # is a counted day. Sat 25 and Sun 26 are the weekend. Day 3 Mon 27.
    result = count_due_date(at(2027, 12, 22), CO, DENVER)
    assert result.day_one == date(2027, 12, 23) and result.due_on == date(2027, 12, 27)
    assert skip_text(result) == "2027-12-25 weekend; 2027-12-26 weekend"
    # Received Wed Jul 1 2026. Day 1 Thu Jul 2, day 2 Fri Jul 3.
    # Jul 4 2026 is a Saturday: it does not move to Friday or Monday.
    # Sat 4, Sun 5 are the weekend. Day 3 Mon Jul 6 -> due Jul 6.
    july = count_due_date(at(2026, 7, 1), CO, DENVER)
    assert july.day_one == date(2026, 7, 2) and july.due_on == date(2026, 7, 6)


def test_ma_holiday_arrival_moves_to_next_business_day():
    # Received Mon Sep 6 2027 (Labor Day) -> received Tue Sep 7, day 1 Wed Sep 8.
    # 1 Wed 8, 2 Thu 9, 3 Fri 10, 4 Mon 13, 5 Tue 14, 6 Wed 15, 7 Thu 16,
    # 8 Fri 17, 9 Mon 20, 10 Tue 21 -> due Tue Sep 21.
    result = count_due_date(at(2027, 9, 6, 10, 0, "America/New_York"), MA, BOSTON)
    assert result.received_on == date(2027, 9, 7)
    assert result.day_one == date(2027, 9, 8) and result.due_on == date(2027, 9, 21)
    assert result.explanation.startswith(
        "Received Monday, September 6, 2027, so it counts as received on Tuesday, September 7."
    )


def test_state_holiday_differences():
    # CO received Thu Sep 30 2027. Day 1 Fri Oct 1. Sat 2, Sun 3 weekend.
    # Mon Oct 4 is Cabrini Day in Colorado, skipped. Day 2 Tue Oct 5,
    # day 3 Wed Oct 6 -> due Oct 6.
    assert count_due_date(at(2027, 9, 30), CO, DENVER).due_on == date(2027, 10, 6)
    # CO received Thu Oct 7 2027. Day 1 Fri 8. Mon Oct 11 is Columbus Day,
    # which is not a Colorado holiday: day 2 Mon 11, day 3 Tue 12 -> Oct 12.
    assert count_due_date(at(2027, 10, 7), CO, DENVER).due_on == date(2027, 10, 12)
    # MA received Thu Sep 30 2027. Day 1 Fri Oct 1, 2 Mon Oct 4 (MA counts it),
    # 3 Tue 5, 4 Wed 6, 5 Thu 7, 6 Fri 8, Mon Oct 11 Columbus Day skipped,
    # 7 Tue 12, 8 Wed 13, 9 Thu 14, 10 Fri 15 -> due Fri Oct 15.
    ma_columbus = count_due_date(at(2027, 9, 30, 10, 0, "America/New_York"), MA, BOSTON)
    assert ma_columbus.due_on == date(2027, 10, 15)
    # MA received Wed Apr 14 2027. 1 Thu 15, 2 Fri 16, Mon Apr 19 Patriots' Day
    # skipped, 3 Tue 20, 4 Wed 21, 5 Thu 22, 6 Fri 23, 7 Mon 26, 8 Tue 27,
    # 9 Wed 28, 10 Thu 29 -> due Thu Apr 29.
    ma_patriots = count_due_date(at(2027, 4, 14, 10, 0, "America/New_York"), MA, BOSTON)
    assert ma_patriots.due_on == date(2027, 4, 29)
    # CO received Wed Apr 14 2027. Day 1 Thu 15, day 2 Fri 16,
    # day 3 Mon 19 (CO has no Patriots' Day) -> due Mon Apr 19.
    assert count_due_date(at(2027, 4, 14), CO, DENVER).due_on == date(2027, 4, 19)


def test_co_late_december_into_january():
    # Received Wed Dec 29 2027. Day 1 Thu 30, day 2 Fri 31.
    # Sat Jan 1 2028 is New Year's Day on a Saturday: it does not move.
    # Sat 1 and Sun 2 are the weekend. Day 3 Mon Jan 3 2028 -> due Jan 3.
    result = count_due_date(at(2027, 12, 29), CO, DENVER)
    assert result.day_one == date(2027, 12, 30) and result.due_on == date(2028, 1, 3)
    assert skip_text(result) == "2028-01-01 weekend; 2028-01-02 weekend"


def test_ma_late_december_into_january_and_outside_limit():
    # Received Mon Dec 27 2027. 1 Tue 28, 2 Wed 29, 3 Thu 30, 4 Fri 31,
    # (Sat Jan 1 2028, Sun Jan 2), 5 Mon Jan 3, 6 Tue 4, 7 Wed 5, 8 Thu 6,
    # 9 Fri 7, (Sat 8, Sun 9), 10 Mon Jan 10 -> due Jan 10.
    # Outside limit: 11 Tue 11, 12 Wed 12, 13 Thu 13, 14 Fri 14,
    # (Sat 15, Sun 16), Mon Jan 17 MLK skipped, 15 Tue 18, 16 Wed 19,
    # 17 Thu 20, 18 Fri 21, (Sat 22, Sun 23), 19 Mon 24, 20 Tue 25,
    # 21 Wed 26, 22 Thu 27, 23 Fri 28, (Sat 29, Sun 30), 24 Mon 31,
    # 25 Tue Feb 1 -> outside limit Feb 1 2028.
    result = count_due_date(at(2027, 12, 27, 10, 0, "America/New_York"), MA, BOSTON)
    assert result.day_one == date(2027, 12, 28) and result.due_on == date(2028, 1, 10)
    assert result.outside_limit_on == date(2028, 2, 1)
    assert skip_text(result) == (
        "2028-01-01 weekend; 2028-01-02 weekend; 2028-01-08 weekend; 2028-01-09 weekend"
    )


def test_co_closed_day_in_middle_of_count():
    # Closed Fri Feb 4 2028. Received Tue Feb 1 2028.
    # Day 1 Wed 2, day 2 Thu 3, Fri 4 office closed, Sat 5 + Sun 6 weekend,
    # day 3 Mon 7 -> due Feb 7.
    closed = TownCalendar(timezone="America/Denver", closed_dates=frozenset({date(2028, 2, 4)}))
    result = count_due_date(at(2028, 2, 1), CO, closed)
    assert result.day_one == date(2028, 2, 2) and result.due_on == date(2028, 2, 7)
    assert skip_text(result) == "2028-02-04 office closed; 2028-02-05 weekend; 2028-02-06 weekend"
    assert result.explanation == (
        "Received Tuesday, February 1, 2028. Day 1 is Wednesday, February 2. "
        "3 working days end on Monday, February 7. "
        "Skipped: weekends, office closed (February 4)."
    )


def test_ma_closed_day_in_middle_shifts_due_and_outside_limit():
    # Closed Tue Sep 21 2027. Received Mon Sep 13 2027, day 1 = Tue Sep 14.
    # 1 Tue 14, 2 Wed 15, 3 Thu 16, 4 Fri 17, 5 Mon 20, Tue 21 office closed,
    # 6 Wed 22, 7 Thu 23, 8 Fri 24, 9 Mon 27, 10 Tue 28 -> due Sep 28.
    # Outside: 11 Wed 29, 12 Thu 30, 13 Fri Oct 1, 14 Mon 4, 15 Tue 5,
    # 16 Wed 6, 17 Thu 7, 18 Fri 8, Mon Oct 11 Columbus Day skipped,
    # 19 Tue 12, 20 Wed 13, 21 Thu 14, 22 Fri 15, 23 Mon 18, 24 Tue 19,
    # 25 Wed Oct 20 -> outside limit Oct 20 2027.
    closed = TownCalendar(timezone="America/New_York", closed_dates=frozenset({date(2027, 9, 21)}))
    result = count_due_date(at(2027, 9, 13, 10, 0, "America/New_York"), MA, closed)
    assert result.day_one == date(2027, 9, 14) and result.due_on == date(2027, 9, 28)
    assert result.outside_limit_on == date(2027, 10, 20)
    assert skip_text(result) == (
        "2027-09-18 weekend; 2027-09-19 weekend; 2027-09-21 office closed; 2027-09-25 weekend; "
        "2027-09-26 weekend"
    )
    assert result.explanation.endswith("Skipped: weekends, office closed (September 21).")


def test_town_extra_holiday_skipped():
    # Extra town holiday Tue Aug 24 2027. Received Mon Aug 23 2027 (CO).
    # Day 1 Wed 25, day 2 Thu 26, day 3 Fri 27 -> due Aug 27.
    calendar = TownCalendar(
        timezone="America/Denver", extra_holidays=frozenset({date(2027, 8, 24)})
    )
    result = count_due_date(at(2027, 8, 23), CO, calendar)
    assert result.day_one == date(2027, 8, 25) and result.due_on == date(2027, 8, 27)
    assert skip_text(result) == "2027-08-24 town holiday"


def test_cutoff_off_and_exact_time_count_same_day():
    # No cutoff: 23:30 Mon Aug 23 2027 counts as received Mon 23.
    # Day 1 Tue 24, day 2 Wed 25, day 3 Thu 26 -> due Aug 26.
    late = count_due_date(at(2027, 8, 23, 23, 30), CO, DENVER)
    assert late.received_on == date(2027, 8, 23) and late.due_on == date(2027, 8, 26)
    # 17:00 exactly is not after a 17:00 cutoff. Received Fri Dec 17 2027.
    # Sat 18, Sun 19 weekend. Day 1 Mon 20, day 2 Tue 21, day 3 Wed 22.
    exact = TownCalendar(timezone="America/Denver", after_hours_cutoff=time(17, 0))
    result = count_due_date(at(2027, 12, 17, 17, 0), CO, exact)
    assert result.received_on == date(2027, 12, 17)
    assert result.day_one == date(2027, 12, 20) and result.due_on == date(2027, 12, 22)


def test_cutoff_after_time_moves_to_next_working_day():
    # 17:01 Fri Dec 17 2027 is after 17:00, so received Mon Dec 20.
    # Day 1 Tue 21, day 2 Wed 22, day 3 Thu 23 -> due Dec 23.
    calendar = TownCalendar(timezone="America/Denver", after_hours_cutoff=time(17, 0))
    result = count_due_date(at(2027, 12, 17, 17, 1), CO, calendar)
    assert result.received_on == date(2027, 12, 20)
    assert result.day_one == date(2027, 12, 21) and result.due_on == date(2027, 12, 23)
    assert result.explanation == (
        "Received Friday, December 17, 2027 at 5:01 PM, after the 5:00 PM cutoff, "
        "so it counts as received on Monday, December 20. Day 1 is Tuesday, December 21. "
        "3 working days end on Thursday, December 23. Skipped: weekends."
    )


def test_cutoff_on_saturday_moves_once_with_ma_rule():
    # Sat Aug 21 2027 at 19:00, cutoff 17:00, MA town.
    # Cutoff moves receipt to Mon Aug 23. The MA weekend rule gives the same
    # Monday, so it moves once. Day 1 Tue Aug 24, 10 business days -> Tue Sep 7.
    calendar = TownCalendar(timezone="America/New_York", after_hours_cutoff=time(17, 0))
    result = count_due_date(at(2027, 8, 21, 19, 0, "America/New_York"), MA, calendar)
    assert result.received_on == date(2027, 8, 23)
    assert result.day_one == date(2027, 8, 24) and result.due_on == date(2027, 9, 7)
    assert result.explanation.startswith(
        "Received Saturday, August 21, 2027 at 7:00 PM, after the 5:00 PM cutoff, "
        "so it counts as received on Monday, August 23. Day 1 is Tuesday, August 24."
    )


def test_cutoff_massachusetts_received_monday_evening():
    # Received Mon Sep 13 2027 at 18:00, cutoff 17:00 -> received Tue Sep 14.
    # Day 1 Wed Sep 15. 1 Wed 15, 2 Thu 16, 3 Fri 17, 4 Mon 20, 5 Tue 21,
    # 6 Wed 22, 7 Thu 23, 8 Fri 24, 9 Mon 27, 10 Tue 28 -> due Sep 28.
    # Outside: 11 Wed 29, 12 Thu 30, 13 Fri Oct 1, 14 Mon 4, 15 Tue 5,
    # 16 Wed 6, 17 Thu 7, 18 Fri 8, Oct 11 Columbus skipped, 19 Tue 12,
    # 20 Wed 13, 21 Thu 14, 22 Fri 15, 23 Mon 18, 24 Tue 19, 25 Wed 20.
    calendar = TownCalendar(timezone="America/New_York", after_hours_cutoff=time(17, 0))
    result = count_due_date(at(2027, 9, 13, 18, 0, "America/New_York"), MA, calendar)
    assert result.received_on == date(2027, 9, 14)
    assert result.day_one == date(2027, 9, 15) and result.due_on == date(2027, 9, 28)
    assert result.outside_limit_on == date(2027, 10, 20)


def test_open_weekdays_town_closed_on_fridays():
    # Colorado, open Mon-Thu only. Received Wed Aug 25 2027.
    # Day 1 Thu 26. Fri 27 closed weekday, Sat 28 + Sun 29 weekend.
    # Day 2 Mon 30, day 3 Tue 31 -> due Tue Aug 31.
    calendar = TownCalendar(
        timezone="America/Denver",
        count_only_open_weekdays=True,
        open_weekdays=frozenset({0, 1, 2, 3}),
    )
    result = count_due_date(at(2027, 8, 25), CO, calendar)
    assert result.day_one == date(2027, 8, 26) and result.due_on == date(2027, 8, 31)
    assert skip_text(result) == "2027-08-27 closed weekday; 2027-08-28 weekend; 2027-08-29 weekend"
    assert result.explanation == (
        "Received Wednesday, August 25, 2027. Day 1 is Thursday, August 26. "
        "3 working days end on Tuesday, August 31. "
        "Skipped: weekends, closed weekdays (Friday)."
    )


def test_open_weekdays_town_open_on_saturday():
    # Colorado, open Mon-Sat. Received Thu Aug 26 2027.
    # Day 1 Fri 27, day 2 Sat 28 (open), Sun 29 weekend, day 3 Mon 30 -> Aug 30.
    calendar = TownCalendar(
        timezone="America/Denver",
        count_only_open_weekdays=True,
        open_weekdays=frozenset({0, 1, 2, 3, 4, 5}),
    )
    result = count_due_date(at(2027, 8, 26), CO, calendar)
    assert result.day_one == date(2027, 8, 27) and result.due_on == date(2027, 8, 30)
    assert skip_text(result) == "2027-08-29 weekend"


def test_open_weekdays_flag_off_ignores_the_set():
    # With count_only_open_weekdays off the town set is not used, even if empty.
    # Received Mon Aug 23 2027 -> day1 Tue 24, day2 Wed 25, day3 Thu 26.
    calendar = TownCalendar(
        timezone="America/Denver", count_only_open_weekdays=False, open_weekdays=frozenset()
    )
    assert count_due_date(at(2027, 8, 23), CO, calendar).due_on == date(2027, 8, 26)
    # With the flag on and the default set, the same request gives the same date.
    default_on = TownCalendar(timezone="America/Denver", count_only_open_weekdays=True)
    assert count_due_date(at(2027, 8, 23), CO, default_on).due_on == date(2027, 8, 26)


def test_spring_forward_converts_with_daylight_offset():
    # 2027-03-15 06:30 UTC is 00:30 MDT on Mon Mar 15 2027 in Denver
    # (MST would wrongly make it Sun Mar 14 23:30).
    # Day 1 Tue 16, day 2 Wed 17, day 3 Thu 18 -> due Thu Mar 18.
    received = datetime(2027, 3, 15, 6, 30, tzinfo=UTC)
    result = count_due_date(received, CO, DENVER)
    assert result.received_on == date(2027, 3, 15)
    assert result.day_one == date(2027, 3, 16) and result.due_on == date(2027, 3, 18)
    assert result.explanation.endswith("No days were skipped.")


def test_fall_back_repeated_hour_without_cutoff():
    # DST ends Sun Nov 7 2027. 01:30 happens twice:
    # 07:30 UTC is 01:30 MDT (-06:00); 08:30 UTC is 01:30 MST (-07:00).
    # Both are Sunday Nov 7 in Denver. Received Sun 7.
    # Day 1 Mon 8, day 2 Tue 9, day 3 Wed 10 -> due Wed Nov 10.
    for utc_hour in (7, 8):
        received = datetime(2027, 11, 7, utc_hour, 30, tzinfo=UTC)
        result = count_due_date(received, CO, DENVER)
        assert result.received_on == date(2027, 11, 7)
        assert result.day_one == date(2027, 11, 8) and result.due_on == date(2027, 11, 10)
        assert result.explanation.endswith("Skipped: weekends.")


def test_fall_back_repeated_hour_with_cutoff():
    # Same two instants, local 01:30, cutoff 01:15 -> after cutoff.
    # Received Mon Nov 8. Day 1 Tue 9, day 2 Wed 10, Thu Nov 11 is
    # Veterans Day (skipped), day 3 Fri 12 -> due Fri Nov 12 2027.
    calendar = TownCalendar(timezone="America/Denver", after_hours_cutoff=time(1, 15))
    for utc_hour in (7, 8):
        received = datetime(2027, 11, 7, utc_hour, 30, tzinfo=UTC)
        result = count_due_date(received, CO, calendar)
        assert result.received_on == date(2027, 11, 8)
        assert result.day_one == date(2027, 11, 9) and result.due_on == date(2027, 11, 12)
        assert result.explanation.startswith(
            "Received Sunday, November 7, 2027 at 1:30 AM, after the 1:15 AM cutoff, "
            "so it counts as received on Monday, November 8."
        )
        assert result.explanation.endswith("Skipped: weekends, Veterans Day (November 11).")


def test_received_at_must_have_a_timezone():
    with pytest.raises(ValueError, match="timezone"):
        count_due_date(datetime(2027, 8, 23, 10, 0), CO, DENVER)


def test_bad_calendar_settings_are_refused():
    with pytest.raises(ValueError, match="IANA"):
        count_due_date(at(2027, 8, 23), CO, TownCalendar(timezone="Mars/Olympus"))
    aware_cutoff = TownCalendar(
        timezone="America/Denver", after_hours_cutoff=time(17, 0, tzinfo=UTC)
    )
    with pytest.raises(ValueError, match="without a timezone"):
        count_due_date(at(2027, 8, 23), CO, aware_cutoff)
    bad_weekday = TownCalendar(
        timezone="America/Denver", count_only_open_weekdays=True, open_weekdays=frozenset({7})
    )
    with pytest.raises(ValueError, match="weekday number"):
        count_due_date(at(2027, 8, 23), CO, bad_weekday)
    empty_weekdays = TownCalendar(
        timezone="America/Denver", count_only_open_weekdays=True, open_weekdays=frozenset()
    )
    with pytest.raises(ValueError, match="open_weekdays is empty"):
        count_due_date(at(2027, 8, 23), CO, empty_weekdays)


def test_bad_rule_values_are_refused_on_count():
    with pytest.raises(ValueError, match="at least 1 day"):
        count_due_date(at(2027, 8, 23), replace(CO, days=0), DENVER)
    with pytest.raises(ValueError, match="unknown day kind"):
        count_due_date(at(2027, 8, 23), replace(CO, day_kind="calendar_day"), DENVER)
    with pytest.raises(ValueError, match="outside limit"):
        count_due_date(at(2027, 8, 23), replace(CO, outside_limit_days=2), DENVER)

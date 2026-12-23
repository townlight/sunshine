"""Case and account codes with several parts are read whole."""
from datetime import date

import pytest

from townlight_records.request_pile.grouping import suggest_piles
from townlight_records.request_pile.reading import RequestText, read_ask

TEXT = "Please send the incident report for {} from June 2023."


@pytest.mark.parametrize("left, right", [
    ("AB-2023-0017", "AB-2023-0018"), ("ABC-D4-2023-0017", "ABC-D4-2023-0018"),
    ("XX-Q2-1009", "XX-Q2-1008"), ("24-0113", "24-0114"), ("26-08-0413", "26-08-0412"),
])
def test_codes_are_whole_and_one_digit_keeps_requests_apart(left, right):
    items = [RequestText(key, TEXT.format(code), date(2027, 1, 4))
             for key, code in (("a", left), ("b", right), ("c", left))]
    assert [f.value for f in read_ask(items[0]).case_numbers] == [left]
    same = [set(p.member_keys) for p in suggest_piles(items) if p.relation == "same_request"]
    assert same == [{"a", "c"}]


@pytest.mark.parametrize("text", ["2022-2024", "970-555-0130", "2023-06-04"])
def test_years_phones_and_dates_are_not_codes(text):
    assert not read_ask(RequestText("a", TEXT.format(text), date(2027, 1, 4))).case_numbers

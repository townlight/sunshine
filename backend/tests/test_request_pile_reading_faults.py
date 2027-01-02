"""Reading faults that were found with the synthetic request sets."""

from datetime import date

import pytest

from townlight_records.request_pile import reading
from townlight_records.request_pile.grouping import read_requests, suggest_piles
from townlight_records.request_pile.reading import RequestText


def _items(*texts):
    return [RequestText(str(number), text, date(2027, 10, 12))
            for number, text in enumerate(texts)]


def _thing(text):
    return next(thing for thing in read_requests(_items(text)).things if thing.key == "0")


@pytest.mark.parametrize(("text", "addresses"), [
    ("the May 14 Cannery Road warehouse fire report", set()),
    ("permits for 14 Cannery Road from May 2027", {"14 cannery road"}),
    ("On Aug. 3 12 Oak Street was inspected", {"12 oak street"}),
    ("In May 14 Oak Street got a permit", {"14 oak street"}),
])
def test_a_day_of_a_month_is_not_a_house_number(text, addresses):
    assert set(_thing(text).addresses) == addresses


@pytest.mark.parametrize("words", [
    "FY 2027", "FY27", "FY 2026-27", "FY2026-27", "FY 26/27", "FY 2026-2027",
    "fiscal year 2026-27", "fiscal year 2027", "fiscal year 2026-2027",
])
def test_every_way_to_write_a_fiscal_year_is_the_same_year(words):
    assert _thing(f"the street budget for {words}").period == (
        date(2026, 7, 1), date(2027, 6, 30))


LETTER = ("Please send the noise complaints and the written warnings about late concerts on the "
          "town green between June 1, 2027 and August 31, 2027.")


def test_a_form_letter_with_another_name_below_it_is_a_repeat():
    piles = suggest_piles(_items(LETTER, LETTER + "\nThank you,\nMarla Quist"), ())
    assert [len(pile.member_keys) for pile in piles if pile.relation == "same_request"] == [2]


@pytest.mark.parametrize("change", [
    ("June 1, 2027", "June 1, 2026"),
    ("the town green", "the Harrow Pier"),
])
def test_a_copied_letter_about_something_else_stays_apart(change):
    piles = suggest_piles(_items(LETTER, LETTER.replace(*change)), ())
    assert not [pile for pile in piles if pile.relation == "same_request"]


def test_copied_letters_about_two_trucks_stay_apart():
    letter = ("Please send the odometer readings and tire rotation sheets of the "
              "yellow truck 12 between June 1, 2027 and August 31, 2027.")
    same = suggest_piles(_items(letter, letter + "\nThanks, Orrin Pell"), ())
    other = suggest_piles(_items(letter, letter.replace("truck 12", "truck 14")), ())
    assert [pile.relation for pile in same] == ["same_request"]
    assert not [pile for pile in other if pile.relation == "same_request"]


def test_a_kept_reading_is_the_same_as_a_new_one():
    """A request that uses no learned word is not read twice. The answer must not change."""
    texts = [
        "Please send the emails between Marla Quist and the Harrow Pier project.",
        "please send what marla quist wrote about the harrow pier project",
        "Please send the noise complaints for 14 Oak Street from May 2027.",
        "Town of Merrowby: the Merrowby salary list for 2026.",
        "I want the merrowby dog license list. Thanks, Orrin Pell",
        "I want the dog license list.", "", "the quist contract",
    ]
    items = _items(*texts)
    names, projects, town = reading.learn_vocabulary(items)
    assert names and town
    kept = [reading.read_ask_with_names(item, names, projects, town) for item in items]
    assert kept == [reading._parse(item, names, projects, town) for item in items]
    assert kept[2] is reading.read_ask(items[2]) and kept[1] != reading.read_ask(items[1])

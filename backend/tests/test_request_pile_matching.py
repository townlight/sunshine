"""The repeat finder: what joins, what must stay apart, and what a town record can tie together."""
from __future__ import annotations

import itertools
from datetime import date

import pytest

from townlight_records.request_pile.asides import without_asides
from townlight_records.request_pile.grouping import Pile, suggest_piles
from townlight_records.request_pile.links import Link, learn_links, named_things
from townlight_records.request_pile.reading import RequestText, read_ask
from townlight_records.request_pile.spelling import repair_texts

RECEIVED = date(2027, 6, 15)


def _items(*texts: str) -> list[RequestText]:
    return [RequestText(f"q{index}", text, RECEIVED) for index, text in enumerate(texts)]


def _same(items: list[RequestText], links: tuple[Link, ...] = ()) -> list[Pile]:
    return [pile for pile in suggest_piles(items, links) if pile.relation == "same_request"]


@pytest.mark.parametrize("texts", [
    # A side remark does not make another request.
    ("Please send the Planning Board minutes for March 2026.",
     ("Please send the Planning Board minutes for March 2026. I want to check the vote on the "
     "budget for the new park.")),
    # The same person, project and papers in other words and another order.
    ("Send me the emails between Orrin Vantwell and Quellish Builders LLC for May 2026.",
     "I would like all correspondence of Quellish Builders with Orrin Vantwell in May 2026."),
    # English and Spanish.
    ("Please send the building permits for 14 Merrowby Lane for 2024.",
     "Solicito los permisos de construccion para 14 Merrowby Lane durante el ano 2024."),
    # A slip of the pen.
    ("Please send the inspection reports for 9 Tolverne Court for February 2025.",
     "pls send the inspecton reports for 9 Tolverne Ct for febuary 2025"),
    # The case number is enough when one text gives no dates.
    ("Please send the police report for incident 25-0712-0447.",
     "I need the incident report, number 25-0712-0447, for July 12, 2025."),
])
def test_other_words_for_the_same_request_join(texts):
    piles = _same(_items(*texts))
    assert [pile.member_keys for pile in piles] == [("q0", "q1")]


@pytest.mark.parametrize("texts", [
    ("Please send the police report for incident 25-0712-0447.",
     "Please send the police report for incident 25-0712-0448."),
    ("Send the invoices for the Merrowby Lane sidewalk project for 2025.",
     "Send the invoices for the Tolverne Court sidewalk project for 2025."),
    ("Send the emails about the roof job with Quellish Builders for May 2026.",
     "Send the emails about the roof job with Dunmarrow Roofing for May 2026."),
    ("Please send all food truck permits issued in 2025.",
     "Please send all water connection permits issued in 2025."),
    ("Please send the invoices for 14 Merrowby Lane for 2024.",
     "Please send the purchase orders for 14 Merrowby Lane for 2024."),
    # Part of a request is not the same request.
    ("Please send the body camera index for incident INC-2025-0061 for July 2025.",
     ("Please send the incident report, the arrest report and the body camera index for "
     "incident INC-2025-0061 for July 2025.")),
    ("Please send the plans for the Riverwalk Trail Phase 2 project for 2025.",
     "Please send the plans for the Riverwalk Trail Phase 3 project for 2025."),
    ("Please send the Planning Board minutes for March 2026.",
     "Please send the Conservation Commission minutes for March 2026."),
    ("Please send the building permits for 14 Merrowby Lane for 2024.",
     "Please send the building permits for 14 Merrowby Lane for 2025."),
    # Nobody can tell which street this is, so the same words are not the same request.
    ("Please send everything about what happened on my street.",
     "Please send everything about what happened on my street."),
])
def test_a_conflict_keeps_requests_apart(texts):
    assert _same(_items(*texts)) == []


def test_a_long_list_does_not_swallow_a_small_request():
    long_list = ("Please send all of the following for 2025: 1) all building permits for "
                 "14 Merrowby Lane 2) all police logs 3) all election results 4) all dog licenses "
                 "5) all payroll records 6) all library programs 7) all water test results")
    items = _items(long_list, "Please send the building permits for 14 Merrowby Lane for 2025.")
    assert _same(items) == []
    assert len(_same(_items(long_list, long_list))) == 1


def test_input_order_does_not_change_the_piles():
    items = _items(
        "Please send the building permits for 14 Merrowby Lane for 2024.",
        "Copies of building permits, 14 Merrowby Lane, calendar year 2024.",
        "Please send the invoices for 14 Merrowby Lane for 2024.",
        "Please send the building permits for 16 Merrowby Lane for 2024.",
    )
    first = suggest_piles(items)
    assert all(suggest_piles(list(order)) == first for order in itertools.permutations(items))


@pytest.mark.parametrize(("words", "start", "end"), [
    ("the first six months of 2023", (2023, 1, 1), (2023, 6, 30)),
    ("the last six months of 2023", (2023, 7, 1), (2023, 12, 31)),
    ("09/01/2025 to 12/31/2025", (2025, 9, 1), (2025, 12, 31)),
    ("2026-01-01 to 2026-03-31", (2026, 1, 1), (2026, 3, 31)),
    ("May, June and July of 2026", (2026, 5, 1), (2026, 7, 31)),
    ("march 2026", (2026, 3, 1), (2026, 3, 31)),
    ("March of this year (2026)", (2026, 3, 1), (2026, 3, 31)),
    ("8/14/26", (2026, 8, 14), (2026, 8, 14)),
    ("summer 2025 (June 1 to Sept 1)", (2025, 6, 1), (2025, 9, 1)),
    ("del 1 de marzo al 31 de mayo de 2025", (2025, 3, 1), (2025, 5, 31)),
])
def test_more_ways_to_write_a_period(words, start, end):
    ask = read_ask(RequestText("d", f"Please send the police log for {words}.", RECEIVED))
    assert (ask.period_start, ask.period_end) == (date(*start), date(*end))


def test_spelling_repair_leaves_real_words_and_names_alone():
    texts = ["I am writing a story about the reports filed by Mr. Brige.",
             "please send the minuts", "Please send the minutes.", "Quellish Builders", "Quellish Builders",
             "Quellish Builders", "the quelish job"]
    fixed = repair_texts(texts)
    assert fixed[0] == texts[0]
    assert fixed[1] == "please send the minutes"
    assert fixed[6] == "the quellish job"


def test_asides_are_blanked_and_the_length_stays():
    text = "Please send the minutes. I want to see who voted for the budget. Send the packet."
    plain = without_asides(text)
    assert len(plain) == len(text)
    assert "budget" not in plain
    assert "minutes" in plain
    assert "packet" in plain


PERMIT = ("permit-118.txt", "Building permit. Parcel MB-0204. Site: 14 Merrowby Lane.")
CODE_REQUEST = "Please send the building permits for parcel MB-0204 for 2024."
PLACE_REQUEST = "Please send the building permits for 14 Merrowby Lane for 2024."


def _learn(items: list[RequestText], *records: tuple[str, str]) -> tuple[Link, ...]:
    codes, _addresses = named_things(items)
    return learn_links(records, set(codes))


def test_a_town_record_ties_a_parcel_number_to_an_address():
    items = _items(CODE_REQUEST, PLACE_REQUEST)
    assert _same(items) == []
    piles = _same(items, _learn(items, PERMIT))
    assert [pile.member_keys for pile in piles] == [("q0", "q1")]
    reasons = " ".join(piles[0].reasons.values())
    assert 'The town record "permit-118.txt" gives 14 Merrowby Lane for MB-0204.' in reasons
    assert "Same address: MB-0204" not in reasons


def test_records_that_disagree_make_no_link():
    items = _items(CODE_REQUEST, PLACE_REQUEST)
    other = ("permit-119.txt", "Building permit. Parcel MB-0204. Site: 90 Tolverne Court.")
    assert _learn(items, PERMIT, other) == ()


def test_two_codes_at_one_address_need_the_same_day():
    first = "Incident INC-2025-0061 at 14 Merrowby Lane on July 12, 2025."
    second = "Incident INC-2025-0077 at 14 Merrowby Lane on July 30, 2025."
    records = (("a.txt", first), ("b.txt", second))
    ask = "Please send the police report for {} for July 2025."
    by_code = ask.format("incident INC-2025-0061")
    vague = _items(by_code, ask.format("14 Merrowby Lane"))
    assert _same(vague, _learn(vague, *records)) == []
    exact = _items(by_code, "Please send the police report for the call at 14 Merrowby Lane on "
                            "July 12, 2025, for July 2025.")
    assert len(_same(exact, _learn(exact, *records))) == 1
    wrong = _items(by_code, "Please send the police report for the call at 14 Merrowby Lane on "
                            "July 30, 2025, for July 2025.")
    assert _same(wrong, _learn(wrong, *records)) == []


def test_a_list_of_parcels_ties_each_code_to_its_own_address():
    roll = ("roll.txt", ("Parcel MB-0204, 14 Merrowby Lane, assessed 2024. "
                        "Parcel MB-0311, 90 Tolverne Court, assessed 2024. "
                        "Parcel MB-0412, 3 Hesperly Road, assessed 2024."))
    items = _items(CODE_REQUEST, "Please send the permits for parcel MB-0311 for 2024.")
    assert {link.code: link.address for link in _learn(items, roll)} == {
        "mb0204": "14 merrowby lane", "mb0311": "90 tolverne court"}


def test_each_reason_says_only_what_that_request_says():
    items = _items(CODE_REQUEST, PLACE_REQUEST, "Building permits, 14 Merrowby Lane, 2024 please.")
    pile = _same(items, _learn(items, PERMIT))[0]
    assert pile.reasons["q0"].startswith("The town record")
    assert pile.reasons["q1"].startswith("Same address: 14 Merrowby Lane.")
    assert all("Same period: 2024." in reason for reason in pile.reasons.values())

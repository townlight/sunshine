"""Hand-written tests for the looser repeat rule, clean names and subject bridges."""
from __future__ import annotations

from datetime import date

from townlight_records.request_pile.grouping import Pile, suggest_piles
from townlight_records.request_pile.marks import suggest_marks
from townlight_records.request_pile.reading import RequestText, read_ask


def _r(key: str, text: str, received: date = date(2027, 6, 15)) -> RequestText:
    return RequestText(key, text, received)


def _together(piles: list[Pile], left: str, right: str, relation: str) -> bool:
    return any(left in pile.member_keys and right in pile.member_keys
               and pile.relation == relation for pile in piles)


# One base request has a code, an address and two kinds of records.
# Each variant drops one identifier or adds a reason, greeting or delivery wish.
DETAIL_MATTERS = [
    ("parcel PX-6142", "7 Bracken Hollow Road", "invoices", "site plans"),
    ("case CV-3098", "23 Orchard Bend", "police log", "property cards"),
    ("permit 58231", "11 Lantern Ridge Road", "building permits", "purchase orders"),
    ("account 94017", "5 Harbor Fern Court", "septic records", "bids"),
    ("contract TR-7044", "18 Willowgate Path", "meeting minutes", "water test results"),
    ("parcel PX-6188", "42 Foxglove Terrace", "inspection cards", "abatement records"),
    ("case CV-3125", "9 Bellhaven Street", "emails", "surveys"),
    ("permit 58277", "31 Alderwick Lane", "kennel permits", "tax bills"),
    ("account 94083", "16 Thistledown Way", "deeds", "budgets"),
    ("contract TR-7091", "27 Marigold Crossing", "voter lists", "site plans"),
]

REASON = (
    " I want to see who voted for the park plan because it is about the budget vote. "
    "I am helping my mother at 99 False Road."
)


def detail_drop_cases() -> list[tuple[str, str, str]]:
    cases: list[tuple[str, str, str]] = []
    for index, (code, address, first, second) in enumerate(DETAIL_MATTERS):
        base_text = f"Please send the {first} and {second} for {code} at {address} for 2025."
        base = f"D{index}base"
        cases.append((base, base_text, base_text))
        cases.append((
            f"D{index}code",
            base_text,
            f"Request for copies of the {first} and {second} for {address} for 2025.",
        ))
        cases.append((
            f"D{index}addr",
            base_text,
            f"Please send the {first} and {second} for {code} for 2025.",
        ))
        cases.append((f"D{index}reason", base_text, base_text + REASON))
        cases.append((f"D{index}greet", base_text, "Hello, " + base_text[0].lower()
                      + base_text[1:]))
        cases.append((f"D{index}deliver", base_text,
                      base_text + " Email them if that is easier."))
    return cases


def test_detail_drop_variants_still_join():
    cases = detail_drop_cases()
    assert len(cases) >= 40
    for index in range(len(DETAIL_MATTERS)):
        base_key = f"D{index}base"
        base_text = next(text for key, text, _ in cases if key == base_key)
        variants = [(key, text) for key, _, text in cases if key != base_key
                    and key.startswith(f"D{index}")]
        assert len(variants) == 5
        for key, text in variants:
            piles = suggest_piles([_r(base_key, base_text), _r(key, text)])
            assert _together(piles, base_key, key, "same_request"), (base_key, key)


def test_reason_words_add_no_name_family_or_identifier():
    base = _r("base", "Please send the invoices for Tamsin Excavating at 7 Bracken "
                      "Hollow Road for 2025.")
    noisy = _r("noisy", "Please send the invoices for Tamsin Excavating at 7 Bracken "
                        "Hollow Road for 2025. I want to see who voted for the park plan "
                        "because Morwix Works helped my mother at 99 False Road.")
    piles = suggest_piles([base, noisy])
    assert _together(piles, "base", "noisy", "same_request")
    clean_ask = read_ask(base)
    noisy_ask = read_ask(noisy)
    assert [x.value for x in noisy_ask.record_kinds] == [
        x.value for x in clean_ask.record_kinds]
    assert [x.value for x in noisy_ask.families] == [x.value for x in clean_ask.families]
    assert [x.value for x in noisy_ask.addresses] == [
        x.value for x in clean_ask.addresses]
    assert noisy_ask.identifiers == clean_ask.identifiers


# Same strong thing and period, other main records: never same request, same subject.
SUBJECT_ROWS = [
    ("address", "3 Sedge Meadow Lane", "invoices", "site plans", "2024"),
    ("address", "19 Quarry Bend Road", "police log", "property cards", "2023"),
    ("address", "8 Osprey Landing", "building permits", "bids", "2022"),
    ("address", "44 Kettlebrook Way", "septic records", "water test results", "2021"),
    ("address", "12 Marrow Field Court", "minutes", "tax bills", "2020"),
    ("address", "26 Fernhill Street", "inspection cards", "budgets", "2024"),
    ("address", "5 Hollow Pine Drive", "kennel permits", "deeds", "2023"),
    ("address", "30 Bramblegate Road", "emails", "surveys", "2022"),
    ("address", "17 Saltmarsh Place", "abatement records", "voter lists", "2021"),
    ("address", "2 Wickham Terrace", "purchase orders", "site plans", "2020"),
    ("project", "Fennel Creek Culvert Replacement", "invoices", "site plans", "2024"),
    ("project", "Larkspur Dam Spillway Repair", "police log", "property cards", "2023"),
    ("project", "Mallow Run Bridge Project", "building permits", "bids", "2022"),
    ("project", "Old Quarry Ramp Replacement", "septic records", "water test results",
     "2021"),
    ("project", "Tansy Hill Roof Repair", "minutes", "tax bills", "2020"),
    ("project", "Wickford Lane Sidewalk Replacement", "inspection cards", "budgets", "2024"),
    ("project", "Alderway Water Main Project", "kennel permits", "deeds", "2023"),
    ("project", "Redpoll Crossing Tree Removal", "emails", "surveys", "2022"),
    ("company", "Tamsin Excavating", "invoices", "site plans", "2024"),
    ("company", "Bracken Ridge Roofing", "police log", "property cards", "2023"),
    ("company", "Ostler Supply", "building permits", "bids", "2022"),
    ("company", "Pellow Plumbing", "septic records", "water test results", "2021"),
    ("company", "Rookery Electrical", "minutes", "tax bills", "2020"),
    ("company", "Gorse Hill Paving", "inspection cards", "budgets", "2024"),
    ("company", "Wrenfield Survey Associates", "kennel permits", "deeds", "2023"),
    ("company", "Cinderbrook Excavating", "emails", "surveys", "2022"),
    ("case", "parcel QR-5510", "invoices", "site plans", "2024"),
    ("case", "case ZX-8104", "police log", "property cards", "2023"),
    ("case", "permit 61504", "building permits", "bids", "2022"),
    ("case", "account 73318", "septic records", "water test results", "2021"),
    ("case", "contract CT-2290", "minutes", "tax bills", "2020"),
    ("case", "parcel QR-5577", "inspection cards", "budgets", "2024"),
    ("case", "case ZX-8149", "kennel permits", "deeds", "2023"),
    ("case", "permit 61582", "emails", "surveys", "2022"),
]


def test_other_main_records_stay_same_subject():
    assert len(SUBJECT_ROWS) >= 30
    for index, (kind, anchor, first, second, year) in enumerate(SUBJECT_ROWS):
        left = _r(f"S{index}a", f"Please send the {first} for {anchor} for {year}.")
        right = _r(f"S{index}b", f"Request for copies of the {second} for {anchor} "
                                 f"during {year}.")
        piles = suggest_piles([left, right])
        assert not _together(piles, left.key, right.key, "same_request"), (index, kind)
        assert _together(piles, left.key, right.key, "same_subject"), (index, kind)


# One digit changed in a code, a house number or a year is never a same request.
def digit_change_cases() -> list[tuple[str, str, str]]:
    cases: list[tuple[str, str, str]] = []
    addresses = [
        "4 Sorrel Bend", "12 Fennwick Row", "28 Larkfield Road", "7 Bramble Hollow",
        "19 Kestrel Croft", "33 Waverly Green", "6 Tansy Mews", "41 Old Mill Lane",
        "9 Harrowgate Close", "15 Quillon Walk", "22 Meadow Fern", "30 Pellow Street",
        "11 Cinder Row", "25 Gorse Way", "8 Linchpin Court",
    ]
    for index, address in enumerate(addresses):
        code = f"PC-{4100 + index}"
        other = f"PC-{4101 + index}"
        text = (f"Please send the invoices and site plans for parcel {code} at {address} "
                f"for 2023.")
        changed = (f"Please send the invoices and site plans for parcel {other} at {address} "
                   f"for 2023.")
        cases.append((f"code{index}", text, changed))
    for index in range(15):
        number = 10 + index
        other = number + 1
        street = ["Sable Court", "Quill Road", "Pine Hollow Road", "Alder Bend",
                  "Marrow Close"][index % 5]
        text = (f"Please send the police log and call sheets for {number} {street} "
                f"for 2022.")
        changed = (f"Please send the police log and call sheets for {other} {street} "
                   f"for 2022.")
        cases.append((f"house{index}", text, changed))
    for index in range(15):
        year = 2010 + index
        other = year + 1
        anchor = ["Tamsin Excavating", "Bracken Ridge Roofing", "Ostler Supply",
                  "Pellow Plumbing", "Rookery Electrical"][index % 5]
        text = f"Please send the invoices and site plans for {anchor} for {year}."
        changed = f"Please send the invoices and site plans for {anchor} for {other}."
        cases.append((f"year{index}", text, changed))
    return cases


def test_one_changed_digit_never_same_request():
    cases = digit_change_cases()
    assert len(cases) >= 40
    for key, left_text, right_text in cases:
        piles = suggest_piles([_r(key + "a", left_text), _r(key + "b", right_text)])
        assert not _together(piles, key + "a", key + "b", "same_request"), key


def test_first_six_months_is_not_the_whole_year():
    left = _r("half", "Please send the invoices for parcel PC-4100 at 4 Sorrel Bend "
                       "for the first six months of 2025.")
    right = _r("year", "Please send the invoices for parcel PC-4100 at 4 Sorrel Bend "
                       "for 2025.")
    piles = suggest_piles([left, right])
    assert not _together(piles, "half", "year", "same_request")
    assert _together(piles, "half", "year", "same_subject")
    ask = read_ask(left)
    assert (ask.period_start, ask.period_end) == (date(2025, 1, 1), date(2025, 6, 30))


def test_one_matter_fifteen_texts_five_ways_and_neighbour_stays_out():
    matter_texts = [
        "Please send the invoices for the work on Harrowfen Road for calendar year 2025.",
        "Request for copies of the invoices for work on Harrowfen Road during 2025.",
        "I need the invoices for Harrowfen Road for 2025.",
        "Please send the invoices for Tamsin Excavating for calendar year 2025.",
        "Requesting invoices for Tamsin Excavating during 2025.",
        "Can you send the invoices for Tamsin Excavating for 2025?",
        "Please send the invoices for Harrowfen Road Culvert Replacement for 2025.",
        "Request for invoices for Harrowfen Road Culvert Replacement during 2025.",
        "Send copies of the invoices for Harrowfen Road Culvert Replacement, 2025.",
        "Please send the invoices for Tamsin for calendar year 2025.",
        "Requesting the invoices for Tamsin during 2025.",
        "Can you send the invoices for Tamsin for 2025?",
        ("Please send the invoices for Tamsin Excavating for Harrowfen Road Culvert "
         "Replacement for 2025."),
        ("Request for invoices for Tamsin Excavating on the Harrowfen Road Culvert "
         "Replacement job during 2025."),
        ("Send the invoices for Tamsin Excavating at Harrowfen Road Culvert Replacement "
         "for 2025."),
    ]
    neighbour_texts = [
        "Please send the site plans for Harrowfen Road Sidewalk Repair for calendar year 2025.",
        "Request for site plans for Harrowfen Road Sidewalk Repair during 2025.",
        "Please send the site plans for the work on Harrowfen Road for calendar year 2025.",
    ]
    matter_keys = {f"M{i}" for i in range(len(matter_texts))}
    neighbour_keys = {f"N{i}" for i in range(len(neighbour_texts))}
    items = [_r(f"M{i}", text) for i, text in enumerate(matter_texts)]
    items += [_r(f"N{i}", text) for i, text in enumerate(neighbour_texts)]
    piles = suggest_piles(items)
    subjects = [pile for pile in piles if pile.relation == "same_subject"]
    best = max(subjects, key=lambda pile: len(matter_keys & set(pile.member_keys)))
    assert len(matter_keys & set(best.member_keys)) >= 13
    assert not (neighbour_keys & set(best.member_keys))


CLEAR_UNUSUAL = [
    "Please send the snow plow routes for 2024.",
    "Send the parking tickets from 12 Sorrel Bend for 2025.",
    "I need the tree inventory for 2023.",
    "Please send the fire hydrant maps for 2022.",
    "Send the bus schedules for 2024.",
    "Please send the lifeguard rosters for 2023.",
    "I want the community calendar for 2025.",
    "Send the equipment checklists for 2022.",
    "Please send the street sweeper schedules for 2024.",
    "Send the recycling calendars for 2023.",
    "Please send the fuel receipts for 2021.",
    "Send the bank statements for 2022.",
    "I need the travel vouchers for 2024.",
    "Please send the credit card statements for 2023.",
    "Send the grant award letters for 2020.",
    "Please send the maintenance tickets for 2022.",
    "I want the vehicle inspection stickers for 2024.",
    "Send the trail maps for 2023.",
    "Please send the pool schedules for 2022.",
    "Send the beach passes for 2021.",
    "Please send the snow plow routes for 18 Fenwick Road.",
    "Send the parking tickets for 7 Oakum Street.",
    "I need the tree inventory for Tamsin Park.",
    "Please send the fire hydrant maps for Pellow Hill.",
    "Send the bus schedules for 9 Kestrel Lane.",
    "Please send the lifeguard rosters for Lake Bramble.",
    "I want the community calendar for Town Hall.",
    "Send the equipment checklists for the Highway Barn.",
    "Please send the street sweeper schedules for Market Square.",
    "Send the recycling calendars for 4 Sorrel Bend.",
    "Please send the fuel receipts for the Police Garage.",
    "Send the bank statements for the Town Accountant.",
    "I need the travel vouchers for the Finance Office.",
    "Please send the credit card statements for the Town Clerk.",
    "Send the grant award letters for the Library Roof Repair.",
    "Please send the maintenance tickets for 15 Quillon Walk.",
    "I want the vehicle inspection stickers for the Fire Station.",
    "Send the trail maps for Old Quarry Hill.",
    "Please send the pool schedules for Memorial Beach.",
    "Send the beach passes for 26 Fernhill Street.",
]


def test_forty_unusual_record_kinds_are_not_vague():
    assert len(CLEAR_UNUSUAL) >= 40
    for index, text in enumerate(CLEAR_UNUSUAL):
        marks = suggest_marks(_r(f"U{index}", text), [])
        assert all(mark.kind != "too_vague" for mark in marks), (text, marks)


def test_codes_stay_whole_and_pieces_are_not_identifiers():
    ask = read_ask(_r("clean", "Please send the invoices for parcel PC-0412 at "
                                "09 Kestrel Lane for 2023, case C1."))
    assert "PC-0412" in [found.value for found in ask.case_numbers]
    identifiers = {found.value for found in ask.identifiers}
    assert "PC-0412" in identifiers
    for piece in ("pc", "0412", "09", "01", "2023", "c1", "C1"):
        assert piece not in identifiers


def test_company_ending_partners_and_word_order_do_not_split_names():
    rows = [
        ("Please send the invoices for Tamsin Roofing Partners for 2024.",
         "Please send the invoices for Roofing Tamsin Inc. for 2024."),
        ("Please send the invoices for Ostler Supply Co. for 2023.",
         "Request for invoices for Supply Ostler LLC covering 2023."),
    ]
    for index, (left_text, right_text) in enumerate(rows):
        piles = suggest_piles([_r(f"C{index}a", left_text), _r(f"C{index}b", right_text)])
        assert _together(piles, f"C{index}a", f"C{index}b", "same_request")
    base = _r("good", "Good morning. Please send the invoices for Tamsin Roofing for 2024.")
    other = _r("plain", "Please send the invoices for Tamsin Roofing for 2024.")
    piles = suggest_piles([base, other])
    assert _together(piles, "good", "plain", "same_request")
    assert "good" not in read_ask(base).name_words

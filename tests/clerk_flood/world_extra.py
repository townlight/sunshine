# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Build the record-holding entities and meeting schedule for the shared world."""

from __future__ import annotations

from datetime import date, timedelta

from world_helpers import _iso, _spread


def build_extra(profile: dict, pfx: dict, key: str, addresses: list[dict],
                people_pool: list[str], projects: list[dict], doc_start: date,
                doc_end: date, start_year: int, end_year: int) -> dict:
    # Elections, liquor, housing, water, health, septic, licenses, etc.
    election_filings = []
    filing_count = 60 if key == "big" else 20
    filing_dates = _spread(doc_start + timedelta(days=30), doc_end - timedelta(days=30), filing_count, jitter=f"{key}-elec")
    for index in range(filing_count):
        day = filing_dates[index]
        election_filings.append({
            "number": f"{pfx['election']}-{day.year}-{index + 1:03d}",
            "title": ["Notice of municipal election", "Candidate nomination petition", "Polling place designation",
                      "Ballot question notice", "Election results certification"][index % 5],
            "year": day.year,
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "candidate": people_pool[index % len(people_pool)],
        })
    liquor_licenses = []
    liquor_count = 44 if key == "big" else 12
    for index in range(liquor_count):
        day = _spread(doc_start + timedelta(days=40), doc_end - timedelta(days=40), liquor_count, jitter=f"{key}-liq")[index]
        addr = addresses[index % len(addresses)]
        holder = (profile["org_names"] + people_pool)[index % (len(profile["org_names"]) + len(people_pool))]
        liquor_licenses.append({
            "number": f"{pfx['liquor']}-{day.year}-{index + 1:03d}",
            "holder": holder,
            "address": addr["address"],
            "type": ["tavern", "restaurant", "beer and wine", "special event", "package store"][index % 5],
            "status": ["active", "pending", "renewal due", "suspended"][index % 4],
            "year": day.year,
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
        })
    housing_cases = []
    housing_count = 60 if key == "big" else 10
    for index in range(housing_count):
        day = _spread(doc_start + timedelta(days=50), doc_end - timedelta(days=50), housing_count, jitter=f"{key}-hou")[index]
        addr = addresses[index % len(addresses)]
        housing_cases.append({
            "number": f"{pfx['housing']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "applicant": people_pool[(index + 12) % len(people_pool)],
            "program": ["rental assistance", "home repair grant", "first-time buyer", "fair housing complaint"][index % 4],
            "year": day.year,
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "status": ["open", "approved", "closed", "waitlist"][index % 4],
        })
    water_samples = []
    for index in range(100 if key == "big" else 40):
        day = _spread(doc_start + timedelta(days=20), doc_end - timedelta(days=20), 100 if key == "big" else 40, jitter=f"{key}-water")[index]
        addr = addresses[index % len(addresses)]
        water_samples.append({
            "number": f"{pfx['water']}-{day.year}-{index + 1:03d}",
            "site": addr["address"],
            "analyte": ["lead", "copper", "nitrate", "coliform bacteria", "turbidity", "chlorine residual"][index % 6],
            "result": ["below action level", "within range", "detected below limit", "resample required"][index % 4],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
        })
    health_files = []
    for index in range(48):
        day = _spread(doc_start + timedelta(days=30), doc_end - timedelta(days=30), 48, jitter=f"{key}-health")[index]
        addr = addresses[index % len(addresses)]
        health_files.append({
            "number": f"{pfx['health']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "subject": ["food service inspection", "well water sample", "housing complaint", "nuisance complaint",
                        "tanning bed inspection"][index % 5],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "status": ["closed", "open", "reinspection scheduled"][index % 3],
        })
    septic_files = []
    for index in range(48):
        day = _spread(doc_start + timedelta(days=30), doc_end - timedelta(days=30), 48, jitter=f"{key}-septic")[index]
        addr = addresses[index % len(addresses)]
        septic_files.append({
            "number": f"{pfx['septic']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "system": ["Title 5 conventional", "mounded system", "shared system", "new construction", "repair permit"][index % 5],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "status": ["approved", "passed", "failed", "pending"][index % 4],
        })
    dog_licenses = []
    dog_names = ["Biscuit", "Maggie", "Duke", "Luna", "Scout", "Bella", "Rocky", "Daisy", "Max", "Sadie"]
    for index in range(60 if key == "small" else 20):
        day = _spread(doc_start + timedelta(days=120), doc_end - timedelta(days=30), 60 if key == "small" else 20, jitter=f"{key}-dog")[index]
        dog_licenses.append({
            "number": f"{pfx['dog']}-{day.year}-{index + 1:03d}",
            "owner": people_pool[(index + 20) % len(people_pool)],
            "dog": dog_names[index % len(dog_names)],
            "breed": ["Labrador mix", "beagle", "terrier", "shepherd mix", "golden retriever", "corgi"][index % 6],
            "address": addresses[index % len(addresses)]["address"],
            "year": day.year,
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "status": ["current", "expired", "renewed"][index % 3],
        })
    businesses = []
    business_names = [
        "Brookside Auto Repair", "Quarry Brook Antiques", "Maple Lane Farm Stand",
        "Stonewall Pottery", "Ferry Lane Bait & Tackle", "Elm Street Bakery",
        "Mill Street Books", "Hollow Road Woodworks", "Ridge Road Apiary",
        "Cross Street Garage", "Meadow Lane Florist", "Old Turnpike Antiques",
    ]
    for index in range(48 if key == "small" else 16):
        day = _spread(doc_start + timedelta(days=90), doc_end - timedelta(days=30), 48 if key == "small" else 16, jitter=f"{key}-biz")[index]
        businesses.append({
            "number": f"{pfx['business']}-{day.year}-{index + 1:03d}",
            "name": business_names[index % len(business_names)],
            "owner": people_pool[(index + 30) % len(people_pool)],
            "address": addresses[index % len(addresses)]["address"],
            "filed": _iso(day),
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
        })
    zoning_files = []
    for index in range(40 if key == "small" else 16):
        day = _spread(doc_start + timedelta(days=70), doc_end - timedelta(days=30), 40 if key == "small" else 16, jitter=f"{key}-zba")[index]
        addr = addresses[index % len(addresses)]
        zoning_files.append({
            "number": f"{pfx['zoning']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "applicant": addr["owner"] if index % 2 else people_pool[(index + 5) % len(people_pool)],
            "request": ["variance for setback", "special permit for accessory dwelling", "appeal of building permit",
                        "sign height variance", "nonconforming use extension"][index % 5],
            "year": day.year,
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "status": ["approved", "denied", "continued", "withdrawn"][index % 4],
        })
    cemetery_plots = []
    for index in range(30 if key == "small" else 10):
        day = _spread(doc_start + timedelta(days=200), doc_end - timedelta(days=30), 30 if key == "small" else 10, jitter=f"{key}-cem")[index]
        cemetery_plots.append({
            "number": f"{pfx['cemetery']}-{day.year}-{index + 1:03d}",
            "plot": f"Section {chr(65 + index % 4)} Lot {index + 1}",
            "holder": f"{profile['last_names'][index % len(profile['last_names'])]} family",
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
            "status": ["occupied", "reserved", "available"][index % 3],
        })
    historical_items = []
    for index in range(30 if key == "small" else 10):
        day = _spread(doc_start + timedelta(days=100), doc_end - timedelta(days=30), 30 if key == "small" else 10, jitter=f"{key}-hist")[index]
        historical_items.append({
            "number": f"{pfx['historical']}-{day.year}-{index + 1:03d}",
            "title": ["Quarry Brook schoolhouse survey", "Old mill ruins inventory", "Barn survey project",
                      "Cemetery stone survey", "Historic district walking tour", "Stone wall documentation"][index % 6],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
        })
    conservation_files = []
    for index in range(30 if key == "small" else 10):
        day = _spread(doc_start + timedelta(days=80), doc_end - timedelta(days=30), 30 if key == "small" else 10, jitter=f"{key}-con")[index]
        addr = addresses[index % len(addresses)]
        conservation_files.append({
            "number": f"{pfx['conservation']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "subject": ["wetland delineation", "stream crossing filing", "shoreline buffer",
                        "vernal pool review", "forest cutting plan"][index % 5],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
            "status": ["approved", "conditioned", "pending", "denied"][index % 4],
        })
    aging_cases = []
    for index in range(20 if key == "small" else 8):
        day = _spread(doc_start + timedelta(days=110), doc_end - timedelta(days=30), 20 if key == "small" else 8, jitter=f"{key}-age")[index]
        aging_cases.append({
            "number": f"{pfx['aging']}-{day.year}-{index + 1:03d}",
            "participant": people_pool[(index + 42) % len(people_pool)],
            "service": ["meal delivery", "transportation voucher", "senior center program", "fuel assistance referral"][index % 4],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
        })
    animal_cases = []
    for index in range(20 if key == "small" else 8):
        day = _spread(doc_start + timedelta(days=95), doc_end - timedelta(days=30), 20 if key == "small" else 8, jitter=f"{key}-animal")[index]
        addr = addresses[index % len(addresses)]
        animal_cases.append({
            "number": f"{pfx['animal']}-{day.year}-{index + 1:03d}",
            "address": addr["address"],
            "subject": ["dog complaint", "stray dog pickup", "barking complaint", "kennel inspection", "wildlife call"][index % 5],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "officer": "Peggy Rowan",
        })
    counsel_subjects = [
        "Zoning appeal procedure", "Public records response guidance", "Contract signing authority",
        "Open meeting law question", "Tax title matter", "Right-of-way permit question",
        "Utility rate notice procedure", "Records retention and litigation hold",
    ]
    if key == "small":
        counsel_subjects = [
            "Zoning appeal procedure", "Public records response guidance", "Contract signing authority",
            "Open meeting law question", "Septic bylaw enforcement", "Tax title matter",
            "Road project easement question", "Town meeting article procedure",
        ]
    counsel_memos = []
    for index in range(40 if key == "big" else 20):
        day = _spread(doc_start + timedelta(days=60), doc_end - timedelta(days=40), 40 if key == "big" else 20, jitter=f"{key}-counsel")[index]
        counsel_memos.append({
            "number": f"{pfx['counsel']}-{day.year}-{index + 1:03d}",
            "subject": counsel_subjects[index % len(counsel_subjects)],
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "year": day.year,
        })
    library_patrons = [
        {"card": f"LIB-{1000 + index}", "name": people_pool[(index + 60) % len(people_pool)]}
        for index in range(24)
    ]
    budgets = [
        {"year": year, "title": f"Adopted budget fiscal year {year}"}
        for year in range(max(2024, start_year), end_year + 1)
    ]
    payment_registers = [
        {"month": f"{year}-{month:02d}"}
        for year in (2026, 2027)
        for month in range(1, 13)
        if date(year, month, 1) >= doc_start and date(year, month, 1) <= doc_end
    ]

    # Meeting schedules. Each meeting has a start and end.
    meetings = []
    if key == "big":
        tuesdays = []
        day = date(2023, 1, 3)
        while day <= date(2027, 12, 21):
            tuesdays.append(day)
            day += timedelta(days=7)
        for i, day in enumerate(tuesdays):
            meetings.append({
                "body": "City Council", "date": _iso(day), "start": f"{_iso(day)}T18:00:00",
                "end": f"{_iso(day)}T20:00:00", "room": "Council Chambers",
                "group": "council", "index": i,
            })
        # Special council meetings to reach 290 agendas.
        day = date(2023, 1, 23)
        for j in range(30):
            special = day + timedelta(days=j * 61)
            meetings.append({
                "body": "City Council", "date": _iso(special), "start": f"{_iso(special)}T17:30:00",
                "end": f"{_iso(special)}T19:00:00", "room": "Council Chambers",
                "group": "council", "index": len(tuesdays) + j,
            })
        boards = profile["boards"]
        for board_index, board in enumerate(boards):
            for j in range(35):
                m_day = date(2023, 1, 12) + timedelta(days=board_index * 11 + j * 52)
                if m_day > date(2027, 12, 20):
                    continue
                meetings.append({
                    "body": board, "date": _iso(m_day), "start": f"{_iso(m_day)}T18:00:00",
                    "end": f"{_iso(m_day)}T19:30:00", "room": "Meeting Room A",
                    "group": "board", "index": board_index * 40 + j,
                })
    else:
        sb_dates = _spread(date(1999, 3, 1), date(2027, 11, 15), 72, jitter="small-sb")
        for i, day in enumerate(sb_dates):
            meetings.append({
                "body": "Selectboard", "date": _iso(day), "start": f"{_iso(day)}T19:00:00",
                "end": f"{_iso(day)}T21:00:00", "room": "Town Hall",
                "group": "selectboard", "index": i,
            })
        for year in range(2000, 2028):
            day = date(year, 5, 6) if year % 2 == 0 else date(year, 6, 3)
            meetings.append({
                "body": "Annual Town Meeting", "date": _iso(day), "start": f"{_iso(day)}T19:00:00",
                "end": f"{_iso(day)}T22:00:00", "room": "Town Hall",
                "group": "town_meeting", "index": year - 2000,
            })
        for year in (2004, 2009, 2013, 2017, 2021, 2025):
            day = date(year, 10, 20)
            meetings.append({
                "body": "Special Town Meeting", "date": _iso(day), "start": f"{_iso(day)}T19:00:00",
                "end": f"{_iso(day)}T21:00:00", "room": "Town Hall",
                "group": "town_meeting", "index": 100 + year,
            })

    return {
        "election_filings": election_filings,
        "liquor_licenses": liquor_licenses,
        "housing_cases": housing_cases,
        "water_samples": water_samples,
        "health_files": health_files,
        "septic_files": septic_files,
        "dog_licenses": dog_licenses,
        "businesses": businesses,
        "zoning_files": zoning_files,
        "cemetery_plots": cemetery_plots,
        "historical_items": historical_items,
        "conservation_files": conservation_files,
        "aging_cases": aging_cases,
        "animal_cases": animal_cases,
        "counsel_memos": counsel_memos,
        "library_patrons": library_patrons,
        "budgets": budgets,
        "payment_registers": payment_registers,
        "meetings": meetings,
    }

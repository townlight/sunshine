# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Build the small shared world that documents and requests refer to."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from common import rng_for

HERE = Path(__file__).resolve().parent
PROFILE_DIR = HERE / "profiles"


def load_profile(name: str) -> dict:
    path = PROFILE_DIR / f"{name}.json"
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _fallback(profile: dict, name: str) -> str:
    prefixes = profile["prefixes"]
    if name in prefixes:
        return prefixes[name]
    return f"{name[:3].upper()}-{profile['key'][0].upper()}"


def _date_between(rng, start: date, end: date) -> date:
    span = (end - start).days
    return start + timedelta(days=rng.randrange(span + 1))


def _year_ranges(profile: dict) -> list[str]:
    start = profile["document_year_start"]
    end = profile["document_year_end"]
    ranges = [
        "January through June 2027",
        "July through December 2027",
        "2027",
        "2026",
        "2025",
        "2024",
        "2023 through 2025",
        "2026 and 2027",
        "January 2027",
        "October through December 2027",
    ]
    if start <= 2005:
        ranges.extend(
            [
                "1999 through 2005",
                "2006 through 2012",
                "2013 through 2019",
                "2020 through 2023",
            ]
        )
    if end >= 2027 and start < 2020:
        ranges.append(f"{start} through 2027")
    return ranges


def build_world(profile: dict) -> dict:
    key = profile["key"]
    rng = rng_for(key, "world", profile["seed"])
    pfx = {name: _fallback(profile, name) for name in (
        "permit", "inspection", "case", "po", "invoice", "incident", "arrest",
        "accident", "fire", "ordinance", "resolution", "contract", "bid",
        "election", "liquor", "water", "housing", "legal", "project", "parcel",
        "vendor", "staff", "library", "board", "warrant", "town_meeting",
        "results", "annual_report", "health", "septic", "zoning", "dog",
        "business", "road", "cemetery", "historical", "aging", "conservation",
        "animal", "police_log", "counsel", "wiring", "plumbing",
    )}
    departments = {item["slug"]: item for item in profile["departments"]}
    staff = list(profile["staff"])
    vendors = list(profile["vendors"])
    addresses = list(profile["addresses"])
    projects = list(profile["projects"])
    utility_accounts = list(profile["utility_accounts"])
    org_names = profile["org_names"]
    start_year = profile["document_year_start"]
    end_year = profile["document_year_end"]
    doc_start = date(start_year, 1, 1)
    doc_end = date(end_year, 12, 31)

    def person() -> str:
        return rng.choice(org_names + [s["name"] for s in staff])

    parcel_rows = [
        {
            "parcel": a["parcel"],
            "address": a["address"],
            "owner": a["owner"],
            "zoning": a["zoning"],
            "acres": a["acres"],
        }
        for a in addresses
    ]

    permits: list[dict] = []
    inspections: list[dict] = []
    permit_seq = 1
    inspection_seq = 1
    for index, addr in enumerate(addresses):
        for _ in range(2):
            p_year = max(2023, min(end_year, 2023 + (permit_seq % max(1, end_year - 2022))))
            p_year = max(p_year, start_year)
            number = f"{pfx['permit']}-{p_year}-{permit_seq:04d}"
            opened = _date_between(rng, date(p_year, 1, 1), date(p_year, 12, 28))
            valuation = rng.randrange(12000, 420000, 500)
            permit = {
                "number": number,
                "address": addr["address"],
                "parcel": addr["parcel"],
                "applicant": addr["owner"] if permit_seq % 3 else rng.choice(org_names),
                "type": rng.choice(profile["permit_types"]),
                "status": rng.choice(["approved", "issued", "closed", "pending", "expired"]),
                "valuation": f"${valuation:,}.00",
                "sqft": rng.randrange(120, 3200, 20),
                "opened": opened.isoformat(),
                "year": p_year,
                "inspector": "Frank Mercer" if key == "small" else "Rosa Delgado",
                "inspection_numbers": [],
            }
            for _ in range(2):
                insp_number = f"{pfx['inspection']}-{p_year}-{inspection_seq:04d}"
                insp_date = opened + timedelta(days=rng.randrange(5, 120))
                insp_date = min(insp_date, doc_end)
                inspection = {
                    "number": insp_number,
                    "permit": number,
                    "address": addr["address"],
                    "parcel": addr["parcel"],
                    "date": insp_date.isoformat(),
                    "result": rng.choice(["passed", "passed with corrections", "failed", "partial", "scheduled"]),
                    "inspector": permit["inspector"],
                    "type": rng.choice(["footing", "framing", "rough electrical", "rough plumbing", "final", "insulation"]),
                }
                inspections.append(inspection)
                permit["inspection_numbers"].append(insp_number)
                inspection_seq += 1
            permits.append(permit)
            permit_seq += 1

    cases: list[dict] = []
    for index in range(24):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        addr = addresses[index % len(addresses)]
        opened = _date_between(rng, date(year, 1, 1), date(year, 12, 20))
        cases.append({
            "number": f"{pfx['case']}-{year}-{index + 1:04d}",
            "address": addr["address"],
            "parcel": addr["parcel"],
            "type": rng.choice(profile["case_types"]),
            "opened": opened.isoformat(),
            "status": rng.choice(["open", "closed", "in compliance", "appealed"]),
            "officer": rng.choice(["Luis Ortega", "Hazel Pruitt", "Frank Mercer"]),
        })

    incidents: list[dict] = []
    for index in range(60):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        addr = addresses[index % len(addresses)]
        day = _date_between(rng, date(year, 1, 1), date(year, 12, 25))
        incidents.append({
            "number": f"{pfx['incident']}-{year}-{index + 1:04d}",
            "date": day.isoformat(),
            "location": addr["address"],
            "type": rng.choice(profile["incident_types"]),
            "officer": (f"Officer {profile['first_names'][index % len(profile['first_names'])]} "
                        f"{profile['last_names'][index % len(profile['last_names'])]}"),
            "status": rng.choice(["closed", "open", "under review", "cleared"]),
        })
    arrests = []
    for index, inc in enumerate(incidents[:24]):
        arrests.append({
            "number": f"{pfx['arrest']}-{inc['number'].split('-')[-2]}-{index + 1:04d}",
            "incident": inc["number"],
            "date": inc["date"],
            "location": inc["location"],
            "charge": rng.choice(["assault", "theft", "DUI", "trespass", "disorderly conduct", "criminal mischief"]),
            "officer": inc["officer"],
        })
    accidents = []
    for index, inc in enumerate(incidents[10:40]):
        accidents.append({
            "number": f"{pfx['accident']}-{inc['number'].split('-')[-2]}-{index + 1:04d}",
            "incident": inc["number"],
            "date": inc["date"],
            "location": inc["location"],
            "severity": rng.choice(["property damage only", "minor injury", "no injury", "injury"]),
            "officer": inc["officer"],
        })
    fires = []
    for index in range(30):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        addr = addresses[index % len(addresses)]
        fires.append({
            "number": f"{pfx['fire']}-{year}-{index + 1:04d}",
            "date": _date_between(rng, date(year, 1, 1), date(year, 12, 25)).isoformat(),
            "location": addr["address"],
            "type": rng.choice(profile["fire_types"]),
            "chief": "Helen Park" if key == "big" else "Alma Beck",
        })

    ordinances = []
    for index in range(40):
        year = max(2023, min(end_year, 2023 + index % max(1, end_year - 2022)))
        year = max(year, start_year)
        ordinances.append({
            "number": f"{pfx['ordinance']}-{year}-{index + 1:03d}",
            "title": rng.choice([
                "An ordinance amending the municipal code regarding right-of-way permits",
                "An ordinance setting the fee schedule for parks and recreation",
                "An ordinance adopting the annual budget",
                "An ordinance regulating short-term rentals",
                "An ordinance amending the zoning map",
                "An ordinance establishing water rates",
            ]),
            "year": year,
            "introduced": _date_between(rng, date(year, 1, 8), date(year, 11, 20)).isoformat(),
            "sponsor": rng.choice(profile.get("council_members") or profile.get("selectboard_members") or ["Council"]),
        })
    resolutions = []
    for index in range(60):
        year = max(2023, min(end_year, 2023 + index % max(1, end_year - 2022)))
        year = max(year, start_year)
        projects_pool = projects
        resolutions.append({
            "number": f"{pfx['resolution']}-{year}-{index + 1:03d}",
            "title": rng.choice([
                "A resolution approving a road project agreement",
                "A resolution authorizing a grant application",
                "A resolution awarding a construction contract",
                "A resolution adopting the records retention schedule",
                "A resolution approving a fee waiver policy",
                "A resolution supporting a state grant application",
            ]),
            "year": year,
            "date": _date_between(rng, date(year, 1, 8), date(year, 12, 20)).isoformat(),
            "project": projects_pool[index % len(projects_pool)]["name"],
        })
    purchase_orders = []
    for index in range(80):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        vendor = vendors[index % len(vendors)]
        amount = rng.randrange(450, 68000, 25)
        purchase_orders.append({
            "number": f"{pfx['po']}-{year}-{index + 1:04d}",
            "vendor": vendor["name"],
            "vendor_id": vendor["id"],
            "amount": f"${amount:,}.00",
            "year": year,
            "issued": _date_between(rng, date(year, 1, 5), date(year, 12, 20)).isoformat(),
            "project": projects[index % len(projects)]["name"],
        })
    contracts = []
    for index in range(30):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        vendor = vendors[index % len(vendors)]
        contracts.append({
            "number": f"{pfx['contract']}-{year}-{index + 1:03d}",
            "vendor": vendor["name"],
            "vendor_id": vendor["id"],
            "title": rng.choice([
                "Professional services agreement",
                "Construction contract",
                "Annual supply agreement",
                "Maintenance and repair agreement",
                "Engineering services agreement",
            ]),
            "year": year,
            "amount": f"${rng.randrange(12000, 950000, 500):,}.00",
            "project": projects[index % len(projects)]["name"],
        })
    bids = []
    for index in range(24):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        bids.append({
            "number": f"{pfx['bid']}-{year}-{index + 1:03d}",
            "title": f"Invitation to bid: {projects[index % len(projects)]['name']}",
            "project": projects[index % len(projects)]["name"],
            "year": year,
            "due": _date_between(rng, date(year, 1, 15), date(year, 11, 15)).isoformat(),
            "vendor": vendors[index % len(vendors)]["name"],
        })
    election_filings = []
    for index in range(24):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        election_filings.append({
            "number": f"{pfx['election']}-{year}-{index + 1:03d}",
            "title": rng.choice([
                "Notice of municipal election",
                "Candidate nomination petition",
                "Polling place designation",
                "Ballot question notice",
                "Election results certification",
            ]),
            "year": year,
            "candidate": person(),
            "date": _date_between(rng, date(year, 1, 10), date(year, 10, 20)).isoformat(),
        })
    liquor_licenses = []
    for index in range(30):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        vendor = vendors[index % len(vendors)]
        liquor_licenses.append({
            "number": f"{pfx['liquor']}-{year}-{index + 1:03d}",
            "holder": vendor["name"] if index % 2 else f"{profile['first_names'][index]} {profile['last_names'][index]}",
            "address": addresses[index % len(addresses)]["address"],
            "type": rng.choice(["tavern", "restaurant", "beer and wine", "special event", "package store"]),
            "status": rng.choice(["active", "pending", "renewal due", "suspended"]),
            "year": year,
        })
    housing_cases = []
    for index in range(30):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        addr = addresses[index % len(addresses)]
        housing_cases.append({
            "number": f"{pfx['housing']}-{year}-{index + 1:03d}",
            "address": addr["address"],
            "applicant": rng.choice(profile["first_names"]) + " " + rng.choice(profile["last_names"]),
            "program": rng.choice(["rental assistance", "home repair grant", "first-time buyer", "fair housing complaint"]),
            "year": year,
            "status": rng.choice(["open", "approved", "closed", "waitlist"]),
        })
    water_samples = []
    for index in range(30):
        addr = addresses[index % len(addresses)]
        water_samples.append({
            "number": f"{pfx['water']}-{2027 - index % 4}-{index + 1:03d}",
            "site": addr["address"],
            "analyte": rng.choice(["lead", "copper", "nitrate", "coliform bacteria", "turbidity", "chlorine residual"]),
            "result": rng.choice(["below action level", "within range", "detected below limit", "resample required"]),
            "date": _date_between(rng, date(2024, 1, 1), date(2027, 12, 20)).isoformat(),
        })
    health_files = []
    for index in range(24):
        addr = addresses[index % len(addresses)]
        health_files.append({
            "number": f"{pfx['health']}-{2024 + index % 4}-{index + 1:03d}",
            "address": addr["address"],
            "subject": rng.choice(["food service inspection", "well water sample", "housing complaint", "nuisance complaint", "tanning bed inspection"]),
            "date": _date_between(rng, date(2024, 1, 1), date(2027, 12, 20)).isoformat(),
            "status": rng.choice(["closed", "open", "reinspection scheduled"]),
        })
    septic_files = []
    for index in range(24):
        addr = addresses[index % len(addresses)]
        septic_files.append({
            "number": f"{pfx['septic']}-{2024 + index % 4}-{index + 1:03d}",
            "address": addr["address"],
            "system": rng.choice(["Title 5 conventional", "mounded system", "shared system", "new construction", "repair permit"]),
            "date": _date_between(rng, date(2005, 1, 1), date(2027, 12, 20)).isoformat(),
            "status": rng.choice(["approved", "passed", "failed", "pending"]),
        })
    dog_licenses = []
    dog_names = ["Biscuit", "Maggie", "Duke", "Luna", "Scout", "Bella", "Rocky", "Daisy", "Max", "Sadie"]
    for index in range(36):
        year = max(2024, min(end_year, 2024 + index % max(1, end_year - 2023)))
        owner = f"{profile['first_names'][index % len(profile['first_names'])]} {profile['last_names'][index % len(profile['last_names'])]}"
        dog_licenses.append({
            "number": f"{pfx['dog']}-{year}-{index + 1:03d}",
            "owner": owner,
            "dog": dog_names[index % len(dog_names)],
            "breed": rng.choice(["Labrador mix", "beagle", "terrier", "shepherd mix", "golden retriever", "corgi"]),
            "address": addresses[index % len(addresses)]["address"],
            "year": year,
            "status": rng.choice(["current", "expired", "renewed"]),
        })
    businesses = []
    for index in range(20):
        businesses.append({
            "number": f"{pfx['business']}-{2024 + index % 4}-{index + 1:03d}",
            "name": rng.choice([
                "Brookside Auto Repair", "Quarry Brook Antiques", "Maple Lane Farm Stand",
                "Stonewall Pottery", "Ferry Lane Bait & Tackle", "Elm Street Bakery",
                "Mill Street Books", "Hollow Road Woodworks", "Ridge Road Apiary",
            ]),
            "owner": f"{profile['first_names'][index % len(profile['first_names'])]} {profile['last_names'][(index * 3) % len(profile['last_names'])]}",
            "address": addresses[index % len(addresses)]["address"],
            "filed": _date_between(rng, date(2020, 1, 1), date(2027, 12, 20)).isoformat(),
            "year": 2024 + index % 4,
        })
    zoning_files = []
    for index in range(20):
        addr = addresses[index % len(addresses)]
        zoning_files.append({
            "number": f"{pfx['zoning']}-{2024 + index % 4}-{index + 1:03d}",
            "address": addr["address"],
            "applicant": addr["owner"],
            "request": rng.choice(["variance for setback", "special permit for accessory dwelling", "appeal of building permit", "sign height variance", "nonconforming use extension"]),
            "year": 2024 + index % 4,
            "status": rng.choice(["approved", "denied", "continued", "withdrawn"]),
        })
    cemetery_plots = []
    for index in range(24):
        cemetery_plots.append({
            "number": f"{pfx['cemetery']}-{2000 + index}-{index + 1:03d}",
            "plot": f"Section {chr(65 + index % 4)} Lot {index + 1}",
            "holder": f"{profile['last_names'][index % len(profile['last_names'])]} family",
            "year": 2000 + index,
            "status": rng.choice(["occupied", "reserved", "available"]),
        })
    historical_items = []
    for index in range(20):
        historical_items.append({
            "number": f"{pfx['historical']}-{2005 + index}-{index + 1:03d}",
            "title": rng.choice([
                "Quarry Brook schoolhouse survey", "Old mill ruins inventory",
                "Barn survey project", "Cemetery stone survey", "Historic district walking tour",
                "Stone wall documentation",
            ]),
            "year": 2005 + index,
        })
    conservation_files = []
    for index in range(20):
        addr = addresses[index % len(addresses)]
        conservation_files.append({
            "number": f"{pfx['conservation']}-{2024 + index % 4}-{index + 1:03d}",
            "address": addr["address"],
            "subject": rng.choice(["wetland delineation", "stream crossing filing", "shoreline buffer", "vernal pool review", "forest cutting plan"]),
            "year": 2024 + index % 4,
            "status": rng.choice(["approved", "conditioned", "pending", "denied"]),
        })
    aging_cases = []
    for index in range(16):
        aging_cases.append({
            "number": f"{pfx['aging']}-{2024 + index % 4}-{index + 1:03d}",
            "participant": f"{profile['first_names'][index % len(profile['first_names'])]} {profile['last_names'][(index * 2) % len(profile['last_names'])]}",
            "service": rng.choice(["meal delivery", "transportation voucher", "senior center program", "fuel assistance referral"]),
            "year": 2024 + index % 4,
        })
    animal_cases = []
    for index in range(20):
        addr = addresses[index % len(addresses)]
        animal_cases.append({
            "number": f"{pfx['animal']}-{2024 + index % 4}-{index + 1:03d}",
            "address": addr["address"],
            "subject": rng.choice(["dog complaint", "stray dog pickup", "barking complaint", "kennel inspection", "wildlife call"]),
            "date": _date_between(rng, date(2024, 1, 1), date(2027, 12, 20)).isoformat(),
            "officer": "Peggy Rowan",
        })
    counsel_memos = []
    for index in range(20):
        counsel_memos.append({
            "number": f"{pfx['counsel']}-{2024 + index % 4}-{index + 1:03d}",
            "subject": rng.choice([
                "Zoning appeal procedure", "Public records response guidance",
                "Contract signing authority", "Open meeting law question",
                "Septic bylaw enforcement", "Tax title matter",
            ]),
            "year": 2024 + index % 4,
        })
    library_patrons = [
        {"card": f"LIB-{1000 + index}", "name": f"{profile['first_names'][index % len(profile['first_names'])]} {profile['last_names'][index % len(profile['last_names'])]}"}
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
    pool_map = {
        "address": [a["address"] for a in addresses],
        "year_range": _year_ranges(profile),
        "incident": [i["number"] for i in incidents],
        "account": [a["number"] for a in utility_accounts],
        "vendor": [v["name"] for v in vendors],
        "project": [p["name"] for p in projects],
        "person": [s["name"] for s in staff],
        "case": [c["number"] for c in cases],
    }
    world = {
        "town": {
            "key": key,
            "name": profile["name"],
            "short_name": profile["short_name"],
            "state": profile["state"],
            "state_abbr": profile["state_abbr"],
            "population": profile["population"],
            "county": profile["county"],
            "timezone": profile["timezone"],
            "domain": profile["domain"],
            "watermark": "TOWNLIGHT SYNTHETIC TEST DATA \u2014 NOT A REAL MUNICIPAL RECORD",
        },
        "departments": departments,
        "staff": staff,
        "vendors": vendors,
        "addresses": addresses,
        "parcels": parcel_rows,
        "projects": projects,
        "permits": permits,
        "inspections": inspections,
        "cases": cases,
        "incidents": incidents,
        "arrests": arrests,
        "accidents": accidents,
        "fires": fires,
        "utility_accounts": utility_accounts,
        "library_events": profile["library_events"],
        "library_patrons": library_patrons,
        "ordinances": ordinances,
        "resolutions": resolutions,
        "purchase_orders": purchase_orders,
        "contracts": contracts,
        "bids": bids,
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
        "budgets": budgets,
        "payment_registers": payment_registers,
        "boards": profile["boards"],
        "council_members": profile.get("council_members") or profile.get("selectboard_members") or [],
        "person_pool": [s["name"] for s in staff],
        "pools": pool_map,
    }
    return world

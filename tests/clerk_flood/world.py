# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Build the small shared world that documents and requests refer to.

Every entity carries a start date (and usually an end date). Documents only
select entities that already existed on the document's true date.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from common import rng_for
from world_extra import build_extra
from world_helpers import _fallback, _iso, _money_value, _person_name, _spread

HERE = Path(__file__).resolve().parent
PROFILE_DIR = HERE / "profiles"


def load_profile(name: str) -> dict:
    path = PROFILE_DIR / f"{name}.json"
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_world(profile: dict) -> dict:
    key = profile["key"]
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
    start_year = profile["document_year_start"]
    end_year = profile["document_year_end"]
    doc_start = date(start_year, 1, 1)
    doc_end = date(end_year, 12, 31)

    # Staff and officers: all hired early enough for the town's document range.
    staff = []
    for index, item in enumerate(profile["staff"]):
        row = dict(item)
        if key == "big":
            hired = date(2001, 1, 1) + timedelta(days=index * 330)
        else:
            hired = date(1984, 1, 1) + timedelta(days=index * 430)
        row["hire_date"] = hired.isoformat()
        row["start"] = row["hire_date"]
        row["end"] = None
        staff.append(row)
    council_members = list(profile.get("council_members") or profile.get("selectboard_members") or [])
    all_people = [_person_name(profile, i) for i in range(120)]
    people_pool = sorted(set(all_people + council_members + [s["name"] for s in staff]))

    addresses = []
    for item in profile["addresses"]:
        row = dict(item)
        row["since"] = "1985-01-01"
        addresses.append(row)

    vendors = []
    for item in profile["vendors"]:
        row = dict(item)
        row["start"] = "2008-01-01" if key == "big" else "1984-01-01"
        row["end"] = None
        vendors.append(row)

    # Projects with a full story: design, bid, award, construction, closeout.
    projects = []
    for index, item in enumerate(profile["projects"]):
        row = dict(item)
        if key == "big":
            p_start = date(2022, 12, 15) + timedelta(days=index * 118)
        elif index == 0:
            p_start = date(1998, 5, 1)
        else:
            small_starts = [
                date(1998, 5, 1), date(2003, 4, 7), date(2006, 9, 5), date(2009, 5, 4),
                date(2012, 4, 2), date(2015, 6, 1), date(2018, 5, 7), date(2021, 5, 3),
                date(2024, 4, 1), date(2026, 4, 6),
            ]
            p_start = small_starts[index % len(small_starts)]
        p_end = p_start + timedelta(days=520 if key == "big" else 410)
        row["start"] = _iso(p_start)
        row["end"] = _iso(p_end)
        row["budget_amount"] = _money_value(item.get("budget", ""))
        row["design_end"] = _iso(p_start + timedelta(days=110))
        row["bid_date"] = _iso(p_start + timedelta(days=135))
        row["award_date"] = _iso(p_start + timedelta(days=190))
        row["construction_start"] = _iso(p_start + timedelta(days=235))
        row["closeout_date"] = _iso(p_end - timedelta(days=30))
        projects.append(row)

    # Permits, inspections.
    permits = []
    inspections = []
    permit_seq = 1
    insp_seq = 1
    per_address = 5 if key == "big" else 4
    permit_span_start = date(2023, 1, 10) if key == "big" else date(2015, 2, 2)
    permit_span_end = date(2027, 10, 20)
    for a_index, addr in enumerate(addresses):
        for j in range(per_address):
            idx = a_index * per_address + j
            p_year = permit_span_start.year + (idx * (permit_span_end.year - permit_span_start.year + 1)) // (len(addresses) * per_address)
            rng = rng_for(key, "permit", idx)
            opened = date(p_year, 1, 15) + timedelta(days=rng.randrange(300))
            opened = min(opened, doc_end - timedelta(days=120))
            closed = opened + timedelta(days=rng.randrange(45, 240))
            number = f"{pfx['permit']}-{opened.year}-{permit_seq:04d}"
            valuation = rng.randrange(12000, 420000, 500)
            permit = {
                "number": number,
                "address": addr["address"],
                "parcel": addr["parcel"],
                "applicant": addr["owner"] if permit_seq % 3 else profile["org_names"][permit_seq % len(profile["org_names"])],
                "type": rng.choice(profile["permit_types"]),
                "status": "closed" if closed < doc_end else "issued",
                "valuation": f"${valuation:,}.00",
                "sqft": rng.randrange(120, 3200, 20),
                "opened": _iso(opened),
                "closed": _iso(closed),
                "start": _iso(opened),
                "end": _iso(closed),
                "year": opened.year,
                "inspector": "Rosa Delgado" if key == "big" else "Frank Mercer",
                "inspection_numbers": [],
            }
            stages = [("footing", 7, 18), ("framing", 28, 55), ("rough electrical", 48, 80),
                      ("final", 90, 170)]
            for stage, lo, hi in stages:
                idate = min(doc_end, opened + timedelta(days=rng.randrange(lo, hi)))
                insp_number = f"{pfx['inspection']}-{idate.year}-{insp_seq:04d}"
                result = "passed" if stage != "framing" or permit_seq % 4 else "passed with corrections"
                if stage == "final" and closed > doc_end:
                    result = "scheduled"
                inspection = {
                    "number": insp_number,
                    "permit": number,
                    "address": addr["address"],
                    "parcel": addr["parcel"],
                    "date": _iso(idate),
                    "start": _iso(idate),
                    "end": _iso(idate),
                    "result": result,
                    "inspector": permit["inspector"],
                    "type": stage,
                }
                inspections.append(inspection)
                permit["inspection_numbers"].append(insp_number)
                insp_seq += 1
            permits.append(permit)
            permit_seq += 1

    # Code / land cases.
    cases = []
    case_count = 60 if key == "big" else 20
    case_dates = _spread(doc_start + timedelta(days=40), doc_end - timedelta(days=60), case_count, jitter=f"{key}-case")
    for index in range(case_count):
        opened = case_dates[index]
        addr = addresses[index % len(addresses)]
        closed = opened + timedelta(days=40 + (index * 37) % 260)
        cases.append({
            "number": f"{pfx['case']}-{opened.year}-{index + 1:04d}",
            "address": addr["address"],
            "parcel": addr["parcel"],
            "type": profile["case_types"][index % len(profile["case_types"])],
            "opened": _iso(opened),
            "closed": _iso(closed),
            "start": _iso(opened),
            "end": _iso(closed),
            "status": "closed" if closed < doc_end else "open",
            "officer": "Luis Ortega" if key == "big" else "Frank Mercer",
        })

    # Incidents, arrests, accidents, fires.
    incidents = []
    incident_count = 120 if key == "big" else 80
    inc_dates = _spread(doc_start + timedelta(days=20), doc_end - timedelta(days=15), incident_count, jitter=f"{key}-inc")
    for index in range(incident_count):
        day = inc_dates[index]
        addr = addresses[index % len(addresses)]
        incidents.append({
            "number": f"{pfx['incident']}-{day.year}-{index + 1:04d}",
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "location": addr["address"],
            "type": profile["incident_types"][index % len(profile["incident_types"])],
            "officer": f"Officer {profile['first_names'][index % len(profile['first_names'])]} "
                       f"{profile['last_names'][index % len(profile['last_names'])]}",
            "status": ["closed", "closed", "cleared", "under review", "open"][index % 5],
        })
    arrests = []
    for index, inc in enumerate(incidents[::2]):
        arrests.append({
            "number": f"{pfx['arrest']}-{inc['date'][:4]}-{index + 1:04d}",
            "incident": inc["number"],
            "date": inc["date"],
            "start": inc["date"],
            "end": inc["date"],
            "location": inc["location"],
            "charge": ["assault", "theft", "DUI", "trespass", "disorderly conduct", "criminal mischief"][index % 6],
            "officer": inc["officer"],
        })
    accidents = []
    for index, inc in enumerate(incidents[1::2]):
        accidents.append({
            "number": f"{pfx['accident']}-{inc['date'][:4]}-{index + 1:04d}",
            "incident": inc["number"],
            "date": inc["date"],
            "start": inc["date"],
            "end": inc["date"],
            "location": inc["location"],
            "severity": ["property damage only", "minor injury", "no injury", "injury"][index % 4],
            "officer": inc["officer"],
        })
    fires = []
    fire_count = 70 if key == "big" else 30
    fire_dates = _spread(doc_start + timedelta(days=30), doc_end - timedelta(days=20), fire_count, jitter=f"{key}-fire")
    for index in range(fire_count):
        day = fire_dates[index]
        addr = addresses[index % len(addresses)]
        fires.append({
            "number": f"{pfx['fire']}-{day.year}-{index + 1:04d}",
            "date": _iso(day),
            "start": _iso(day),
            "end": _iso(day),
            "location": addr["address"],
            "type": profile["fire_types"][index % len(profile["fire_types"])],
            "chief": "Helen Park" if key == "big" else "Alma Beck",
        })

    # Ordinances and resolutions (big town; small has no such document kinds).
    ordinances = []
    if key == "big":
        titles = [
            "An ordinance amending the municipal code regarding right-of-way permits",
            "An ordinance setting the fee schedule for parks and recreation",
            "An ordinance adopting the annual budget",
            "An ordinance regulating short-term rentals",
            "An ordinance amending the zoning map",
            "An ordinance establishing water rates",
            "An ordinance updating the sidewalk maintenance policy",
            "An ordinance revising the alarm permit system",
        ]
        ord_dates = _spread(doc_start + timedelta(days=20), doc_end - timedelta(days=30), 40, jitter="big-ord")
        for index in range(40):
            introduced = ord_dates[index]
            ordinances.append({
                "number": f"{pfx['ordinance']}-{introduced.year}-{index + 1:03d}",
                "title": titles[index % len(titles)],
                "year": introduced.year,
                "introduced": _iso(introduced),
                "start": _iso(introduced),
                "end": _iso(introduced + timedelta(days=90)),
                "sponsor": (profile.get("council_members") or ["Council"])[index % len(profile.get("council_members") or ["Council"])],
            })
    resolutions = []
    if key == "big":
        res_titles = [
            "A resolution approving a road project agreement",
            "A resolution authorizing a grant application",
            "A resolution awarding a construction contract",
            "A resolution adopting the records retention schedule",
            "A resolution approving a fee waiver policy",
            "A resolution supporting a state grant application",
        ]
        for index in range(60):
            project = projects[index % len(projects)]
            p_start = date.fromisoformat(project["start"])
            r_date = p_start + timedelta(days=200 + (index * 17) % 300)
            r_date = min(r_date, doc_end)
            resolutions.append({
                "number": f"{pfx['resolution']}-{r_date.year}-{index + 1:03d}",
                "title": res_titles[index % len(res_titles)],
                "year": r_date.year,
                "date": _iso(r_date),
                "start": _iso(r_date),
                "end": _iso(r_date),
                "project": project["name"],
            })

    # Purchase orders and invoices.
    purchase_orders = []
    po_count = 120 if key == "big" else 72
    for index in range(po_count):
        rng = rng_for(key, "po", index)
        vendor = vendors[index % len(vendors)]
        project = projects[index % len(projects)]
        p_start = date.fromisoformat(project["start"])
        po_min = max(date(2024, 2, 1), p_start + timedelta(days=150)) if key == "big" else max(date(2025, 2, 1), p_start + timedelta(days=150))
        po_min = min(po_min, date(2027, 9, 15))
        issued = po_min + timedelta(days=rng.randrange(max(1, (date(2027, 10, 1) - po_min).days)))
        amount = rng.randrange(450, 68000, 25)
        purchase_orders.append({
            "number": f"{pfx['po']}-{issued.year}-{index + 1:04d}",
            "vendor": vendor["name"],
            "vendor_id": vendor["id"],
            "amount": f"${amount:,}.00",
            "year": issued.year,
            "issued": _iso(issued),
            "start": _iso(issued),
            "end": _iso(issued + timedelta(days=60)),
            "project": project["name"],
        })
    invoices = []
    inv_count = 350 if key == "big" else 70
    for index in range(inv_count):
        rng = rng_for(key, "invoice", index)
        po = purchase_orders[index % len(purchase_orders)]
        po_date = date.fromisoformat(po["issued"])
        idate = po_date + timedelta(days=rng.randrange(8, 48))
        idate = min(idate, doc_end)
        idate = max(idate, po_date)
        vendor = next(v for v in vendors if v["name"] == po["vendor"])
        invoices.append({
            "number": f"{pfx['invoice']}-{idate.year}-{index + 1:04d}",
            "date": _iso(idate),
            "start": _iso(idate),
            "end": _iso(idate),
            "po": po["number"],
            "vendor": po["vendor"],
            "vendor_id": po["vendor_id"],
            "amount": po["amount"],
            "project": po["project"],
            "address": vendor["address"],
            "vendor_contact": vendor["contact"],
            "vendor_email": vendor["email"],
            "vendor_phone": vendor["phone"],
        })

    # Contracts and bids.
    contracts = []
    contract_count = 40 if key == "big" else 12
    for index in range(contract_count):
        rng = rng_for(key, "contract", index)
        vendor = vendors[index % len(vendors)]
        project = projects[index % len(projects)]
        p_start = date.fromisoformat(project["start"])
        c_date = min(doc_end, max(p_start + timedelta(days=170), date(2023, 3, 1) if key == "big" else p_start + timedelta(days=170)))
        c_date += timedelta(days=rng.randrange(0, 90))
        c_date = min(c_date, doc_end)
        contracts.append({
            "number": f"{pfx['contract']}-{c_date.year}-{index + 1:03d}",
            "vendor": vendor["name"],
            "vendor_id": vendor["id"],
            "title": ["Professional services agreement", "Construction contract", "Annual supply agreement",
                      "Maintenance and repair agreement", "Engineering services agreement"][index % 5],
            "year": c_date.year,
            "amount": f"${rng.randrange(12000, 950000, 500):,}.00",
            "start": _iso(c_date),
            "end": _iso(min(doc_end, c_date + timedelta(days=400))),
            "project": project["name"],
        })
    bids = []
    bid_count = 30 if key == "big" else 8
    for index in range(bid_count):
        rng = rng_for(key, "bid", index)
        project = projects[index % len(projects)]
        p_start = date.fromisoformat(project["start"])
        issued = min(doc_end - timedelta(days=20), p_start + timedelta(days=120))
        due = min(doc_end, issued + timedelta(days=rng.randrange(18, 40)))
        bids.append({
            "number": f"{pfx['bid']}-{issued.year}-{index + 1:03d}",
            "title": f"Invitation to bid: {project['name']}",
            "project": project["name"],
            "year": issued.year,
            "issued": _iso(issued),
            "start": _iso(issued),
            "due": _iso(due),
            "end": _iso(due),
            "vendor": vendors[index % len(vendors)]["name"],
        })

    extra = build_extra(profile, pfx, key, addresses, people_pool, projects,
                         doc_start, doc_end, start_year, end_year)
    election_filings = extra["election_filings"]
    liquor_licenses = extra["liquor_licenses"]
    housing_cases = extra["housing_cases"]
    water_samples = extra["water_samples"]
    health_files = extra["health_files"]
    septic_files = extra["septic_files"]
    dog_licenses = extra["dog_licenses"]
    businesses = extra["businesses"]
    zoning_files = extra["zoning_files"]
    cemetery_plots = extra["cemetery_plots"]
    historical_items = extra["historical_items"]
    conservation_files = extra["conservation_files"]
    aging_cases = extra["aging_cases"]
    animal_cases = extra["animal_cases"]
    counsel_memos = extra["counsel_memos"]
    library_patrons = extra["library_patrons"]
    budgets = extra["budgets"]
    payment_registers = extra["payment_registers"]
    meetings = extra["meetings"]

    pool_map = {
        "address": [a["address"] for a in addresses],
        "year_range": ["2026", "2025", "2024", "January through June 2027", "2023 through 2026"],
        "incident": [i["number"] for i in incidents],
        "account": [a["number"] for a in profile["utility_accounts"]],
        "vendor": [v["name"] for v in vendors],
        "project": [p["name"] for p in projects],
        "person": [s["name"] for s in staff],
        "case": [c["number"] for c in cases],
    }
    return {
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
        "parcels": [{"parcel": a["parcel"], "address": a["address"], "owner": a["owner"],
                     "zoning": a["zoning"], "acres": a["acres"]} for a in addresses],
        "projects": projects,
        "permits": permits,
        "inspections": inspections,
        "cases": cases,
        "incidents": incidents,
        "arrests": arrests,
        "accidents": accidents,
        "fires": fires,
        "utility_accounts": profile["utility_accounts"],
        "library_events": profile["library_events"],
        "library_patrons": library_patrons,
        "ordinances": ordinances,
        "resolutions": resolutions,
        "purchase_orders": purchase_orders,
        "invoices": invoices,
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
        "council_members": council_members,
        "meetings": meetings,
        "people": people_pool,
        "org_names": profile["org_names"],
        "first_names": profile["first_names"],
        "last_names": profile["last_names"],
        "streets": profile["streets"],
        "person_pool": [s["name"] for s in staff],
        "pools": pool_map,
    }

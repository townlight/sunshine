# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Document context, entity selection and small block helpers."""

from __future__ import annotations

import random


def T(text: str) -> tuple:
    return ("title", text)


def SUB(text: str) -> tuple:
    return ("subtitle", text)


def META(text: str) -> tuple:
    return ("meta", text)


def H(text: str) -> tuple:
    return ("h", text)


def P(text: str) -> tuple:
    return ("p", text)


def B(text: str) -> tuple:
    return ("bullet", text)


def N(text: str) -> tuple:
    return ("num", text)


def NOTE(text: str) -> tuple:
    return ("note", text)


def TABLE(headers: list[str], rows: list[list[str]]) -> tuple:
    return ("table", headers, rows)


def SIG(lines: list[str]) -> tuple:
    return ("sig", lines)


def PAGEBREAK() -> tuple:
    return ("pagebreak", None)


def money(rng: random.Random, low: int, high: int) -> str:
    value = rng.randrange(low, high, 25)
    return f"${value:,}.00"


def choose(rng: random.Random, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def entity_for(kind: str, world: dict, index: int, rng: random.Random) -> dict:
    """Return the primary world entity and reference values for one document."""
    addresses = world["addresses"]
    permits = world["permits"]
    inspections = world["inspections"]
    projects = world["projects"]
    staff = world["staff"]
    vendors = world["vendors"]

    def addr(i: int) -> dict:
        item = addresses[i % len(addresses)]
        return {
            "address": item["address"],
            "parcel": item["parcel"],
            "owner": item["owner"],
            "zoning": item["zoning"],
            "acres": item["acres"],
        }

    if kind in {"council_agenda", "council_packet", "council_minutes", "board_agenda",
                "board_packet", "board_minutes", "selectboard_agenda", "selectboard_minutes",
                "town_meeting_warrant", "town_meeting_minutes", "annual_town_report"}:
        project = projects[index % len(projects)]
        a = addr(index)
        return {
            "project": project["name"],
            "street": project["street"],
            "project_id": project["id"],
            "address": a["address"],
            "parcel": a["parcel"],
            "permit": permits[index % len(permits)]["number"],
            "vendor": vendors[index % len(vendors)]["name"],
            "board": world["boards"][index % len(world["boards"])],
            "members": world["council_members"],
            "staff_name": staff[index % len(staff)]["name"],
            "year": 2027,
        }
    if kind == "ordinance":
        item = world["ordinances"][index % len(world["ordinances"])]
        return {"ordinance": item["number"], "ordinance_title": item["title"],
                "year": item["year"], "sponsor": item["sponsor"],
                "introduced": item["introduced"]}
    if kind == "resolution":
        return dict(world["resolutions"][index % len(world["resolutions"])])
    if kind == "annexation_file" or kind == "easement_file" or kind == "subdivision_file":
        a = addr(index)
        return {"address": a["address"], "parcel": a["parcel"], "owner": a["owner"],
                "zoning": a["zoning"], "acres": a["acres"]}
    if kind == "building_permit":
        item = permits[index % len(permits)]
        return dict(item)
    if kind == "building_inspection":
        item = inspections[index % len(inspections)]
        return dict(item)
    if kind in {"wiring_permit", "plumbing_permit"}:
        item = permits[index % len(permits)]
        prefix = "WIR" if kind == "wiring_permit" else "PLB"
        year = item["year"]
        own = f"{prefix}-{world['town']['key'][0].upper()}-{year}-{(index % 900) + 100}"
        out = dict(item)
        out["own_number"] = own
        out["kind"] = kind
        return out
    if kind == "code_enforcement_case":
        return dict(world["cases"][index % len(world["cases"])])
    if kind == "contract":
        return dict(world["contracts"][index % len(world["contracts"])])
    if kind == "bid_package":
        return dict(world["bids"][index % len(world["bids"])])
    if kind == "purchase_order":
        return dict(world["purchase_orders"][index % len(world["purchase_orders"])])
    if kind == "invoice":
        po = world["purchase_orders"][index % len(world["purchase_orders"])]
        vendor = vendors[index % len(vendors)]
        return {"number": f"INV-{2027}-{index % 900 + 100:04d}",
                "po": po["number"], "vendor": po["vendor"], "vendor_id": po["vendor_id"],
                "amount": po["amount"], "project": po["project"],
                "address": vendor["address"], "vendor_contact": vendor["contact"],
                "vendor_email": vendor["email"], "vendor_phone": vendor["phone"]}
    if kind == "budget":
        item = world["budgets"][index % len(world["budgets"])]
        return {"year": item["year"], "title": item["title"],
                "project": projects[index % len(projects)]["name"],
                "address": addr(index)["address"], "vendor": vendors[index % len(vendors)]["name"]}
    if kind == "payment_register":
        item = world["payment_registers"][index % len(world["payment_registers"])]
        po = world["purchase_orders"][index % len(world["purchase_orders"])]
        return {"month": item["month"], "po": po["number"], "vendor": po["vendor"],
                "amount": po["amount"], "project": po["project"]}
    if kind in {"election_filing", "campaign_finance_filing"}:
        item = world["election_filings"][index % len(world["election_filings"])]
        return dict(item)
    if kind == "liquor_license":
        return dict(world["liquor_licenses"][index % len(world["liquor_licenses"])])
    if kind == "utility_account_record":
        item = world["utility_accounts"][index % len(world["utility_accounts"])]
        return dict(item)
    if kind == "personnel_record":
        item = staff[index % len(staff)]
        emp_no = item["id"].split("-")[-1]
        return {"employee_id": item["id"], "name": item["name"], "role": item["role"],
                "department": item["department"], "email": item["email"],
                "phone": item["phone"], "employee_number": f"EMP-{emp_no}",
                "hire_year": 2018 + index % 8}
    if kind == "staff_email":
        project = projects[index % len(projects)]
        vendor = vendors[(index + 3) % len(vendors)]
        a = addr((index * 5) % len(addresses))
        permit = permits[(index * 3) % len(permits)]
        return {"project": project["name"], "street": project["street"],
                "vendor": vendor["name"], "vendor_email": vendor["email"],
                "address": a["address"], "parcel": a["parcel"],
                "permit": permit["number"], "inspection": permit["inspection_numbers"][0],
                "from_staff": staff[index % len(staff)], "to_staff": staff[(index + 5) % len(staff)]}
    if kind == "police_incident":
        return dict(world["incidents"][index % len(world["incidents"])])
    if kind == "police_arrest":
        return dict(world["arrests"][index % len(world["arrests"])])
    if kind == "police_accident":
        return dict(world["accidents"][index % len(world["accidents"])])
    if kind in {"bodycam_index", "police_log"}:
        item = world["incidents"][index % len(world["incidents"])]
        return {"incident": item["number"], "date": item["date"],
                "location": item["location"], "type": item["type"],
                "officer": item["officer"]}
    if kind == "fire_incident":
        return dict(world["fires"][index % len(world["fires"])])
    if kind == "housing_record":
        return dict(world["housing_cases"][index % len(world["housing_cases"])])
    if kind in {"library_record", "historical_record", "council_on_aging_record"}:
        event = world["library_events"][index % len(world["library_events"])]
        patron = world["library_patrons"][index % len(world["library_patrons"])]
        if kind == "historical_record":
            item = world["historical_items"][index % len(world["historical_items"])]
            return dict(item)
        if kind == "council_on_aging_record":
            item = world["aging_cases"][index % len(world["aging_cases"])]
            return dict(item)
        return {"event": event, "card": patron["card"], "patron": patron["name"],
                "year": 2027, "address": addr(index)["address"]}
    if kind in {"legal_memo", "town_counsel_memo"}:
        item = world["counsel_memos"][index % len(world["counsel_memos"])]
        case = world["cases"][index % len(world["cases"])]
        inc = world["incidents"][index % len(world["incidents"])]
        return {"memo": item["number"], "subject": item["subject"], "year": item["year"],
                "case": case["number"], "address": case["address"],
                "incident": inc["number"], "street": projects[index % len(projects)]["street"]}
    if kind == "water_monitoring":
        item = world["water_samples"][index % len(world["water_samples"])]
        return dict(item)
    if kind == "water_record":
        acc = world["utility_accounts"][index % len(world["utility_accounts"])]
        ws = world["water_samples"][index % len(world["water_samples"])]
        return {"number": acc["number"], "address": acc["address"], "holder": acc["holder"],
                "usage": acc["usage"], "balance": acc["balance"], "analyte": ws["analyte"],
                "result": ws["result"], "site": ws["site"]}
    if kind == "assessor_property_card":
        a = addr(index)
        return {"address": a["address"], "parcel": a["parcel"], "owner": a["owner"],
                "zoning": a["zoning"], "acres": a["acres"]}
    if kind == "election_results":
        item = world["election_filings"][index % len(world["election_filings"])]
        return {"year": item["year"], "candidate": item["candidate"],
                "date": item["date"], "title": item["title"],
                "address": addr(index)["address"]}
    if kind == "board_of_health_file":
        return dict(world["health_files"][index % len(world["health_files"])])
    if kind == "septic_file":
        return dict(world["septic_files"][index % len(world["septic_files"])])
    if kind == "road_project_file":
        project = projects[index % len(projects)]
        return {"project": project["name"], "street": project["street"],
                "project_id": project["id"], "status": project["status"],
                "budget": project["budget"], "road_id": f"RD-{2027}-{index % 900 + 100:03d}"}
    if kind == "dog_license":
        return dict(world["dog_licenses"][index % len(world["dog_licenses"])])
    if kind == "business_certificate":
        return dict(world["businesses"][index % len(world["businesses"])])
    if kind == "zoning_zba":
        return dict(world["zoning_files"][index % len(world["zoning_files"])])
    if kind == "cemetery_record":
        return dict(world["cemetery_plots"][index % len(world["cemetery_plots"])])
    if kind == "conservation_record":
        return dict(world["conservation_files"][index % len(world["conservation_files"])])
    if kind == "animal_control":
        return dict(world["animal_cases"][index % len(world["animal_cases"])])
    raise ValueError(f"no entity mapping for kind: {kind}")


def department_for(profile: dict, kind: str) -> dict:
    slug = profile["kind_departments"][kind]
    for dept in profile["departments"]:
        if dept["slug"] == slug:
            return dept
    raise KeyError(slug)


def signature_block(profile: dict, dept: dict, rng: random.Random) -> list[str]:
    officers = [s for s in profile["staff"] if s["department"] == dept["slug"]]
    officer = officers[0] if officers else None
    name = officer["name"] if officer else dept["officer"]
    role = officer["role"] if officer else dept["name"]
    return [
        "Respectfully submitted,",
        "",
        name,
        role,
        f"{profile['name']}",
        dept.get("email", ""),
    ]


def date_ref(date_text: str, town: str, state: str) -> str:
    return f"{town}, {state}  |  {date_text}" if date_text else f"{town}, {state}"

# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Document context, date-aware entity selection and small block helpers."""

from __future__ import annotations

import random
from datetime import date

from stories import d as _date
from stories import project_stage, staff_at, valid_entities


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


def _start_of(item: dict) -> date | None:
    for key in ("start", "date", "opened", "issued", "introduced", "filed", "hire_date", "due"):
        value = _date(item.get(key))
        if value is not None:
            return value
    return None


def _pick(world: dict, list_name: str, index: int, doc_date: date,
          start_keys: tuple[str, ...] = ("start", "date", "opened", "issued",
                                         "introduced", "filed", "hire_date", "due")) -> dict | None:
    items = world.get(list_name, [])
    if not items:
        return None
    item = items[index % len(items)]
    start = None
    for key in start_keys:
        start = _date(item.get(key))
        if start is not None:
            break
    if start is None or start <= doc_date:
        return item
    valid = valid_entities(world, list_name, doc_date, start_keys)
    if not valid:
        return None
    return valid[index % len(valid)]


def _addr_fields(addr: dict) -> dict:
    return {
        "address": addr["address"],
        "parcel": addr["parcel"],
        "owner": addr["owner"],
        "zoning": addr["zoning"],
        "acres": addr["acres"],
    }


def _project_fields(p: dict, doc_date: date) -> dict:
    stage = project_stage(p, doc_date)
    return {
        "project": p["name"], "project_id": p["id"], "street": p["street"],
        "budget": p["budget"], "budget_amount": p["budget_amount"],
        "project_start": p["start"], "project_end": p["end"],
        "stage": stage["stage"], "stage_label": stage["label"],
    }


def _meeting_for(world: dict, doc_date: date, group: str, body: str | None = None) -> dict:
    meetings = [m for m in world.get("meetings", []) if m.get("group") == group
                and (body is None or m.get("body") == body)]
    if not meetings:
        meetings = world.get("meetings", [])
    exact = [m for m in meetings if m["date"] == doc_date.isoformat()]
    if exact:
        return exact[0]
    earlier = [m for m in meetings if m["date"] <= doc_date.isoformat()]
    if earlier:
        return max(earlier, key=lambda m: m["date"])
    return meetings[0] if meetings else {"body": "Board", "date": doc_date.isoformat(),
                                         "start": doc_date.isoformat(), "end": doc_date.isoformat(),
                                         "room": "Town Hall", "group": group, "index": 0}


def entity_for(kind: str, world: dict, index: int, rng: random.Random, doc_date: date | None = None) -> dict:
    """Return date-valid world entities and reference values for one document."""
    if doc_date is None:
        doc_date = date(world["town"]["key"] == "big" and 2024 or 2024, 6, 15)
    addresses = world["addresses"]
    projects = world["projects"]
    staff = staff_at(world, doc_date) or world["staff"]
    vendors = world["vendors"]

    def addr(i: int) -> dict:
        return _addr_fields(addresses[i % len(addresses)])

    def project(i: int) -> dict:
        p = _pick(world, "projects", i, doc_date) or projects[0]
        return _project_fields(p, doc_date)

    def permit(i: int) -> dict | None:
        return _pick(world, "permits", i, doc_date, ("opened", "start"))

    if kind in {"council_agenda", "council_packet", "council_minutes", "board_agenda",
                "board_packet", "board_minutes", "selectboard_agenda", "selectboard_minutes",
                "town_meeting_warrant", "town_meeting_minutes", "annual_town_report"}:
        if kind.startswith("council_"):
            meeting = _meeting_for(world, doc_date, "council")
        elif kind.startswith("board_"):
            meeting = _meeting_for(world, doc_date, "board")
        elif kind.startswith("selectboard_"):
            meeting = _meeting_for(world, doc_date, "selectboard")
        elif kind.startswith("town_meeting_"):
            meeting = _meeting_for(world, doc_date, "town_meeting")
        else:
            meeting = {"body": "Town Report", "date": doc_date.isoformat(),
                       "start": doc_date.isoformat(), "end": doc_date.isoformat(),
                       "room": "Town Hall", "group": "annual", "index": index}
        p = project(index)
        a = addr(index)
        perm = permit(index)
        vendor = vendors[index % len(vendors)]
        out = {
            "board": meeting.get("body", "Board"),
            "meeting": meeting,
            "meeting_date": meeting.get("date", doc_date.isoformat()),
            "meeting_start": meeting.get("start", doc_date.isoformat()),
            "meeting_end": meeting.get("end", doc_date.isoformat()),
            "room": meeting.get("room", "Town Hall"),
            "members": world["council_members"],
            "staff_name": staff[index % len(staff)]["name"],
            "year": doc_date.year,
            "vendor": vendor["name"], "vendor_contact": vendor["contact"],
            "vendor_email": vendor["email"], "vendor_phone": vendor["phone"],
            "vendor_address": vendor["address"], "vendor_id": vendor["id"],
        }
        out.update(p)
        out.update(a)
        if perm:
            out.update({
                "permit": perm["number"], "permit_type": perm["type"],
                "permit_status": perm["status"], "valuation": perm["valuation"],
                "sqft": perm["sqft"], "opened": perm["opened"], "closed": perm["closed"],
                "inspector": perm["inspector"],
            })
        return out
    if kind == "ordinance":
        item = _pick(world, "ordinances", index, doc_date, ("introduced", "start")) or world["ordinances"][index % len(world["ordinances"])]
        return {"ordinance": item["number"], "ordinance_title": item["title"],
                "year": item["year"], "sponsor": item["sponsor"],
                "introduced": item["introduced"], "start": item["start"], "end": item["end"]}
    if kind == "resolution":
        item = _pick(world, "resolutions", index, doc_date, ("date", "start")) or world["resolutions"][index % len(world["resolutions"])]
        out = dict(item)
        out.update({"resolution": item["number"], "project": item["project"]})
        return out
    if kind in {"annexation_file", "easement_file", "subdivision_file"}:
        return addr(index)
    if kind in {"building_permit", "wiring_permit", "plumbing_permit"}:
        item = permit(index) or world["permits"][index % len(world["permits"])]
        out = dict(item)
        out.update({"permit": item["number"], "permit_number": item["number"],
                    "permit_type": item["type"], "permit_status": item["status"]})
        if kind in {"wiring_permit", "plumbing_permit"}:
            prefix = "WIR" if kind == "wiring_permit" else "PLB"
            out["own_number"] = f"{prefix}-{world['town']['key'][0].upper()}-{item['year']}-{(index % 900) + 100}"
            out["kind"] = kind
        return out
    if kind == "building_inspection":
        item = _pick(world, "inspections", index, doc_date, ("date", "start")) or world["inspections"][index % len(world["inspections"])]
        out = dict(item)
        out.update({"inspection": item["number"], "inspection_type": item["type"],
                    "inspection_result": item["result"], "inspection_date": item["date"],
                    "permit_number": item["permit"]})
        return out
    if kind == "code_enforcement_case":
        item = _pick(world, "cases", index, doc_date, ("opened", "start")) or world["cases"][index % len(world["cases"])]
        out = dict(item)
        out.update({"case": item["number"], "number": item["number"],
                    "case_type": item["type"], "case_status": item["status"],
                    "case_opened": item["opened"], "case_closed": item["closed"],
                    "case_officer": item["officer"]})
        return out
    if kind == "contract":
        item = _pick(world, "contracts", index, doc_date, ("start", "date")) or world["contracts"][index % len(world["contracts"])]
        out = dict(item)
        out.update({"contract": item["number"], "contract_title": item["title"],
                    "contract_start": item["start"], "contract_amount": item["amount"],
                    "vendor_id": item["vendor_id"]})
        return out
    if kind == "bid_package":
        item = _pick(world, "bids", index, doc_date, ("issued", "start")) or world["bids"][index % len(world["bids"])]
        out = dict(item)
        out.update({"bid": item["number"], "bid_title": item["title"],
                    "bid_due": item["due"], "bid_issued": item["issued"]})
        return out
    if kind == "purchase_order":
        item = _pick(world, "purchase_orders", index, doc_date, ("issued", "start")) or world["purchase_orders"][index % len(world["purchase_orders"])]
        out = dict(item)
        out.update({"po": item["number"], "po_issued": item["issued"]})
        return out
    if kind == "invoice":
        item = _pick(world, "invoices", index, doc_date, ("date", "start")) or world["invoices"][index % len(world["invoices"])]
        out = dict(item)
        out.update({"invoice": item["number"], "number": item["number"],
                    "invoice_date": item["date"], "po": item["po"]})
        return out
    if kind == "budget":
        item = world["budgets"][index % len(world["budgets"])]
        p = project(index)
        a = addr(index)
        v = vendors[index % len(vendors)]
        return {"year": item["year"], "title": item["title"], "project": p["project"],
                "address": a["address"], "vendor": v["name"]}
    if kind == "payment_register":
        item = world["payment_registers"][index % len(world["payment_registers"])]
        po = _pick(world, "purchase_orders", index, doc_date, ("issued", "start")) or world["purchase_orders"][index % len(world["purchase_orders"])]
        return {"month": item["month"], "po": po["number"], "vendor": po["vendor"],
                "amount": po["amount"], "project": po["project"]}
    if kind in {"election_filing", "campaign_finance_filing"}:
        item = _pick(world, "election_filings", index, doc_date, ("date", "start")) or world["election_filings"][index % len(world["election_filings"])]
        out = dict(item)
        out.update({"election": item["number"], "election_title": item["title"],
                    "election_date": item["date"]})
        return out
    if kind == "liquor_license":
        item = _pick(world, "liquor_licenses", index, doc_date, ("date", "start")) or world["liquor_licenses"][index % len(world["liquor_licenses"])]
        out = dict(item)
        out.update({"liquor": item["number"], "liquor_type": item["type"],
                    "liquor_status": item["status"]})
        return out
    if kind == "utility_account_record":
        item = world["utility_accounts"][index % len(world["utility_accounts"])]
        return {"account": item["number"], "number": item["number"],
                "address": item["address"], "holder": item["holder"],
                "usage": item["usage"], "balance": item["balance"]}
    if kind == "personnel_record":
        item = staff[index % len(staff)]
        emp_no = item["id"].split("-")[-1]
        dept_name = world.get("departments", {}).get(item["department"], {}).get("name", item["department"])
        if item["department"] == "city_council":
            dept_name = "City Council"
        return {"employee_id": item["id"], "name": item["name"], "role": item["role"],
                "department": dept_name, "email": item["email"],
                "phone": item["phone"], "employee_number": f"EMP-{emp_no}",
                "hire_date": item["hire_date"], "hire_year": int(item["hire_date"][:4])}
    if kind == "staff_email":
        p = project(index)
        v = vendors[(index + 3) % len(vendors)]
        a = addr((index * 5) % len(addresses))
        perm = permit(index * 3)
        if perm is None:
            valid_permits = [x for x in world["permits"] if str(x.get("opened", ""))[:10] <= doc_date.isoformat()]
            perm = valid_permits[-1] if valid_permits else {"number": "n/a", "type": "permit", "inspection_numbers": []}
        insp = None
        if perm.get("inspection_numbers"):
            insp_num = perm["inspection_numbers"][0]
            insp = next((i for i in world["inspections"] if i["number"] == insp_num), None)
        from_s = staff[index % len(staff)]
        to_s = staff[(index + 5) % len(staff)] if len(staff) > 1 else from_s
        out = {
            "project": p["project"], "street": p["street"], "project_id": p["project_id"],
            "vendor": v["name"], "vendor_contact": v["contact"], "vendor_email": v["email"],
            "vendor_phone": v["phone"], "address": a["address"], "parcel": a["parcel"],
            "owner": a["owner"], "permit": perm["number"], "permit_type": perm["type"],
            "inspection": insp["number"] if insp else perm["number"],
            "inspection_type": insp["type"] if insp else "inspection",
            "inspection_result": insp["result"] if insp else "scheduled",
            "from_staff": from_s, "to_staff": to_s,
            "staff_from": from_s["name"], "staff_to": to_s["name"],
            "to_first": to_s["name"].split()[0], "from_first": from_s["name"].split()[0],
        }
        case = _pick(world, "cases", index, doc_date, ("opened", "start"))
        if case:
            out["case"] = case["number"]
        inc = _pick(world, "incidents", index, doc_date, ("date", "start"))
        if inc:
            out["incident"] = inc["number"]
        acct = world["utility_accounts"][index % len(world["utility_accounts"])]
        out["account"] = acct["number"]
        out["event"] = world["library_events"][index % len(world["library_events"])]
        out["amount"] = money(rng, 250, 48000)
        return out
    if kind == "police_incident":
        item = _pick(world, "incidents", index, doc_date, ("date", "start")) or world["incidents"][index % len(world["incidents"])]
        out = dict(item)
        out.update({"incident": item["number"], "incident_date": item["date"],
                    "incident_type": item["type"], "incident_officer": item["officer"],
                    "incident_location": item["location"], "incident_status": item["status"]})
        return out
    if kind == "police_arrest":
        item = _pick(world, "arrests", index, doc_date, ("date", "start")) or world["arrests"][index % len(world["arrests"])]
        out = dict(item)
        out.update({"arrest": item["number"], "incident": item["incident"]})
        return out
    if kind == "police_accident":
        item = _pick(world, "accidents", index, doc_date, ("date", "start")) or world["accidents"][index % len(world["accidents"])]
        out = dict(item)
        out.update({"accident": item["number"], "incident": item["incident"]})
        return out
    if kind in {"bodycam_index", "police_log"}:
        item = _pick(world, "incidents", index, doc_date, ("date", "start")) or world["incidents"][index % len(world["incidents"])]
        return {"incident": item["number"], "incident_date": item["date"],
                "incident_type": item["type"], "incident_officer": item["officer"],
                "incident_location": item["location"], "incident_status": item["status"]}
    if kind == "fire_incident":
        item = _pick(world, "fires", index, doc_date, ("date", "start")) or world["fires"][index % len(world["fires"])]
        out = dict(item)
        out.update({"fire": item["number"], "fire_date": item["date"],
                    "fire_type": item["type"], "fire_chief": item["chief"]})
        return out
    if kind == "housing_record":
        item = _pick(world, "housing_cases", index, doc_date, ("date", "start")) or world["housing_cases"][index % len(world["housing_cases"])]
        out = dict(item)
        out.update({"housing": item["number"], "program": item["program"]})
        return out
    if kind in {"library_record", "historical_record", "cemetery_record", "council_on_aging_record"}:
        if kind == "historical_record":
            item = _pick(world, "historical_items", index, doc_date, ("date", "start")) or world["historical_items"][index % len(world["historical_items"])]
            out = dict(item)
            out.update({"historical": item["number"], "number": item["number"]})
            return out
        if kind == "cemetery_record":
            item = _pick(world, "cemetery_plots", index, doc_date, ("date", "start")) or world["cemetery_plots"][index % len(world["cemetery_plots"])]
            out = dict(item)
            out.update({"cemetery": item["number"], "number": item["number"]})
            return out
        if kind == "council_on_aging_record":
            item = _pick(world, "aging_cases", index, doc_date, ("date", "start")) or world["aging_cases"][index % len(world["aging_cases"])]
            out = dict(item)
            out.update({"aging": item["number"], "number": item["number"]})
            return out
        event = world["library_events"][index % len(world["library_events"])]
        patron = world["library_patrons"][index % len(world["library_patrons"])]
        civic = next((a["address"] for a in addresses if "City of" in a["owner"] or "Town of" in a["owner"]),
                     addresses[0]["address"])
        return {"event": event, "library_event": event, "card": patron["card"],
                "patron": patron["name"], "year": doc_date.year,
                "address": civic}
    if kind in {"legal_memo", "town_counsel_memo"}:
        item = _pick(world, "counsel_memos", index, doc_date, ("date", "start")) or world["counsel_memos"][index % len(world["counsel_memos"])]
        case = _pick(world, "cases", index, doc_date, ("opened", "start"))
        inc = _pick(world, "incidents", index, doc_date, ("date", "start"))
        a = addr(index)
        out = {"memo": item["number"], "counsel": item["number"], "subject": item["subject"],
               "memo_subject": item["subject"], "year": item["year"],
               "memo_date": item["date"], "address": a["address"], "parcel": a["parcel"],
               "owner": a["owner"], "street": projects[index % len(projects)]["street"]}
        if case:
            out["case"] = case["number"]
        if inc:
            out["incident"] = inc["number"]
        return out
    if kind == "water_monitoring":
        item = _pick(world, "water_samples", index, doc_date, ("date", "start")) or world["water_samples"][index % len(world["water_samples"])]
        out = dict(item)
        out.update({"water": item["number"], "site": item["site"]})
        return out
    if kind == "water_record":
        acc = world["utility_accounts"][index % len(world["utility_accounts"])]
        ws = _pick(world, "water_samples", index, doc_date, ("date", "start"))
        if ws is None:
            ws = world["water_samples"][index % len(world["water_samples"])]
        return {"number": acc["number"], "account": acc["number"], "address": acc["address"],
                "holder": acc["holder"], "usage": acc["usage"], "balance": acc["balance"],
                "analyte": ws["analyte"], "result": ws["result"], "site": ws["site"],
                "water": ws["number"]}
    if kind == "assessor_property_card":
        return addr(index)
    if kind == "election_results":
        item = _pick(world, "election_filings", index, doc_date, ("date", "start")) or world["election_filings"][index % len(world["election_filings"])]
        return {"year": item["year"], "candidate": item["candidate"],
                "date": item["date"], "title": item["title"], "number": item["number"],
                "election": item["number"], "address": addr(index)["address"]}
    if kind == "board_of_health_file":
        item = _pick(world, "health_files", index, doc_date, ("date", "start")) or world["health_files"][index % len(world["health_files"])]
        out = dict(item)
        out.update({"health": item["number"], "number": item["number"]})
        return out
    if kind == "septic_file":
        item = _pick(world, "septic_files", index, doc_date, ("date", "start")) or world["septic_files"][index % len(world["septic_files"])]
        out = dict(item)
        out.update({"septic": item["number"], "number": item["number"], "system": item["system"]})
        return out
    if kind == "road_project_file":
        p = _pick(world, "projects", index, doc_date, ("start", "start")) or projects[index % len(projects)]
        out = _project_fields(p, doc_date)
        out["road_id"] = f"RD-{doc_date.year}-{index % 900 + 100:03d}"
        out["number"] = out["road_id"]
        return out
    if kind == "dog_license":
        item = _pick(world, "dog_licenses", index, doc_date, ("date", "start")) or world["dog_licenses"][index % len(world["dog_licenses"])]
        out = dict(item)
        out.update({"dog": item["dog"], "license": item["number"], "number": item["number"]})
        return out
    if kind == "business_certificate":
        item = _pick(world, "businesses", index, doc_date, ("date", "start")) or world["businesses"][index % len(world["businesses"])]
        out = dict(item)
        out.update({"business": item["number"], "number": item["number"]})
        return out
    if kind == "zoning_zba":
        item = _pick(world, "zoning_files", index, doc_date, ("date", "start")) or world["zoning_files"][index % len(world["zoning_files"])]
        out = dict(item)
        out.update({"zoning": item["number"], "number": item["number"]})
        return out
    if kind == "conservation_record":
        item = _pick(world, "conservation_files", index, doc_date, ("date", "start")) or world["conservation_files"][index % len(world["conservation_files"])]
        out = dict(item)
        out.update({"conservation": item["number"], "number": item["number"]})
        return out
    if kind == "animal_control":
        item = _pick(world, "animal_cases", index, doc_date, ("date", "start")) or world["animal_cases"][index % len(world["animal_cases"])]
        out = dict(item)
        out.update({"animal": item["number"], "number": item["number"]})
        return out
    raise ValueError(f"no entity mapping for kind: {kind}")


def department_for(profile: dict, kind: str) -> dict:
    slug = profile["kind_departments"][kind]
    for dept in profile["departments"]:
        if dept["slug"] == slug:
            return dept
    raise KeyError(slug)


def signature_block(profile: dict, dept: dict, rng: random.Random, doc_date: date | None = None) -> list[str]:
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


def address_forms(address: str) -> dict[str, str]:
    short = address
    return {
        "address": address,
        "address_short": short,
        "address_house": f"the place at {address}",
        "address_neighbor": f"my neighbor's place, {address}",
    }

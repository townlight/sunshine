# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Story helpers: project stages, dated event pools and meeting items."""

from __future__ import annotations

import random
from datetime import date, timedelta


def d(value) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def valid_entities(world: dict, list_name: str, doc_date: date, start_keys: tuple[str, ...] = (
        "start", "date", "opened", "issued", "introduced", "filed", "hire_date", "due")) -> list[dict]:
    items = world.get(list_name, [])
    result = []
    for item in items:
        start = None
        for key in start_keys:
            start = d(item.get(key))
            if start is not None:
                break
        if start is None or start <= doc_date:
            result.append(item)
    return result


def pick_valid(world: dict, list_name: str, index: int, doc_date: date,
               start_keys: tuple[str, ...] = ("start", "date", "opened", "issued",
                                              "introduced", "filed", "hire_date", "due")) -> dict | None:
    items = valid_entities(world, list_name, doc_date, start_keys)
    if not items:
        return None
    return items[index % len(items)]


def staff_at(world: dict, doc_date: date) -> list[dict]:
    return valid_entities(world, "staff", doc_date, ("hire_date", "start"))


def project_stage(project: dict, doc_date: date) -> dict:
    iso = doc_date.isoformat()
    if iso < project["start"]:
        stage = "planned"
        label = "pre-design"
    elif iso < project["design_end"]:
        stage, label = "design", "design and public comment"
    elif iso < project["bid_date"]:
        stage, label = "bid", "advertising for bids"
    elif iso < project["award_date"]:
        stage, label = "award", "bid evaluation and award"
    elif iso < project["construction_start"]:
        stage, label = "award", "contract signing and mobilization"
    elif iso < project["closeout_date"]:
        stage, label = "construction", "active construction"
    elif iso < project["end"]:
        stage, label = "closeout", "punch list and closeout"
    else:
        stage, label = "complete", "project closed"
    return {"stage": stage, "label": label}


def active_projects(world: dict, doc_date: date, *, window_days: int = 300) -> list[dict]:
    result = []
    for p in world.get("projects", []):
        start = d(p["start"])
        end = d(p["end"])
        if start is None or end is None:
            continue
        if start <= doc_date <= end + timedelta(days=60):
            result.append(p)
    return result


def recent(items: list[dict], doc_date: date, key: str, days: int, limit: int = 8) -> list[dict]:
    picked = []
    for item in items:
        value = d(item.get(key))
        if value is None or value > doc_date:
            continue
        if (doc_date - value).days <= days:
            picked.append((value, item))
    picked.sort(key=lambda pair: (pair[0], str(pair[1].get("number", ""))), reverse=True)
    return [item for _, item in picked[:limit]]


def story_items(world: dict, doc_date: date, rng: random.Random, *, limit: int = 5) -> list[dict]:
    """Return meeting agenda/business items drawn from what happened near doc_date."""
    items: list[dict] = []
    key = world["town"]["key"]
    projs = active_projects(world, doc_date, window_days=120)
    for p in projs[:3]:
        stage = project_stage(p, doc_date)
        items.append({
            "title": p["name"],
            "detail": (f"Staff reported that {p['name']} on {p['street']} is in {stage['label']}. "
                       f"The adopted budget for the work is {p['budget']}."),
            "refs": {"project": p["name"], "street": p["street"]},
            "kind": "project",
        })
    permits = recent(world.get("permits", []), doc_date, "opened", 50, 2)
    for perm in permits:
        items.append({
            "title": f"Permit {perm['number']} at {perm['address']}",
            "detail": (f"The inspector reported that permit {perm['number']} for {perm['type'].lower()} at "
                       f"{perm['address']} is {perm['status']}. Declared value is {perm['valuation']}."),
            "refs": {"permit": perm["number"], "address": perm["address"]},
            "kind": "permit",
        })
    cases = recent(world.get("cases", []), doc_date, "opened", 75, 1)
    for case in cases:
        items.append({
            "title": f"Case {case['number']} - {case['address']}",
            "detail": (f"Code staff updated the body on case {case['number']} at {case['address']}. "
                       f"The matter is {case['type'].lower()} and status is {case['status']}."),
            "refs": {"case": case["number"], "address": case["address"]},
            "kind": "case",
        })
    invoices = recent(world.get("invoices", []), doc_date, "date", 45, 1)
    for inv in invoices:
        items.append({
            "title": f"Invoice {inv['number']} from {inv['vendor']}",
            "detail": (f"Finance placed invoice {inv['number']} from {inv['vendor']} for {inv['amount']} "
                       f"against {inv['project']} on the approval list."),
            "refs": {"invoice": inv["number"], "vendor": inv["vendor"], "project": inv["project"]},
            "kind": "invoice",
        })
    if key == "small":
        for item in recent(world.get("zoning_files", []), doc_date, "date", 80, 1):
            items.append({
                "title": f"ZBA application {item['number']}",
                "detail": (f"The Zoning Board will review application {item['number']} for "
                           f"{item['request']} at {item['address']}. Status is {item['status']}."),
                "refs": {"zoning": item["number"], "address": item["address"]},
                "kind": "zoning",
            })
        for item in recent(world.get("septic_files", []), doc_date, "date", 80, 1):
            items.append({
                "title": f"Septic file {item['number']}",
                "detail": (f"Board of Health file {item['number']} covers a {item['system']} at "
                           f"{item['address']}; status {item['status']}."),
                "refs": {"septic": item["number"], "address": item["address"]},
                "kind": "septic",
            })
        for item in recent(world.get("road_project_file" if False else "projects", []), doc_date, "start", 400, 1):
            if not any(i["title"] == item["name"] for i in items):
                stage = project_stage(item, doc_date)
                items.append({
                    "title": item["name"],
                    "detail": f"Highway Superintendent reported on {item['name']} along {item['street']}; stage: {stage['label']}.",
                    "refs": {"project": item["name"], "street": item["street"]},
                    "kind": "project",
                })
    if len(items) < limit:
        for incident in recent(world.get("incidents", []), doc_date, "date", 40, 1):
            items.append({
                "title": f"Public safety report {incident['number']}",
                "detail": (f"The department summarized incident {incident['number']} at {incident['location']} "
                           f"({incident['type'].lower()}), handled by {incident['officer']}."),
                "refs": {"incident": incident["number"], "address": incident["location"]},
                "kind": "incident",
            })
    if len(items) < limit:
        for fire in recent(world.get("fires", []), doc_date, "date", 50, 1):
            items.append({
                "title": f"Fire report {fire['number']}",
                "detail": (f"The fire chief reported on {fire['type'].lower()} at {fire['location']} "
                           f"on {fire['date']}."),
                "refs": {"fire": fire["number"], "address": fire["location"]},
                "kind": "fire",
            })
    seen = set()
    unique = []
    for item in items:
        if item["title"] in seen:
            continue
        seen.add(item["title"])
        unique.append(item)
    if len(unique) < limit:
        extras = [
            {"title": "Approval of prior meeting minutes", "detail": "The draft minutes of the last meeting were distributed for review.", "refs": {}, "kind": "minutes"},
            {"title": "Public comment", "detail": "Residents may speak on any matter within the body's jurisdiction.", "refs": {}, "kind": "comment"},
            {"title": "Department reports", "detail": "Staff gave brief updates on routine operations and upcoming work.", "refs": {}, "kind": "report"},
            {"title": "Correspondence", "detail": "Letters and notices received since the last meeting were placed on file.", "refs": {}, "kind": "correspondence"},
            {"title": "Adjournment", "detail": "There being no further business, the meeting was adjourned.", "refs": {}, "kind": "adjourn"},
        ]
        for extra in extras:
            if len(unique) >= limit:
                break
            if extra["title"] not in seen:
                seen.add(extra["title"])
                unique.append(extra)
    return unique[:limit]

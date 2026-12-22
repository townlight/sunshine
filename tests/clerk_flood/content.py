# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Dispatch one document kind and layout variant to its content builder."""

from __future__ import annotations

import random
from datetime import date

from docbuild import department_for, entity_for
from layouts_a import (
    build_minutes,
    build_ordinance,
    build_warrant,
)
from layouts_b import build_enforcement, build_inspection, build_land, build_permit
from layouts_budget import build_budget_register
from layouts_c import (
    build_contract_bid,
    build_election_filing,
    build_invoice,
    build_purchase_order,
)
from layouts_d import (
    build_email,
    build_personnel,
    build_police,
    build_safety_table,
)
from layouts_e import (
    build_annual_report,
    build_assessor_card,
    build_election_results,
    build_license,
    build_utility,
)
from layouts_f import (
    build_fire,
    build_housing,
    build_legal,
    build_library,
)
from layouts_meeting import build_agenda, build_packet

AGENDA_KINDS = {"council_agenda", "board_agenda", "selectboard_agenda"}
MINUTES_KINDS = {"council_minutes", "board_minutes", "selectboard_minutes", "town_meeting_minutes"}
PACKET_KINDS = {"council_packet", "board_packet"}
LAND_KINDS = {"annexation_file", "easement_file", "subdivision_file", "road_project_file",
              "conservation_record", "zoning_zba"}
PERMIT_KINDS = {"building_permit", "wiring_permit", "plumbing_permit"}
ENFORCEMENT_KINDS = {"code_enforcement_case", "board_of_health_file", "septic_file", "animal_control"}
CONTRACT_KINDS = {"contract", "bid_package"}
BUDGET_KINDS = {"budget", "payment_register"}
FILING_KINDS = {"election_filing", "campaign_finance_filing"}
LICENSE_KINDS = {"liquor_license", "business_certificate", "dog_license"}
UTILITY_KINDS = {"utility_account_record", "water_monitoring", "water_record"}
POLICE_KINDS = {"police_incident", "police_arrest", "police_accident"}
SAFETY_TABLE_KINDS = {"bodycam_index", "police_log"}
LIBRARY_KINDS = {"library_record", "historical_record", "cemetery_record", "council_on_aging_record"}
LEGAL_KINDS = {"legal_memo", "town_counsel_memo"}

ALIASES = {
    "building_permit": ("permit", "number"),
    "building_inspection": ("inspection", "number"),
    "code_enforcement_case": ("case", "number"),
    "contract": ("contract", "number"),
    "bid_package": ("bid", "number"),
    "purchase_order": ("po", "number"),
    "invoice": ("invoice", "number"),
    "election_filing": ("election", "number"),
    "campaign_finance_filing": ("election", "number"),
    "liquor_license": ("liquor", "number"),
    "utility_account_record": ("account", "number"),
    "water_monitoring": ("water", "number"),
    "water_record": ("account", "number"),
    "housing_record": ("housing", "number"),
    "fire_incident": ("fire", "number"),
    "dog_license": ("dog", "number"),
    "business_certificate": ("business", "number"),
    "septic_file": ("septic", "number"),
    "board_of_health_file": ("health", "number"),
    "conservation_record": ("conservation", "number"),
    "zoning_zba": ("zoning", "number"),
    "cemetery_record": ("cemetery", "number"),
    "historical_record": ("historical", "number"),
    "council_on_aging_record": ("aging", "number"),
    "animal_control": ("animal", "number"),
    "road_project_file": ("road_id", "number"),
    "personnel_record": ("name", "name"),
    "legal_memo": ("memo", "memo"),
    "town_counsel_memo": ("memo", "memo"),
    "police_incident": ("incident", "number"),
    "police_arrest": ("arrest", "number"),
    "police_accident": ("accident", "number"),
}

REF_KEYS = (
    "address", "parcel", "owner", "project", "project_id", "permit", "inspection",
    "vendor", "case", "incident", "account", "employee_id", "site", "street",
    "ordinance", "resolution", "memo", "road_id", "po", "own_number", "contract",
    "bid", "election", "liquor", "housing", "fire", "library_event", "card", "dog",
    "business", "holder", "name", "arrest", "accident", "candidate", "year",
    "employee_number", "subject", "invoice", "health", "septic", "conservation",
    "zoning", "cemetery", "historical", "aging", "animal", "water",
)


def build_content(
    profile: dict,
    world: dict,
    kind: str,
    variant: int,
    doc_date: date,
    date_text: str,
    is_long: bool,
    index: int,
    rng: random.Random,
    doc_ordinal: int | None = None,
    set_name: str = "full",
) -> dict:
    ent = entity_for(kind, world, index, rng, doc_date)
    if kind in ALIASES:
        alias, src = ALIASES[kind]
        if alias not in ent and src in ent:
            ent[alias] = ent[src]
    dept = department_for(profile, kind)
    ctx = {
        "profile": profile,
        "world": world,
        "kind": kind,
        "variant": variant,
        "doc_date": doc_date,
        "date_text": date_text,
        "is_long": is_long,
        "dept": dept,
        "ent": ent,
        "rng": rng,
        "refs": {},
        "index": index,
        "town": profile["name"],
        "short": profile["short_name"],
        "state": profile["state"],
        "sensitive_rows": [],
    }
    if kind in AGENDA_KINDS:
        title, blocks = build_agenda(ctx)
    elif kind in MINUTES_KINDS:
        title, blocks = build_minutes(ctx)
    elif kind in PACKET_KINDS:
        title, blocks = build_packet(ctx)
    elif kind == "ordinance" or kind == "resolution":
        title, blocks = build_ordinance(ctx)
    elif kind == "town_meeting_warrant":
        title, blocks = build_warrant(ctx)
    elif kind in LAND_KINDS:
        title, blocks = build_land(ctx)
    elif kind in PERMIT_KINDS:
        title, blocks = build_permit(ctx)
    elif kind == "building_inspection":
        title, blocks = build_inspection(ctx)
    elif kind in ENFORCEMENT_KINDS:
        title, blocks = build_enforcement(ctx)
    elif kind in CONTRACT_KINDS:
        title, blocks = build_contract_bid(ctx)
    elif kind == "purchase_order":
        title, blocks = build_purchase_order(ctx)
    elif kind == "invoice":
        title, blocks = build_invoice(ctx)
    elif kind in BUDGET_KINDS:
        title, blocks = build_budget_register(ctx)
    elif kind in FILING_KINDS:
        title, blocks = build_election_filing(ctx)
    elif kind in LICENSE_KINDS:
        title, blocks = build_license(ctx)
    elif kind in UTILITY_KINDS:
        title, blocks = build_utility(ctx)
    elif kind == "annual_town_report":
        title, blocks = build_annual_report(ctx)
    elif kind == "election_results":
        title, blocks = build_election_results(ctx)
    elif kind == "assessor_property_card":
        title, blocks = build_assessor_card(ctx)
    elif kind == "personnel_record":
        title, blocks = build_personnel(ctx)
    elif kind == "staff_email":
        title, blocks = build_email(ctx)
    elif kind in POLICE_KINDS:
        title, blocks = build_police(ctx)
    elif kind in SAFETY_TABLE_KINDS:
        title, blocks = build_safety_table(ctx)
    elif kind == "fire_incident":
        title, blocks = build_fire(ctx)
    elif kind == "housing_record":
        title, blocks = build_housing(ctx)
    elif kind in LIBRARY_KINDS:
        title, blocks = build_library(ctx)
    elif kind in LEGAL_KINDS:
        title, blocks = build_legal(ctx)
    else:
        raise ValueError(f"no layout for kind: {kind}")

    from sensitive import plant_sensitive, register_public_emails
    ctx["blocks"] = blocks
    plant_sensitive(ctx, set_name, doc_ordinal)
    existing = {row["text"].lower() for row in ctx["sensitive_rows"]}
    email_rows = register_public_emails(blocks, profile, existing)
    ctx["sensitive_rows"].extend(email_rows)
    sensitive_rows = list(ctx["sensitive_rows"])
    refs: dict[str, str] = {}
    for key in REF_KEYS:
        if key in ent and isinstance(ent[key], (str, int)):
            refs[key] = str(ent[key])
    for key, value in ctx["refs"].items():
        if isinstance(value, (str, int)) and value != "":
            refs[key] = str(value)
    return {
        "title": title,
        "blocks": blocks,
        "refs": refs,
        "eml_headers": ctx.get("eml_headers"),
        "attachment": ctx.get("attachment"),
        "sensitive_rows": sensitive_rows,
    }

# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Shared layout helpers for headings, attendees and long appendices."""

from __future__ import annotations

from docbuild import (
    META,
    PAGEBREAK,
    SUB,
    TABLE,
    H,
    P,
    T,
    choose,
    money,
)


def head(ctx: dict, title: str, ref: str | None = None) -> list[tuple]:
    blocks = [T(title), SUB(ctx["dept"]["name"])]
    meta = ctx["town"] + ", " + ctx["state"]
    if ctx["date_text"]:
        meta += "  |  " + ctx["date_text"]
    if ref:
        meta += "  |  " + ref
    blocks.append(META(meta))
    return blocks


def meeting_people(ctx: dict) -> tuple[list[str], list[str], str, str]:
    ent = ctx["ent"]
    members = list(ent.get("members") or [])
    if not members:
        members = ["Chair", "Member One", "Member Two"]
    rng = ctx["rng"]
    chair = members[0]
    present = [m for i, m in enumerate(members) if i == 0 or rng.randrange(10) >= 2]
    absent = [m for m in members if m not in present]
    if not absent:
        absent = ["none"]
    return present, absent, chair, ", ".join(members[:5])


def clerk_name(ctx: dict) -> str:
    if ctx["profile"]["key"] == "big":
        return "Ana Reyes"
    return "Hazel Pruitt"


def append_long_packet(ctx: dict) -> list[tuple]:
    """Append enough unique tabular detail for a 40+ page PDF packet."""
    rng = ctx["rng"]
    ent = ctx["ent"]
    project = ent.get("project", "Capital project")
    street = ent.get("street", "Main Street")
    blocks: list[tuple] = [PAGEBREAK(), H("Appendix A: Detailed Cost Breakdown")]
    for section in range(1, 13):
        blocks.append(SUB(f"A.{section} Line item group {section}"))
        rows = []
        for row in range(26):
            rows.append([
                f"A-{section:02d}-{row + 1:02d}",
                choose(rng, ["Labor", "Materials", "Equipment", "Traffic control", "Engineering", "Contingency", "Survey", "Erosion control"]),
                money(rng, 500, 45000),
                choose(rng, ["General fund", "Capital projects", "Streets fund", "Utility fund", "Water fund"]),
            ])
        blocks.append(TABLE(["Code", "Category", "Amount", "Fund"], rows))
        blocks.append(P(f"Line item group {section} covers phase {section} of {project} on {street}. Figures are planning estimates only."))
    blocks.append(PAGEBREAK())
    blocks.append(H("Appendix B: Supporting Tables"))
    for section in range(1, 23):
        rows = [[f"{section}-{r}", choose(rng, ["2023", "2024", "2025", "2026", "2027"]),
                 money(rng, 1000, 99000), choose(rng, ["Approved", "Pending", "Closed", "Paid"])]
                for r in range(1, 50)]
        blocks.append(SUB(f"B.{section} Summary table {section}"))
        blocks.append(TABLE(["Ref", "Year", "Amount", "Status"], rows))
        blocks.append(P(f"Table B.{section} is part of the {project} packet and shows unaudited figures for {street}."))
    blocks.append(PAGEBREAK())
    blocks.append(H("Appendix C: Project Detail Sheets"))
    for section in range(1, 15):
        rows = [[f"C-{section:02d}-{r:02d}",
                 choose(rng, ["Design", "Right of way", "Utility", "Paving", "Inspection", "Closeout"]),
                 money(rng, 800, 88000),
                 choose(rng, ["Complete", "In progress", "Planned", "On hold"])]
                for r in range(1, 50)]
        blocks.append(SUB(f"C.{section} Detail sheet {section}"))
        blocks.append(TABLE(["Code", "Phase", "Estimate", "Status"], rows))
        blocks.append(P(f"Detail sheet C.{section} relates to {project} and is kept with the packet for reference."))
    return blocks


def append_long_report(ctx: dict) -> list[tuple]:
    rng = ctx["rng"]
    year = ctx["doc_date"].year
    ent = ctx["ent"]
    blocks: list[tuple] = [PAGEBREAK(), H("STATISTICAL TABLES")]
    for section in range(1, 42):
        rows = [[str(r), choose(rng, ["General fund", "Water", "Cemetery", "Trust", "Highway", "Library"]),
                 money(rng, 100, 45000), money(rng, 50, 44000)] for r in range(1, 48)]
        blocks.append(SUB(f"Table {section}: {choose(rng, ['Receipts', 'Expenditures', 'Warrant articles', 'Tax abatements', 'Vital statistics', 'Water accounts', 'Cemetery plots'])}"))
        blocks.append(TABLE(["Line", "Fund", "Appropriated", "Spent"], rows))
        blocks.append(P(f"Table {section} covers the fiscal year {year} and is taken from the town accountant's books for {ctx['short']}."))
    blocks.append(PAGEBREAK())
    blocks.append(H("DEPARTMENT DETAIL"))
    for section in range(1, 22):
        blocks.append(SUB(f"Department note {section}"))
        for para in range(4):
            blocks.append(P(
                f"Note {section}.{para + 1} ({year}): the department reported activity for "
                f"{choose(rng, ['road maintenance', 'water testing', 'library programs', 'pole inspections', 'culvert cleaning', 'permit reviews', 'septic inspections', 'cemetery care'])} "
                f"near {choose(rng, ['Quarry Road', 'Mill Street', 'School Street', 'Brookside Drive', 'Water Street'])}. "
                f"The record for {ent.get('project', 'the town')} is filed with the town clerk in {year}."
            ))
    return blocks


PAD_CLAUSES = [
    "the department confirmed that the file was complete before the meeting packet was posted",
    "staff walked the site with the contractor and noted the access points along the frontage",
    "the clerk logged the correspondence and forwarded a copy to the department head",
    "the finance office checked the account coding and found the line item within budget",
    "the inspector reviewed the correction letter and added a note to the daily log",
    "the engineer compared the revised sheet with the approved plan and marked the changes",
    "the board asked for a written update at the next regular session of the body",
    "a neighbor called the office and asked about the schedule for the paving work",
    "the committee reviewed the estimate and asked staff to confirm the contingency amount",
    "the contractor provided an updated insurance certificate and the file was refreshed",
    "staff checked the parcel record and confirmed the owner of record for the notice",
    "the clerk read the motion into the record and noted the vote on the roll call sheet",
    "the water crew checked the valve and recorded the pressure reading on the work order",
    "the fire marshal reviewed the plan and asked for the address numbers to be posted",
    "the treasurer reconciled the payment and attached the receipt to the voucher",
    "the assessor compared the sketch with the permit drawing and updated the card note",
    "the public works lead confirmed that the signs and cones were set out before the shift",
    "the library director reported the program attendance and the room use for the month",
    "the housing specialist verified the income documents and updated the eligibility note",
    "the town counsel reviewed the notice language and suggested one clarifying sentence",
    "the election office checked the nomination sheet and confirmed the signature count",
    "the highway crew filled the shoulder and swept the pavement before reopening the lane",
    "the building office confirmed that the permit card was posted and visible from the street",
    "the police records clerk indexed the report and checked the body camera log entry",
]
PAD_POOLS = [
    "the project team", "the committee", "the department", "the clerk's office",
    "the review group", "the inspection team", "the finance staff", "the public works crew",
    "the planning office", "the utilities office", "the board", "the records officer",
]


def paragraph_chars(blocks: list[tuple]) -> int:
    total = 0
    for block in blocks:
        if block[0] in {"table", "pagebreak", "sig"}:
            continue
        total += len(str(block[1]))
    return total


def pad_blocks(ctx: dict, blocks: list[tuple], target: int) -> list[tuple]:
    """Append varied, value-bearing paragraphs until the body reaches target chars."""
    ent, rng = ctx["ent"], ctx["rng"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    ref = (ent.get("number") or ent.get("permit") or ent.get("project_id")
           or ent.get("memo") or ent.get("road_id") or "the file")
    project = ent.get("project") or ent.get("name") or "the town work"
    address = ent.get("address") or ent.get("street") or ent.get("location") or "the property"
    counter = 0
    while paragraph_chars(blocks) < target:
        counter += 1
        clause = PAD_CLAUSES[rng.randrange(len(PAD_CLAUSES))]
        pool = PAD_POOLS[rng.randrange(len(PAD_POOLS))]
        blocks.append(P(
            f"File note {counter} for {ref} dated {date_text}: {pool} reviewed {project} at {address}. "
            f"In connection with this record, {clause}. This entry was added to the official file on {date_text}."
        ))
    return blocks

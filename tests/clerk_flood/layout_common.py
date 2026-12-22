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


_VARIED_A = [
    "The inspector checked the posted card against the approved plan set.",
    "Staff confirmed the fee receipt matches the recorded application.",
    "The reviewer noted the site plan and the survey agree at the corners.",
    "The department placed a copy of the notice in the correspondence folder.",
    "The clerk verified the mailing list and the proof of posting.",
    "The engineer compared the revised sheet with the stamped drawing.",
    "The file includes photographs taken during the site visit.",
    "The contractor submitted the updated insurance certificate for review.",
    "The board asked for a written update at the next regular session.",
    "The finance office checked the account coding before approval.",
    "The assessor compared the sketch with the building plan on file.",
    "The water crew recorded the pressure reading on the work order.",
    "The fire marshal asked that address numbers be visible from the road.",
    "The planner confirmed the setback line on the survey drawing.",
    "The records clerk indexed the report and the attached exhibits.",
    "The resident's letter was entered in the correspondence log.",
    "The highway crew set cones and signs before the lane closure.",
    "The treasurer matched the payment to the voucher and receipt.",
    "The file was checked for prior permits and open enforcement cases.",
    "The department verified the mailing address against the parcel record.",
    "The engineer marked the revised quantities on the cost sheet.",
    "The clerk noted the application date and the fee receipt number.",
    "The inspector photographed the work area before leaving the site.",
    "The board chair read the motion and asked for a roll call vote.",
    "The office confirmed the insurance certificate is current.",
    "The applicant signed the acknowledgment and received a copy.",
    "The public works crew logged the repair and closed the work order.",
    "The assessor updated the sketch and filed the change note.",
    "The finance office checked the invoice against the purchase order.",
    "The committee reviewed the estimate and the project schedule.",
    "The resident was sent a written reply with the case reference.",
    "The records clerk checked the attachment list against the file.",
    "The planner verified the lot line on the recorded plan.",
    "The water operator recorded the sample collection time and site.",
    "The fire officer confirmed the alarm panel was restored to service.",
]
_VARIED_B = [
    "A copy was placed in the project file for later review.",
    "The entry was initialed by the reviewer and dated in the log.",
    "Staff marked the item complete and forwarded the record to the clerk.",
    "The applicant was sent a short written reply about the next step.",
    "No further comment was received before the file closed.",
    "The note was added to the chronological record.",
    "The attachment list was checked against the envelope contents.",
    "The department confirmed the correction and updated the tracking sheet.",
    "The chair asked that the correspondence be kept with the minutes.",
    "The office scanned the signed page into the permanent record.",
    "The reviewer initialed the change and returned the file to the clerk.",
    "A copy was emailed to the department head for information.",
    "The correction was noted in the inspection log and the tracking sheet.",
    "Staff confirmed no additional comments arrived before the deadline.",
    "The original was returned to the applicant with the receipt attached.",
    "The item was continued to the next meeting at the chair's request.",
    "The department will confirm the date with the contractor in writing.",
    "The note was placed with the photographs and the survey exhibit.",
    "The record was reconciled with the monthly register before filing.",
    "The clerk added the correspondence to the official meeting folder.",
    "The inspector verified the permit card was posted at the site.",
    "The treasurer acknowledged receipt and credited the account.",
    "The board requested a cost update at its next regular session.",
    "The file was flagged for follow-up after the compliance date.",
    "The applicant was told to call the office before starting work.",
    "The survey exhibit was compared with the deed description on file.",
    "The work order was closed after the crew leader signed the sheet.",
    "The clerk recorded the vote and the roll call in the journal.",
    "The department sent the revised notice to the property owner.",
    "The resident asked for electronic copies and provided an email address.",
]


def varied_note(rng) -> str:
    """Return a short factual note built from real office clauses."""
    a1, a2 = rng.sample(_VARIED_A, 2)
    b = _VARIED_B[rng.randrange(len(_VARIED_B))]
    return a1 + " " + a2 + " " + b

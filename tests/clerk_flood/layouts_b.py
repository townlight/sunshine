# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for land files, permits, inspections and enforcement files."""

from __future__ import annotations

from docbuild import (
    META,
    PAGEBREAK,
    SIG,
    SUB,
    TABLE,
    B,
    H,
    N,
    P,
    T,
    choose,
    money,
    signature_block,
)


def _head(ctx: dict, title: str, ref: str | None = None) -> list[tuple]:
    meta = ctx["town"] + ", " + ctx["state"]
    if ctx["date_text"]:
        meta += "  |  " + ctx["date_text"]
    if ref:
        meta += "  |  " + ref
    return [T(title), SUB(ctx["dept"]["name"]), META(meta)]


def build_land(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    is_project = kind == "road_project_file"
    is_conservation = kind == "conservation_record"
    is_zoning = kind == "zoning_zba"
    if is_project:
        title = f"Project File: {ent['project']}"
        ref = ent["road_id"]
        ctx["refs"].update({"project": ent["project"], "street": ent["street"], "project_id": ent["project_id"]})
        subject = f"{ent['project']} on {ent['street']}"
        place = ent["street"]
        owner = "Highway Department"
        parcel = ent["project_id"]
        acres = ent["budget"]
        status = ent["status"]
        subject_line = f"Project status: {status}. Budget: {ent['budget']}."
    elif is_conservation:
        title = f"Conservation Commission File {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"address": ent["address"], "number": ent["number"]})
        subject = ent["subject"]
        place = ent["address"]
        owner = "Property owner"
        parcel = ent["number"]
        acres = "see plan"
        status = ent["status"]
        subject_line = f"Filing type: {ent['subject']}. Status: {ent['status']}."
    elif is_zoning:
        title = f"ZBA Application {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"address": ent["address"], "number": ent["number"]})
        subject = ent["request"]
        place = ent["address"]
        owner = ent["applicant"]
        parcel = ent["number"]
        acres = "see site plan"
        status = ent["status"]
        subject_line = f"Requested relief: {ent['request']}. Decision status: {ent['status']}."
    else:
        label = {"annexation_file": "Annexation File", "easement_file": "Easement File",
                 "subdivision_file": "Subdivision File"}[kind]
        title = f"{label}: {ent['address']}"
        ref = ent["parcel"]
        ctx["refs"].update({"address": ent["address"], "parcel": ent["parcel"], "owner": ent["owner"]})
        subject = f"{label.lower()} for {ent['address']}"
        place = ent["address"]
        owner = ent["owner"]
        parcel = ent["parcel"]
        acres = f"{ent['acres']} acres"
        status = choose(rng, ["recorded", "under review", "approved", "pending"])
        subject_line = f"Parcel {ent['parcel']}, {ent['acres']} acres, zoning {ent['zoning']}, owner {ent['owner']}."
    blocks = _head(ctx, title, ref)
    surveyor = choose(rng, ["Mesa Ridge Engineering", "Pinewood Surveying", "Hale Survey Associates"])
    if v == 1:
        blocks.append(H("Application Summary"))
        blocks.append(P(f"Applicant: {owner}. Location: {place}. {subject_line}"))
        blocks.append(P(f"The application was submitted for review. A site visit was made by staff and {surveyor}. The file contains the plan, the legal description, and the review comments."))
        blocks.append(TABLE(["Field", "Entry"], [
            ["Reference", ref],
            ["Location", place],
            ["Parcel / ID", parcel],
            ["Area / budget", acres],
            ["Status", status],
        ]))
    elif v == 2:
        blocks.append(P(f"To the {ctx['dept']['name']}: Please find the attached filing for {subject}. The property at {place} is described as parcel {parcel} ({acres})."))
        blocks.append(P(f"Abutters were notified by mail. Comments were received from the {choose(rng, ['Highway Department', 'Conservation Commission', 'Building Inspector', 'Town Counsel'])} and are part of this file."))
        blocks.append(B(f"Applicant/owner: {owner}"))
        blocks.append(B(f"Surveyor: {surveyor}"))
        blocks.append(B(f"Current status: {status}"))
    elif v == 3:
        blocks.append(TABLE(["Review step", "Date", "Reviewer", "Result"], [
            ["Intake", ctx["date_text"] or "received", ctx["dept"]["officer"], "Complete"],
            ["Staff review", ctx["date_text"] or "pending", "Owen Castellanos" if ctx["profile"]["key"] == "big" else "Marta Quinn", "Reviewed"],
            ["Site visit", ctx["date_text"] or "scheduled", surveyor, "Completed"],
            ["Final action", ctx["date_text"] or "pending", ctx["dept"]["officer"], status.title()],
        ]))
        blocks.append(P(f"Notes: {subject_line} The file is cross-referenced to the project record and the assessor parcel {parcel}."))
    elif v == 4:
        blocks.append(H("Staff Findings"))
        blocks.append(N(f"The property at {place} is identified as {parcel}."))
        blocks.append(N(f"Owner of record: {owner}. Area: {acres}."))
        blocks.append(N(f"The request concerns {subject.lower()}."))
        blocks.append(N(f"Status: {status}. Any appeal must be filed within the time allowed by ordinance."))
        blocks.append(P("Findings are based on the site plan, the survey, and the staff review memo."))
    elif v == 5:
        blocks.append(SUB("Public Notice"))
        blocks.append(P(f"Notice is given that a filing has been received for {place}. The file is available for inspection at the {ctx['dept']['name']} office. Written comments may be sent to {ctx['dept']['email']}."))
        blocks.append(P(subject_line))
        blocks.append(P(f"Related reference: {ref}. Applicant or owner: {owner}."))
    else:
        blocks.append(H("File Index"))
        blocks.append(B("Application and fee receipt"))
        blocks.append(B("Site plan and survey"))
        blocks.append(B("Review comments"))
        blocks.append(B("Notice and correspondence"))
        blocks.append(B("Final decision or record"))
        blocks.append(P(f"This index covers {subject} at {place}. Reference {ref}. Current status: {status}."))
        blocks.append(P("Documents in this file may overlap with building, public works, and assessor records for the same property."))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Correspondence and Exhibits"))
        for i in range(1, 10):
            blocks.append(SUB(f"Exhibit {i}"))
            blocks.append(P(f"Correspondence {i} regarding {subject} at {place}. The writer asks about {choose(rng, ['drainage', 'access', 'setbacks', 'tree removal', 'fees', 'timeline'])} and requests a response before the next meeting."))
            blocks.append(TABLE(["Item", "Value"], [["Exhibit", str(i)], ["Reference", ref], ["Date", ctx["date_text"] or "filed"]]))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_permit(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    permit_no = ent.get("own_number") or ent["number"]
    label = {"building_permit": "Building Permit", "wiring_permit": "Wiring Permit",
             "plumbing_permit": "Plumbing Permit"}[kind]
    title = f"{label} {permit_no}"
    ctx["refs"].update({"permit": ent["number"], "address": ent["address"], "parcel": ent["parcel"]})
    blocks = _head(ctx, title, permit_no)
    fee = money(rng, 95, 2400)
    inspector = ent["inspector"]
    if v == 1:
        blocks.append(H("Permit Information"))
        blocks.append(TABLE(["Field", "Value"], [
            ["Permit number", permit_no],
            ["Work location", ent["address"]],
            ["Parcel", ent["parcel"]],
            ["Applicant", ent["applicant"]],
            ["Scope of work", ent["type"]],
            ["Declared valuation", ent["valuation"]],
            ["Area", f"{ent['sqft']} square feet"],
            ["Status", ent["status"]],
            ["Fee paid", fee],
        ]))
        blocks.append(P(f"This permit authorizes the work described above. Inspections must be requested at the following stages: footing, framing, and final. Contact {inspector} at {ctx['dept']['phone']}."))
    elif v == 2:
        blocks.append(P(f"Permit {permit_no} is issued to {ent['applicant']} for {ent['type'].lower()} at {ent['address']}."))
        blocks.append(P(f"Declared valuation is {ent['valuation']}. The permit fee of {fee} was received. Issued on {ctx['date_text'] or 'the recorded date'}."))
        blocks.append(P("This card must be posted at the work site. The permit expires if work does not begin within twelve months."))
        blocks.append(SIG([f"{inspector}, {label} Inspector", f"{ctx['town']}"]))
    elif v == 3:
        blocks.append(H("Inspection Record"))
        blocks.append(TABLE(["Inspection", "Date", "Result", "Inspector"], [
            ["Footing", ctx["date_text"] or "pending", choose(rng, ["Passed", "Failed", "Not ready"]), inspector],
            ["Framing", ctx["date_text"] or "pending", choose(rng, ["Passed", "Scheduled", "Pending"]), inspector],
            ["Final", ctx["date_text"] or "pending", "Pending", inspector],
        ]))
        blocks.append(P(f"Permit {permit_no} at {ent['address']}; parcel {ent['parcel']}. Applicant: {ent['applicant']}. Work: {ent['type']}."))
        blocks.append(P(f"Related inspection records are filed under {ent['inspection_numbers'][0] if ent.get('inspection_numbers') else ent['number']}."))
    elif v == 4:
        blocks.append(SUB("Conditions of Approval"))
        blocks.append(N("All work must match the approved plans and the scope stated on this permit."))
        blocks.append(N(f"Call for inspection at least 24 hours before covering work. Inspector: {inspector}."))
        blocks.append(N(f"Post this permit at {ent['address']} and keep a copy on site."))
        blocks.append(N(f"Project value: {ent['valuation']}. Permit status: {ent['status']}."))
        blocks.append(P("Failure to comply may result in a stop-work order and additional fees."))
    elif v == 5:
        blocks.append(H("Review Summary"))
        blocks.append(P(f"The {label.lower()} application for {ent['type'].lower()} at {ent['address']} was reviewed by this office. Zoning and parcel records were checked against parcel {ent['parcel']}."))
        blocks.append(P(f"Applicant {ent['applicant']} paid the fee and received permit {permit_no}. The inspector assigned is {inspector}."))
        blocks.append(P("This permit is separate from any planning board or zoning approval that may also be required."))
        blocks.append(B(f"Address: {ent['address']}"))
        blocks.append(B(f"Valuation: {ent['valuation']}"))
        blocks.append(B(f"Status: {ent['status']}"))
    else:
        blocks.append(TABLE(["Step", "Record"], [
            ["Application received", ctx["date_text"] or "filed"],
            ["Plan review", "Complete" if ent["status"] != "pending" else "Pending"],
            ["Fee", fee],
            ["Permit number", permit_no],
            ["Inspection contact", inspector],
        ]))
        blocks.append(P(f"Work: {ent['type']} at {ent['address']}. Applicant: {ent['applicant']}. Parcel {ent['parcel']}, {ent['sqft']} square feet, declared value {ent['valuation']}."))
        blocks.append(P("The applicant is responsible for requesting all required inspections and for keeping the permit on site."))
    blocks.append(META(f"Office copy. Reference: {permit_no}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_inspection(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Inspection Record {ent['number']}"
    ctx["refs"].update({"inspection": ent["number"], "permit": ent["permit"], "address": ent["address"], "parcel": ent["parcel"]})
    blocks = _head(ctx, title, ent["permit"])
    result = ent["result"]
    if v == 1:
        blocks.append(H("Inspection Details"))
        blocks.append(TABLE(["Field", "Value"], [
            ["Inspection number", ent["number"]],
            ["Permit", ent["permit"]],
            ["Property", ent["address"]],
            ["Parcel", ent["parcel"]],
            ["Inspection type", ent["type"]],
            ["Result", result],
            ["Inspector", ent["inspector"]],
            ["Date", ctx["date_text"] or ent["date"]],
        ]))
        blocks.append(P(f"Comments: {choose(rng, ['No deficiencies noted.', 'Corrections listed on the back of the card.', 'Re-inspection required before covering.', 'Work is progressing as permitted.'])}"))
    elif v == 2:
        blocks.append(P(f"On {ctx['date_text'] or ent['date']}, I inspected the {ent['type']} work at {ent['address']} under permit {ent['permit']}."))
        blocks.append(P(f"Result: {result}. {choose(rng, ['The contractor may proceed to the next phase.', 'The contractor was asked to correct the noted items and call for a re-inspection.', 'No one was on site; the inspection was rescheduled.'])}"))
        blocks.append(SIG([f"{ent['inspector']}, Inspector", ctx["town"]]))
    elif v == 3:
        blocks.append(B(f"Permit: {ent['permit']}"))
        blocks.append(B(f"Address: {ent['address']} (parcel {ent['parcel']})"))
        blocks.append(B(f"Stage: {ent['type']}"))
        blocks.append(B(f"Outcome: {result}"))
        blocks.append(B(f"Inspector: {ent['inspector']}"))
        blocks.append(P("A copy of this record is filed with the permit and in the daily inspection log."))
    elif v == 4:
        blocks.append(H("Correction Notice" if "fail" in result else "Inspection Outcome"))
        if "fail" in result:
            blocks.append(P(f"The inspection at {ent['address']} did not pass. Items to correct: {choose(rng, ['guardrail height', 'missing joist hangers', 'grounding bond', 'vent pipe slope', 'handrail spacing'])}."))
            blocks.append(P("Please correct the items and request a re-inspection. A re-inspection fee may apply."))
        else:
            blocks.append(P(f"The inspection at {ent['address']} for permit {ent['permit']} was recorded as: {result}."))
            blocks.append(P("This record is part of the permanent permit file. Related documents include the building permit and the certificate of occupancy, if issued."))
        blocks.append(META(f"Record {ent['number']} | Permit {ent['permit']}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Inspection", "Result", "Inspector"], [
            [ctx["date_text"] or ent["date"], ent["type"], result, ent["inspector"]],
        ]))
        blocks.append(P(f"Property: {ent['address']}. This sheet is one line of the inspection ledger and is linked to permit {ent['permit']}."))
        blocks.append(P(f"Notes: {choose(rng, ['Owner present during inspection.', 'Contractor called ahead.', 'Gate was locked; access by side yard.', 'Photos attached to the electronic file.'])}"))
    else:
        blocks.append(SUB("Field Note"))
        blocks.append(P(f"Visited {ent['address']} for {ent['type']} under permit {ent['permit']}. {choose(rng, ['Spoke with the owner.', 'Spoke with the foreman.', 'Left a door tag.', 'Called the contractor after the visit.'])}"))
        blocks.append(P(f"Outcome recorded: {result}. Follow-up: {choose(rng, ['none', 're-inspection needed', 'office review', 'send correction letter'])}."))
        blocks.append(P("Filed by " + ent["inspector"] + " on " + (ctx["date_text"] or ent["date"]) + "."))
    blocks.append(META(f"Inspection {ent['number']}"))
    return title, blocks


def build_enforcement(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    if kind == "code_enforcement_case":
        title = f"Code Enforcement Case {ent['number']}"
        ref = ent["number"]
        place = ent["address"]
        issue = ent["type"]
        officer = ent["officer"]
        status = ent["status"]
        opened = ent["opened"]
        ctx["refs"].update({"case": ent["number"], "address": ent["address"], "parcel": ent["parcel"]})
    elif kind == "board_of_health_file":
        title = f"Board of Health File {ent['number']}"
        ref = ent["number"]
        place = ent["address"]
        issue = ent["subject"]
        officer = ctx["dept"]["officer"]
        status = ent["status"]
        opened = ent["date"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"]})
    elif kind == "septic_file":
        title = f"Septic System File {ent['number']}"
        ref = ent["number"]
        place = ent["address"]
        issue = ent["system"]
        officer = ctx["dept"]["officer"]
        status = ent["status"]
        opened = ent["date"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"]})
    else:
        title = f"Animal Control Report {ent['number']}"
        ref = ent["number"]
        place = ent["address"]
        issue = ent["subject"]
        officer = ent["officer"]
        status = "closed" if "picked" in issue or "wildlife" in issue else "open"
        opened = ent["date"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"]})
    blocks = _head(ctx, title, ref)
    if v == 1:
        blocks.append(H("Case Summary"))
        blocks.append(P(f"Location: {place}. Matter: {issue}. Opened: {opened}. Assigned to {officer}. Status: {status}."))
        blocks.append(P("Complaint received and logged. The property owner was notified by letter. A site visit confirmed the condition described in the complaint."))
        blocks.append(TABLE(["Step", "Detail"], [
            ["Complaint", "Received and logged"],
            ["Inspection", "Site visit completed"],
            ["Notice", "Sent to owner of record"],
            ["Status", status],
        ]))
    elif v == 2:
        blocks.append(P(f"Notice is hereby given to the owner or occupant of {place}: a violation of the municipal code has been identified ({issue.lower()})."))
        blocks.append(P("You are required to correct the condition within the time stated by the inspector. Failure to comply may result in a fine and further enforcement action."))
        blocks.append(P(f"Case reference {ref}. Contact {ctx['dept']['email']} or {ctx['dept']['phone']} with questions."))
        blocks.append(SIG([f"{officer}, {ctx['dept']['name']}"]))
    elif v == 3:
        blocks.append(TABLE(["Date", "Activity", "By"], [
            [opened, "Case opened", officer],
            [ctx["date_text"] or opened, "Site inspection", officer],
            [ctx["date_text"] or opened, "Written notice sent", officer],
            [ctx["date_text"] or opened, "Follow-up", "Pending"],
        ]))
        blocks.append(P(f"Case {ref} concerns {issue.lower()} at {place}. Current status: {status}."))
    elif v == 4:
        blocks.append(H("Inspection Findings"))
        blocks.append(N(f"The property at {place} was inspected on the recorded date."))
        blocks.append(N(f"Observed: {issue.lower()}."))
        blocks.append(N(f"Responsible party was given notice. Status: {status}."))
        blocks.append(N(f"File reference: {ref}."))
        blocks.append(P("Photos and correspondence are attached to the case file."))
    elif v == 5:
        blocks.append(SUB("Correspondence"))
        blocks.append(P(f"Re: {issue} at {place}"))
        blocks.append(P(f"Dear resident: We received a complaint regarding the condition at your property. Please contact this office to arrange an inspection or provide proof that the condition has been corrected. Sincerely, {officer}."))
        blocks.append(P(f"Reference {ref}. A copy of this letter is in the case file."))
        blocks.append(P("The case remains open until the inspector confirms compliance."))
    else:
        blocks.append(SUB("Closing Summary"))
        blocks.append(P(f"Case {ref} at {place} was reviewed for {issue.lower()}. Current status: {status}. Contact {officer} for the full record."))
        blocks.append(B(f"Opened: {opened}"))
        blocks.append(B(f"Status: {status}"))
        blocks.append(B("Related records: building permit and inspection files for the same address, if any."))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Case Chronology"))
        for i in range(1, 8):
            blocks.append(TABLE(["Entry", "Date", "Note"], [
                [str(i), ctx["date_text"] or opened, choose(rng, ["Site visit", "Letter sent", "Phone call", "Photo added", "Owner response"])],
                [f"{i}-b", ctx["date_text"] or opened, f"Follow-up on {issue.lower()} at {place}."],
            ]))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

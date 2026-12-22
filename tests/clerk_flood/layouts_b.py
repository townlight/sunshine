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
    choose,
    money,
    signature_block,
)
from layout_common import head
from prose import (
    CASE_ACTIONS,
    CASE_OBSERVATIONS,
    INSPECTION_FOLLOWUPS,
    INSPECTION_OBSERVATIONS,
    PERMIT_NOTES,
    pick_many,
)
from stories import story_items


def _date_text(ctx: dict) -> str:
    return ctx["date_text"] or ctx["doc_date"].isoformat()


def build_land(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = _date_text(ctx)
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
        status = ent.get("stage", "active")
        subject_line = f"Project stage: {ent.get('stage_label', status)}. Budget: {ent['budget']}."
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
    blocks = head(ctx, title, ref)
    surveyor = choose(rng, ["Mesa Ridge Engineering", "Pinewood Surveying", "Hale Survey Associates"])
    items = story_items(ctx["world"], ctx["doc_date"], rng, limit=2)
    if v == 1:
        blocks.append(H("Application Summary"))
        blocks.append(P(f"Applicant: {owner}. Location: {place}. {subject_line} Date of this record: {date_text}."))
        blocks.append(P(f"The application was submitted for review on {date_text}. A site visit was made by staff and {surveyor}. "
                        f"The file contains the plan, the legal description, the review comments and the notice sent to abutters."))
        blocks.append(TABLE(["Field", "Entry"], [
            ["Reference", ref], ["Location", place], ["Parcel / ID", parcel],
            ["Area / budget", acres], ["Status", status],
        ]))
        blocks.append(P(f"The reviewer noted that the plan for {place} matches the assessor parcel sketch and that no easement conflict was found. "
                        f"A copy of the survey bearing the seal of {surveyor} is attached to this file."))
    elif v == 2:
        blocks.append(P(f"To the {ctx['dept']['name']}: Please find the attached filing for {subject} dated {date_text}. The property at {place} is described as parcel {parcel} ({acres})."))
        blocks.append(P(f"Abutters were notified by mail on {date_text}. Comments were received from the {choose(rng, ['Highway Department', 'Conservation Commission', 'Building Inspector', 'Town Counsel'])} and are part of this file."))
        blocks.append(B(f"Applicant/owner: {owner}"))
        blocks.append(B(f"Surveyor: {surveyor}"))
        blocks.append(B(f"Current status: {status}"))
        blocks.append(B(f"Review date: {date_text}"))
        blocks.append(P(f"Staff recommends that the board act on the filing at its next meeting. The applicant has been told that additional survey detail may be requested for parcel {parcel}."))
    elif v == 3:
        blocks.append(TABLE(["Review step", "Date", "Reviewer", "Result"], [
            ["Intake", date_text, ctx["dept"]["officer"], "Complete"],
            ["Staff review", date_text, ctx["ent"].get("staff_name", ctx["dept"]["officer"]), "Reviewed"],
            ["Site visit", date_text, surveyor, "Completed"],
            ["Final action", date_text, ctx["dept"]["officer"], status.title()],
        ]))
        blocks.append(P(f"Notes for {ref}: {subject_line} The file is cross-referenced to the project record and the assessor parcel {parcel}. "
                        f"Staff checked the setback and drainage notes for {place} on {date_text}."))
        blocks.append(P(f"The file index lists the application, the survey, the abutter notice, the review comments and the final action. "
                        f"Any appeal must be filed within the time allowed by ordinance for {ctx['short']}."))
    elif v == 4:
        blocks.append(H("Staff Findings"))
        blocks.append(N(f"The property at {place} is identified as {parcel}."))
        blocks.append(N(f"Owner of record: {owner}. Area: {acres}. Zoning district: {ent.get('zoning', 'see file')}."))
        blocks.append(N(f"The request concerns {subject.lower()} and was reviewed on {date_text}."))
        blocks.append(N(f"Status: {status}. Any appeal must be filed within the time allowed by ordinance."))
        blocks.append(P(f"Findings are based on the site plan, the survey by {surveyor}, and the staff review memo dated {date_text}. "
                        f"Staff found no conflict with the adopted plan for {ctx['short']}."))
    elif v == 5:
        blocks.append(SUB("Public Notice"))
        blocks.append(P(f"Notice is given that a filing has been received for {place}. The file is available for inspection at the {ctx['dept']['name']} office. Written comments may be sent to {ctx['dept']['email']} before {date_text}."))
        blocks.append(P(subject_line + f" Related reference: {ref}. Applicant or owner: {owner}."))
        blocks.append(P(f"The notice was posted at the town office and mailed to the owners of record for the adjoining parcels on {date_text}. "
                        f"Comments received will be summarized in the staff report."))
    else:
        blocks.append(H("File Index"))
        blocks.append(B(f"Application and fee receipt for {ref}"))
        blocks.append(B(f"Site plan and survey by {surveyor}"))
        blocks.append(B("Review comments and correspondence"))
        blocks.append(B("Notice to abutters and proof of mailing"))
        blocks.append(B(f"Final decision or record dated {date_text}"))
        blocks.append(P(f"This index covers {subject} at {place}. Reference {ref}. Current status: {status}."))
        blocks.append(P("Documents in this file may overlap with building, public works and assessor records for the same property."))
    for item in items[:1]:
        blocks.append(P(f"Related matter in this file on {date_text}: {item['title']}. {item['detail']}"))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Correspondence and Exhibits"))
        for i in range(1, 10):
            blocks.append(SUB(f"Exhibit {i}"))
            blocks.append(P(f"Correspondence {i} regarding {subject} at {place} dated {date_text}. The writer asks about "
                            f"{choose(rng, ['drainage', 'access', 'setbacks', 'tree removal', 'fees', 'timeline'])} and requests a response before the next meeting."))
            blocks.append(TABLE(["Item", "Value"], [["Exhibit", str(i)], ["Reference", ref], ["Date", date_text]]))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_permit(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    permit_no = ent.get("own_number") or ent["number"]
    label = {"building_permit": "Building Permit", "wiring_permit": "Wiring Permit",
             "plumbing_permit": "Plumbing Permit"}[kind]
    title = f"{label} {permit_no}"
    date_text = _date_text(ctx)
    ctx["refs"].update({"permit": ent["number"], "address": ent["address"], "parcel": ent["parcel"]})
    blocks = head(ctx, title, permit_no)
    fee = money(rng, 95, 2400)
    inspector = ent.get("inspector", "Inspector")
    notes = pick_many(rng, PERMIT_NOTES, 2)
    filled = [n.format(date_text=date_text, zoning=ent.get("zoning", "R-1")) for n in notes]
    if v == 1:
        blocks.append(H("Permit Information"))
        blocks.append(TABLE(["Field", "Value"], [
            ["Permit number", permit_no], ["Work location", ent["address"]], ["Parcel", ent["parcel"]],
            ["Applicant", ent["applicant"]], ["Scope of work", ent["type"]], ["Declared valuation", ent["valuation"]],
            ["Area", f"{ent['sqft']} square feet"], ["Status", ent["status"]], ["Fee paid", fee],
            ["Issued / opened", ent["opened"]],
        ]))
        blocks.append(P(f"This permit authorizes the work described above at {ent['address']}. Inspections must be requested at the following stages: footing, framing, and final. Contact {inspector} at {ctx['dept']['phone']}."))
        blocks.append(P(f"Recorded on {date_text}: {filled[0]}"))
        blocks.append(P(f"Additional file note for {permit_no}: {filled[1]}"))
    elif v == 2:
        blocks.append(P(f"Permit {permit_no} is issued to {ent['applicant']} for {ent['type'].lower()} at {ent['address']}. "
                        f"Declared valuation is {ent['valuation']}. The permit fee of {fee} was received on {date_text}."))
        blocks.append(P("This card must be posted at the work site. The permit expires if work does not begin within twelve months."))
        blocks.append(P(f"Office note dated {date_text}: {filled[0]}"))
        blocks.append(P(f"Follow-up entry for permit {permit_no}: {filled[1]}"))
        blocks.append(SIG([f"{inspector}, {label} Inspector", f"{ctx['town']}"]))
    elif v == 3:
        blocks.append(H("Inspection Record"))
        blocks.append(TABLE(["Inspection", "Date", "Result", "Inspector"], [
            ["Footing", ent["opened"], choose(rng, ["Passed", "Failed", "Not ready"]), inspector],
            ["Framing", ent.get("closed", date_text), choose(rng, ["Passed", "Scheduled", "Pending"]), inspector],
            ["Final", ent.get("closed", date_text), "Pending", inspector],
        ]))
        blocks.append(P(f"Permit {permit_no} at {ent['address']}; parcel {ent['parcel']}. Applicant: {ent['applicant']}. Work: {ent['type']}. Status: {ent['status']}."))
        blocks.append(P(f"Related inspection records are filed under {ent['inspection_numbers'][0] if ent.get('inspection_numbers') else ent['number']}. "
                        f"File note from {date_text}: {filled[0]}"))
        blocks.append(P(f"Review note for {ent['address']}: {filled[1]}"))
    elif v == 4:
        blocks.append(SUB("Conditions of Approval"))
        blocks.append(N("All work must match the approved plans and the scope stated on this permit."))
        blocks.append(N(f"Call for inspection at least 24 hours before covering work. Inspector: {inspector}."))
        blocks.append(N(f"Post this permit at {ent['address']} and keep a copy on site."))
        blocks.append(N(f"Project value: {ent['valuation']}. Permit status: {ent['status']}."))
        blocks.append(P(f"Failure to comply may result in a stop-work order and additional fees. This permit was recorded on {date_text}."))
        blocks.append(P(f"Comment entered in the file on {date_text}: {filled[0]}"))
        blocks.append(P(f"Second comment for permit {permit_no}: {filled[1]}"))
    elif v == 5:
        blocks.append(H("Review Summary"))
        blocks.append(P(f"The {label.lower()} application for {ent['type'].lower()} at {ent['address']} was reviewed by this office on {date_text}. Zoning and parcel records were checked against parcel {ent['parcel']}."))
        blocks.append(P(f"Applicant {ent['applicant']} paid the fee and received permit {permit_no}. The inspector assigned is {inspector}. "
                        f"Planning file note: {filled[0]}"))
        blocks.append(P("This permit is separate from any planning board or zoning approval that may also be required."))
        blocks.append(B(f"Address: {ent['address']}"))
        blocks.append(B(f"Valuation: {ent['valuation']}"))
        blocks.append(B(f"Status: {ent['status']}"))
        blocks.append(P(f"Records note dated {date_text}: {filled[1]}"))
    else:
        blocks.append(TABLE(["Step", "Record"], [
            ["Application received", ent["opened"]],
            ["Plan review", "Complete" if ent["status"] != "pending" else "Pending"],
            ["Fee", fee], ["Permit number", permit_no], ["Inspection contact", inspector],
        ]))
        blocks.append(P(f"Work: {ent['type']} at {ent['address']}. Applicant: {ent['applicant']}. Parcel {ent['parcel']}, {ent['sqft']} square feet, declared value {ent['valuation']}."))
        blocks.append(P(f"The applicant is responsible for requesting all required inspections and for keeping the permit on site. Record date: {date_text}. {filled[0]}"))
        blocks.append(P(f"Staff note on {date_text} for permit {permit_no}: {filled[1]}"))
    blocks.append(META(f"Office copy. Reference: {permit_no}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_inspection(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Inspection Record {ent['number']}"
    date_text = _date_text(ctx)
    ctx["refs"].update({"inspection": ent["number"], "permit": ent["permit"], "address": ent["address"], "parcel": ent["parcel"]})
    blocks = head(ctx, title, ent["permit"])
    result = ent["result"]
    inspector = ent.get("inspector", "Inspector")
    obs = pick_many(rng, INSPECTION_OBSERVATIONS, 2)
    follow = pick_many(rng, INSPECTION_FOLLOWUPS, 1)[0]
    if v == 1:
        blocks.append(H("Inspection Details"))
        blocks.append(TABLE(["Field", "Value"], [
            ["Inspection number", ent["number"]], ["Permit", ent["permit"]],
            ["Property", ent["address"]], ["Parcel", ent["parcel"]],
            ["Inspection type", ent["type"]], ["Result", result],
            ["Inspector", inspector], ["Date", date_text],
        ]))
        blocks.append(P(f"Comments recorded on {date_text}: {obs[0]} {obs[1]}"))
        blocks.append(P(f"Record for inspection {ent['number']} under permit {ent['permit']}: {follow}"))
    elif v == 2:
        blocks.append(P(f"On {date_text}, I inspected the {ent['type']} work at {ent['address']} under permit {ent['permit']}."))
        blocks.append(P(f"Result: {result}. {obs[0]} The contractor may proceed to the next phase where the work is complete."))
        blocks.append(P(f"Additional observation for inspection {ent['number']} on {date_text}: {obs[1]} {follow}"))
        blocks.append(SIG([f"{inspector}, Inspector", ctx["town"]]))
    elif v == 3:
        blocks.append(B(f"Permit: {ent['permit']}"))
        blocks.append(B(f"Address: {ent['address']} (parcel {ent['parcel']})"))
        blocks.append(B(f"Stage: {ent['type']}"))
        blocks.append(B(f"Outcome: {result}"))
        blocks.append(B(f"Inspector: {inspector}"))
        blocks.append(P(f"Inspection {ent['number']} on {date_text}: {obs[0]} {obs[1]}"))
        blocks.append(P(f"A copy of this record is filed with the permit and in the daily inspection log. {follow}"))
    elif v == 4:
        blocks.append(H("Correction Notice" if "fail" in result or "correction" in result else "Inspection Outcome"))
        if "fail" in result or "correction" in result:
            blocks.append(P(f"The inspection at {ent['address']} on {date_text} did not pass. Items to correct: {choose(rng, ['guardrail height', 'missing joist hangers', 'grounding bond', 'vent pipe slope', 'handrail spacing'])}."))
            blocks.append(P(f"Inspector note for {ent['number']}: {obs[0]} Please correct the items and request a re-inspection. {follow}"))
        else:
            blocks.append(P(f"The inspection at {ent['address']} for permit {ent['permit']} on {date_text} was recorded as: {result}. {obs[0]}"))
            blocks.append(P(f"Record {ent['number']} is part of the permanent permit file. {obs[1]} {follow}"))
        blocks.append(META(f"Record {ent['number']} | Permit {ent['permit']}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Inspection", "Result", "Inspector"], [[date_text, ent["type"], result, inspector]]))
        blocks.append(P(f"Property: {ent['address']}. This sheet is one line of the inspection ledger and is linked to permit {ent['permit']}."))
        blocks.append(P(f"Notes recorded on {date_text}: {obs[0]} {obs[1]} {follow}"))
    else:
        blocks.append(SUB("Field Note"))
        blocks.append(P(f"Visited {ent['address']} on {date_text} for {ent['type']} under permit {ent['permit']}. {obs[0]}"))
        blocks.append(P(f"Outcome recorded: {result}. Detail: {obs[1]} Follow-up: {follow}"))
        blocks.append(P(f"Filed by {inspector} on {date_text} for inspection {ent['number']}."))
    blocks.append(META(f"Inspection {ent['number']}"))
    return title, blocks


def build_enforcement(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = _date_text(ctx)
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
    blocks = head(ctx, title, ref)
    obs = pick_many(rng, CASE_OBSERVATIONS, 2)
    actions = pick_many(rng, CASE_ACTIONS, 2)
    if v == 1:
        blocks.append(H("Case Summary"))
        blocks.append(P(f"Location: {place}. Matter: {issue}. Opened: {opened}. Assigned to {officer}. Status: {status}. Record date: {date_text}."))
        blocks.append(P(f"Complaint received and logged on {opened}. The property owner was notified by letter. A site visit on {date_text} confirmed the condition described in the complaint."))
        blocks.append(P(f"Site note: {obs[0]}"))
        blocks.append(TABLE(["Step", "Detail", "Date"], [
            ["Complaint", "Received and logged", opened],
            ["Inspection", "Site visit completed", date_text],
            ["Notice", "Sent to owner of record", date_text],
            ["Status", status, date_text],
        ]))
    elif v == 2:
        blocks.append(P(f"Notice is hereby given to the owner or occupant of {place}: a violation of the municipal code has been identified ({issue.lower()})."))
        blocks.append(P(f"The inspector noted on {date_text}: {obs[0]} {obs[1]}"))
        blocks.append(P("You are required to correct the condition within the time stated by the inspector. Failure to comply may result in a fine and further enforcement action."))
        blocks.append(P(f"Case reference {ref}. Contact {ctx['dept']['email']} or {ctx['dept']['phone']} with questions. {actions[0]}"))
        blocks.append(SIG([f"{officer}, {ctx['dept']['name']}"]))
    elif v == 3:
        blocks.append(TABLE(["Date", "Activity", "By"], [
            [opened, "Case opened", officer],
            [date_text, "Site inspection", officer],
            [date_text, "Written notice sent", officer],
            [date_text, "Follow-up", "Pending"],
        ]))
        blocks.append(P(f"Case {ref} concerns {issue.lower()} at {place}. Current status: {status}. On {date_text}, the officer recorded: {obs[0]}"))
        blocks.append(P(f"File note dated {date_text}: {obs[1]} {actions[1]}"))
    elif v == 4:
        blocks.append(H("Inspection Findings"))
        blocks.append(N(f"The property at {place} was inspected on {date_text}."))
        blocks.append(N(f"Observed: {issue.lower()}. {obs[0]}"))
        blocks.append(N(f"Responsible party was given notice. Status: {status}."))
        blocks.append(N(f"File reference: {ref}."))
        blocks.append(P(f"Photos and correspondence are attached to the case file. {obs[1]} {actions[0]}"))
    elif v == 5:
        blocks.append(SUB("Correspondence"))
        blocks.append(P(f"Re: {issue} at {place}. Date: {date_text}."))
        blocks.append(P(f"Dear resident: We received a complaint regarding the condition at your property dated {date_text} under reference {ref}. {obs[0]} Please contact this office to arrange an inspection or provide proof that the condition has been corrected. Sincerely, {officer}."))
        blocks.append(P(f"Reference {ref}. A copy of this letter is in the case file. {actions[0]} The case remains open until the inspector confirms compliance."))
    else:
        blocks.append(SUB("Closing Summary"))
        blocks.append(P(f"Case {ref} at {place} was reviewed for {issue.lower()} on {date_text}. Current status: {status}. Contact {officer} for the full record."))
        blocks.append(B(f"Opened: {opened}"))
        blocks.append(B(f"Status: {status}"))
        blocks.append(B(f"Observation: {obs[0]}"))
        blocks.append(B("Related records: building permit and inspection files for the same address, if any."))
        blocks.append(P(f"File note for {ref}: {obs[1]} {actions[1]}"))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Case Chronology"))
        for i in range(1, 8):
            blocks.append(TABLE(["Entry", "Date", "Note"], [
                [str(i), date_text, choose(rng, ["Site visit", "Letter sent", "Phone call", "Photo added", "Owner response"])],
                [f"{i}-b", date_text, f"Follow-up on {issue.lower()} at {place}."],
            ]))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

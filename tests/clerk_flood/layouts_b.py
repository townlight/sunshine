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
from layout_common import head, varied_note

ENFORCEMENT_OBS = {
    "septic_file": [
        "The site visit confirmed the system location and the setback to the well.",
        "The inspector observed the tank cover, distribution box and leaching field during the visit.",
        "The owner showed the septic plan and the most recent pump-out receipt.",
        "The health agent checked the soil absorption area and found no surfacing effluent.",
        "The system riser and inspection port were visible at grade.",
        "The property owner described the last repair and provided the installer receipt.",
    ],
    "board_of_health_file": [
        "The inspector checked the food prep area, hand sink and refrigeration temperatures.",
        "The well water sample was collected from the kitchen tap and logged.",
        "The complaint described odors near the property line; the agent looked for standing water.",
        "The agent reviewed the inspection report and the corrective action list.",
        "The work area was clean and the required notices were posted.",
        "The owner provided the most recent water test and service record.",
    ],
    "animal_control": [
        "The officer observed the dog tied near the rear door without water.",
        "The kennel run and outdoor pen were checked during the visit.",
        "The owner showed the rabies certificate and the registration tag.",
        "The officer spoke with the neighbor who made the call and recorded the time.",
        "The animal was secure in the fenced yard when the officer arrived.",
        "The officer checked the shelter and left contact information for follow-up.",
    ],
}
from prose import (
    CASE_ACTIONS,
    CASE_OBSERVATIONS,
    INSPECTION_FOLLOWUPS,
    INSPECTION_OBSERVATIONS,
    PERMIT_NOTES,
    pick_many,
)


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def _date_text(ctx: dict) -> str:
    return ctx["date_text"] or ctx["doc_date"].isoformat()


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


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
    from layouts_a import _items as _bank_items
    items = _bank_items(ctx, limit=2)
    if v == 1:
        blocks.append(H("Application Summary"))
        blocks.append(P(_p(rng, [
            f"Applicant: {owner}. Location: {place}. {subject_line} Date of this record: {date_text}.",
            f"Filing for {place} by {owner}. {subject_line} Record date {date_text}.",
            f"This file covers {place}; applicant or owner {owner}. {subject_line} Dated {date_text}.",
            f"Owner/applicant {owner} filed for {place}. {subject_line} Date of record: {date_text}.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(_p(rng, [
            f"The application was submitted for review on {date_text}. A site visit was made by staff and {surveyor}. The file contains the plan, the legal description, the review comments and the notice sent to abutters.",
            f"Staff received the filing on {date_text} and walked the site with {surveyor}. Plans, the legal description, comments and the abutter notice are in the folder.",
            f"On {date_text} the office logged the application and completed a site visit with {surveyor}. The legal description and review comments were added to the file.",
            f"The submission arrived on {date_text}; staff and {surveyor} visited the property and attached the plan, abutter notice and comments.",
            f"Review began on {date_text} with a site visit by {surveyor}. The folder holds the legal description, the plan and the notice mailed to abutters.",
        ]) + " " + varied_note(rng)))
        blocks.append(TABLE(["Field", "Entry"], [
            ["Reference", ref], ["Location", place], ["Parcel / ID", parcel],
            ["Area / budget", acres], ["Status", status],
        ]))
        blocks.append(P(_p(rng, [
            f"The reviewer noted that the plan for {place} matches the assessor parcel sketch and that no easement conflict was found. A copy of the survey bearing the seal of {surveyor} is attached to this file.",
            f"Staff compared the plan at {place} with the assessor sketch and found the boundaries in agreement. The survey sealed by {surveyor} is part of the file.",
            f"The survey by {surveyor} matches the parcel record for {place}; no conflict with a recorded easement was identified.",
            f"On review, the plan for {place} agrees with the assessor parcel sketch. A sealed copy from {surveyor} is attached.",
            f"The reviewer found no easement conflict at {place} and placed the survey sealed by {surveyor} in the file.",
        ]) + " " + _p(rng, ["The review note was dated for the file.", "A copy was sent to the applicant.", "The sketch was compared with the deed description.", "Staff marked the plan as reviewed."])))
    elif v == 2:
        blocks.append(P(f"To the {ctx['dept']['name']}: Please find the attached filing for {subject} dated {date_text}. The property at {place} is described as parcel {parcel} ({acres})."))
        blocks.append(P(f"Abutters were notified by mail on {date_text}. Comments were received from the {choose(rng, ['Highway Department', 'Conservation Commission', 'Building Inspector', 'Town Counsel'])} and are part of this file."))
        blocks.append(B(f"Applicant/owner: {owner}"))
        blocks.append(B(f"Surveyor: {surveyor}"))
        blocks.append(B(f"Current status: {status}"))
        blocks.append(B(f"Review date: {date_text}"))
        blocks.append(P(f"Staff recommends that the board act on the filing at its next meeting. The applicant has been told that additional survey detail may be requested for parcel {parcel}. " + varied_note(rng)))
    elif v == 3:
        blocks.append(TABLE(["Review step", "Date", "Reviewer", "Result"], [
            ["Intake", date_text, ctx["dept"]["officer"], "Complete"],
            ["Staff review", date_text, ctx["ent"].get("staff_name", ctx["dept"]["officer"]), "Reviewed"],
            ["Site visit", date_text, surveyor, "Completed"],
            ["Final action", date_text, ctx["dept"]["officer"], status.title()],
        ]))
        blocks.append(P(f"Notes for {ref} at {place}: {subject_line} "
                        + _p(rng, [
                            f"The file is cross-referenced to the project record and the assessor parcel {parcel}.",
                            f"Staff linked this record to parcel {parcel} and the project file.",
                            f"The survey references parcel {parcel} and the street project record.",
                            f"Cross-references include parcel {parcel} and the department project file.",
                        ]) + " " + _p(rng, [
                            f"Staff checked the setback and drainage notes for {place} on {date_text}.",
                            f"The setback and drainage notes were reviewed on {date_text}.",
                            f"On {date_text} the reviewer confirmed the drainage and setback notes.",
                            f"Setback and drainage comments for {place} were read into the file on {date_text}.",
                        ]) + " " + varied_note(rng)))
        index_items = rng.sample([
            "the application form", "the sealed survey", "the abutter notice", "the staff review memo",
            "the drainage calculation", "the site photographs", "the fee receipt", "the zoning table",
            "the access plan", "the legal description", "the mailing affidavit", "the tree inventory",
        ], rng.randrange(3, 7))
        blocks.append(P(f"The file index includes {', '.join(index_items[:-1])} and {index_items[-1]}. "
                        + _p(rng, [
                            "Any appeal must be filed within the time allowed by ordinance.",
                            "Appeals are heard by the board after written notice is filed.",
                            "A person aggrieved by the decision may appeal within the statutory period.",
                            "The clerk will record the decision and send a copy to the owner.",
                            "The decision runs with the land and is recorded with the registry.",
                        ]) + " " + _p(rng, [
                            "The file is available for public inspection.",
                            "Copies may be requested from the clerk's office.",
                            "The applicant was notified of the decision in writing.",
                            "A copy was mailed to each abutter on record.",
                        ])))
    elif v == 4:
        blocks.append(H("Staff Findings"))
        if is_project:
            blocks.append(N(f"The project is {ent['project']} along {ent['street']} ({ent['project_id']})."))
            blocks.append(N(f"Budget authority: {ent['budget']}. Stage: {ent.get('stage_label', status)}."))
            blocks.append(N(f"The file concerns {subject.lower()} and was reviewed on {date_text}."))
        else:
            blocks.append(N(f"The property at {place} is identified as {parcel}."))
            blocks.append(N(f"Owner of record: {owner}. Area: {acres}. Zoning district: {ent.get('zoning', 'see file')}."))
            blocks.append(N(f"The request concerns {subject.lower()} and was reviewed on {date_text}."))
        blocks.append(N(f"Status: {status}. Any appeal must be filed within the time allowed by ordinance."))
        blocks.append(P(f"Findings are based on the site plan, the survey by {surveyor}, and the staff review memo dated {date_text}. "
                        f"Staff found no conflict with the adopted plan for {ctx['short']}."))
    elif v == 5:
        blocks.append(SUB("Public Notice"))
        blocks.append(P(_p(rng, [
            f"Notice is given that a filing has been received for {place}. The file is available for inspection at the {ctx['dept']['name']} office. Written comments may be sent to {ctx['dept']['email']} before {date_text}.",
            f"A filing for {place} is on file with the {ctx['dept']['name']}. The record may be reviewed at the office, and written comments go to {ctx['dept']['email']} before {date_text}.",
            f"The {ctx['dept']['name']} has received an application for {place}. The file is open for inspection; send comments to {ctx['dept']['email']} by {date_text}.",
            f"Public notice: a filing concerning {place} is available at the {ctx['dept']['name']} office. Written comments should reach {ctx['dept']['email']} before {date_text}.",
            f"An application for {place} has been filed with the {ctx['dept']['name']}. The record may be inspected during office hours; comments may go to {ctx['dept']['email']} before {date_text}.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(subject_line + _p(rng, [
            f" Related reference: {ref}. Applicant or owner: {owner}.",
            f" File reference {ref}. Party of record: {owner}.",
            f" Application number {ref}; applicant {owner}.",
            f" Reference {ref}; owner or applicant {owner}.",
        ])))
        blocks.append(P(_p(rng, [
            f"The notice was posted at the town office and mailed to the owners of record for the adjoining parcels on {date_text}. Comments received will be summarized in the staff report.",
            f"On {date_text} the clerk posted the notice and mailed a copy to each adjoining owner. Staff will summarize any comments in the report.",
            f"Notice was posted at the office and sent to abutters by mail on {date_text}; comments will be listed in the staff report.",
            f"The office posted the notice and mailed it to neighboring owners on {date_text}. Written comments are included in the staff summary.",
            f"Posting and abutter mailings were completed on {date_text}. All comments received will be summarized for the board.",
        ]) + " " + varied_note(rng)))
    else:
        blocks.append(H("File Index"))
        blocks.append(B(f"Application and fee receipt for {ref}"))
        blocks.append(B(f"Site plan and survey by {surveyor}"))
        blocks.append(B("Review comments and correspondence"))
        blocks.append(B("Notice to abutters and proof of mailing"))
        blocks.append(B(f"Final decision or record dated {date_text}"))
        subject_txt = subject if kind in {"annexation_file", "easement_file", "subdivision_file"} else f"{subject} at {place}"
        blocks.append(P(f"This index covers {subject_txt}. Reference {ref}. Current status: {status}."))
        blocks.append(P("Documents in this file may overlap with building, public works and assessor records for the same property."))
    for item in items[:1]:
        blocks.append(P(_p(rng, [
            f"Related business noted in this file on {date_text}: {item['title']}. {item.get('detail', '')}",
            f"The file cross-references {item['title']} on {date_text}. {item.get('detail', '')}",
            f"Staff added a note on {date_text} about {item['title']}. {item.get('debate', item.get('detail', ''))}",
            f"Related item for {date_text}: {item['title']}. {item.get('debate', item.get('detail', ''))}",
        ]) + " " + _p(rng, [item.get("debate", ""), "The clerk filed the note with the application.", "A copy was placed in the correspondence folder.", "The reviewer initialed the entry."])))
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
            ["Issued / opened", ent["opened"]], ["Field note", varied_note(rng)],
        ]))
        stages = _p(rng, [
            "footing, framing and final",
            "foundation, rough framing, rough electrical and final",
            "footing, framing, plumbing rough-in and final",
            "excavation, foundation, framing and final",
            "footing, framing, insulation and final",
            "slab, framing, electrical rough-in and final",
        ])
        blocks.append(P(_p(rng, [
            f"This permit authorizes the work described above at {ent['address']}.",
            f"The work allowed by this card is limited to the scope at {ent['address']}.",
            f"Approval is granted for the work shown on the plans for {ent['address']}.",
            f"This card covers the permitted work at {ent['address']} only.",
            f"The permittee may proceed with the approved scope at {ent['address']}.",
        ]) + " " + _p(rng, [
            f"Inspections must be requested at the following stages: {stages}.",
            f"Call for inspection at these stages: {stages}.",
            f"Required inspection stages are {stages}.",
            f"The inspector must see the work at {stages}.",
        ]) + " " + _p(rng, [
            f"Contact {inspector} at {ctx['dept']['phone']} at least 24 hours before work is covered.",
            f"Schedule inspections with {inspector} by phone at {ctx['dept']['phone']}.",
            f"Questions on the inspection schedule go to {inspector}, {ctx['dept']['phone']}.",
            f"Reach {inspector} at {ctx['dept']['phone']} to arrange a visit.",
        ])))
        blocks.append(P(f"Recorded on {date_text}: {filled[0]} {varied_note(rng)}"))
        blocks.append(P(f"Additional file note for {permit_no}: {filled[1]} {varied_note(rng)}"))
    elif v == 2:
        blocks.append(P(_p(rng, [
            f"Permit {permit_no} is issued to {ent['applicant']} for {ent['type'].lower()} at {ent['address']}. Declared valuation is {ent['valuation']}. The permit fee of {fee} was received on {date_text}.",
            f"On {date_text} the office issued permit {permit_no} to {ent['applicant']} for {ent['type'].lower()} at {ent['address']}, with declared value {ent['valuation']} and fee {fee}.",
            f"{permit_no} authorizes {ent['type'].lower()} at {ent['address']} for {ent['applicant']}. The declared valuation is {ent['valuation']} and fee {fee} was paid on {date_text}.",
            f"Permit {permit_no}, issued {date_text}, covers {ent['type'].lower()} for {ent['applicant']} at {ent['address']}; value {ent['valuation']}, fee {fee}.",
        ]) + " " + varied_note(rng)))
        blocks.append(P("This card must be posted at the work site. The permit expires if work does not begin within twelve months."))
        blocks.append(P(f"Office note dated {date_text}: {filled[0]} {varied_note(rng)}"))
        blocks.append(P(f"Follow-up entry for permit {permit_no}: {filled[1]} {varied_note(rng)}"))
        blocks.append(SIG([f"{inspector}, {label} Inspector", f"{ctx['town']}"]))
    elif v == 3:
        blocks.append(H("Inspection Record"))
        blocks.append(TABLE(["Inspection", "Date", "Result", "Inspector"], [
            ["Footing", ent["opened"], choose(rng, ["Passed", "Failed", "Not ready"]), inspector],
            ["Framing", ent.get("closed", date_text), choose(rng, ["Passed", "Scheduled", "Pending"]), inspector],
            ["Final", ent.get("closed", date_text), "Pending", inspector],
        ]))
        blocks.append(P(_p(rng, [
            f"Permit {permit_no} at {ent['address']}; parcel {ent['parcel']}. Applicant: {ent['applicant']}. Work: {ent['type']}. Status: {ent['status']}.",
            f"This inspection sheet covers {ent['address']} under permit {permit_no} for {ent['type'].lower()}; applicant {ent['applicant']}; status {ent['status']}.",
            f"File reference {permit_no}; property {ent['address']}; applicant {ent['applicant']}; scope {ent['type']}; current status {ent['status']}.",
        ])))
        blocks.append(P(f"Related inspection records are filed under {ent['inspection_numbers'][0] if ent.get('inspection_numbers') else ent['number']}. "
                        f"File note from {date_text}: {filled[0]}"))
        blocks.append(P(f"Review note for {ent['address']}: {filled[1]} {varied_note(rng)}"))
    elif v == 4:
        blocks.append(SUB("Conditions of Approval"))
        blocks.append(P(f"Property: {ent['address']}; permit {permit_no}; parcel {ent['parcel']}."))
        for cond in rng.sample([
            "All work must match the approved plans and the scope stated on this permit.",
            "The permittee shall keep the approved plan on the job site while work is in progress.",
            "Any change to the approved layout requires a written revision before construction.",
            "The permit expires if work does not begin within twelve months of issuance.",
            f"Call for inspection at least 24 hours before covering work. Inspector: {inspector}.",
            f"Post this permit at {ent['address']} and keep a copy on site.",
            f"Project value: {ent['valuation']}. Permit status: {ent['status']}.",
            "The work area must be kept clear of debris and safe for pedestrians.",
            "The inspector may require rework if any stage does not match the approved drawing.",
            "A final inspection is required before the space may be occupied.",
        ], 4):
            blocks.append(N(cond))
        blocks.append(P(_p(rng, [
            f"Failure to comply may result in a stop-work order and additional fees. This permit was recorded on {date_text}.",
            f"Work without a posted permit may be stopped. The permit was issued for the record on {date_text}.",
            f"Additional inspection fees may apply if corrections are not complete at the re-inspection. Recorded {date_text}.",
            f"The inspector may suspend work that does not follow these conditions. This permit was dated {date_text}.",
        ])))
        blocks.append(P(f"Comment entered in the file on {date_text}: {filled[0]}"))
        blocks.append(P(f"Second comment for permit {permit_no}: {filled[1]}"))
    elif v == 5:
        blocks.append(H("Review Summary"))
        blocks.append(P(_p(rng, [
            f"The {label.lower()} application for {ent['type'].lower()} at {ent['address']} was reviewed by this office on {date_text}. Zoning and parcel records were checked against parcel {ent['parcel']}.",
            f"Staff reviewed the {label.lower()} request for {ent['type'].lower()} at {ent['address']} on {date_text} and matched it to parcel {ent['parcel']}.",
            f"On {date_text} this office checked the plans for {ent['type'].lower()} at {ent['address']} against zoning and parcel {ent['parcel']}.",
            f"The {ent['type'].lower()} permit file for {ent['address']} was reviewed on {date_text}; the assessor parcel {ent['parcel']} matched the application.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(f"Applicant {ent['applicant']} paid the fee and received permit {permit_no}. The inspector assigned is {inspector}. "
                        f"Planning file note: {filled[0]} {varied_note(rng)}"))
        blocks.append(P("This permit is separate from any planning board or zoning approval that may also be required."))
        blocks.append(B(f"Address: {ent['address']}"))
        blocks.append(B(f"Valuation: {ent['valuation']}"))
        blocks.append(B(f"Status: {ent['status']}"))
        blocks.append(P(f"Records note dated {date_text}: {filled[1]} {varied_note(rng)}"))
    else:
        blocks.append(TABLE(["Step", "Record"], [
            ["Application received", ent["opened"]],
            ["Plan review", "Complete" if ent["status"] != "pending" else "Pending"],
            ["Fee", fee], ["Permit number", permit_no], ["Inspection contact", inspector],
            ["Scope", ent["type"]], ["Field note", varied_note(rng)],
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
    obs_pool = ENFORCEMENT_OBS.get(kind, CASE_OBSERVATIONS)
    obs = pick_many(rng, obs_pool, 2)
    actions = pick_many(rng, CASE_ACTIONS, 2)
    if v == 1:
        blocks.append(H("Case Summary"))
        blocks.append(P(f"Location: {place}. Matter: {issue}. Opened: {opened}. Assigned to {officer}. Status: {status}. Record date: {date_text}. {obs[0]} {actions[0]} {varied_note(rng)}"))
        blocks.append(P(_p(rng, [
            f"A complaint about {issue.lower()} was received and logged on {opened}. The owner of record was notified by letter. A site visit on {date_text} confirmed the condition.",
            f"The office opened this matter on {opened} after a complaint about {issue.lower()}. Notice went to the owner by mail and the inspector visited on {date_text}.",
            f"On {opened} the department logged a report of {issue.lower()} at {place}. A notice was mailed to the owner and the site was checked on {date_text}.",
            f"This case began with a complaint about {issue.lower()} logged on {opened}. The owner received written notice; the inspector confirmed the condition on {date_text}.",
            f"The department received a complaint concerning {issue.lower()} on {opened}. Staff sent a letter to the owner and documented the condition during the visit of {date_text}.",
        ]) + " " + _p(rng, [
            "Photographs were added to the case file.",
            "The reporting party was given the case number.",
            "The owner was told how to request a re-inspection.",
            "A copy of the notice is in the correspondence folder.",
            "The inspector recorded the measurements at the site.",
        ])))
        blocks.append(P(f"Site note: {obs[0]}"))
        blocks.append(TABLE(["Step", "Detail", "Date"], [
            ["Complaint", "Received and logged", opened],
            ["Inspection", "Site visit completed", date_text],
            ["Notice", "Sent to owner of record", date_text],
            ["Status", status, date_text],
            ["Observation", f"{obs[1]} {actions[1]}", date_text],
        ]))
    elif v == 2:
        blocks.append(P(f"Notice is hereby given to the owner or occupant of {place}: a violation of the municipal code has been identified ({issue.lower()}). {obs[0]} {actions[0]} {varied_note(rng)}"))
        blocks.append(P(f"The inspector noted on {date_text}: {obs[0]} {obs[1]} {varied_note(rng)}"))
        blocks.append(P(_p(rng, [
            "You are required to correct the condition within the time stated by the inspector. Failure to comply may result in a fine and further enforcement action.",
            "The condition must be corrected by the deadline on the notice. A second visit will be scheduled after the deadline, and a penalty may be assessed if the work is not complete.",
            "Please remove or correct the described condition within the compliance period. If it remains, the city may issue a citation and recover its costs.",
            "The notice gives you the stated time to bring the property into compliance. Continued violation may lead to additional enforcement and daily penalties.",
            "Correct the condition before the date shown above and call this office for a re-inspection. Failure to act can result in further legal action.",
        ]) + " " + _p(rng, [
            "A copy of this notice is in the case file.",
            "Call the office if you need more time to complete the work.",
            "The inspector will document the condition on the next visit.",
            "Keep this notice posted until the work is finished.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(f"Case reference {ref}. Contact {ctx['dept']['email']} or {ctx['dept']['phone']} with questions. {actions[0]} {obs[1]} {actions[1]}"))
        blocks.append(SIG([f"{officer}, {ctx['dept']['name']}"]))
    elif v == 3:
        blocks.append(TABLE(["Date", "Activity", "By"], [
            [opened, "Case opened", officer],
            [date_text, "Site inspection", officer],
            [date_text, "Written notice sent", officer],
            [date_text, "Follow-up", "Pending"],
            [date_text, issue.lower(), varied_note(rng)],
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
        blocks.append(P(f"Dear resident: We received a complaint regarding the condition at your property dated {date_text} under reference {ref}. {obs[0]} Please contact this office to arrange an inspection or provide proof that the condition has been corrected. Sincerely, {officer}. {obs[1]} {actions[1]} {varied_note(rng)}"))
        blocks.append(P(f"Reference {ref}. A copy of this letter is in the case file. {actions[0]} The case remains open until the inspector confirms compliance. {obs[1]} {actions[1]}"))
    else:
        blocks.append(SUB("Closing Summary"))
        blocks.append(P(_p(rng, [
            f"Case {ref} at {place} was reviewed for {issue.lower()} on {date_text}. Current status: {status}. Contact {officer} for the full record.",
            f"The file for {ref} concerns {issue.lower()} at {place}; it was reviewed on {date_text} and is {status}. Contact {officer} for copies.",
            f"On {date_text} staff checked case {ref} about {issue.lower()} at {place}. Status: {status}. The assigned officer is {officer}.",
            f"Review of {ref} on {date_text} found the matter of {issue.lower()} at {place} marked {status}. Questions go to {officer}.",
            f"Case {ref} covers {issue.lower()} at {place}; review date {date_text}; status {status}; contact {officer}.",
        ]) + " " + varied_note(rng)))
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

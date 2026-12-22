# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for fire, housing, library and legal records."""

from __future__ import annotations

from docbuild import (
    META,
    SIG,
    SUB,
    TABLE,
    B,
    N,
    P,
    choose,
    signature_block,
)
from layout_common import head, varied_note
from prose import (
    FIRE_CONDITIONS,
    HOUSING_NOTES,
    LEGAL_SECTIONS,
    LEGAL_TONE,
    LIBRARY_NOTES,
    pick_many,
)


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


FIRE_NOTES = [
    "The owner was advised to replace the smoke alarm batteries and to keep the driveway clear for the engine.",
    "The crew checked the neighboring roof for embers and found no extension across the gap.",
    "A mutual aid tanker was requested and released after the hot spots were overhauled.",
    "The gas meter was shut off by the utility crew and the appliance was tagged out of service.",
    "The department left a smoke detector and a fire safety sheet with the occupant before clearing.",
    "The report notes that the nearest hydrant was clear and the supply line was laid without blocking the lane.",
    "The fire marshal visited the next morning and confirmed the cause area had been secured with tape.",
    "The apartment manager provided a key to the rear unit and confirmed all occupants were accounted for.",
    "The vehicle owner signed a release for the tow company and asked for a copy of this report.",
    "The chimney sweep invoice was attached to the file after the owner sent it to the fire office.",
    "Crews returned to the scene later in the evening to check for a rekindle and found none.",
    "The alarm company confirmed the signal came from a pull station in the second floor hallway.",
]
HOUSING_EXTRA = [
    "The applicant provided a current lease and proof that the rent was within the program limit.",
    "The contractor submitted a written scope and a lien waiver before the first payment.",
    "The housing inspector photographed the bathroom floor and the loose toilet flange.",
    "A lead paint test was completed because the house was built before 1978 and the result was negative.",
    "The household income was verified against the pay stubs and the benefit letter on file.",
    "The applicant asked for an extension and the housing specialist granted two weeks in writing.",
    "The landlord signed the participation agreement and agreed to keep the rent fixed for one year.",
    "The grant payment was held until the final inspection and the lien waiver were received.",
    "A tenant called about a broken furnace and the repair was completed the same day by the contractor.",
    "The fair housing complaint was referred to the state agency after the initial intake was reviewed.",
    "The home repair grant covered the ramp, the handrails and the flashing around the chimney.",
    "The file was closed after the applicant moved and the assistance was transferred to the new address.",
]
LIBRARY_EXTRA = [
    "The children's room hosted the story hour and the librarian recorded the attendance on the program sheet.",
    "The book sale raised funds for new shelving and the treasurer will report at the next trustee meeting.",
    "The interlibrary loan request was filled and the borrower picked up the item at the front desk.",
    "The trustee packet included the hours report and the request to add a Saturday craft session.",
    "The local history talk used maps from the historical commission and drew questions about the old mill.",
    "The library added large print titles and the catalog records were updated before the report.",
    "The meeting room reservation for the cemetery commission was confirmed on the library calendar.",
    "The summer reading program ended with a picnic on the lawn and the staff logged the attendance.",
]
LEGAL_ACTIONS = {
    "records": "respond to the records request and release the non-privileged pages",
    "zoning": "process the zoning appeal under the hearing procedure",
    "appeal": "process the zoning appeal under the hearing procedure",
    "contract": "approve the contract and confirm the signing authority",
    "meeting": "notice the meeting and record the vote in open session",
    "septic": "enforce the septic bylaw and send the correction notice",
    "tax": "continue the tax title process under the statute",
    "right-of-way": "issue the right-of-way permit with conditions",
    "utility": "adopt the rate notice and mail it to customers",
    "rate": "adopt the rate notice and mail it to customers",
    "easement": "accept the easement and record it with the registry",
    "town meeting": "place the article in the warrant and explain the fiscal effect",
    "article": "place the article in the warrant and explain the fiscal effect",
}


def _legal_action(subject: str) -> str:
    low = subject.lower()
    for key, action in LEGAL_ACTIONS.items():
        if key in low:
            return action
    return "take the action described in the request and document the reasons"


def build_fire(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Fire Incident Report {ent['number']}"
    date_text = ctx["date_text"] or ent.get("date", "")
    ctx["refs"].update({"fire": ent["number"], "address": ent["location"]})
    blocks = head(ctx, title, ent["number"])
    cond = pick_many(rng, FIRE_CONDITIONS, 2)
    notes = pick_many(rng, FIRE_NOTES, 2)
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [
            ["Incident", ent["number"]], ["Date", date_text], ["Location", ent["location"]],
            ["Type", ent["type"]], ["Chief", ent["chief"]],
        ]))
        blocks.append(P(f"Crews responded to {ent['location']} on {date_text} for {ent['type'].lower()}. {cond[0]} The scene was checked and the area was made safe. No injuries were reported unless noted in the attachment."))
        blocks.append(P(f"Response note for {ent['number']}: {cond[1]} {notes[0]}"))
        blocks.append(P(f"Follow-up on {date_text}: {notes[1]}"))
    elif v == 2:
        blocks.append(P(f"On {date_text}, the {ctx['town']} Fire Department responded to {ent['location']} for {ent['type'].lower()} under report {ent['number']}. {cond[0]}"))
        blocks.append(P(f"Actions taken: {cond[1]} {notes[0]} The incident was mitigated and the property owner received fire safety information."))
        blocks.append(P(f"Report filed by {ent['chief']} on {date_text}. {notes[1]}"))
    elif v == 3:
        blocks.append(B(f"Alarm time: {choose(rng, ['06:12', '10:45', '15:28', '20:03'])}"))
        blocks.append(B(f"Location: {ent['location']}"))
        blocks.append(B(f"Type: {ent['type']}"))
        blocks.append(B(f"Chief: {ent['chief']}"))
        blocks.append(B(f"Report date: {date_text}"))
        blocks.append(B(f"Cause note: {choose(rng, ['under investigation', 'accidental', 'electrical', 'undetermined', 'cooking'])}"))
        blocks.append(P(f"Conditions on arrival for {ent['number']}: {cond[0]} {cond[1]} {notes[0]}"))
        blocks.append(P(f"Additional note: {notes[1]}"))
    elif v == 4:
        blocks.append(SUB("Response Summary"))
        blocks.append(P(f"Units responded to {ent['location']} on {date_text} for a reported {ent['type'].lower()} (report {ent['number']}). {cond[0]}"))
        blocks.append(P(f"The first unit arrived within minutes. Crews checked for extension and ventilated the area as needed. {cond[1]} {notes[0]}"))
        blocks.append(P(f"The incident was closed after the scene was released to the owner or occupant. {notes[1]}"))
        blocks.append(META(f"Report {ent['number']} | {ctx['town']} Fire Department | {date_text}"))
    elif v == 5:
        unit = _p(rng, ["Engine 1", "Engine 2", "Ladder 1", "Rescue 1", "Tanker 4"])
        start_h = rng.randrange(0, 22)
        blocks.append(TABLE(["Time", "Unit", "Action"], [
            [f"{start_h:02d}:{rng.randrange(60):02d}", unit, _p(rng, ["Dispatched", "Alarm received", "Response started", "Tone out"])],
            [f"{start_h:02d}:{rng.randrange(60):02d}", unit, _p(rng, ["On scene", "Arrived", "Staged at hydrant", "Entered structure"])],
            [f"{start_h + 1:02d}:{rng.randrange(60):02d}", unit, _p(rng, ["Returned to service", "Cleared scene", "Released", "Back in quarters"])],
        ]))
        blocks.append(P(f"Location: {ent['location']}. Incident: {ent['type']}. Reference {ent['number']}, dated {date_text}. {cond[0]}"))
        blocks.append(P(f"Fireground note: {cond[1]} {notes[0]} {notes[1]}"))
    else:
        blocks.append(P(f"Summary: {ent['type']} at {ent['location']} on {date_text}. Responding chief: {ent['chief']}. Report {ent['number']} is filed with the department."))
        blocks.append(P(f"Details: {cond[0]} {cond[1]} {notes[0]}"))
        blocks.append(P(f"For a copy of any attachment or inspection note, contact {ctx['dept']['email']}. {notes[1]}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_housing(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Housing Program File {ent['number']}"
    date_text = ctx["date_text"] or ent.get("date", "")
    ctx["refs"].update({"housing": ent["number"], "address": ent["address"]})
    blocks = head(ctx, title, ent["number"])
    notes = pick_many(rng, HOUSING_NOTES + HOUSING_EXTRA, 3)
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [
            ["File", ent["number"]], ["Applicant", ent["applicant"]], ["Property", ent["address"]],
            ["Program", ent["program"]], ["Status", ent["status"]], ["Year", str(ent["year"])],
        ]))
        blocks.append(P(_p(rng, [
            f"This file is confidential. It contains application details, income documentation and inspection records for the household. Record date: {date_text}.",
            f"The housing file holds eligibility papers, income verification and inspection notes for the household. Date: {date_text}.",
            f"Confidential program record for {ent['number']}: application data, income documents and property inspection results dated {date_text}.",
            f"Household documents in this file include the application, verified income and inspection notes. Record date: {date_text}.",
            f"This folder contains protected household information and inspection records for the {ent['program']} file dated {date_text}.",
        ])))
        blocks.append(P(f"File note for {ent['number']} dated {date_text}: {notes[0]} {notes[1]}"))
    elif v == 2:
        blocks.append(P(f"Application for the {ent['program']} program for the property at {ent['address']}. Applicant: {ent['applicant']}. File {ent['number']}. Date: {date_text}. " + varied_note(rng)))
        blocks.append(P(f"The application for {ent['number']} was reviewed for eligibility on {date_text}. Supporting documents were verified and the file was updated with the current status. {notes[0]}"))
        blocks.append(P(f"Household information in file {ent['number']} dated {date_text} is protected and is released only as allowed by program rules and law. {notes[1]} {notes[2]}"))
    elif v == 3:
        for item in [f"File: {ent['number']}", f"Applicant: {ent['applicant']}", f"Address: {ent['address']}",
                     f"Program: {ent['program']}", f"Status: {ent['status']}", f"Date: {date_text}"]:
            blocks.append(B(item))
        blocks.append(P(f"Inspection notes and income verification are kept in the confidential section of the file. {notes[0]} {notes[1]}"))
    elif v == 4:
        blocks.append(SUB("Program Review"))
        blocks.append(P(_p(rng, [
            f"Staff reviewed the {ent['program']} application for {ent['address']} on {date_text}. The applicant provided the required documentation. A site visit was completed and photos were added to the file.",
            f"On {date_text} the housing specialist checked the {ent['program']} file for {ent['address']}. The needed documents were received and inspection photos are in the folder.",
            f"The {ent['program']} request for {ent['address']} was evaluated on {date_text}; supporting papers were verified and a site visit was documented.",
            f"Staff completed the eligibility review for {ent['address']} on {date_text}, confirmed the required records and added inspection photos to the {ent['program']} file.",
            f"A site visit and document review for the {ent['program']} application at {ent['address']} were completed on {date_text}.",
        ]) + " " + _p(rng, ["The applicant was notified of the next step by mail.", "A copy of the inspection note was placed in the file.", "The specialist recorded the visit in the program log.", "The housing office updated the tracking sheet."]) + " " + varied_note(rng)))
        blocks.append(P(f"Current status: {ent['status']}. Year: {ent['year']}. {notes[0]} {notes[1]} {notes[2]}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Action", "By"], [
            [date_text, "Application received", "Housing staff"],
            [date_text, "Eligibility review", "Housing staff"],
            [date_text, ent["status"].title(), "Housing staff"],
        ]))
        blocks.append(P(f"Applicant {ent['applicant']}; property {ent['address']}; file {ent['number']}. {notes[0]} {notes[1]}"))
    else:
        blocks.append(P(_p(rng, [
            f"Housing file summary: {ent['number']} concerns {ent['address']} under the {ent['program']} program. Applicant {ent['applicant']}. Status: {ent['status']}. Date: {date_text}.",
            f"This summary covers {ent['number']} for {ent['address']} in the {ent['program']} program. Applicant {ent['applicant']}; status {ent['status']}; dated {date_text}.",
            f"File {ent['number']} under the {ent['program']} program relates to {ent['address']}. Applicant {ent['applicant']}; current status {ent['status']}; date {date_text}.",
            f"Program summary for {ent['address']}: file {ent['number']}, {ent['program']}, applicant {ent['applicant']}, status {ent['status']}, dated {date_text}.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(f"Contact the housing office for questions about this file. {notes[0]} {notes[1]} {notes[2]}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_library(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    if kind == "historical_record":
        title = f"Historical Commission Record {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"]})
    elif kind == "cemetery_record":
        title = f"Cemetery Record {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"]})
    elif kind == "council_on_aging_record":
        title = f"Council on Aging Record {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"]})
    else:
        title = f"Library Record: {ent['event']}"
        ref = ent["card"]
        ctx["refs"].update({"library_event": ent["event"], "card": ent["card"], "address": ent["address"]})
    blocks = head(ctx, title, ref)
    notes = pick_many(rng, LIBRARY_NOTES + LIBRARY_EXTRA, 3)
    if kind == "historical_record":
        rows = [("Record", ent["number"]), ("Title", ent["title"]), ("Year", str(ent["year"])), ("Status", "On file")]
    elif kind == "cemetery_record":
        rows = [("Record", ent["number"]), ("Plot", ent["plot"]), ("Holder", ent["holder"]),
                ("Year", str(ent["year"])), ("Status", ent["status"])]
    elif kind == "council_on_aging_record":
        rows = [("Record", ent["number"]), ("Participant", ent["participant"]),
                ("Service", ent["service"]), ("Year", str(ent["year"]))]
    else:
        rows = [("Event", ent["event"]), ("Year", str(ent["year"])),
                ("Location", ent["address"]), ("Program", "Library program record")]
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [[k, val] for k, val in rows]))
        blocks.append(P(f"This record is part of the department file on {date_text}. Library user and participant details are confidential where required by library policy or law."))
        blocks.append(P(f"File note for {ref} dated {date_text}: {notes[0]} {notes[1]}"))
    elif v == 2:
        blocks.append(P(f"Record dated {date_text}: " + ", ".join(f"{k}: {val}" for k, val in rows) + "."))
        blocks.append(P(f"The record was reviewed and filed. Contact the office for information about the program or collection. {notes[0]} {notes[1]}"))
    elif v == 3:
        for k, val in rows:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P(f"Supporting materials are kept in the department file. Record date: {date_text}. {notes[0]} {notes[1]} {notes[2]}"))
    elif v == 4:
        blocks.append(SUB("Program Note"))
        blocks.append(P(f"At the {rows[0][1]} event on {date_text}, staff recorded attendance and program notes. A visitor asked about {choose(rng, ['book availability', 'meeting room use', 'historic maps', 'cemetery plot records', 'transportation', 'large print books'])} and was given assistance."))
        blocks.append(P(f"Program records are used for planning and reporting. {notes[0]} {notes[1]} {rows[1][1]}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Item", "Note"], [
            [date_text, rows[0][1], choose(rng, ["Reviewed", "Filed", "Updated"])],
            [date_text, "Follow-up", "Complete"],
        ]))
        blocks.append(P(f"Reference: {ref} dated {date_text}. {notes[0]} {notes[1]} {notes[2]}"))
    else:
        blocks.append(P(f"Summary dated {date_text}: {rows[0][1]}. " + "; ".join(f"{k} {val}" for k, val in rows[1:]) + "."))
        blocks.append(P(f"This summary is provided for index purposes. {notes[0]} {notes[1]} {notes[2]}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_legal(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Legal Memorandum {ent['memo']}"
    date_text = ctx["date_text"] or ent.get("memo_date", "")
    ctx["refs"].update({"memo": ent["memo"], "address": ent["address"]})
    if ent.get("case"):
        ctx["refs"]["case"] = ent["case"]
    blocks = head(ctx, title, ent["memo"])
    recipient = "City Council" if ctx["profile"]["key"] == "big" else "Selectboard"
    authority = "city" if ctx["profile"]["key"] == "big" else "town"
    subject = ent.get("memo_subject", ent.get("subject", "Municipal matter"))
    action = _legal_action(subject)
    case_ref = ent.get("case") or ent.get("memo", "the file")
    addr = ent.get("address", "the property")
    sections = pick_many(rng, LEGAL_SECTIONS, 5)
    tones = pick_many(rng, LEGAL_TONE, 3)

    def fill(text: str) -> str:
        return text.format(action=action, address=addr, case=case_ref)

    if v == 1:
        blocks.append(SUB("Privileged and Confidential"))
        blocks.append(P(f"To: {recipient}\nFrom: {ctx['dept']['officer']}, {ctx['dept']['name']}\nRe: {subject}\nDate: {date_text}"))
        blocks.append(P(f"Question presented: whether the {authority} may {action} in connection with {addr} and file {case_ref}. "
                        f"Short answer: the action is permitted if the stated conditions are met and the record is documented."))
        blocks.append(P(f"Facts: this office reviewed the file for {addr} and case {case_ref} in connection with {subject.lower()}. "
                        f"The record includes the notice, the inspection notes and the correspondence received before {date_text}."))
        blocks.append(P(f"Analysis: {fill(sections[0])} {fill(sections[1])} {fill(tones[0])} (Memo {ent['memo']}, {date_text}.)"))
        blocks.append(P(f"Further analysis for {case_ref} dated {date_text}: {fill(sections[2])} {fill(sections[3])} {fill(tones[1])}"))
        blocks.append(P(f"Conclusion: {fill(sections[4])} {fill(tones[2])} This advice is provided to the {authority} on {date_text}."))
        from sensitive import record_sensitive
        blocks.append(P(record_sensitive(
            ctx, "attorney_client",
            "Privileged attorney-client advice: do not distribute outside the governing body.")))
    elif v == 2:
        blocks.append(P(f"Memorandum on {subject} dated {date_text}. This office was asked to review {case_ref} involving {addr}."))
        blocks.append(P(f"The relevant statute and local bylaw were reviewed for {ctx['short']}. The {authority} may {action} only after the notice and hearing steps in the adopted procedure are complete. "
                        f"{fill(tones[0])}"))
        blocks.append(P(f"Facts and record on {case_ref} dated {date_text}: {fill(sections[0])} {fill(sections[1])}"))
        blocks.append(P(f"Analysis dated {date_text} (memo {ent['memo']}): {fill(sections[2])} {fill(sections[3])} {fill(sections[4])}"))
        blocks.append(P(f"Recommendation for {addr} dated {date_text}: {fill(tones[1])} {fill(tones[2])} The {authority} should document its decision in writing and keep a copy in file {case_ref}."))
        blocks.append(P(f"Privileged and confidential attorney-client communication dated {date_text}. Memo reference {ent['memo']}."))
    elif v == 3:
        blocks.append(TABLE(["Item", "Detail"], [
            ["Memo", ent["memo"]], ["Subject", subject], ["Related file", case_ref],
            ["Property", addr], ["Year", str(ent["year"])], ["Date", date_text],
        ]))
        blocks.append(P(f"This memorandum provides legal advice to the governing body on {subject.lower()} dated {date_text}. It is not a public record to the extent that privilege applies. "
                        f"{fill(tones[0])}"))
        blocks.append(P(f"Summary of advice dated {date_text} (memo {ent['memo']}): {fill(sections[0])} {fill(sections[1])} {fill(sections[2])}"))
        blocks.append(P(f"Risk and next steps for {case_ref} dated {date_text}: {fill(sections[3])} {fill(sections[4])} {fill(tones[1])} {fill(tones[2])}"))
    elif v == 4:
        for item in [f"To: {recipient}", f"Re: {subject}", "Status: Attorney-client privileged",
                     f"Related matter: {case_ref}", f"Property: {addr}", f"Date: {date_text}"]:
            blocks.append(B(item))
        blocks.append(P(f"Staff should consult this office before releasing related documents or discussing the matter in open session. Memo {ent['memo']} dated {date_text}. {fill(tones[0])}"))
        blocks.append(P(f"Analysis of the record for {case_ref} dated {date_text} (memo {ent['memo']}): {fill(sections[0])} {fill(sections[1])} {fill(sections[2])}"))
        blocks.append(P(f"Recommended action for {addr} dated {date_text}: {fill(sections[3])} {fill(sections[4])} {fill(tones[1])} {fill(tones[2])}"))
    elif v == 5:
        blocks.append(SUB("Analysis"))
        blocks.append(N(f"The file for {case_ref} dated {date_text} was reviewed in connection with {subject.lower()}."))
        blocks.append(N(f"The property at {addr} is the subject of the inquiry. {fill(sections[0])} {fill(tones[0])}"))
        blocks.append(N(f"Legal standard (memo {ent['memo']}, {date_text}): {fill(sections[1])} {fill(sections[2])}"))
        blocks.append(N(f"Application to the facts dated {date_text}: {fill(sections[3])} {fill(sections[4])}"))
        blocks.append(N(f"The proposed action carries limited legal risk if the procedural steps are followed. {fill(tones[1])} {fill(tones[2])}"))
        blocks.append(P(f"This advice is confidential and subject to privilege. Memo {ent['memo']} dated {date_text}."))
    else:
        blocks.append(P(f"Legal file summary dated {date_text}: {ent['memo']} addresses {subject}. Related matter {case_ref}; property {addr}. Advice is confidential and protected."))
        blocks.append(P(f"Question and short answer: whether the {authority} may {action}. {fill(tones[0])}"))
        blocks.append(P(f"Facts and analysis for {case_ref} dated {date_text}: {fill(sections[0])} {fill(sections[1])} {fill(sections[2])}"))
        blocks.append(P(f"Further review for {addr} dated {date_text}: {fill(sections[3])} {fill(sections[4])} {fill(tones[1])} {fill(tones[2])}"))
        blocks.append(P(f"Prepared by {ctx['dept']['officer']}, {ctx['dept']['name']}, on {date_text}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

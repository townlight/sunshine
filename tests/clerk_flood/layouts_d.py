# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for personnel, email, public safety, housing, library and legal records."""

from __future__ import annotations

from docbuild import (
    META,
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


def build_personnel(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Personnel File: {ent['name']}"
    ctx["refs"].update({"employee_id": ent["employee_id"], "name": ent["name"]})
    blocks = _head(ctx, title, ent["employee_number"])
    fields = [("Employee", ent["name"]), ("Employee number", ent["employee_number"]),
              ("Position", ent["role"]), ("Department", ent["department"]),
              ("Work email", ent["email"]), ("Work phone", ent["phone"]),
              ("Hire year", str(ent["hire_year"]))]
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [[k, val] for k, val in fields]))
        blocks.append(P(f"Pay rate: {money(rng, 18 * 100, 42 * 100)} per hour. Leave balances and benefit elections are recorded separately in the payroll system."))
        blocks.append(P("This file is confidential. Access is limited to human resources and authorized supervisors."))
    elif v == 2:
        blocks.append(P(", ".join(f"{k}: {val}" for k, val in fields) + "."))
        blocks.append(H("Service Record"))
        blocks.append(P(f"{ent['name']} was hired in {ent['hire_year']} as {ent['role']}. The employee works in {ent['department']} and reports to the department supervisor."))
        blocks.append(P("Personnel actions such as step increases, leave approvals, and evaluations are kept in chronological order in this file."))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P(f"Emergency contact and payroll details are on the confidential cover sheet. Position: {ent['role']}."))
    elif v == 4:
        blocks.append(SUB("Pay and Position History"))
        blocks.append(TABLE(["Effective", "Position", "Rate"], [
            [f"{ent['hire_year']}-07-01", ent["role"], "$" + str(rng.randrange(18, 36)) + ".00/hr"],
            ["2026-07-01", ent["role"], "$" + str(rng.randrange(19, 38)) + ".00/hr"],
            ["2027-07-01", ent["role"], "$" + str(rng.randrange(20, 40)) + ".00/hr"],
        ]))
        blocks.append(P(f"Record for {ent['name']}, {ent['employee_number']}, {ctx['town']}."))
    elif v == 5:
        blocks.append(SUB("Confidential Note"))
        blocks.append(P(f"File contains application materials, reference checks, and supervisor notes for {ent['name']}."))
        blocks.append(P("Release of any information from this file requires review by human resources and the town's legal counsel."))
        blocks.append(META(f"{ent['role']} | {ent['department']}"))
    else:
        blocks.append(P(f"Summary of personnel record for {ent['employee_number']}: {ent['name']}, {ent['role']} in {ent['department']}, hired {ent['hire_year']}."))
        blocks.append(P(f"Contact: {ent['email']}, {ent['phone']}. The full file includes payroll, benefits, and evaluation documents."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_email(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    sender = ent["from_staff"]
    recipient = ent["to_staff"]
    town = ctx["profile"]["name"]
    subject = choose(rng, [
        f"RE: {ent['project']} permit {ent['permit']}",
        f"Update on {ent['address']} inspection",
        f"Question about {ent['vendor']} invoice",
        f"{ent['project']} status",
        f"Permit {ent['permit']} at {ent['address']}",
        f"Meeting follow-up: {ent['project']}",
    ])
    title = subject
    ctx["refs"].update({"project": ent["project"], "permit": ent["permit"], "address": ent["address"],
                        "vendor": ent["vendor"], "inspection": ent["inspection"]})
    ctx["eml_headers"] = {
        "From": f"{sender['name']} <{sender['email']}>",
        "To": f"{recipient['name']} <{recipient['email']}>",
        "Date": ctx.get("email_date", ctx["date_text"] or "Mon, 01 Jan 2027 09:00:00 -0700"),
        "Subject": subject,
    }
    body: list[tuple] = []
    if v == 1:
        body.append(P(f"{recipient['name']},"))
        body.append(P(f"Quick note on {ent['project']} at {ent['address']}. Permit {ent['permit']} was issued and the inspection {ent['inspection']} is scheduled. The contractor contact at {ent['vendor']} asked whether the right-of-way can be used for staging."))
        body.append(P(f"Please let me know if we can approve staging on {ent['street']} before Thursday. Thanks,"))
        body.append(P(sender["name"]))
    elif v == 2:
        body.append(P(f"Hi {recipient['name']},"))
        body.append(P(f"Following up on the email about {ent['project']}. I attached the latest note from {ent['vendor']} and the inspection card for permit {ent['permit']}. The property is {ent['address']}."))
        body.append(P("Do we need a second review before the next meeting? I can put it on the agenda if you want."))
        body.append(P(f"--\n{sender['name']}\n{sender['role']}\n{town}"))
    elif v == 3:
        body.append(P(f"Subject: {ent['project']} / permit {ent['permit']}"))
        body.append(P(f"Staff met at {ent['address']} to review the work under permit {ent['permit']}. The inspection result was recorded as {ent['inspection']}. Please confirm that {ent['vendor']} has signed the revised scope."))
        body.append(P(f"Sent from {ctx['dept']['name']}, {town}."))
    elif v == 4:
        body.append(P(f"{recipient['name']} —"))
        body.append(N(f"Project: {ent['project']}"))
        body.append(N(f"Address: {ent['address']}"))
        body.append(N(f"Permit: {ent['permit']}"))
        body.append(N(f"Vendor: {ent['vendor']}"))
        body.append(P("The inspection went well. No follow-up items were noted. Let me know if the invoice from the vendor should be approved this week."))
        body.append(P(f"Regards, {sender['name']}"))
    elif v == 5:
        body.append(P("Hello,"))
        body.append(P(f"I am writing about a resident inquiry about {ent['street']}. The resident asked about {ent['project']} and whether the work affects {ent['address']}. Permit {ent['permit']} covers the address."))
        body.append(P(f"Can you send me the inspection note and the contact for {ent['vendor']}? I will reply to the resident once I have both."))
        body.append(P(f"Best,\n{sender['name']}\n{sender['role']}"))
    else:
        body.append(P(f"{recipient['name']},"))
        body.append(P(f"We discussed {ent['project']} at the last meeting. I checked the file: permit {ent['permit']} at {ent['address']} is current and inspection {ent['inspection']} is on file. The vendor, {ent['vendor']}, has not submitted the final invoice."))
        body.append(P("Unless you hear otherwise, I will mark this item complete for the next agenda."))
        body.append(P(f"Sincerely,\n{sender['name']}\n{town}"))
    if v in (2, 5):
        ctx["attachment"] = (
            f"inspection-{ent['inspection']}.txt",
            (f"Inspection note {ent['inspection']}\nPermit {ent['permit']}\nAddress {ent['address']}\n"
             f"Vendor {ent['vendor']}\nTOWNLIGHT SYNTHETIC TEST DATA \u2014 NOT A REAL MUNICIPAL RECORD\n").encode(),
        )
    return title, body


def build_police(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    if kind == "police_incident":
        title = f"Incident Report {ent['number']}"
        ref = ent["number"]
        place, event = ent["location"], ent["type"]
        officer = ent["officer"]
        status = ent["status"]
        ctx["refs"].update({"incident": ent["number"], "address": ent["location"]})
    elif kind == "police_arrest":
        title = f"Arrest Report {ent['number']}"
        ref = ent["number"]
        place, event = ent["location"], ent["charge"]
        officer = ent["officer"]
        status = "closed"
        ctx["refs"].update({"arrest": ent["number"], "incident": ent["incident"], "address": ent["location"]})
    else:
        title = f"Accident Report {ent['number']}"
        ref = ent["number"]
        place, event = ent["location"], ent["severity"]
        officer = ent["officer"]
        status = "closed"
        ctx["refs"].update({"accident": ent["number"], "incident": ent["incident"], "address": ent["location"]})
    blocks = _head(ctx, title, ref)
    if v == 1:
        blocks.append(H("Report Summary"))
        blocks.append(TABLE(["Field", "Entry"], [
            ["Report", ref],
            ["Date", ctx["date_text"] or ent["date"]],
            ["Location", place],
            ["Type / charge", event],
            ["Officer", officer],
            ["Status", status],
        ]))
        blocks.append(P(f"Narrative: On the date shown, {officer} responded to {place} for a report of {event.lower()}. The reporting party was interviewed and a written statement was taken. The matter was documented and referred as appropriate."))
    elif v == 2:
        blocks.append(P(f"To: Records Division. Re: {ref}. On {ctx['date_text'] or ent['date']} at {choose(rng, ['14:20', '09:05', '22:40', '17:15'])}, officers responded to {place} regarding {event.lower()}."))
        blocks.append(P("The scene was secured and witnesses were identified. Evidence was photographed and logged. The report was completed the same day and forwarded for review."))
        blocks.append(P(f"Reporting officer: {officer}. Status: {status}."))
    elif v == 3:
        for item in [
            f"Case number: {ref}",
            f"Location: {place}",
            f"Nature: {event}",
            f"Officer: {officer}",
            "Disposition: See narrative",
        ]:
            blocks.append(B(item))
        blocks.append(P(f"Summary: Officers responded to {place}. The incident was documented and the parties were advised of the report process."))
    elif v == 4:
        blocks.append(SUB("Narrative"))
        blocks.append(P(f"At approximately {choose(rng, ['2:15 a.m.', '8:40 a.m.', '1:05 p.m.', '6:30 p.m.', '11:50 p.m.'])}, dispatch sent {officer} to {place} for a report of {event.lower()}."))
        blocks.append(P("Upon arrival the officer met with the reporting party. Information was exchanged and the scene was checked. No further action was taken at that time unless noted in the disposition."))
        blocks.append(P(f"Disposition: {status}. Report reference {ref}."))
        blocks.append(SIG([f"{officer}, Reporting Officer", ctx["town"]]))
    elif v == 5:
        blocks.append(TABLE(["Date", "Time", "Action"], [
            [ctx["date_text"] or ent["date"], "14:20", "Call received"],
            [ctx["date_text"] or ent["date"], "14:35", "Officer on scene"],
            [ctx["date_text"] or ent["date"], "15:10", "Statements taken"],
            [ctx["date_text"] or ent["date"], "15:45", "Report filed"],
        ]))
        blocks.append(P(f"Location {place}; matter {event.lower()}; officer {officer}; reference {ref}."))
    else:
        blocks.append(P(f"Records summary for report {ref}: {event} at {place} on {ctx['date_text'] or ent['date']}. Assigned to {officer}. Status: {status}."))
        blocks.append(P("This summary is provided for indexing and review. The full report and any attachments are kept in the department records system."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_safety_table(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    is_log = kind == "police_log"
    if is_log:
        title = f"Police Log {ctx['doc_date'].year}"
        ref = "Log"
        ctx["refs"].update({"incident": ent["incident"], "address": ent["location"]})
    else:
        title = f"Body Camera Index {ctx['doc_date'].year}"
        ref = "Index"
        ctx["refs"].update({"incident": ent["incident"], "address": ent["location"]})
    blocks = _head(ctx, title, ref)
    types = ctx["world"]["incidents"]
    if v == 1:
        rows = [[item["number"], item["date"], item["location"], item["type"],
                 item["officer"], choose(rng, ["Indexed", "Pending upload", "Retained", "Reviewed"])]
                for item in types[:12]]
        headers = ["Entry", "Date", "Location", "Nature", "Officer", "Status"]
        if not is_log:
            headers = ["Entry", "Date", "Location", "Nature", "Officer", "Video status"]
        blocks.append(TABLE(headers, rows))
        blocks.append(P("This table lists entries for the period. No video files are included in this record." if not is_log else "This log lists calls for service. Entries may be updated as follow-up occurs."))
    elif v == 2:
        for item in types[:8]:
            blocks.append(B(f"{item['date']} — {item['number']} — {item['location']} — {item['type']} — {item['officer']}"))
        blocks.append(P("Entries are listed by date received. Contact the records officer for a full report."))
    elif v == 3:
        blocks.append(P(f"Daily summary for {ctx['date_text'] or 'the period'}. Officers responded to {len(types[:8])} calls including the following:"))
        blocks.append(TABLE(["Time", "Call", "Location", "Disposition"], [
            [choose(rng, ["08:15", "11:40", "15:05", "19:30", "23:10"]), item["type"], item["location"], choose(rng, ["Cleared", "Report taken", "Assist given", "No action"])]
            for item in types[:7]
        ]))
    elif v == 4:
        rows = [[item["number"], item["date"], item["officer"], item["type"]] for item in types[:10]]
        blocks.append(TABLE(["Ref", "Date", "Officer", "Category"], rows))
        blocks.append(P("Retention follows the department schedule. Requests for a specific report should include the reference number."))
    elif v == 5:
        blocks.append(SUB("Monthly Totals"))
        blocks.append(TABLE(["Category", "Count"], [
            [cat, str(10 + i * 3)] for i, cat in enumerate(sorted({item["type"] for item in types[:8]}))
        ]))
        blocks.append(P(f"Summary for {title}. Individual entries are available in the full log."))
    else:
        blocks.append(P(f"{title}: entries are sorted by date. The records officer maintains the official log and the associated reports."))
        for item in types[4:10]:
            blocks.append(P(f"{item['date']} | {item['number']} | {item['location']} | {item['type']} | {item['officer']}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_fire(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Fire Incident Report {ent['number']}"
    ctx["refs"].update({"fire": ent["number"], "address": ent["location"]})
    blocks = _head(ctx, title, ent["number"])
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [
            ["Incident", ent["number"]], ["Date", ctx["date_text"] or ent["date"]],
            ["Location", ent["location"]], ["Type", ent["type"]], ["Chief", ent["chief"]],
        ]))
        blocks.append(P(f"Crews responded to {ent['location']} for {ent['type'].lower()}. The scene was checked and the area was made safe. No injuries were reported unless noted in the attachment."))
    elif v == 2:
        blocks.append(P(f"On {ctx['date_text'] or ent['date']}, the {ctx['town']} Fire Department responded to {ent['location']} for {ent['type'].lower()}. {choose(rng, ['Smoke was visible on arrival.', 'No smoke was showing on arrival.', 'The alarm was activated by cooking.', 'The fire was confined to a single area.'])}"))
        blocks.append(P("The incident was mitigated and the property owner received fire safety information. Report filed by the Chief's office."))
    elif v == 3:
        blocks.append(B(f"Alarm time: {choose(rng, ['06:12', '10:45', '15:28', '20:03'])}"))
        blocks.append(B(f"Location: {ent['location']}"))
        blocks.append(B(f"Type: {ent['type']}"))
        blocks.append(B(f"Chief: {ent['chief']}"))
        blocks.append(P("Cause: " + choose(rng, ["under investigation", "accidental", "electrical", "undetermined", "cooking"])))
    elif v == 4:
        blocks.append(SUB("Response Summary"))
        blocks.append(P(f"Units responded to {ent['location']} for a reported {ent['type'].lower()}. The first unit arrived within minutes. Crews checked for extension and ventilated the area as needed."))
        blocks.append(P("The incident was closed after the scene was released to the owner or occupant."))
        blocks.append(META(f"Report {ent['number']} | {ctx['town']} Fire Department"))
    elif v == 5:
        blocks.append(TABLE(["Time", "Unit", "Action"], [
            [choose(rng, ["06:12", "10:45", "15:28"]), "Engine 1", "Dispatched"],
            [choose(rng, ["06:16", "10:50", "15:33"]), "Engine 1", "On scene"],
            [choose(rng, ["06:40", "11:15", "16:05"]), "Engine 1", "Returned to service"],
        ]))
        blocks.append(P(f"Location: {ent['location']}. Incident: {ent['type']}. Reference {ent['number']}."))
    else:
        blocks.append(P(f"Summary: {ent['type']} at {ent['location']} on {ctx['date_text'] or ent['date']}. Responding chief: {ent['chief']}. Report {ent['number']} is filed with the department."))
        blocks.append(P("For a copy of any attachment or inspection note, contact " + ctx["dept"]["email"] + "."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_housing(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Housing Program File {ent['number']}"
    ctx["refs"].update({"housing": ent["number"], "address": ent["address"]})
    blocks = _head(ctx, title, ent["number"])
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [
            ["File", ent["number"]], ["Applicant", ent["applicant"]],
            ["Property", ent["address"]], ["Program", ent["program"]],
            ["Status", ent["status"]], ["Year", str(ent["year"])],
        ]))
        blocks.append(P("This file is confidential. It contains application details, income documentation, and inspection records for the household."))
    elif v == 2:
        blocks.append(P(f"Application for the {ent['program']} program for the property at {ent['address']}. Applicant: {ent['applicant']}. File {ent['number']}."))
        blocks.append(P("The application was reviewed for eligibility. Supporting documents were verified and the file was updated with the current status."))
        blocks.append(P("Household information is protected and is released only as allowed by program rules and law."))
    elif v == 3:
        for item in [f"File: {ent['number']}", f"Applicant: {ent['applicant']}", f"Address: {ent['address']}",
                     f"Program: {ent['program']}", f"Status: {ent['status']}"]:
            blocks.append(B(item))
        blocks.append(P("Inspection notes and income verification are kept in the confidential section of the file."))
    elif v == 4:
        blocks.append(SUB("Program Review"))
        blocks.append(P(f"Staff reviewed the {ent['program']} application for {ent['address']}. The applicant provided the required documentation. A site visit was completed and photos were added to the file."))
        blocks.append(P(f"Current status: {ent['status']}. Year: {ent['year']}."))
    elif v == 5:
        blocks.append(TABLE(["Date", "Action", "By"], [
            [ctx["date_text"] or str(ent["year"]), "Application received", "Housing staff"],
            [ctx["date_text"] or str(ent["year"]), "Eligibility review", "Housing staff"],
            [ctx["date_text"] or str(ent["year"]), ent["status"].title(), "Housing staff"],
        ]))
        blocks.append(P(f"Applicant {ent['applicant']}; property {ent['address']}; file {ent['number']}."))
    else:
        blocks.append(P(f"Housing file summary: {ent['number']} concerns {ent['address']} under the {ent['program']} program. Applicant {ent['applicant']}. Status: {ent['status']}."))
        blocks.append(P("Contact the housing office for questions about this file."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_library(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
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
    blocks = _head(ctx, title, ref)
    if kind == "historical_record":
        rows = [("Record", ent["number"]), ("Title", ent["title"]), ("Year", str(ent["year"])), ("Status", "On file")]
    elif kind == "cemetery_record":
        rows = [("Record", ent["number"]), ("Plot", ent["plot"]), ("Holder", ent["holder"]),
                ("Year", str(ent["year"])), ("Status", ent["status"])]
    elif kind == "council_on_aging_record":
        rows = [("Record", ent["number"]), ("Participant", ent["participant"]),
                ("Service", ent["service"]), ("Year", str(ent["year"]))]
    else:
        rows = [("Event", ent["event"]), ("Patron card", ent["card"]), ("Patron", ent["patron"]),
                ("Year", str(ent["year"])), ("Location", ent["address"])]
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [[k, val] for k, val in rows]))
        blocks.append(P("This record is part of the department file. Patron and participant details are confidential where required by library policy or law."))
    elif v == 2:
        blocks.append(P(", ".join(f"{k}: {val}" for k, val in rows) + "."))
        blocks.append(P("The record was reviewed and filed. Contact the office for information about the program or collection."))
    elif v == 3:
        for k, val in rows:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P("Supporting materials are kept in the department file."))
    elif v == 4:
        blocks.append(SUB("Program Note"))
        blocks.append(P(f"At the {rows[0][1]} event, staff recorded attendance and program notes. A patron asked about {choose(rng, ['book availability', 'meeting room use', 'historic maps', 'cemetery plot records', 'transportation', 'large print books'])} and was given assistance."))
        blocks.append(P("Program records are used for planning and reporting."))
    elif v == 5:
        blocks.append(TABLE(["Date", "Item", "Note"], [
            [ctx["date_text"] or "recorded", rows[0][1], choose(rng, ["Reviewed", "Filed", "Updated"])],
            [ctx["date_text"] or "recorded", "Follow-up", "Complete"],
        ]))
        blocks.append(P("Reference: " + ref + "."))
    else:
        blocks.append(P(f"Summary: {rows[0][1]}. " + "; ".join(f"{k} {val}" for k, val in rows[1:]) + "."))
        blocks.append(P("This summary is provided for index purposes."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_legal(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Legal Memorandum {ent['memo']}"
    ctx["refs"].update({"memo": ent["memo"], "case": ent["case"], "address": ent["address"]})
    blocks = _head(ctx, title, ent["memo"])
    recipient = "City Council" if ctx["profile"]["key"] == "big" else "Selectboard"
    if v == 1:
        blocks.append(SUB("Privileged and Confidential"))
        blocks.append(P(f"To: {recipient}\nFrom: {ctx['dept']['officer']}, {ctx['dept']['name']}\nRe: {ent['subject']}"))
        authority = "city" if ctx["profile"]["key"] == "big" else "town"
        blocks.append(P(f"Issue presented: whether the {authority} may take the requested action concerning {ent['address']} and case {ent['case']}. Brief answer: the action is permitted if the stated conditions are met."))
        blocks.append(P("This memorandum is attorney work product and is protected by attorney-client privilege. Do not distribute outside the governing body."))
    elif v == 2:
        blocks.append(P(f"Memorandum on {ent['subject']}. This office was asked to review {ent['case']} involving {ent['address']}."))
        authority = "city" if ctx["profile"]["key"] == "big" else "town"
        blocks.append(P(f"The relevant statute and local bylaw were reviewed. The {authority} should document its findings in a written decision and provide notice to the affected party. Any appeal should be handled according to the applicable deadline."))
        blocks.append(P("Privileged and confidential attorney-client communication."))
    elif v == 3:
        blocks.append(TABLE(["Item", "Detail"], [
            ["Memo", ent["memo"]], ["Subject", ent["subject"]],
            ["Related case", ent["case"]], ["Property", ent["address"]],
            ["Year", str(ent["year"])],
        ]))
        blocks.append(P("This memorandum provides legal advice to the governing body. It is not a public record to the extent that privilege applies."))
    elif v == 4:
        for item in [
            f"To: {recipient}",
            f"Re: {ent['subject']}",
            "Status: Attorney-client privileged",
            f"Related matter: {ent['case']}",
            f"Property: {ent['address']}",
        ]:
            blocks.append(B(item))
        blocks.append(P("Staff should consult this office before releasing related documents or discussing the matter in open session."))
    elif v == 5:
        blocks.append(SUB("Analysis"))
        blocks.append(N(f"The file for {ent['case']} was reviewed."))
        blocks.append(N(f"The property at {ent['address']} is the subject of the inquiry."))
        blocks.append(N("The proposed action carries limited legal risk if the procedural steps are followed."))
        blocks.append(N("This advice is confidential and subject to privilege."))
    else:
        blocks.append(P(f"Legal file summary: {ent['memo']} addresses {ent['subject']}. Related case {ent['case']}; property {ent['address']}. Advice is confidential and protected."))
        blocks.append(P(f"Prepared by {ctx['dept']['officer']}, {ctx['dept']['name']}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

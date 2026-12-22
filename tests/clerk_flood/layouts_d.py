# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for personnel records, staff email, police and safety tables."""

from __future__ import annotations

from datetime import timedelta

from docbuild import (
    META,
    SIG,
    SUB,
    TABLE,
    B,
    H,
    P,
    choose,
    money,
    signature_block,
)
from layout_common import head, pad_blocks
from prose import (
    POLICE_DISPOSITIONS,
    POLICE_NARRATIVE_BITS,
    load_wording,
    pick,
    pick_many,
)
from stories import recent, valid_entities

PERSONNEL_NOTES = [
    "The employee completed the annual ethics training and the certificate was placed in the file.",
    "A step increase was approved after the supervisor's written evaluation and the finance office updated the pay rate.",
    "The employee requested a leave of absence for a family matter and the request was approved for six weeks.",
    "A written reprimand was issued after a late report; the employee signed the acknowledgment.",
    "The employee transferred from the parks crew to the water division and the position description was updated.",
    "The annual performance review notes that the employee met expectations and should focus on report timeliness.",
    "A medical leave request was submitted with a note from the employee's provider and kept in the confidential section.",
    "The employee received a commendation for work during the storm response and a copy was placed in the file.",
    "The supervisor documented a scheduling conflict and the employee agreed to a revised shift assignment.",
    "The employee completed the required safety refresher and the sign-in sheet is attached to the record.",
    "A pay correction was processed after the timesheet showed the employee worked the holiday shift.",
    "The employee updated the emergency contact form and the old copy was removed from the active file.",
    "A grievance was filed concerning the assignment of overtime and the matter was referred to human resources.",
    "The employee attended the certification course and the exam result was added to the training record.",
    "The supervisor noted that the employee's probation period ended with a satisfactory rating.",
    "The employee asked to adjust the work schedule and the request was granted for the summer months.",
]
PERSONNEL_ACTIONS = [
    "routine file review", "payroll verification", "leave request", "training record update",
    "supervisor note", "position change", "annual evaluation", "benefit election",
    "timesheet correction", "certification filing", "grievance intake", "safety training",
]


def build_personnel(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Personnel File: {ent['name']}"
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    ctx["refs"].update({"employee_id": ent["employee_id"], "name": ent["name"]})
    blocks = head(ctx, title, ent["employee_number"])
    fields = [("Employee", ent["name"]), ("Employee number", ent["employee_number"]),
              ("Position", ent["role"]), ("Department", ent["department"]),
              ("Work email", ent["email"]), ("Work phone", ent["phone"]),
              ("Hire year", str(ent["hire_year"]))]
    notes = pick_many(rng, PERSONNEL_NOTES, 3)
    action = choose(rng, PERSONNEL_ACTIONS)
    if v == 1:
        blocks.append(TABLE(["Field", "Entry"], [[k, val] for k, val in fields]))
        blocks.append(P(f"Pay rate: {money(rng, 18 * 100, 42 * 100)} per hour as of {date_text}. Leave balances and benefit elections are recorded separately in the payroll system."))
        blocks.append(P(f"This file is confidential. Access is limited to human resources and authorized supervisors. Record note for {date_text}: {notes[0]}"))
        blocks.append(P(f"Personnel entry ({action}) on {date_text}: {notes[1]} {notes[2]}"))
    elif v == 2:
        blocks.append(P(", ".join(f"{k}: {val}" for k, val in fields) + f". Date of entry: {date_text}."))
        blocks.append(H("Service Record"))
        blocks.append(P(f"{ent['name']} was hired in {ent['hire_year']} as {ent['role']}. The employee works in {ent['department']} and reports to the department supervisor. {notes[0]}"))
        blocks.append(P(f"Personnel actions such as step increases, leave approvals and evaluations are kept in chronological order in this file. Entry dated {date_text}: {notes[1]} {notes[2]}"))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P(f"Emergency contact and payroll details are on the confidential cover sheet. Position: {ent['role']}. Record date: {date_text}. {notes[0]}"))
        blocks.append(P(f"Action on {date_text} ({action}): {notes[1]} {notes[2]}"))
    elif v == 4:
        blocks.append(SUB("Pay and Position History"))
        blocks.append(TABLE(["Effective", "Position", "Rate"], [
            [f"{ent['hire_year']}-07-01", ent["role"], "$" + str(rng.randrange(18, 36)) + ".00/hr"],
            ["2026-07-01", ent["role"], "$" + str(rng.randrange(19, 38)) + ".00/hr"],
            ["2027-07-01", ent["role"], "$" + str(rng.randrange(20, 40)) + ".00/hr"],
        ]))
        blocks.append(P(f"Record for {ent['name']}, {ent['employee_number']}, {ctx['town']}, dated {date_text}. {notes[0]} {notes[1]}"))
        blocks.append(P(f"Payroll note ({action}) on {date_text}: {notes[2]}"))
    elif v == 5:
        blocks.append(SUB("Confidential Note"))
        blocks.append(P(f"File contains application materials, reference checks and supervisor notes for {ent['name']}. Record date: {date_text}."))
        blocks.append(P(f"Release of any information from the file of {ent['name']} ({ent['employee_number']}) on {date_text} requires review by human resources and the town's legal counsel. {notes[0]} {notes[1]}"))
        blocks.append(META(f"{ent['role']} | {ent['department']} | {action} | {date_text}"))
        blocks.append(P(f"Supervisor entry for {date_text}: {notes[2]}"))
    else:
        blocks.append(P(f"Summary of personnel record for {ent['employee_number']} dated {date_text}: {ent['name']}, {ent['role']} in {ent['department']}, hired {ent['hire_year']}."))
        blocks.append(P(f"Contact: {ent['email']}, {ent['phone']}. The full file includes payroll, benefits and evaluation documents. {notes[0]}"))
        blocks.append(P(f"Latest entry ({action}) on {date_text}: {notes[1]} {notes[2]}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


_EMAIL_SITUATIONS: list[dict] | None = None


def _email_values(ent: dict, ctx: dict) -> dict:
    vals = dict(ent)
    vals.update({
        "town": ctx["town"], "short": ctx["short"], "dept": ctx["dept"]["name"],
        "address": ent.get("address", "the property"),
        "street": ent.get("street", "the street"),
        "project": ent.get("project", "the project"),
        "permit": ent.get("permit", "the permit"),
        "inspection": ent.get("inspection", "the inspection"),
        "vendor": ent.get("vendor", "the vendor"),
        "vendor_contact": ent.get("vendor_contact", "the vendor contact"),
        "amount": ent.get("amount", "$1,000.00"),
        "case": ent.get("case", "the open case"),
        "incident": ent.get("incident", "the incident"),
        "account": ent.get("account", "the account"),
        "event": ent.get("event", "the library event"),
        "to_first": ent.get("to_first", "there"),
        "from_first": ent.get("from_first", "the office"),
        "staff_from": ent.get("staff_from", "Staff"),
        "staff_to": ent.get("staff_to", "Staff"),
    })
    return vals


def build_email(ctx: dict) -> tuple[str, list[tuple]]:
    global _EMAIL_SITUATIONS
    if _EMAIL_SITUATIONS is None:
        _EMAIL_SITUATIONS = load_wording("emails.json")
    ent = ctx["ent"]
    idx = int(ctx.get("index", 0))
    situation_idx = ((int(ctx.get("variant", 1)) - 1) if idx == 0 else idx) % len(_EMAIL_SITUATIONS)
    situation = _EMAIL_SITUATIONS[situation_idx]
    vals = _email_values(ent, ctx)
    subject = situation["subject"].format(**vals)
    sender = ent["from_staff"]
    recipient = ent["to_staff"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    earlier = ctx["doc_date"] - timedelta(days=3 + (idx % 5))
    earlier_text = earlier.strftime("%B %d, %Y")
    title = subject or "(no subject)"
    ctx["refs"].update({"project": ent.get("project", ""), "permit": ent.get("permit", ""),
                        "address": ent.get("address", ""), "vendor": ent.get("vendor", "")})
    ctx["eml_headers"] = {
        "From": f"{recipient['name']} <{recipient['email']}>",
        "To": f"{sender['name']} <{sender['email']}>",
        "Date": ctx.get("email_date", date_text),
        "Subject": subject,
    }
    reply_paras = [p.format(**vals) for p in situation["reply"]]
    first_paras = [p.format(**vals) for p in situation["first"]]
    blocks: list[tuple] = []
    for para in reply_paras:
        blocks.append(P(para))
    blocks.append(P(f"On {earlier_text}, {sender['name']} wrote:"))
    for para in first_paras:
        blocks.append(P("> " + para))
    blocks.append(SIG([recipient["name"], recipient["role"], ctx["town"]]))
    return title, blocks


def build_police(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ent.get("date", "")
    if kind == "police_incident":
        title = f"Incident Report {ent['number']}"
        ref = ent["number"]
        place = ent["location"]
        event = ent["type"]
        officer = ent["officer"]
        status = ent["status"]
        ctx["refs"].update({"incident": ent["number"], "address": ent["location"]})
        incident_id = ent["number"]
    elif kind == "police_arrest":
        title = f"Arrest Report {ent['number']}"
        ref = ent["number"]
        place = ent["location"]
        event = ent["charge"]
        officer = ent["officer"]
        status = "closed"
        ctx["refs"].update({"arrest": ent["number"], "incident": ent["incident"], "address": ent["location"]})
        incident_id = ent["incident"]
    else:
        title = f"Accident Report {ent['number']}"
        ref = ent["number"]
        place = ent["location"]
        event = ent["severity"]
        officer = ent["officer"]
        status = "closed"
        ctx["refs"].update({"accident": ent["number"], "incident": ent["incident"], "address": ent["location"]})
        incident_id = ent["incident"]
    blocks = head(ctx, title, ref)
    bits = [b.format(officer=officer, location=place, incident_type_lower=event.lower(),
                     street="the main road") for b in pick_many(rng, POLICE_NARRATIVE_BITS, 5)]
    disp = pick(rng, POLICE_DISPOSITIONS)
    if v == 1:
        blocks.append(H("Report Summary"))
        blocks.append(TABLE(["Field", "Entry"], [
            ["Report", ref], ["Date", date_text], ["Location", place],
            ["Type / charge", event], ["Officer", officer], ["Status", status],
        ]))
        blocks.append(P(f"Narrative: On {date_text}, {officer} responded to {place} for a report of {event.lower()} linked to incident {incident_id}. {bits[0]}"))
        blocks.append(P(f"During the response on {date_text}: {bits[1]} {bits[2]}"))
        blocks.append(P(f"Follow-up for report {ref}: {bits[3]} {disp} This report was reviewed on {date_text}."))
        blocks.append(P(f"Additional note: {bits[4]} The reporting officer, {officer}, completed the report under reference {ref}."))
    elif v == 2:
        blocks.append(P(f"To: Records Division. Re: {ref}. On {date_text}, officers responded to {place} regarding {event.lower()} (incident {incident_id})."))
        blocks.append(P(f"Arrival narrative: {bits[0]} {bits[1]}"))
        blocks.append(P(f"The scene narrative for {ref} records the following: {bits[2]} {bits[3]}"))
        blocks.append(P(f"Disposition and review: {bits[4]} {disp} Reporting officer: {officer}. Status: {status}."))
        blocks.append(P(f"Records note for incident {incident_id}: the report was logged on {date_text} and the supervisor approved the entry for release subject to redaction."))
    elif v == 3:
        for item in [f"Case number: {ref}", f"Location: {place}", f"Nature: {event}",
                     f"Officer: {officer}", f"Incident reference: {incident_id}", f"Date: {date_text}",
                     "Disposition: See narrative"]:
            blocks.append(B(item))
        blocks.append(P(f"Summary: Officers responded to {place} on {date_text}. {bits[0]} The incident was documented and the parties were advised of the report process."))
        blocks.append(P(f"Detailed account: {bits[1]} {bits[2]} {bits[3]}"))
        blocks.append(P(f"Closing entry for {ref}: {bits[4]} {disp}"))
    elif v == 4:
        blocks.append(SUB("Narrative"))
        blocks.append(P(f"At approximately {choose(rng, ['2:15 a.m.', '8:40 a.m.', '1:05 p.m.', '6:30 p.m.', '11:50 p.m.'])}, dispatch sent {officer} to {place} for a report of {event.lower()} (incident {incident_id}) on {date_text}."))
        blocks.append(P(f"Upon arrival the officer met with the reporting party. {bits[0]} {bits[1]}"))
        blocks.append(P(f"The officer continued the investigation for {ref}: {bits[2]} {bits[3]}"))
        blocks.append(P(f"Disposition for {ref}: {status}. {bits[4]} {disp} Report reference {ref}, dated {date_text}."))
        blocks.append(SIG([f"{officer}, Reporting Officer", ctx["town"]]))
    elif v == 5:
        blocks.append(TABLE(["Date", "Time", "Action"], [
            [date_text, "14:20", "Call received"], [date_text, "14:35", "Officer on scene"],
            [date_text, "15:10", "Statements taken"], [date_text, "15:45", "Report filed"],
        ]))
        blocks.append(P(f"Location {place}; matter {event.lower()}; officer {officer}; reference {ref}; incident {incident_id}; date {date_text}."))
        blocks.append(P(f"Timeline detail: {bits[0]} {bits[1]} {bits[2]}"))
        blocks.append(P(f"Evidence and follow-up for {ref}: {bits[3]} {bits[4]} {disp}"))
    else:
        blocks.append(P(f"Records summary for report {ref}: {event} at {place} on {date_text}. Assigned to {officer}. Status: {status}. Incident reference {incident_id}."))
        blocks.append(P(f"Narrative summary: {bits[0]} {bits[1]} {bits[2]}"))
        blocks.append(P(f"Additional summary: {bits[3]} {bits[4]} {disp}"))
        blocks.append(P(f"This summary is provided for indexing and review. The full report for {ref} and any attachments are kept in the department records system under incident {incident_id}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    if kind == "police_incident":
        pad_blocks(ctx, blocks, 3200)
    return title, blocks


def build_safety_table(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    is_log = kind == "police_log"
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    if is_log:
        title = f"Police Log {ctx['doc_date'].year}"
        ref = "Log"
        ctx["refs"].update({"incident": ent["incident"], "address": ent["incident_location"]})
    else:
        title = f"Body Camera Index {ctx['doc_date'].year}"
        ref = "Index"
        ctx["refs"].update({"incident": ent["incident"], "address": ent["incident_location"]})
    blocks = head(ctx, title, ref)
    incidents = valid_entities(ctx["world"], "incidents", ctx["doc_date"], ("date", "start"))
    # Prefer entries near the document date, then fall back to the full valid list.
    near = recent(incidents, ctx["doc_date"], "date", 75, 12)
    pool = near if len(near) >= 6 else incidents[-14:]
    if not pool:
        pool = incidents
    if v == 1:
        rows = [[item["number"], item["date"], item["location"], item["type"], item["officer"],
                 choose(rng, ["Indexed", "Pending upload", "Retained", "Reviewed"])] for item in pool[:12]]
        headers = ["Entry", "Date", "Location", "Nature", "Officer", "Video status" if not is_log else "Status"]
        blocks.append(TABLE(headers, rows))
        blocks.append(P(("This table lists entries for the period. No video files are included in this record." if not is_log else "This log lists calls for service. Entries may be updated as follow-up occurs.") + f" Date: {date_text}."))
        blocks.append(P(f"Log page prepared on {date_text} by {ctx['dept']['officer']} for {ctx['short']}. Contact the records officer for a full report."))
    elif v == 2:
        for item in pool[:9]:
            blocks.append(B(f"{item['date']} - {item['number']} - {item['location']} - {item['type']} - {item['officer']}"))
        blocks.append(P(f"Entries are listed by date received for the period ending {date_text}. Contact the records officer for a full report."))
        blocks.append(P(f"This extract was prepared on {date_text} and covers {len(pool[:9])} entries linked to the department log."))
    elif v == 3:
        blocks.append(P(f"Daily summary for {date_text}. Officers responded to {len(pool[:8])} calls including the following:"))
        blocks.append(TABLE(["Time", "Call", "Location", "Disposition"], [
            [choose(rng, ["08:15", "11:40", "15:05", "19:30", "23:10"]), item["type"], item["location"],
             choose(rng, ["Cleared", "Report taken", "Assist given", "No action"])] for item in pool[:7]
        ]))
        blocks.append(P(f"Summary prepared for {date_text}. The official log is kept at the station and entries may be updated after follow-up."))
    elif v == 4:
        rows = [[item["number"], item["date"], item["officer"], item["type"]] for item in pool[:10]]
        blocks.append(TABLE(["Ref", "Date", "Officer", "Category"], rows))
        blocks.append(P(f"Retention follows the department schedule. Requests for a specific report should include the reference number. Index date: {date_text}."))
        blocks.append(P(f"Page compiled on {date_text} for {ctx['short']}; video index entries are kept separately from the written reports."))
    elif v == 5:
        blocks.append(SUB("Monthly Totals"))
        cats = sorted({item["type"] for item in pool[:9]})
        blocks.append(TABLE(["Category", "Count"], [[cat, str(10 + i * 3)] for i, cat in enumerate(cats)]))
        blocks.append(P(f"Summary for {title} dated {date_text}. Individual entries are available in the full log."))
    else:
        blocks.append(P(f"{title} dated {date_text}: entries are sorted by date. The records officer maintains the official log and the associated reports."))
        for item in pool[2:8]:
            blocks.append(P(f"{item['date']} | {item['number']} | {item['location']} | {item['type']} | {item['officer']}"))
        blocks.append(P(f"Extract prepared on {date_text} for {ctx['short']}. No video files are attached to this index."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

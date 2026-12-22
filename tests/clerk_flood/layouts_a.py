# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for agendas, minutes, packets, ordinances, resolutions and warrants."""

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
    blocks = [T(title), SUB(ctx["dept"]["name"])]
    meta = ctx["town"] + ", " + ctx["state"]
    if ctx["date_text"]:
        meta += "  |  " + ctx["date_text"]
    if ref:
        meta += "  |  " + ref
    blocks.append(META(meta))
    return blocks


def _clerk(ctx: dict) -> str:
    return "Ana Reyes" if ctx["profile"]["key"] == "big" else "Hazel Pruitt"


def build_agenda(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    kind = ctx["kind"]
    is_council = kind == "council_agenda"
    is_select = kind == "selectboard_agenda"
    body_name = "City Council" if is_council else ("Board of " + ent["board"] if not is_select else "Selectboard")
    title = ("City Council Regular Meeting Agenda" if is_council
             else ("Selectboard Meeting Agenda" if is_select else ent["board"] + " Meeting Agenda"))
    ctx["refs"].update({"project": ent["project"], "address": ent["address"],
                        "permit": ent["permit"], "vendor": ent["vendor"]})
    blocks = _head(ctx, title, "Agenda")
    chair = ent["members"][0] if ent["members"] else "Chair"
    members = ", ".join(ent["members"][:3])
    items = [
        "Call to order and roll call",
        "Approval of the agenda",
        f"Public hearing: {ent['project']} on {ent['street']}",
        f"Staff report on permit {ent['permit']} at {ent['address']}",
        f"Request from {ent['vendor']} regarding {ent['project']}",
        "Public comment",
        "Consent agenda and minutes approval",
        "Executive session notice, if needed",
        "Adjournment",
    ]
    if v == 1:
        blocks.append(H("Agenda"))
        blocks.append(P(f"The {body_name} will meet at the {ctx['town']} offices. Presiding officer: {chair}. Members: {members}."))
        for i, item in enumerate(items, 1):
            blocks.append(N(item))
        blocks.append(P("Times are estimated. Items may be taken out of order. Written comment may be sent to " + ctx["dept"]["email"] + "."))
    elif v == 2:
        blocks.append(H("Meeting Items"))
        rows = [[str(i), item, choose(rng, [chair, ent["staff_name"], "City Clerk" if is_council else "Town Clerk"])]
                for i, item in enumerate(items, 1)]
        blocks.append(TABLE(["No.", "Item", "Presented by"], rows))
        blocks.append(P("This agenda is posted at the town office and online. Accommodation requests should be made two days in advance."))
    elif v == 3:
        blocks.append(H("Notice of Meeting"))
        blocks.append(P(f"Notice is hereby given that the {body_name} will hold a public meeting on {ctx['date_text'] or 'the posted date'} at the {ctx['town']} meeting room."))
        blocks.append(P(f"The principal matter is {ent['project']} and permit {ent['permit']} at {ent['address']}."))
        blocks.append(B("Roll call and quorum check"))
        blocks.append(B("Public comment, three minutes per speaker"))
        blocks.append(B("Action items listed below"))
        blocks.append(B("Adjournment"))
        blocks.append(TABLE(["Action item", "Reference"], [
            [ent["project"], "Project"],
            [ent["permit"], "Permit"],
            [ent["vendor"], "Vendor"],
        ]))
    elif v == 4:
        blocks.append(H("Call to Order"))
        blocks.append(P(f"The Chair calls the meeting to order. Roll call will be taken for the following members: {members}."))
        blocks.append(H("Scheduled Business"))
        blocks.append(P(f"Item 1. {ent['project']}. Staff will present the scope, schedule and cost estimate for work on {ent['street']}. The packet includes the latest cost sheet and the correspondence from {ent['vendor']}."))
        blocks.append(P(f"Item 2. Permit {ent['permit']} at {ent['address']}. The inspector will summarize the review and any conditions recommended for approval."))
        blocks.append(P(f"Item 3. General business. Any item raised by a member of the {body_name} before adjournment."))
        blocks.append(H("Public Comment"))
        blocks.append(P("Members of the public may speak on any matter within the body's jurisdiction. Please state your name and address for the record."))
    elif v == 5:
        blocks.append(H("Pursuant to Open Meeting Notice"))
        blocks.append(P(f"Meeting date: {ctx['date_text'] or 'to be posted'}. Location: {ctx['town']} offices."))
        blocks.append(SUB("Consent Agenda"))
        blocks.append(B("Approval of prior meeting minutes"))
        blocks.append(B(f"Acceptance of the bid summary for {ent['project']}"))
        blocks.append(SUB("Public Hearings"))
        blocks.append(P(f"Hearing on {ent['project']} and related permit {ent['permit']} for {ent['address']}."))
        blocks.append(SUB("New Business"))
        blocks.append(B(f"Contract discussion with {ent['vendor']}"))
        blocks.append(B("Records retention schedule update"))
        blocks.append(SUB("Announcements"))
        blocks.append(P("The next regular meeting date will be announced at adjournment."))
    else:
        blocks.append(SUB("REVISED AGENDA"))
        blocks.append(P(f"Revision posted for the {body_name} meeting. The order of items has changed. Total estimated time: {choose(rng, ['45 minutes', '1 hour', '1 hour 30 minutes', '2 hours'])}."))
        blocks.append(TABLE(["Time", "Item", "Notes"], [
            ["6:00", "Call to order", "Roll call"],
            ["6:05", "Minutes", "Consent"],
            ["6:15", f"Permit {ent['permit']}", ent["address"]],
            ["6:45", ent["project"], ent["street"]],
            ["7:15", "Public comment", "3 minutes each"],
            ["7:30", f"Vendor: {ent['vendor']}", "Discussion"],
            ["7:45", "Adjournment", ""],
        ]))
        blocks.append(P("Posted by the Clerk. Persons needing an interpreter should call " + ctx["dept"]["phone"] + "."))
    ref = f"DEPT {ctx['dept'].get('id', '')} | {ent['project']}"
    blocks.append(META(ref))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_minutes(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    kind = ctx["kind"]
    is_council = kind == "council_minutes"
    is_town = kind == "town_meeting_minutes"
    is_select = kind == "selectboard_minutes"
    if is_council:
        title, body_name = "Minutes of the City Council", "City Council"
    elif is_select:
        title, body_name = "Selectboard Meeting Minutes", "Selectboard"
    elif is_town:
        title, body_name = "Minutes of the Annual Town Meeting", "Town Meeting"
    else:
        title, body_name = f"Minutes of the {ent['board']}", ent["board"]
    ctx["refs"].update({"project": ent["project"], "address": ent["address"],
                        "permit": ent["permit"], "vendor": ent["vendor"]})
    blocks = _head(ctx, title, "Minutes")
    members = ent["members"]
    chair = members[0] if members else "Chair"
    attendees = ", ".join(members[:4])
    if v == 1:
        blocks.append(H("Call to Order"))
        blocks.append(P(f"Chair {chair} called the meeting to order. Present: {attendees}. Also present: {ctx['dept']['officer']}."))
        blocks.append(H("Minutes"))
        blocks.append(P("On a motion duly made and seconded, the minutes of the prior meeting were approved as written."))
        blocks.append(H("Discussion"))
        blocks.append(P(f"The body reviewed {ent['project']}. Staff reported that work on {ent['street']} is on schedule. The permit {ent['permit']} for {ent['address']} was discussed and no objection was raised."))
        blocks.append(P(f"A representative of {ent['vendor']} asked about the payment schedule. The body took no formal action."))
        blocks.append(H("Adjournment"))
        blocks.append(P("There being no further business, the meeting was adjourned."))
    elif v == 2:
        blocks.append(TABLE(["Item", "Action", "Vote"], [
            ["Roll call", "Quorum present", "4-0" if is_council else "3-0"],
            ["Prior minutes", "Approved", "Unanimous"],
            [ent["project"], "Accepted staff update", "Unanimous"],
            [f"Permit {ent['permit']}", "Referred to staff", "Unanimous"],
            [f"Vendor {ent['vendor']}", "No action", "None"],
            ["Adjournment", "Motion carried", "Unanimous"],
        ]))
        blocks.append(P(f"Members present: {attendees}. Meeting recorded by {_clerk(ctx)}."))
    elif v == 3:
        blocks.append(P(f"Meeting held at the {ctx['town']} offices. The Chair, {chair}, opened the meeting and led the roll call."))
        blocks.append(P(f"The main topic was {ent['project']} on {ent['street']}. A resident asked when the work would end. Staff answered that the contractor, {ent['vendor']}, would finish in the fall."))
        blocks.append(P(f"The body also reviewed permit {ent['permit']} at {ent['address']}. The inspector's note was received and filed."))
        blocks.append(P("The meeting adjourned at 8:12 p.m."))
    elif v == 4:
        blocks.append(H("Roll Call"))
        blocks.append(P(f"Present: {attendees}. Absent: none. Chair: {chair}."))
        blocks.append(H("Public Comment"))
        blocks.append(P(f"Two residents spoke about {ent['project']}. One asked about dust control on {ent['street']}."))
        blocks.append(H("Old Business"))
        blocks.append(P(f"The {body_name} returned to {ent['project']}. The engineer's estimate and bid documents were placed on file. The clerk noted that {ent['vendor']} submitted the low bid."))
        blocks.append(H("New Business"))
        blocks.append(P(f"Permit application {ent['permit']} for {ent['address']} was presented for information. The body asked staff to confirm the inspection schedule."))
        blocks.append(H("Next Meeting"))
        blocks.append(P("The next meeting date was set at adjournment."))
    elif v == 5:
        blocks.append(SUB("Record of Proceedings"))
        blocks.append(META(f"Presiding: {chair}  |  Clerk: {_clerk(ctx)}  |  Members: {attendees}"))
        rows = []
        for i in range(4):
            rows.append([choose(rng, ["6:02", "6:05", "6:18", "6:30", "6:44", "7:02"]),
                         choose(rng, [ent["project"], f"Permit {ent['permit']}", f"Vendor: {ent['vendor']}",
                                      "Public comment", "Minutes approval", "Road report"]),
                         choose(rng, ["Discussed", "Motion carried", "No action", "Filed", "Referred"])])
        blocks.append(TABLE(["Time", "Subject", "Result"], rows))
        blocks.append(P(f"Staff from {ctx['dept']['name']} presented the status of {ent['project']} and answered questions about {ent['address']}."))
    else:
        blocks.append(H("Summary"))
        blocks.append(B(f"Date: {ctx['date_text'] or 'undated'}"))
        blocks.append(B(f"Presiding: {chair}"))
        blocks.append(B(f"Members: {attendees}"))
        blocks.append(H("Decisions"))
        blocks.append(P(f"1. Approved the consent agenda. 2. Received the report on {ent['project']}. 3. Directed staff to schedule the next step for permit {ent['permit']} at {ent['address']}."))
        blocks.append(H("Other Business"))
        blocks.append(P(f"Met with {ent['vendor']} about costs. The body asked for a written quote at the next meeting."))
        blocks.append(P("Meeting adjourned."))
    blocks.append(SIG([f"Minutes prepared by {_clerk(ctx)}, {ctx['dept']['name']}", ctx["town"]]))
    return title, blocks


def build_packet(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    is_council = ctx["kind"] == "council_packet"
    body_name = "City Council" if is_council else ent["board"]
    title = f"{body_name} Meeting Packet"
    ctx["refs"].update({"project": ent["project"], "address": ent["address"],
                        "permit": ent["permit"], "vendor": ent["vendor"]})
    blocks = _head(ctx, title, "PACKET")
    blocks.append(P(f"Packet for the {body_name} meeting of {ctx['date_text'] or 'the scheduled date'}. Prepared by the {ctx['dept']['name']}."))
    blocks.append(H("Item 1: Call to Order and Roll Call"))
    blocks.append(P(f"Presiding officer: {ent['members'][0] if ent['members'] else 'Chair'}. Members: {', '.join(ent['members'][:4])}."))
    blocks.append(H("Item 2: Minutes Approval"))
    if v == 1:
        blocks.append(P("The draft minutes of the previous meeting are appended. Staff recommends approval as written."))
        blocks.append(TABLE(["Motion", "Recommended", "Note"], [["Approve minutes", "Yes", "No changes requested"]]))
    elif v == 2:
        blocks.append(P("Minutes were distributed in advance. Two corrections were received from the clerk and are shown in the attachment list."))
    elif v == 3:
        blocks.append(P("No corrections received. The clerk will read the summary."))
    elif v == 4:
        blocks.append(P("Draft minutes follow. Approval is requested subject to any floor amendments."))
    elif v == 5:
        blocks.append(P("Minutes are presented for the record only. No action is scheduled."))
    else:
        blocks.append(P("Approval of the prior minutes is on the consent agenda."))
    blocks.append(H("Item 3: " + ent["project"]))
    if v in (1, 6):
        blocks.append(P(f"Background: {ent['project']} covers work on {ent['street']}. The project is funded in the capital budget. Staff has completed the design and requests direction on the next phase."))
        blocks.append(TABLE(["Element", "Detail"], [
            ["Project", ent["project"]],
            ["Location", ent["street"]],
            ["Related permit", ent["permit"]],
            ["Contractor contact", ent["vendor"]],
            ["Estimate", money(rng, 45000, 850000)],
        ]))
        blocks.append(P("Fiscal note: funds are available in the adopted capital fund. No additional appropriation is requested at this meeting."))
    elif v == 2:
        blocks.append(P(f"The engineer's report for {ent['project']} is summarized below. A resident near {ent['address']} submitted a comment about access during construction."))
        blocks.append(B("Scope: reconstruction and drainage improvements"))
        blocks.append(B("Schedule: construction start in the fall, substantial completion in the spring"))
        blocks.append(B("Cost: see attached engineer's estimate"))
        blocks.append(B(f"Correspondence: email from {ent['vendor']} dated last week"))
        blocks.append(P("Staff recommends that the body receive the report and approve the advertisement for bids."))
    elif v == 3:
        blocks.append(P(f"Staff requests approval of a resolution authorizing {ent['project']}. The full cost estimate and bid summary are included as attachments. The low bidder is expected to be {ent['vendor']}."))
        blocks.append(SUB("Attachments"))
        blocks.append(N("Engineer's cost estimate"))
        blocks.append(N("Bid tabulation"))
        blocks.append(N("Site photographs"))
        blocks.append(N("Public comment summary"))
    elif v == 4:
        blocks.append(P(f"This item asks the body to review the proposed change order for {ent['project']} related to permit {ent['permit']} at {ent['address']}. The change adds utility relocation and extends the schedule by three weeks."))
        blocks.append(TABLE(["Change", "Cost", "Schedule"], [
            ["Utility relocation", money(rng, 8000, 45000), "+2 weeks"],
            ["Traffic control", money(rng, 1500, 12000), "+1 week"],
        ]))
    else:
        blocks.append(P(f"A presentation on {ent['project']} will be given. The packet includes the previous minutes, the financial summary, and the letter from {ent['vendor']} about material pricing."))
        blocks.append(P("Questions may be directed to " + ctx["dept"]["email"] + "."))
    if is_council and ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix A: Detailed Cost Breakdown"))
        for section in range(1, 13):
            blocks.append(SUB(f"A.{section} Line item group {section}"))
            rows = []
            for row in range(25):
                rows.append([f"A-{section:02d}-{row + 1:02d}",
                             choose(rng, ["Labor", "Materials", "Equipment", "Traffic control", "Engineering", "Contingency"]),
                             money(rng, 500, 45000),
                             choose(rng, ["General fund", "Capital projects", "Streets fund", "Utility fund"])])
            blocks.append(TABLE(["Code", "Category", "Amount", "Fund"], rows))
            blocks.append(P(f"Line item group {section} covers phase {section} of {ent['project']} on {ent['street']}. Amounts are estimates for planning and do not authorize spending."))
        blocks.append(H("Appendix B: Correspondence"))
        for letter in range(1, 13):
            blocks.append(SUB(f"B.{letter} Letter from resident or vendor"))
            blocks.append(P(f"To the {body_name}: I am writing about {ent['project']} near {ent['address']}. Please consider the effect on {choose(rng, ['parking', 'driveway access', 'school traffic', 'drainage', 'noise', 'trees'])}. Thank you for your time."))
            blocks.append(SIG([choose(rng, [s["name"] for s in ctx["profile"]["staff"]]),
                               choose(rng, ["Resident", "Business owner", "Contractor", "Neighbor"])]))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix C: Supporting Tables"))
        for section in range(1, 23):
            rows = [[f"{section}-{r}", choose(rng, ["2024", "2025", "2026", "2027"]),
                     money(rng, 1000, 99000), choose(rng, ["Approved", "Pending", "Closed"])] for r in range(1, 49)]
            blocks.append(SUB(f"C.{section} Summary table {section}"))
            blocks.append(TABLE(["Ref", "Year", "Amount", "Status"], rows))
            blocks.append(P("These tables are provided for reference. Figures are unaudited."))
    if ctx["is_long"]:
        blocks.append(H("Appendix D: Project Detail Sheets"))
        for section in range(1, 15):
            rows = [[f"D-{section:02d}-{r:02d}", choose(rng, ["Design", "Right of way", "Utility", "Paving", "Inspection"]),
                     money(rng, 800, 88000), choose(rng, ["Complete", "In progress", "Planned"])] for r in range(1, 49)]
            blocks.append(SUB(f"D.{section} Detail sheet {section}"))
            blocks.append(TABLE(["Code", "Phase", "Estimate", "Status"], rows))
            blocks.append(P(f"Detail sheet {section} relates to {ent['project']} and is kept with the packet."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_ordinance(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    kind = ctx["kind"]
    if kind == "ordinance":
        number = ent["ordinance"]
        heading = f"Ordinance No. {number.split('-')[-1]}"
        subject = ent["ordinance_title"]
        ctx["refs"]["ordinance"] = number
        title = f"{heading}: {subject}"
        blocks = _head(ctx, title, number)
        sponsor = ent["sponsor"]
        if v == 1:
            blocks.append(H("Be It Ordained"))
            blocks.append(P(f"The governing body of the {ctx['town']} ordains: Section 1. {subject}."))
            blocks.append(P("Section 2. The effective date of this ordinance is the first day of the month following adoption."))
            blocks.append(P("Section 3. All prior ordinances or parts of ordinances in conflict are repealed to the extent of the conflict."))
            blocks.append(SIG([f"Introduced by {sponsor}", f"Clerk: {_clerk(ctx)}", f"Introduced: {ent['introduced']}"]))
        elif v == 2:
            blocks.append(TABLE(["Section", "Subject", "Action"], [
                ["1", "Purpose", "Adopted"],
                ["2", "Definitions", "Adopted"],
                ["3", "Fee schedule", "Adopted"],
                ["4", "Effective date", "Adopted"],
            ]))
            blocks.append(P(f"The ordinance was introduced on {ent['introduced']} by {sponsor}. A public hearing was held before adoption."))
            blocks.append(P(f"Summary: {subject}."))
        elif v == 3:
            blocks.append(SUB("Staff Summary"))
            blocks.append(P(f"This ordinance updates town rules. Sponsor: {sponsor}. The clerk has certified the text and the summary will be published in the local newspaper."))
            blocks.append(P(f"Fiscal impact: {choose(rng, ['minimal', 'estimated at ' + money(rng, 500, 25000) + ' per year', 'no new staff required'])}."))
            blocks.append(SUB("Text"))
            blocks.append(P(f"Section 1. {subject}. Section 2. This ordinance takes effect as provided by law."))
        elif v == 4:
            blocks.append(P("A public hearing was opened. No members of the public offered testimony. The hearing was closed."))
            blocks.append(P(f"The body then read the ordinance by title: {subject}."))
            blocks.append(P(f"On a motion by {sponsor}, seconded and carried, the ordinance was adopted."))
            blocks.append(SIG([f"Attest: {_clerk(ctx)}, Clerk", f"Date: {ctx['date_text'] or 'see record'}", f"Sponsor: {sponsor}"]))
        elif v == 5:
            blocks.append(H("Notice of Adoption"))
            blocks.append(P(f"Notice is given that the {ctx['town']} adopted Ordinance No. {number.split('-')[-1]} on {ctx['date_text'] or 'the recorded date'}."))
            blocks.append(P(subject + "."))
            blocks.append(P("The full text is on file in the clerk's office and available for inspection during regular business hours."))
            blocks.append(TABLE(["Item", "Value"], [["Number", number], ["Introduced", ent["introduced"]], ["Sponsor", sponsor]]))
        else:
            blocks.append(SUB("Proposed Text for First Reading"))
            blocks.append(P(f"Draft presented for introduction on {ent['introduced']}."))
            blocks.append(N("Short title: " + subject))
            blocks.append(N("Findings: the governing body finds that the change serves the public interest."))
            blocks.append(N("Enacting clause: the ordinance is hereby enacted."))
            blocks.append(N("Effective date: upon adoption and publication."))
            blocks.append(P(f"Sponsor: {sponsor}. Clerk: {_clerk(ctx)}."))
        blocks.append(META(f"Record reference: {number}"))
        return title, blocks
    # Resolution
    number = ent["number"]
    project = ent["project"]
    ctx["refs"].update({"resolution": number, "project": project})
    title = f"Resolution No. {number}"
    blocks = _head(ctx, title, number)
    if v == 1:
        blocks.append(H("Resolution"))
        blocks.append(P(f"WHEREAS, the {ctx['town']} has determined that {project} serves the public interest; and"))
        blocks.append(P(f"WHEREAS, the governing body desires to authorize the project and related actions; NOW THEREFORE BE IT RESOLVED that the {ctx['town']} authorizes {project} as described in the attached materials."))
        blocks.append(SIG([f"Adopted by the governing body on {ctx['date_text'] or 'the recorded date'}", f"Attest: {_clerk(ctx)}"]))
    elif v == 2:
        blocks.append(TABLE(["Field", "Value"], [
            ["Resolution", number],
            ["Subject", ent["title"]],
            ["Project", project],
            ["Date", ctx["date_text"] or "undated"],
            ["Action", "Adopted"],
        ]))
        blocks.append(P(f"The resolution relates to {project}. It was adopted after discussion and is effective on adoption."))
    elif v == 3:
        blocks.append(P(f"Motion: Approve Resolution {number.split('-')[-1]} authorizing {project}. Vote: {choose(rng, ['6-0', '5-0', '4-0', '3-0', 'unanimous'])}. Motion carried."))
        blocks.append(P("The clerk will forward a certified copy to the finance office and the project file."))
    elif v == 4:
        blocks.append(SUB("Summary"))
        blocks.append(P(f"The resolution authorizes staff to proceed with {project}. It does not appropriate new funds beyond the adopted budget."))
        blocks.append(P("A copy of the resolution and the staff report are attached to the project record."))
    elif v == 5:
        blocks.append(H("Certification"))
        blocks.append(P(f"I certify that the foregoing resolution number {number} was adopted by the governing body on {ctx['date_text'] or 'the recorded date'} and that the vote was recorded in the minutes."))
        blocks.append(SIG([f"{_clerk(ctx)}, Clerk", ctx["town"]]))
    else:
        blocks.append(P(f"The governing body considered Resolution {number.split('-')[-1]} regarding {ent['title'].lower()}."))
        blocks.append(B(f"Project: {project}"))
        blocks.append(B("Funding source: adopted budget"))
        blocks.append(B("Action requested: adoption"))
        blocks.append(P("Resolution adopted."))
    return title, blocks


def build_warrant(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    year = ctx["doc_date"].year
    kind_word = choose(rng, ["Annual Town Meeting", "Special Town Meeting"]) if ctx["kind"] == "town_meeting_warrant" else "Town Meeting"
    abbrev = "ATM" if kind_word.startswith("Annual") else "STM"
    title = f"Warrant for the {kind_word} {year}"
    ctx["refs"].update({"project": ent["project"], "address": ent["address"]})
    blocks = _head(ctx, title, f"{abbrev} {year}")
    articles = [
        (f"Report of the Finance Committee and action on the annual budget for fiscal year {year + 1}", ent["project"]),
        (f"Authorize the Selectboard to accept a grant for {ent['project']}", ent["project"]),
        (f"Transfer funds for road repairs on {ent['street']}", ent["project"]),
        (f"Authorize a conservation restriction for {ent['address']}", ent["address"]),
        (f"Amend the zoning bylaw regarding {ent['street']}", ent["address"]),
        ("Purchase a used plow truck for the Highway Department", ent["project"]),
    ]
    if v == 1:
        blocks.append(P(f"To either of the Constables of the {ctx['town']}, GREETINGS: You are hereby required to notify the inhabitants of said town to meet at the Town Hall on {ctx['date_text'] or 'the date set by the Selectboard'} at 7:00 p.m. to act on the following articles."))
        for i, (article, ref) in enumerate(articles, 1):
            blocks.append(H(f"Article {i}"))
            blocks.append(P(f"To see if the town will vote to {article.lower()}; or take any other action relative thereto. (Referred to {ref})"))
    elif v == 2:
        blocks.append(TABLE(["Article", "Summary", "Requested by"], [
            [str(i), article, choose(rng, ["Selectboard", "Finance Committee", "Highway Department", "Planning Board"])]
            for i, (article, _) in enumerate(articles, 1)
        ]))
        blocks.append(P("The Finance Committee will make its recommendations at the meeting. A copy of the warrant is posted at the post office and town office."))
    elif v == 3:
        blocks.append(SUB("Warrant Articles"))
        for i, (article, ref) in enumerate(articles, 1):
            blocks.append(B(f"Article {i}: {article}"))
        blocks.append(P(f"Given under our hands this day, the Selectboard of the {ctx['town']}. Any voter may request a written explanation of any article."))
    elif v == 4:
        blocks.append(P("At a duly called meeting, the Selectboard voted to insert the following articles in the warrant for the " + kind_word + "."))
        for i, (article, ref) in enumerate(articles[:4], 1):
            blocks.append(N(article))
        blocks.append(P(f"Article 5 concerns {ent['address']}. Article 6 concerns equipment replacement. The full text is on file with the Town Clerk."))
    elif v == 5:
        blocks.append(H("To the Inhabitants"))
        blocks.append(P(f"The {kind_word} will be held to transact the following business. Voters should bring this warrant. The moderator will preside."))
        blocks.append(P(f"Article 1: {articles[0][0]}."))
        blocks.append(P(f"Article 2: {articles[1][0]}."))
        blocks.append(P("Other articles appear in the posted warrant and on the town website."))
        blocks.append(TABLE(["Meeting", "Date", "Location"], [[abbrev, ctx["date_text"] or "TBD", "Town Hall"]]))
    else:
        blocks.append(SUB("Selectboard Warrant Summary"))
        blocks.append(P(f"Summary prepared for posting. Meeting type: {abbrev}. Town: {ctx['town']}."))
        blocks.append(P(f"Principal articles: {articles[0][0]}; {articles[1][0]}; and {articles[2][0]}."))
        blocks.append(P(f"Related files: project {ent['project']} and property at {ent['address']}."))
        blocks.append(META("Posted by the Selectboard and attested by the Town Clerk."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

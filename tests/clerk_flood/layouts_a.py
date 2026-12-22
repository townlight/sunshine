# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for agendas, minutes, packets, ordinances, resolutions and warrants."""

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
    choose,
    money,
    signature_block,
)
from layout_common import (
    append_long_packet,
    clerk_name,
    head,
    meeting_people,
    pad_blocks,
)
from prose import (
    AGENDA_ACTIONS,
    MEETING_ATTEND,
    MEETING_OPENERS,
    MOTION_PHRASES,
    PUBLIC_COMMENTS,
    PUBLIC_REPLIES,
    pick,
)
from stories import story_items


def _items(ctx: dict, limit: int = 4) -> list[dict]:
    return story_items(ctx["world"], ctx["doc_date"], ctx["rng"], limit=limit)


def _action(ctx: dict, item: dict) -> str:
    ent = ctx["ent"]
    vals = {
        "project": item.get("refs", {}).get("project", ent.get("project", "the project")),
        "permit": item.get("refs", {}).get("permit", ent.get("permit", "the permit")),
        "address": item.get("refs", {}).get("address", ent.get("address", "the property")),
        "case": item.get("refs", {}).get("case", ent.get("case", "the case")),
        "invoice": item.get("refs", {}).get("invoice", ent.get("invoice", "the invoice")),
        "vendor": item.get("refs", {}).get("vendor", ent.get("vendor", "the vendor")),
        "change_no": str(ctx["rng"].randrange(1, 6)),
    }
    return choose(ctx["rng"], AGENDA_ACTIONS).format(**vals)


def build_agenda(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    kind = ctx["kind"]
    is_council = kind == "council_agenda"
    is_select = kind == "selectboard_agenda"
    body_name = "City Council" if is_council else ("Selectboard" if is_select else ent["board"])
    title = ("City Council Regular Meeting Agenda" if is_council
             else ("Selectboard Meeting Agenda" if is_select else ent["board"] + " Meeting Agenda"))
    ctx["refs"].update({"project": ent.get("project", ""), "address": ent.get("address", ""),
                        "permit": ent.get("permit", ""), "vendor": ent.get("vendor", "")})
    blocks = head(ctx, title, "Agenda")
    items = _items(ctx, limit=6)
    _present, _absent, chair, members = meeting_people(ctx)
    meet = ent.get("meeting", {})
    date_text = ctx["date_text"] or ent.get("meeting_date", "")
    intro = (f"Notice is hereby given that the {body_name} will meet at {ctx['town']} "
             f"{'Council Chambers' if is_council else ent.get('room', 'Town Hall')} on {date_text}. "
             f"Presiding officer: {chair}. Members: {members}.")
    if v == 1:
        blocks.append(H("Notice of Meeting"))
        blocks.append(P(intro + f" The clerk has posted this agenda and a copy is available at the {ctx['dept']['name']} office."))
        blocks.append(P(f"Meeting start: {meet.get('start', date_text)}. Estimated end: {meet.get('end', date_text)}. "
                        f"Written comment may be sent to {ctx['dept'].get('email', '')} before noon on the meeting date."))
        blocks.append(H("Agenda Items"))
        for i, item in enumerate(items, 1):
            blocks.append(N(f"{item['title']} - {item['detail']}"))
        blocks.append(N(f"Public comment, three minutes per speaker, limited to matters within the body's jurisdiction on {date_text}."))
        blocks.append(N(f"Consent agenda: approval of the minutes of the prior meeting and receipt of the correspondence log for {ctx['short']}."))
        blocks.append(N(f"Adjournment. Times are estimated and items may be taken out of order by order of {chair}."))
    elif v == 2:
        blocks.append(H("Meeting Items"))
        blocks.append(P(intro + " The table below lists the order of business for the posted meeting."))
        rows = [[str(i), item["title"], item.get("refs", {}).get("address", ent.get("address", "")),
                 choose(rng, [chair, ent.get("staff_name", "Staff"), clerk_name(ctx)])]
                for i, item in enumerate(items, 1)]
        rows.append([str(len(rows) + 1), "Public comment", "Open microphone", chair])
        rows.append([str(len(rows) + 1), "Adjournment", "Motion to adjourn", chair])
        blocks.append(TABLE(["No.", "Item", "Location / reference", "Presented by"], rows))
        blocks.append(P(f"This agenda was posted at {ctx['town']} offices and on the town website on {date_text}. "
                        f"Accommodation requests should be made two business days in advance at {ctx['dept'].get('phone', '')}."))
        blocks.append(P(f"Members of the public may comment on each item when recognized by the chair, {chair}. "
                        f"Copies of the packet are available for inspection in the {ctx['dept']['name']} office."))
    elif v == 3:
        blocks.append(H("Notice of Meeting"))
        blocks.append(P(intro))
        blocks.append(P(f"The principal matters scheduled for {date_text} include {items[0]['title']} and {items[1]['title'] if len(items) > 1 else 'general business'}."))
        for item in items:
            blocks.append(B(f"{item['title']} - {item['detail']}"))
        blocks.append(B("Public comment, three minutes per speaker"))
        blocks.append(B("Consent agenda and approval of prior minutes"))
        blocks.append(B("Executive session notice, if needed, under the open meeting law"))
        blocks.append(B("Adjournment"))
        blocks.append(TABLE(["Action item", "Reference", "Contact"], [
            [items[0]["title"], items[0].get("refs", {}).get("project", ent.get("project", "")), ctx["dept"].get("email", "")],
            [items[1]["title"] if len(items) > 1 else "Department reports", items[1].get("refs", {}).get("permit", ent.get("permit", "")) if len(items) > 1 else "", ctx["dept"].get("phone", "")],
        ]))
        blocks.append(P(f"The {body_name} meets in public and keeps a record of its votes. Anyone needing an interpreter should call the office before {date_text}."))
    elif v == 4:
        blocks.append(H("Call to Order and Scheduled Business"))
        blocks.append(P(f"{chair} will call the meeting to order on {date_text}. Roll call will be taken for {members}. "
                        f"The clerk will note any member attending by remote means under the adopted policy."))
        for i, item in enumerate(items, 1):
            blocks.append(H(f"Item {i}. {item['title']}"))
            blocks.append(P(f"{item['detail']} Staff will present the scope, schedule and cost information for the item on {date_text}."))
            blocks.append(P(f"Action requested: the body may {_action(ctx, item)}. Background materials for this item are in the packet tab for {ctx['short']}."))
        blocks.append(H("Public Comment"))
        blocks.append(P(f"Members of the public may speak on any matter within the body's jurisdiction on {date_text}. "
                        f"Please state your name and address for the record. Comments are generally limited to three minutes."))
        blocks.append(P(f"Agenda prepared by {clerk_name(ctx)}, {ctx['dept']['name']}. Posted {date_text}."))
    elif v == 5:
        blocks.append(H("Pursuant to Open Meeting Notice"))
        blocks.append(P(f"Meeting date: {date_text}. Location: {ctx['town']} {ent.get('room', 'offices')}. Presiding: {chair}. Members: {members}."))
        blocks.append(SUB("Consent Agenda"))
        blocks.append(B(f"Approval of prior meeting minutes for {ctx['short']}"))
        blocks.append(B(f"Acceptance of the bid summary for {ent.get('project', 'the project')}"))
        blocks.append(B(f"Receipt of the correspondence log dated {date_text}"))
        blocks.append(SUB("Public Hearings"))
        for item in items[:2]:
            blocks.append(P(f"Hearing on {item['title']}: {item['detail']}"))
        blocks.append(SUB("New Business"))
        for item in items[2:]:
            blocks.append(B(item["title"] + " - " + item["detail"]))
        blocks.append(B(f"Contract discussion with {ent.get('vendor', 'the vendor')} about {ent.get('project', 'the project')}"))
        blocks.append(B(f"Records retention schedule update for {ctx['short']}"))
        blocks.append(SUB("Announcements"))
        blocks.append(P(f"The next regular meeting date will be announced at adjournment on {date_text}. "
                        f"Agenda questions may go to {ctx['dept'].get('email', '')}."))
    else:
        blocks.append(SUB("REVISED AGENDA"))
        blocks.append(P(f"Revision posted on {date_text} for the {body_name} meeting. The order of items has changed. "
                        f"Total estimated time: {choose(rng, ['45 minutes', '1 hour', '1 hour 30 minutes', '2 hours', '2 hours 30 minutes'])}."))
        rows = [["6:00", "Call to order and roll call", chair]]
        clock = 6
        for item in items[:4]:
            rows.append([f"{clock}:15", item["title"], item["detail"][:70]])
            clock += 1
        rows.append([f"{clock}:15", "Public comment", "3 minutes each"])
        rows.append([f"{clock}:35", "Consent agenda", "Minutes and correspondence"])
        rows.append([f"{clock}:50", "Adjournment", ""])
        blocks.append(TABLE(["Time", "Item", "Notes"], rows))
        blocks.append(P(f"Posted by {clerk_name(ctx)}, {ctx['dept']['name']}. Persons needing an interpreter should call {ctx['dept'].get('phone', '')} before the meeting on {date_text}."))
        blocks.append(P(f"Any resident may ask to be heard on an item listed for {date_text}; the chair, {chair}, will recognize speakers in order."))
    if ctx["profile"]["key"] == "small" and kind == "selectboard_agenda":
        pad_blocks(ctx, blocks, 6400)
    elif ctx["profile"]["key"] == "big":
        pad_blocks(ctx, blocks, 3000)
    blocks.append(META(f"DEPT {ctx['dept'].get('id', '')} | {ent.get('project', '')}"))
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
    ctx["refs"].update({"project": ent.get("project", ""), "address": ent.get("address", ""),
                        "permit": ent.get("permit", ""), "vendor": ent.get("vendor", "")})
    blocks = head(ctx, title, "Minutes")
    items = _items(ctx, limit=4)
    present, absent, chair, attendees = meeting_people(ctx)
    date_text = ctx["date_text"] or ent.get("meeting_date", "")
    time_open = choose(rng, ["6:02 p.m.", "6:05 p.m.", "7:00 p.m.", "7:03 p.m.", "5:32 p.m."])
    action_words = ["approve", "receive", "authorize", "refer", "adopt", "schedule", "accept"]

    def background(item: dict, idx: int) -> list[tuple]:
        refs = item.get("refs", {})
        ref_val = (refs.get("project") or refs.get("permit") or refs.get("case")
                   or refs.get("invoice") or refs.get("address") or ent.get("address", "the property"))
        out = []
        out.append(P(
            f"Item {idx}: {item['title']}. {item['detail']} The file reference for this matter is {ref_val}, "
            f"and the clerk confirmed that the materials were included in the packet posted for the meeting of {date_text}."
        ))
        out.append(P(
            f"Staff reviewed the history of {ref_val} on {date_text} and answered questions from {chair} and the other members about cost, "
            f"schedule and the effect on residents near {ent.get('street', 'the project area')}. "
            f"The body asked that any change be brought back in writing at a future meeting."
        ))
        return out

    def motion(item: dict, idx: int) -> tuple:
        mover = pick(rng, present)
        seconder = pick(rng, [m for m in present if m != mover] or present)
        n = len(present)
        vote = choose(rng, [f"{n}-0", f"{max(1, n - 1)}-0", "unanimous", f"{max(1, n - 1)}-1"])
        action = f"{choose(rng, action_words)} the item on {item['title'].lower()}"
        return P(choose(rng, MOTION_PHRASES).format(
            mover=mover, seconder=seconder, vote=vote, action=action
        ) + f" The vote was recorded on {date_text}.")

    def comment_block(num: int) -> list[tuple]:
        out = []
        for i in range(num):
            item = items[i % len(items)]
            text = choose(rng, PUBLIC_COMMENTS).format(
                street=ent.get("street", "Main Street"),
                project=ent.get("project", item.get("refs", {}).get("project", "the project")),
                address=ent.get("address", "the property"),
                case=ent.get("case", "the pending case"),
            )
            reply = choose(rng, PUBLIC_REPLIES)
            out.append(P(f"{text} {reply} The exchange was recorded in the minutes for {date_text}."))
        return out

    if v == 1:
        blocks.append(H("Call to Order"))
        blocks.append(P(choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get("room", "meeting room")) + " " +
                        choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=", ".join(absent)) + f" Meeting date: {date_text}."))
        blocks.append(H("Approval of Minutes"))
        blocks.append(P(f"On a motion duly made and seconded, the minutes of the prior meeting were approved as written for the record dated {date_text}."))
        for idx, item in enumerate(items, 1):
            blocks.append(H(f"Discussion: {item['title']}"))
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.append(H("Public Comment"))
        blocks.extend(comment_block(3))
        blocks.append(H("Other Business and Adjournment"))
        blocks.append(P(f"The body reviewed the correspondence log and routine department reports for {ctx['short']} on {date_text}. "
                        f"No additional action was taken on the outstanding items from {ent.get('street', 'the project area')}."))
        blocks.append(P(f"There being no further business, the meeting was adjourned at {choose(rng, ['7:48 p.m.', '8:12 p.m.', '8:35 p.m.', '9:04 p.m.'])}. Minutes prepared by {clerk_name(ctx)}."))
    elif v == 2:
        blocks.append(P(f"Meeting date: {date_text}. Presiding: {chair}. Location: {ctx['town']} {ent.get('room', 'meeting room')}."))
        blocks.append(P(choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=", ".join(absent))))
        blocks.append(H("Actions Taken"))
        rows = [["1", "Roll call", "Quorum confirmed", choose(rng, ["Unanimous", "4-0", "3-0"])],
                ["2", "Prior minutes", "Approved as written", "Unanimous"]]
        for i, item in enumerate(items, 3):
            rows.append([str(i), item["title"], f"Motion to {choose(rng, action_words)}", choose(rng, [f"{len(present)}-0", "Unanimous", f"{max(1, len(present) - 1)}-1"])])
        rows.append([str(len(rows) + 1), "Adjournment", "Motion carried", "Unanimous"])
        blocks.append(TABLE(["No.", "Item", "Action", "Vote"], rows))
        for idx, item in enumerate(items, 1):
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.append(H("Public Comment and Reports"))
        blocks.extend(comment_block(2))
        blocks.append(P(f"The clerk, {clerk_name(ctx)}, read the notice of the next meeting for {ctx['short']} and confirmed that the record of {date_text} was complete. "
                        f"Members present: {attendees}. The meeting adjourned at {choose(rng, ['8:05 p.m.', '8:22 p.m.', '8:55 p.m.', '9:18 p.m.'])}."))
    elif v == 3:
        blocks.append(P(f"The {body_name} met on {date_text} at the {ctx['town']} offices. {choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get('room', 'meeting room'))} "
                        f"{choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=', '.join(absent))}"))
        for idx, item in enumerate(items, 1):
            blocks.append(P(f"The body took up {item['title']}. {item['detail']} In the discussion on {date_text}, staff explained that the {ent.get('vendor', 'contractor')} "
                            f"had provided the updated schedule and that the file for {ent.get('address', 'the property')} was available for review."))
            blocks.extend(background(item, idx)[:1])
            blocks.append(motion(item, idx))
        blocks.extend(comment_block(3))
        blocks.append(P(f"The body asked staff to confirm the next steps on {items[0]['title']} before the meeting of {ctx['short']} scheduled later in the month."))
        blocks.append(P(f"The meeting adjourned at {choose(rng, ['7:55 p.m.', '8:14 p.m.', '8:40 p.m.', '9:02 p.m.'])}. Minutes recorded by {clerk_name(ctx)} on {date_text}."))
    elif v == 4:
        blocks.append(H("Roll Call"))
        blocks.append(P(choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get("room", "meeting room")) + " " +
                        choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=", ".join(absent)) + f" Date of record: {date_text}."))
        blocks.append(H("Public Comment"))
        blocks.extend(comment_block(2))
        blocks.append(H("Old Business"))
        blocks.append(P(f"The {body_name} returned to {ent.get('project', items[0]['title'])} on {ent.get('street', 'the project street')}. "
                        f"The engineer's estimate and bid documents were placed on file, and the clerk noted that {ent.get('vendor', 'the vendor')} had submitted the low bid. "
                        f"Discussion on {date_text} covered the schedule and the impact on parking near {ent.get('address', 'the site')}."))
        blocks.append(motion(items[0], 1))
        blocks.append(H("New Business"))
        for idx, item in enumerate(items[1:], 2):
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.append(H("Next Meeting"))
        blocks.append(P(f"The next meeting date was set at adjournment on {date_text}. The clerk will post the agenda for {ctx['short']} at the town office and online."))
        blocks.append(P(f"Meeting adjourned at {choose(rng, ['8:18 p.m.', '8:47 p.m.', '9:10 p.m.'])}. Minutes prepared by {clerk_name(ctx)}, {ctx['dept']['name']}."))
    elif v == 5:
        blocks.append(SUB("Record of Proceedings"))
        blocks.append(META(f"Presiding: {chair}  |  Clerk: {clerk_name(ctx)}  |  Members: {attendees}  |  Date: {date_text}"))
        rows = []
        for i, item in enumerate(items):
            rows.append([choose(rng, ["6:02", "6:14", "6:35", "6:58", "7:20", "7:44"]),
                         item["title"], choose(rng, ["Discussed", "Motion carried", "Referred to staff", "Filed", "Approved"]),
                         choose(rng, [f"{len(present)}-0", "Unanimous", f"{max(1, len(present) - 1)}-1", "No action"])])
        rows.append(["8:10", "Adjournment", "Motion carried", "Unanimous"])
        blocks.append(TABLE(["Time", "Subject", "Result", "Vote"], rows))
        blocks.append(P(f"Staff from {ctx['dept']['name']} presented the status of {ent.get('project', items[0]['title'])} and answered questions about {ent.get('address', 'the property')} on {date_text}."))
        for idx, item in enumerate(items[:3], 1):
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.extend(comment_block(2))
        blocks.append(P(f"The meeting record for {date_text} was approved as read. Adjournment at {choose(rng, ['8:10 p.m.', '8:34 p.m.', '8:58 p.m.'])}."))
    else:
        blocks.append(H("Summary"))
        blocks.append(B(f"Date: {date_text or 'undated'}"))
        blocks.append(B(f"Presiding: {chair}"))
        blocks.append(B(f"Members: {attendees}"))
        blocks.append(B(f"Absent: {', '.join(absent)}"))
        blocks.append(H("Decisions"))
        for idx, item in enumerate(items, 1):
            blocks.append(P(f"{idx}. {item['title']}: {item['detail']} The body voted on {date_text} to {_action(ctx, item)}."))
        blocks.append(H("Other Business"))
        blocks.append(P(f"Met with {ent.get('vendor', 'the contractor')} about costs for {ent.get('project', 'the project')}. "
                        f"The body asked for a written quote at the next meeting and referred the file for {ent.get('address', 'the site')} to staff."))
        blocks.extend(comment_block(2))
        blocks.append(P(f"Meeting adjourned at {choose(rng, ['8:08 p.m.', '8:30 p.m.', '9:05 p.m.'])}. Minutes prepared by {clerk_name(ctx)} on {date_text}."))
    pad_blocks(ctx, blocks, 6400)
    blocks.append(SIG([f"Minutes prepared by {clerk_name(ctx)}, {ctx['dept']['name']}", ctx["town"]]))
    return title, blocks


def build_packet(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    is_council = ctx["kind"] == "council_packet"
    body_name = "City Council" if is_council else ent["board"]
    title = f"{body_name} Meeting Packet"
    ctx["refs"].update({"project": ent.get("project", ""), "address": ent.get("address", ""),
                        "permit": ent.get("permit", ""), "vendor": ent.get("vendor", "")})
    blocks = head(ctx, title, "PACKET")
    items = _items(ctx, limit=4)
    _present, absent, chair, members = meeting_people(ctx)
    date_text = ctx["date_text"] or ent.get("meeting_date", "")
    blocks.append(P(f"Packet for the {body_name} meeting of {date_text} at the {ctx['town']} {ent.get('room', 'meeting room')}. "
                    f"Prepared by the {ctx['dept']['name']} for the members and the public record."))
    blocks.append(H("Item 1: Call to Order and Roll Call"))
    blocks.append(P(f"Presiding officer for the {body_name} meeting of {date_text}: {chair}. Members: {members}. Absent: {', '.join(absent)}. "
                    f"The clerk will note any remote attendance under the policy adopted for {ctx['short']} on {date_text}."))
    blocks.append(H("Item 2: Minutes Approval"))
    if v == 1:
        blocks.append(P(f"The draft minutes of the previous meeting are appended for approval on {date_text}. Staff recommends approval as written."))
        blocks.append(TABLE(["Motion", "Recommended", "Note"], [["Approve minutes", "Yes", "No changes requested"]]))
    elif v == 2:
        blocks.append(P(f"Minutes were distributed in advance for the meeting of {date_text}. Two corrections were received from the clerk and are noted on the attachment sheet."))
    elif v == 3:
        blocks.append(P(f"No corrections were received before the packet deadline for {date_text}. The clerk will read the summary of actions at the meeting."))
    elif v == 4:
        blocks.append(P(f"Draft minutes follow for the session of {date_text}. Approval is requested subject to any floor amendments offered at the table."))
    elif v == 5:
        blocks.append(P(f"Minutes are presented for the record only on {date_text}. No action is scheduled and the clerk will file the signed copy after the meeting."))
    else:
        blocks.append(P(f"Approval of the prior minutes is on the consent agenda for {date_text}, together with the correspondence log."))
    for idx, item in enumerate(items, 3):
        blocks.append(H(f"Item {idx}: {item['title']}"))
        detail = item["detail"]
        if v in (1, 6):
            blocks.append(P(f"Background: {detail} The project file for {ent.get('project', item['title'])} on {ent.get('street', 'the project street')} "
                            f"includes the design notes, the cost sheet and the correspondence from {ent.get('vendor', 'the contractor')}."))
            blocks.append(TABLE(["Element", "Detail"], [
                ["Item", item["title"]],
                ["Location", ent.get("address", ent.get("street", ""))],
                ["Reference", ent.get("permit", ent.get("project_id", ent.get("case", "")))],
                ["Contractor contact", ent.get("vendor", "")],
                ["Estimate", money(rng, 45000, 850000)],
            ]))
            blocks.append(P(f"Fiscal note for {date_text}: funds are available in the adopted capital fund for {item['title']}. "
                            f"No additional appropriation is requested at this meeting; the finance office will encumber the amount after the vote."))
        elif v == 2:
            blocks.append(P(f"The engineer's report for {item['title']} is summarized below for the meeting of {date_text}. "
                            f"A resident near {ent.get('address', 'the site')} submitted a comment about access during construction and the comment is attached."))
            blocks.append(B(f"Scope: {detail}"))
            blocks.append(B("Schedule: construction start in the fall and substantial completion in the spring, weather permitting"))
            blocks.append(B(f"Cost: see the attached engineer's estimate for {ent.get('project', item['title'])}"))
            blocks.append(B(f"Correspondence: email from {ent.get('vendor', 'the contractor')} dated before {date_text}"))
            blocks.append(P(f"Staff recommends that the body receive the report on {date_text} and approve the advertisement for bids."))
            blocks.append(P(f"The bid documents will be posted after the vote and a copy will be placed in the office file for {ctx['short']}."))
        elif v == 3:
            blocks.append(P(f"Staff requests approval of a resolution authorizing {item['title']} on {date_text}. "
                            f"The full cost estimate and bid summary are included as attachments to this packet."))
            blocks.append(P(f"The low bidder for {ent.get('project', item['title'])} is expected to be {ent.get('vendor', 'the vendor')}, "
                            f"subject to confirmation of the bid bond and insurance certificate."))
            blocks.append(SUB("Attachments"))
            blocks.append(N("Engineer's cost estimate and quantity sheet"))
            blocks.append(N("Bid tabulation and addenda acknowledgments"))
            blocks.append(N("Site photographs and location map"))
            blocks.append(N("Public comment summary and correspondence log"))
        elif v == 4:
            blocks.append(P(f"This item asks the body on {date_text} to review the proposed change order for {item['title']}. "
                            f"The change adds utility relocation near {ent.get('address', 'the site')} and extends the schedule by three weeks."))
            blocks.append(TABLE(["Change", "Cost", "Schedule", "Reference"], [
                ["Utility relocation near " + ent.get("street", "the project"), money(rng, 8000, 45000), "+2 weeks", ent.get("permit", "PRJ")],
                ["Traffic control and signs", money(rng, 1500, 12000), "+1 week", ent.get("project_id", "PRJ")],
                ["Erosion control and restoration", money(rng, 900, 9500), "+3 days", ent.get("address", "site")],
            ]))
            blocks.append(P(f"Staff recommends approval of the change order on {date_text} and transfer of the contingency amount within the adopted budget."))
        else:
            blocks.append(P(f"A presentation on {item['title']} will be given on {date_text}. {detail}"))
            blocks.append(P(f"The packet tab includes the previous minutes, the financial summary and the letter from {ent.get('vendor', 'the contractor')} about material pricing. "
                            f"Questions may be directed to {ctx['dept'].get('email', '')}."))
        if len(blocks) > 0:
            blocks.append(P(f"Staff contact for Item {idx} on {date_text}: {ent.get('staff_name', ctx['dept'].get('officer', 'staff'))}, {ctx['dept']['name']}. "
                            f"Written comments received before the meeting will be added to the packet supplement."))
    blocks.append(H("Appendix: Correspondence and Public Comment"))
    for i in range(1, 5):
        blocks.append(P(f"Letter {i} for the packet of {date_text}: a resident near {ent.get('address', 'the site')} wrote about "
                        f"{choose(rng, ['parking', 'driveway access', 'school traffic', 'drainage', 'noise', 'trees'])} during {ent.get('project', 'the project')}. "
                        f"{choose(rng, PUBLIC_REPLIES)}"))
    pad_blocks(ctx, blocks, 6400)
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    if ctx["is_long"]:
        blocks.extend(append_long_packet(ctx))
    return title, blocks


def build_ordinance(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    kind = ctx["kind"]
    date_text = ctx["date_text"] or ent.get("introduced") or ent.get("date", "")
    if kind == "ordinance":
        number = ent["ordinance"]
        heading = f"Ordinance No. {number.split('-')[-1]}"
        subject = ent["ordinance_title"]
        ctx["refs"]["ordinance"] = number
        title = f"{heading}: {subject}"
        blocks = head(ctx, title, number)
        sponsor = ent["sponsor"]
        date_text = ctx["date_text"] or ent["introduced"]
        if v == 1:
            blocks.append(H("Be It Ordained"))
            blocks.append(P(f"The governing body of the {ctx['town']} ordains: Section 1. {subject}. "
                            f"This ordinance was introduced on {ent['introduced']} by {sponsor} and referred to the clerk for publication."))
            blocks.append(P("Section 2. The effective date of this ordinance is the first day of the month following adoption and publication, "
                            "unless a later date is stated in the motion adopted by the governing body."))
            blocks.append(P("Section 3. All prior ordinances or parts of ordinances in conflict are repealed to the extent of the conflict."))
            blocks.append(P(f"Section 4. The clerk shall keep the signed copy in the ordinance book for {ctx['short']} and shall send a copy to each department named in the ordinance."))
            blocks.append(SIG([f"Introduced by {sponsor}", f"Clerk: {clerk_name(ctx)}", f"Introduced: {ent['introduced']}"]))
        elif v == 2:
            blocks.append(TABLE(["Section", "Subject", "Action"], [
                ["1", "Purpose and findings", "Adopted"],
                ["2", "Definitions", "Adopted"],
                ["3", "Standards and fee schedule", "Adopted"],
                ["4", "Enforcement and appeals", "Adopted"],
                ["5", "Effective date", "Adopted"],
            ]))
            blocks.append(P(f"The ordinance was introduced on {ent['introduced']} by {sponsor}. A public hearing was held before adoption and no written objection was received after notice was posted."))
            blocks.append(P(f"Summary: {subject}. The clerk certified the text on {date_text} and the summary was published in the local newspaper of record for {ctx['short']}."))
            blocks.append(P(f"Fiscal impact: {choose(rng, ['minimal', 'estimated at ' + money(rng, 500, 25000) + ' per year', 'no new staff required'])}. "
                            "The finance office reviewed the estimate before the first reading."))
        elif v == 3:
            blocks.append(SUB("Staff Summary"))
            blocks.append(P(f"This ordinance updates town rules for {ctx['short']}. Sponsor: {sponsor}. The clerk has certified the text and the summary will be published in the local newspaper."))
            blocks.append(P(f"Fiscal impact: {choose(rng, ['minimal', 'estimated at ' + money(rng, 500, 25000) + ' per year', 'no new staff required'])}. "
                            f"The ordinance was assigned number {number} on {date_text}."))
            blocks.append(SUB("Text"))
            blocks.append(P(f"Section 1 of Ordinance No. {number.split('-')[-1]} ({date_text}): {subject}. The governing body finds that the change serves the public health, safety and welfare of the residents of {ctx['town']}."))
            blocks.append(P("Section 2. This ordinance takes effect as provided by law. The clerk shall publish notice of adoption within ten days."))
            blocks.append(P(f"Section 3. The several departments shall carry out the ordinance under the direction of the {choose(rng, ['city manager', 'governing body'])}."))
        elif v == 4:
            blocks.append(P(f"A public hearing was opened on {date_text}. {choose(rng, ['No members of the public offered testimony.', 'Two residents spoke in favor and one asked about the fee.', 'The owner of the property affected asked for a delay and the body took the comment under advisement.'])} The hearing was closed."))
            blocks.append(P(f"The body then read the ordinance by title: {subject}."))
            blocks.append(P(f"On a motion by {sponsor}, seconded and carried, the ordinance was adopted on {date_text} by a vote of {choose(rng, ['6-0', '5-0', '4-0', '3-0'])}."))
            blocks.append(SIG([f"Attest: {clerk_name(ctx)}, Clerk", f"Date: {date_text or 'see record'}", f"Sponsor: {sponsor}"]))
        elif v == 5:
            blocks.append(H("Notice of Adoption"))
            blocks.append(P(f"Notice is given that the {ctx['town']} adopted Ordinance No. {number.split('-')[-1]} on {date_text or 'the recorded date'}."))
            blocks.append(P(subject + ". The full text is on file in the clerk's office and available for inspection during regular business hours."))
            blocks.append(TABLE(["Item", "Value"], [["Number", number], ["Introduced", ent["introduced"]], ["Sponsor", sponsor], ["Subject", subject]]))
            blocks.append(P(f"A copy of the adopted ordinance was sent to the {ctx['dept']['name']} and placed in the ordinance book for {ctx['short']}."))
        else:
            blocks.append(SUB("Proposed Text for First Reading"))
            blocks.append(P(f"Draft presented for introduction on {ent['introduced']} by {sponsor}."))
            blocks.append(N("Short title: " + subject))
            blocks.append(N(f"Findings: the governing body finds that the change serves the public interest in {ctx['short']}."))
            blocks.append(N("Enacting clause: the ordinance is hereby enacted."))
            blocks.append(N(f"Effective date: upon adoption and publication; recorded on {date_text}."))
            blocks.append(P(f"Sponsor: {sponsor}. Clerk: {clerk_name(ctx)}. Any resident may request a copy of the draft before the hearing."))
        blocks.append(META(f"Record reference: {number}"))
        pad_blocks(ctx, blocks, 3200)
        return title, blocks
    number = ent["resolution"]
    project = ent["project"]
    ctx["refs"].update({"resolution": number, "project": project})
    title = f"Resolution No. {number}"
    blocks = head(ctx, title, number)
    if v == 1:
        blocks.append(H("Resolution"))
        blocks.append(P(f"WHEREAS, the {ctx['town']} has determined that {project} serves the public interest; and"))
        blocks.append(P(f"WHEREAS, the governing body desires to authorize the project and related actions; NOW THEREFORE BE IT RESOLVED that the {ctx['town']} authorizes {project} as described in the attached materials. Adopted under Resolution {number} dated {date_text or ent.get('date', '')}."))
        blocks.append(P(f"The resolution was adopted on {date_text or ent.get('date', '')} and the clerk was directed to send a certified copy to the finance office."))
        blocks.append(SIG([f"Adopted by the governing body on {date_text or 'the recorded date'}", f"Attest: {clerk_name(ctx)}"]))
    elif v == 2:
        blocks.append(TABLE(["Field", "Value"], [
            ["Resolution", number], ["Subject", ent["title"]], ["Project", project],
            ["Date", date_text or "undated"], ["Action", "Adopted"],
        ]))
        blocks.append(P(f"The resolution relates to {project}. It was adopted after discussion and is effective on adoption on {date_text or ent.get('date', '')}."))
        blocks.append(P(f"The project file for {project} will include this resolution together with the staff report and the cost estimate."))
    elif v == 3:
        blocks.append(P(f"Motion: Approve Resolution {number.split('-')[-1]} authorizing {project}. Vote: {choose(rng, ['6-0', '5-0', '4-0', '3-0', 'unanimous'])}. Motion carried."))
        blocks.append(P(f"The clerk will forward a certified copy to the finance office and the project file for {project} on {date_text or ent.get('date', '')}."))
        blocks.append(P(f"Staff noted that the resolution does not change the scope of work approved in the budget for {project} and that the contract remains subject to review."))
    elif v == 4:
        blocks.append(SUB("Summary"))
        blocks.append(P(f"The resolution authorizes staff to proceed with {project}. It does not appropriate new funds beyond the adopted budget."))
        blocks.append(P(f"A copy of the resolution and the staff report are attached to the project record for {project}. The action was recorded on {date_text or ent.get('date', '')}."))
    elif v == 5:
        blocks.append(H("Certification"))
        blocks.append(P(f"I certify that the foregoing resolution number {number} was adopted by the governing body on {date_text or ent.get('date', 'the recorded date')} and that the vote was recorded in the minutes."))
        blocks.append(P(f"The resolution concerns {project}. The clerk's file for {ctx['short']} contains the signed copy and the notice sent to the project manager."))
        blocks.append(SIG([f"{clerk_name(ctx)}, Clerk", ctx["town"]]))
    else:
        blocks.append(P(f"The governing body considered Resolution {number.split('-')[-1]} regarding {ent['title'].lower()} on {date_text or ent.get('date', '')}."))
        blocks.append(B(f"Project: {project}"))
        blocks.append(B("Funding source: adopted budget"))
        blocks.append(B("Action requested: adoption"))
        blocks.append(B(f"Reference: {number}"))
        blocks.append(P(f"Resolution adopted. The clerk will file the signed copy with the project record for {project}."))
    pad_blocks(ctx, blocks, 3600)
    return title, blocks


def build_warrant(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    year = ctx["doc_date"].year
    kind_word = choose(rng, ["Annual Town Meeting", "Special Town Meeting"]) if ctx["kind"] == "town_meeting_warrant" else "Town Meeting"
    abbrev = "ATM" if kind_word.startswith("Annual") else "STM"
    title = f"Warrant for the {kind_word} {year}"
    ctx["refs"].update({"project": ent.get("project", ""), "address": ent.get("address", "")})
    blocks = head(ctx, title, f"{abbrev} {year}")
    items = _items(ctx, limit=5)
    date_text = ctx["date_text"] or f"{year}-05-06"
    articles = []
    for item in items:
        articles.append((item["title"], item["detail"], item.get("refs", {})))
    articles.extend([
        (f"Report of the Finance Committee and action on the annual budget for fiscal year {year + 1}, including the school and highway accounts", "Finance Committee", {}),
        (f"Authorize the Selectboard to accept a grant for {ent.get('project', 'town road work')} and to sign the related agreements", "Selectboard", {"project": ent.get("project", "")}),
        (f"Transfer funds for road repairs on {ent.get('street', 'Quarry Road')} and for culvert cleaning", "Highway Department", {"street": ent.get("street", "")}),
        (f"Authorize a conservation restriction for {ent.get('address', 'the open land parcel')}", "Conservation Commission", {"address": ent.get("address", "")}),
        (f"Amend the zoning bylaw regarding setbacks and accessory structures near {ent.get('street', 'Mill Street')}", "Planning Board", {}),
        ("Purchase a used plow truck for the Highway Department and authorize a trade-in of the old unit", "Highway Department", {}),
    ])
    if v == 1:
        blocks.append(P(f"To either of the Constables of the {ctx['town']}, GREETINGS: You are hereby required to notify the inhabitants of said town to meet at the Town Hall on {date_text} at 7:00 p.m. to act on the following articles."))
        for i, (article, detail, refs) in enumerate(articles, 1):
            blocks.append(H(f"Article {i}"))
            blocks.append(P(f"To see if the town will vote to {article.lower()}; or take any other action relative thereto. {detail} "
                            f"The Finance Committee will report its recommendation on Article {i} before the vote at the meeting on {date_text}."))
    elif v == 2:
        blocks.append(P(f"The {kind_word} for {ctx['town']} will be held on {date_text}. The warrant was posted at the post office and the town office and mailed to the constable for service."))
        blocks.append(TABLE(["Article", "Summary", "Requested by"], [
            [str(i), article, choose(rng, ["Selectboard", "Finance Committee", "Highway Department", "Planning Board", "Conservation Commission"])]
            for i, (article, _, _) in enumerate(articles, 1)
        ]))
        blocks.append(P(f"The Finance Committee will make its recommendations at the meeting on {date_text}. A copy of the warrant and the committee report is posted at the town office."))
        blocks.append(P("Voters should bring this warrant. The moderator will preside and the clerk will record the votes for each article in the minutes."))
    elif v == 3:
        blocks.append(SUB("Warrant Articles"))
        for i, (article, detail, _) in enumerate(articles, 1):
            blocks.append(B(f"Article {i}: {article}. {detail}"))
        blocks.append(P(f"Given under our hands this day, the Selectboard of the {ctx['town']}. Any voter may request a written explanation of any article before the meeting on {date_text}."))
        blocks.append(P(f"Articles affecting {ent.get('address', 'town property')} are referred to the Selectboard and the town counsel for review before the vote on {date_text}."))
    elif v == 4:
        blocks.append(P(f"At a duly called meeting, the Selectboard voted to insert the following articles in the warrant for the {kind_word} to be held on {date_text}."))
        for i, (article, detail, _) in enumerate(articles[:5], 1):
            blocks.append(N(f"Article {i}: {article}. {detail}"))
        blocks.append(P(f"Article 6 concerns the property at {ent.get('address', 'the town parcel')}. Article 7 concerns equipment replacement for the Highway Department. "
                        f"The full text is on file with the Town Clerk and posted on the town website for the meeting of {date_text}."))
    elif v == 5:
        blocks.append(H("To the Inhabitants"))
        blocks.append(P(f"The {kind_word} will be held on {date_text} to transact the business in this warrant. Voters should bring this warrant. The moderator will preside and the clerk will keep the record."))
        blocks.append(P(f"Article 1: {articles[0][0]}. {articles[0][1]}"))
        blocks.append(P(f"Article 2: {articles[1][0]}. {articles[1][1]}"))
        blocks.append(P(f"Other articles appear in the posted warrant and on the town website. The Finance Committee report will be distributed at the meeting on {date_text}."))
        blocks.append(TABLE(["Meeting", "Date", "Location", "Moderator"], [[abbrev, date_text, "Town Hall", "Moderator"] ]))
    else:
        blocks.append(SUB("Selectboard Warrant Summary"))
        blocks.append(P(f"Summary prepared for posting. Meeting type: {abbrev}. Town: {ctx['town']}. Meeting date: {date_text}."))
        blocks.append(P(f"Principal articles: {articles[0][0]}; {articles[1][0]}; and {articles[2][0]}. Each article appears in full in the posted warrant."))
        blocks.append(P(f"Related files: project {ent.get('project', 'road work')} and property at {ent.get('address', 'the town parcel')}. "
                        f"Voters may ask the clerk for a copy of any article before the meeting on {date_text}."))
        blocks.append(META("Posted by the Selectboard and attested by the Town Clerk."))
    pad_blocks(ctx, blocks, 6400)
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

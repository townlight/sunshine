# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for minutes, ordinances, resolutions and warrants."""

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
from layout_common import clerk_name, head, meeting_people, varied_note
from layouts_meeting import _action, _item_pair, _items, _phrase
from prose import (
    MEETING_ATTEND,
    MEETING_OPENERS,
    MOTION_PHRASES,
    PUBLIC_COMMENTS,
    PUBLIC_REPLIES,
    pick,
)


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
            f"Item {idx}: {item['title']}. {item.get('detail', '')} {_phrase(rng, [
                'The clerk confirmed the materials were included in the posted packet.',
                'Staff summarized the file and answered questions from the members.',
                'The body reviewed the written report and the attached exhibits.',
                'The department head presented the schedule and the cost estimate.',
                'The members discussed the request and asked for the supporting figures.',
            ])} {item.get('debate', '')}"
        ))
        out.append(P(
            f"{_phrase(rng, ['Staff reviewed the history of', 'The body examined the record for', 'The department walked through the file for', 'Members considered the background on'])} {ref_val} "
            f"for {item['title'].lower()} "
            f"{_phrase(rng, ['and answered questions about cost, schedule and local effects', 'and explained the next steps in the schedule', 'and reviewed the notices sent to residents', 'and discussed the effect on nearby streets'])}. "
            f"{_phrase(rng, ['The body asked that any change be brought back in writing.', 'No member objected to the proposed order of action.', 'The chair called for a motion after the discussion closed.', 'Staff agreed to provide a written update at the next meeting.'])} "
            + varied_note(rng)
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
        ) + f" {_phrase(rng, ['The vote was recorded on the roll call sheet.', 'The clerk entered the result in the minutes.', 'The motion carried and the clerk noted the vote.', 'The action was recorded for the file.'])}"
          + f" {item.get('debate', '')[:90]}")

    def comment_block(num: int) -> list[tuple]:
        out = []
        for i in range(num):
            item = items[i % len(items)]
            text = choose(rng, PUBLIC_COMMENTS).format(
                street=ent.get("street", "Main Street"),
                project=ent.get("project", item.get("refs", {}).get("project", "the project")),
                address=ent.get("address", "the property"),
                case=ent.get("case", "the pending case"),
            ) + " " + _phrase(rng, [
                f"The comment related to the agenda item '{item['title']}'.",
                f"Staff responded with the status of the item '{item['title']}'.",
                f"The chair asked how the item '{item['title']}' would affect the neighborhood.",
                f"The body noted the comment on the item '{item['title']}' for the file.",
            ])
            reply = choose(rng, PUBLIC_REPLIES)
            out.append(P(f"{text} {reply} {_phrase(rng, ['The exchange was recorded in the minutes.', 'The clerk noted the speaker and the subject.', 'The comment is summarized in the record.', 'The chair thanked the speaker and moved on.'])}"))
        return out

    if v == 1:
        blocks.append(H("Call to Order"))
        blocks.append(P(choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get("room", "meeting room")) + " " +
                        choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=", ".join(absent)) + f" Meeting date: {date_text}."))
        blocks.append(H("Approval of Minutes"))
        blocks.append(P(f"On a motion duly made and seconded, the minutes of the prior meeting were approved as written for the record dated {date_text}. "
                        + _phrase(rng, ["No corrections were offered.", "The clerk noted one spelling correction.", "The body accepted the record as circulated.", "The vote was unanimous.", "The chair asked that the roll call be corrected.", "A member asked for a name to be spelled out in the record."])
                        + " " + _phrase(rng, ["The clerk entered the approval in the journal.", "A copy was placed with the meeting file.", "The record was signed by the presiding officer.", "The body moved to the next agenda item."])
                        + " " + varied_note(rng)))
        for idx, item in enumerate(items, 1):
            blocks.append(H(f"Discussion: {item['title']}"))
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.append(H("Public Comment"))
        blocks.extend(comment_block(3))
        blocks.append(H("Other Business and Adjournment"))
        blocks.append(P(f"The body reviewed the correspondence log and routine department reports for {ctx['short']} on {date_text}. "
                        f"{_phrase(rng, ['No additional action was taken on the outstanding items.', 'Staff will follow up on the remaining questions in writing.', 'The clerk filed the reports with the meeting record.', 'Members asked for copies of the latest correspondence.'])} "
                        + _phrase(rng, ["The next regular meeting date was noted.", "Committee assignments remain unchanged.", "The body received the monthly department summaries.", "No new business was added to the agenda."])))
        blocks.append(P(f"There being no further business, the meeting was adjourned at {choose(rng, ['7:48 p.m.', '8:12 p.m.', '8:35 p.m.', '9:04 p.m.'])}. Minutes prepared by {clerk_name(ctx)}. "
                        + _phrase(rng, [f"The record covers {items[-1]['title'].lower()} and the other business.", f"The last item discussed was {items[-1]['title'].lower()}.", f"The clerk closed the file for {items[-1]['title'].lower()}.", f"A copy will be posted after approval; the final item was {items[-1]['title'].lower()}."])))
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
                        f"Members present: {attendees}. The meeting adjourned at {choose(rng, ['8:05 p.m.', '8:22 p.m.', '8:55 p.m.', '9:18 p.m.'])}. "
                        + _phrase(rng, ["The clerk will post the draft minutes after review.", "No further business came before the body.", "The record was signed by the presiding officer.", "The correspondence log was filed with the minutes."]) + " " + _item_pair(items) + " " + varied_note(rng)))
    elif v == 3:
        blocks.append(P(f"The {body_name} met on {date_text} at the {ctx['town']} offices. {choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get('room', 'meeting room'))} "
                        f"{choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=', '.join(absent))}"))
        for idx, item in enumerate(items, 1):
            blocks.append(P(f"The body took up {item['title']}. {item['detail']} In the discussion on {date_text}, staff explained that the {ent.get('vendor', 'contractor')} "
                            f"had provided the updated schedule and that the file for {ent.get('address', 'the property')} was available for review."))
            blocks.extend(background(item, idx)[:1])
            blocks.append(motion(item, idx))
        blocks.extend(comment_block(3))
        blocks.append(P(f"The body asked staff to confirm the next steps on {items[0]['title']} before the meeting of {ctx['short']} scheduled later in the month. "
                        + _phrase(rng, ["Staff agreed to send a written update.", "The chair asked for the timeline in the next packet.", "Members requested a copy of the revised schedule.", "The clerk noted the follow-up for the file."]) + " " + _item_pair(items) + " " + varied_note(rng)))
        blocks.append(P(f"The meeting adjourned at {choose(rng, ['7:55 p.m.', '8:14 p.m.', '8:40 p.m.', '9:02 p.m.'])}. Minutes recorded by {clerk_name(ctx)} on {date_text}. "
                        + _item_pair(items) + " " + _phrase(rng, ["The record was reviewed before posting.", "A copy was sent to the department head.", "The draft was placed with the meeting file.", "The clerk corrected the roll call entry."]) + " " + varied_note(rng)))
    elif v == 4:
        blocks.append(H("Roll Call"))
        blocks.append(P(choose(rng, MEETING_OPENERS).format(time=time_open, chair=chair, room=ent.get("room", "meeting room")) + " " +
                        choose(rng, MEETING_ATTEND).format(attendees=attendees, absent=", ".join(absent)) + f" Date of record: {date_text}."))
        blocks.append(H("Public Comment"))
        blocks.extend(comment_block(2))
        blocks.append(H("Old Business"))
        blocks.append(P(f"The {body_name} returned to {ent.get('project', items[0]['title'])} on {ent.get('street', 'the project street')}. "
                        f"{_phrase(rng, ['The engineer placed the estimate and bid documents on file.', 'Staff summarized the bid tabulation and the engineer estimate.', 'The clerk read the bid opening summary into the record.', 'The department reviewed the construction schedule and the cost sheet.'])} "
                        f"{_phrase(rng, ['The body discussed parking and access near the site.', 'Members asked about the effect on nearby driveways.', 'Staff answered questions about the project schedule.', 'The chair asked for a written update on the work.'])} "
                        + _item_pair(items) + " " + varied_note(rng)))
        blocks.append(motion(items[0], 1))
        blocks.append(H("New Business"))
        for idx, item in enumerate(items[1:], 2):
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.append(H("Next Meeting"))
        blocks.append(P(f"The next meeting date was set at adjournment on {date_text}. The clerk will post the agenda for {ctx['short']} at the town office and online. "
                        + _item_pair(items) + " " + _phrase(rng, ["Members were asked to submit agenda items by the prior Friday.", "The clerk will email the packet to members.", "The next meeting will be held in the same room.", "Notice will be posted at least forty-eight hours ahead."]) + " " + varied_note(rng)))
        blocks.append(P(f"Meeting adjourned at {choose(rng, ['8:18 p.m.', '8:47 p.m.', '9:10 p.m.'])}. Minutes prepared by {clerk_name(ctx)}, {ctx['dept']['name']}. "
                        + _phrase(rng, ["The draft will be presented for approval.", "The clerk will correct the attendance record.", "A copy was sent to the board chair.", "The file is held with the meeting packet."])))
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
        blocks.append(P(f"Staff from {ctx['dept']['name']} presented the status of {ent.get('project', items[0]['title'])} and answered questions about {ent.get('address', 'the property')} on {date_text}. "
                        + _phrase(rng, ["The body reviewed the schedule and the cost estimate.", "Members asked about the remaining work items.", "The department answered questions about the permit file.", "The chair noted the next report date."]) + " " + _phrase(rng, [
                            f"The report concerned {items[0]['title'].lower()}.",
                            f"Members asked about {items[0]['title'].lower()}.",
                            f"The clerk noted {items[0]['title'].lower()} in the record.",
                            f"The presentation covered {items[0]['title'].lower()}.",
                        ]) + " " + varied_note(rng)))
        for idx, item in enumerate(items[:3], 1):
            blocks.extend(background(item, idx))
            blocks.append(motion(item, idx))
        blocks.extend(comment_block(2))
        blocks.append(P(f"The meeting record for {date_text} was approved as read. Adjournment at {choose(rng, ['8:10 p.m.', '8:34 p.m.', '8:58 p.m.'])}. "
                        + _item_pair(items) + " " + _phrase(rng, ["The clerk filed the signed record.", "No corrections were requested.", "The body thanked the staff for the reports.", "A copy will be posted for the public."]) + " " + varied_note(rng)))
    else:
        blocks.append(H("Summary"))
        blocks.append(B(f"Date: {date_text or 'undated'}"))
        blocks.append(B(f"Presiding: {chair}"))
        blocks.append(B(f"Members: {attendees}"))
        blocks.append(B(f"Absent: {', '.join(absent)}"))
        blocks.append(H("Decisions"))
        for idx, item in enumerate(items, 1):
            blocks.append(P(f"{idx}. {item['title']}: {item['detail']} The body voted on {date_text} to {item.get('action', _action(ctx, item))}."))
        blocks.append(H("Other Business"))
        blocks.append(P(f"{_phrase(rng, ['Met with', 'The body heard from', 'Staff updated the body on', 'The chair asked staff to follow up with'])} {ent.get('vendor', 'the contractor')} about costs for {ent.get('project', 'the project')}. "
                        f"{_phrase(rng, ['The body asked for a written quote at the next meeting.', 'Members referred the cost question to staff.', 'The department agreed to provide revised figures.', 'The chair requested a copy of the quote for the file.'])} "
                        f"{_phrase(rng, ['The matter was entered in the record.', 'The clerk noted the follow-up item.', 'A copy was placed in the project file.', 'The body will revisit the cost estimate.'])}"))
        blocks.extend(comment_block(2))
        blocks.append(P(f"Meeting adjourned at {choose(rng, ['8:08 p.m.', '8:30 p.m.', '9:05 p.m.'])}. Minutes prepared by {clerk_name(ctx)} on {date_text}. "
                        + _phrase(rng, ["The record was filed after review.", "The clerk will send the draft to the members.", "The roll call was checked against the attendance sheet.", "No further business was raised."])))
    blocks.append(SIG([f"Minutes prepared by {clerk_name(ctx)}, {ctx['dept']['name']}", ctx["town"]]))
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
            blocks.append(P(_phrase(rng, [
                "Section 2. The effective date of this ordinance is the first day of the month following adoption and publication, unless a later date is stated in the motion adopted by the governing body.",
                "Section 2. This ordinance takes effect on the first day of the next month after adoption and publication, or on the later date set by the governing body.",
                "Section 2. The ordinance shall become effective thirty days after adoption and publication unless the adopting motion states another date.",
                "Section 2. The clerk shall publish notice of adoption and the ordinance becomes effective on the date stated in the motion.",
                "Section 2. Unless a later date is approved, this ordinance is effective on the first day of the month following publication.",
            ])))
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
                ["Title", subject, "Recorded"],
                ["Note", varied_note(rng), "Filed"],
            ]))
            blocks.append(P(f"The ordinance was introduced on {ent['introduced']} by {sponsor}. "
                            + _phrase(rng, ["A public hearing was held before adoption and no written objection was received after notice was posted.",
                                            "Notice was published and the hearing drew one comment about the fee schedule.",
                                            "The clerk posted the draft and the hearing was held at the regular session.",
                                            "No petition was filed against the ordinance before the vote.",
                                            "The body held the required hearing and closed the public comment period."]) + " " + varied_note(rng)))
            blocks.append(P(f"Summary: {subject}. "
                            + _phrase(rng, ["The clerk certified the text and the summary was published in the local newspaper of record.",
                                            "The adopted text was filed in the ordinance book and sent for publication.",
                                            "A certified copy was posted at the clerk's office and the town website.",
                                            "The clerk recorded the adoption and forwarded the text to the newspaper.",
                                            "The summary appeared in the newspaper of record after certification."])))
            blocks.append(P(f"Fiscal impact: {choose(rng, ['minimal', 'estimated at ' + money(rng, 500, 25000) + ' per year', 'no new staff required'])}. "
                            + _phrase(rng, ["The finance office reviewed the estimate before the first reading.",
                                            "Staff confirmed the cost can be absorbed in the current budget.",
                                            "The treasurer noted no new appropriation is needed this year.",
                                            "The department will report any added cost at the next budget review.",
                                            "The fiscal note was placed in the ordinance file."])))
        elif v == 3:
            blocks.append(SUB("Staff Summary"))
            blocks.append(P(f"This ordinance updates rules for {ctx['short']}. Sponsor: {sponsor}. "
                            + _phrase(rng, ["The clerk has certified the text and the summary will be published.",
                                            "A fair summary was prepared for the newspaper of record.",
                                            "The adopted text is on file for public inspection.",
                                            "Notice of adoption will be posted within ten days.",
                                            "The clerk mailed a copy to each department named in the text."])))
            blocks.append(P(f"Fiscal impact: {choose(rng, ['minimal', 'estimated at ' + money(rng, 500, 25000) + ' per year', 'no new staff required'])}. "
                            f"The ordinance was assigned number {number} on {date_text}."))
            blocks.append(SUB("Text"))
            blocks.append(P(f"Section 1 of Ordinance No. {number.split('-')[-1]} ({date_text}): {subject}. The governing body finds that the change serves the public health, safety and welfare of the residents of {ctx['town']}."))
            blocks.append(P(_phrase(rng, [
                "Section 2. This ordinance takes effect as provided by law. The clerk shall publish notice of adoption within ten days.",
                "Section 2. The ordinance becomes effective according to law after publication; the clerk will post notice of adoption within ten days.",
                "Section 2. The effective date follows state law. Notice of adoption shall be published by the clerk within ten days.",
                "Section 2. This ordinance shall take effect upon adoption and publication as required by law; the clerk will give notice within ten days.",
                "Section 2. The clerk shall publish the notice of adoption within ten days, and the ordinance takes effect as provided by law.",
            ]) + " " + varied_note(rng)))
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
        return title, blocks
    number = ent["resolution"]
    project = ent["project"]
    ctx["refs"].update({"resolution": number, "project": project})
    title = f"Resolution No. {number}"
    blocks = head(ctx, title, number)
    if v == 1:
        blocks.append(H("Resolution"))
        blocks.append(P(f"WHEREAS, the {ctx['town']} has determined that {project} serves the public interest; and " + _phrase(rng, [
            "the department has prepared the plans and cost estimate for review.",
            "the project is included in the adopted capital program.",
            "the governing body finds that the work is necessary for public safety.",
            "staff recommends that the work proceed under the adopted budget.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(f"WHEREAS, the governing body desires to authorize the project and related actions; NOW THEREFORE BE IT RESOLVED that the {ctx['town']} authorizes {project} as described in the attached materials. "
                        + _phrase(rng, [
                            f"Adopted under Resolution {number} dated {date_text or ent.get('date', '')}.",
                            f"Resolution {number} was adopted on {date_text or ent.get('date', '')}.",
                            f"This action is recorded as Resolution {number}, dated {date_text or ent.get('date', '')}.",
                            f"Recorded on {date_text or ent.get('date', '')} under Resolution {number}.",
                        ]) + " " + varied_note(rng)))
        blocks.append(P(f"The resolution was adopted on {date_text or ent.get('date', '')} and "
                        + _phrase(rng, ["the clerk was directed to send a certified copy to the finance office.",
                                        "the clerk filed the signed copy with the project record.",
                                        "staff was authorized to take the next step described in the resolution.",
                                        "the finance office was notified of the action.",
                                        "a copy was placed in the project file for review."])))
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
        blocks.append(P(_phrase(rng, [
            f"Staff noted that the resolution does not change the scope of work approved in the budget for {project} and that the contract remains subject to review.",
            f"The resolution confirms the budget authority for {project} without adding new funds.",
            f"Members were advised that the contract for {project} still requires legal review.",
            f"The clerk recorded that the action leaves the adopted scope for {project} unchanged.",
            f"Staff explained that the vote authorizes {project} within the existing appropriation.",
            f"No new appropriation was requested for {project}; the contract file remains open for review.",
        ]) + " " + _phrase(rng, ["The project manager will report back on the schedule.", "A copy of the vote was sent to the finance office.", "The next step is the notice to proceed.", "The file was forwarded to procurement."])))
    elif v == 4:
        blocks.append(SUB("Summary"))
        blocks.append(P(f"The resolution authorizes staff to proceed with {project}. It does not appropriate new funds beyond the adopted budget."))
        blocks.append(P(f"A copy of the resolution and the staff report are attached to the project record for {project}. The action was recorded on {date_text or ent.get('date', '')}."))
    elif v == 5:
        blocks.append(H("Certification"))
        blocks.append(P(_phrase(rng, [
            f"I certify that the foregoing resolution number {number} was adopted by the governing body on {date_text or ent.get('date', 'the recorded date')} and that the vote was recorded in the minutes.",
            f"I certify that Resolution {number} passed the governing body on {date_text or ent.get('date', 'the recorded date')} and the roll call is entered in the minutes.",
            f"This certifies that the body adopted Resolution {number} on {date_text or ent.get('date', 'the recorded date')}; the minutes record the vote.",
            f"Clerk's certification: Resolution {number} was adopted on {date_text or ent.get('date', 'the recorded date')} as shown in the official minutes.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(_phrase(rng, [
            f"The resolution concerns {project}. The clerk's file for {ctx['short']} contains the signed copy and the notice sent to the project manager.",
            f"This action relates to {project}; the signed resolution and the manager's notice are kept in the clerk's file for {ctx['short']}.",
            f"The clerk filed the certified copy for {project} and sent notice to the project manager for {ctx['short']}.",
            f"The signed resolution for {project} is held with the notice sent to the project manager and the clerk's file.",
            f"For {project}, the clerk's file for {ctx['short']} includes this resolution, the signed copy and the notice to the manager.",
        ]) + " " + varied_note(rng)))
        blocks.append(SIG([f"{clerk_name(ctx)}, Clerk", ctx["town"]]))
    else:
        blocks.append(P(f"The governing body considered Resolution {number.split('-')[-1]} regarding {ent['title'].lower()} on {date_text or ent.get('date', '')}."))
        blocks.append(B(f"Project: {project}"))
        blocks.append(B("Funding source: adopted budget"))
        blocks.append(B("Action requested: adoption"))
        blocks.append(B(f"Reference: {number}"))
        blocks.append(P(f"Resolution adopted. The clerk will file the signed copy with the project record for {project}. " + varied_note(rng)))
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
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

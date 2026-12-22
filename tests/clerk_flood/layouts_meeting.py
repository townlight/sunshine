# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Agendas and meeting packets with their shared agenda-bank helpers."""

from __future__ import annotations

import json

from docbuild import META, SIG, SUB, TABLE, B, H, N, P, choose, money, signature_block
from layout_common import (
    append_long_packet,
    clerk_name,
    head,
    meeting_people,
    varied_note,
)
from prose import AGENDA_ACTIONS, PUBLIC_REPLIES

_AGENDA_BANK: list[dict] | None = None


def _bank() -> list[dict]:
    global _AGENDA_BANK
    if _AGENDA_BANK is None:
        from prose import WORDING
        _AGENDA_BANK = json.loads((WORDING / "agenda_bank.json").read_text(encoding="utf-8"))
    return _AGENDA_BANK


def _items(ctx: dict, limit: int = 4) -> list[dict]:
    rng = ctx["rng"]
    bank = _bank()
    doc_date = ctx["doc_date"].isoformat()
    future_names = [p["name"] for p in ctx["world"].get("projects", [])
                    if str(p.get("start", ""))[:10] > doc_date]
    eligible = [item for item in bank
                if not any(name.lower() in (item["title"] + " " + item["detail"] + " " + item["debate"]).lower()
                           for name in future_names)]
    if len(eligible) < limit:
        eligible = bank
    picks = rng.sample(eligible, min(max(limit, 1), len(eligible)))
    return [dict(item, refs={}) for item in picks]


def _phrase(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def _item_pair(items: list[dict]) -> str:
    first = items[0]["title"].lower()
    second = items[1]["title"].lower() if len(items) > 1 else "routine business"
    return f"The agenda included {first} and {second}."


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
             f"Presiding officer: {chair}. Members: {members}.") + " " + _phrase(rng, [
        "The posted notice lists the business to be taken up at the meeting.",
        "This notice was filed with the clerk and posted at the usual public places.",
        "The order of business follows the adopted rules of the body.",
        "Questions about the notice may be sent to the clerk before the meeting.",
        "The body may change the order of items if the presiding officer announces the change.",
    ]) + " " + _item_pair(items) + " " + varied_note(rng)
    if v == 1:
        blocks.append(H("Notice of Meeting"))
        blocks.append(P(intro + f" The clerk has posted this agenda and a copy is available at the {ctx['dept']['name']} office. "
                        + _phrase(rng, ["Copies are also placed in the lobby rack.", "The packet is on the city website.", "A large print copy is kept at the front desk.", "The clerk will email a copy on request."])))
        blocks.append(P(f"Meeting start: {meet.get('start', date_text)}. Estimated end: {meet.get('end', date_text)}. "
                        f"Written comment may be sent to {ctx['dept'].get('email', '')} before noon on the meeting date. "
                        + _phrase(rng, ["Staff will log comments received before the deadline.", "Comments are given to members with the packet addendum.", "The clerk will note late comments at the table.", "Written comments are kept with the meeting file."])))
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
                        f"Accommodation requests should be made two business days in advance at {ctx['dept'].get('phone', '')}. "
                        + _phrase(rng, ["The clerk will arrange an interpreter on request.", "Assistive listening equipment is available at the door.", "Large print copies can be requested from the clerk.", "The meeting room is accessible from the street entrance."]) + " " + _item_pair(items) + " " + varied_note(rng)))
        blocks.append(P(f"{_phrase(rng, ['Members of the public may comment on each item when recognized by the chair', 'Speakers may address each item after the presiding officer recognizes them', 'Public comment is taken on each item at the chair’s discretion', 'The chair will recognize residents who wish to speak on an item'])} , {chair}. "
                        f"{_phrase(rng, ['Copies of the packet are available for inspection in the', 'The meeting packet may be reviewed at the', 'A copy of the packet is kept for public review at the', 'Packet materials are on file for inspection in the'])} {ctx['dept']['name']} office. "
                        f"{_phrase(rng, ['Please state your name and address for the record.', 'Comments are generally limited to three minutes per speaker.', 'Written comments may be sent to the clerk before the meeting.', 'The chair may adjust the comment period for an item.'])}"))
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
        blocks.append(P(f"The {body_name} meets in public and keeps a record of its votes. Anyone needing an interpreter should call the office before {date_text}. "
                        + _item_pair(items) + " " + _phrase(rng, ["Agenda materials are available at the clerk's desk.", "The notice was posted on the meeting bulletin board.", "A copy of the open meeting notice is filed with the clerk.", "Members of the public may ask to be heard on each item."]) + " " + varied_note(rng)))
    elif v == 4:
        blocks.append(H("Call to Order and Scheduled Business"))
        blocks.append(P(f"{chair} will call the meeting to order on {date_text}. Roll call will be taken for {members}. "
                        f"The clerk will note any member attending by remote means under the adopted policy. "
                        + _phrase(rng, [
                            f"The first scheduled item is {items[0]['title']}.",
                            f"Business begins with {items[0]['title']}.",
                            f"The agenda opens with {items[0]['title']}.",
                            f"Members will first take up {items[0]['title']}.",
                        ])))
        for i, item in enumerate(items, 1):
            blocks.append(H(f"Item {i}. {item['title']}"))
            blocks.append(P(f"{item['detail']} Staff will present the scope, schedule and cost information for the item on {date_text}."))
            blocks.append(P(f"Action requested on {item['title']}: the body may {item.get('action', _action(ctx, item))}. "
                            + _phrase(rng, [
                                f"Background materials are in the packet tab for {ctx['short']}.",
                                "Staff will present the scope, schedule and cost at the table.",
                                "The attached report explains the proposed action and the cost.",
                                "Members received the supporting papers with this agenda.",
                            ]) + " " + varied_note(rng)))
        blocks.append(H("Public Comment"))
        blocks.append(P(f"Members of the public may speak on any matter within the body's jurisdiction on {date_text}. "
                        f"Please state your name and address for the record. Comments are generally limited to three minutes. "
                        + _phrase(rng, ["The chair may limit debate on a motion.", "Staff reports are limited to ten minutes unless extended.", "The body may continue an item to a later meeting.", "Written comments received before noon are placed in the file."]) + " " + varied_note(rng)))
        blocks.append(P(f"Agenda prepared by {clerk_name(ctx)}, {ctx['dept']['name']}. Posted {date_text}. "
                        + _phrase(rng, ["The clerk will record the vote on each motion.", "The minutes will be posted after approval.", "Any person may request a copy of the agenda.", "The meeting is open to the public."])))
    elif v == 5:
        blocks.append(H("Pursuant to Open Meeting Notice"))
        blocks.append(P(f"Meeting date: {date_text}. Location: {ctx['town']} {ent.get('room', 'offices')}. Presiding: {chair}. Members: {members}. "
                        + _phrase(rng, ["The notice was posted under the open meeting law.", "This revised notice lists the items for action.", "The clerk posted the agenda at the usual locations.", "Members received the packet in advance."]) + " " + varied_note(rng)))
        blocks.append(SUB("Consent Agenda"))
        blocks.append(B(f"Approval of prior meeting minutes for {ctx['short']}"))
        blocks.append(B(f"Acceptance of the bid summary for {items[0]['title'].lower()}"))
        blocks.append(B(f"Receipt of the correspondence log dated {date_text}"))
        blocks.append(B(varied_note(rng)))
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
                        f"Agenda questions may go to {ctx['dept'].get('email', '')}. " + _item_pair(items) + " "
                        + _phrase(rng, ["Agenda materials are available for review at the clerk's office.", "The packet includes the staff reports and correspondence.", "Members of the public may sign up to speak at the meeting.", "Copies of the notice are posted at Town Hall."]) + " " + varied_note(rng)))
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
        blocks.append(P(f"Posted by {clerk_name(ctx)}, {ctx['dept']['name']}. Persons needing an interpreter should call {ctx['dept'].get('phone', '')} before the meeting on {date_text}. "
                        + _phrase(rng, ["The revised order of business is listed above.", "Items may be taken out of order by the chair.", "The clerk will distribute any addendum at the table.", "Written comments received before noon are included in the packet."]) + " " + varied_note(rng)))
        blocks.append(P(f"Any resident may ask to be heard on an item listed for {date_text}; the chair, {chair}, will recognize speakers in order. "
                        + _phrase(rng, ["The body may table an item to a future meeting.", "Staff will answer questions after each presentation.", "The meeting will be recorded for the minutes.", "The clerk will keep a copy of all handout materials."])))
    blocks.append(META(f"DEPT {ctx['dept'].get('id', '')} | {ent.get('project', '')}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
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
    blocks.append(P(
        _phrase(rng, [
            f"Packet for the {body_name} meeting of {date_text} at the {ctx['town']} {ent.get('room', 'meeting room')}.",
            f"Materials for the {body_name} session on {date_text}, prepared for members and the public record.",
            f"The {ctx['dept']['name']} assembled this packet for the {body_name} meeting dated {date_text}.",
            f"This binder contains the reports and exhibits for the {body_name} meeting on {date_text}.",
        ]) + " " + _phrase(rng, [
            f"Prepared by the {ctx['dept']['name']}.",
            "Members received the packet two days before the meeting.",
            "The packet is posted with the meeting notice.",
            "A copy is kept at the front desk for inspection.",
        ]) + f" Opening item: {items[0]['title']}."
    ))
    if v == 1:
        blocks.append(SUB("Packet Contents"))
        blocks.append(P(f"This packet opens with {items[0]['title']} and includes the cost sheet, the staff report and the correspondence log for {date_text}."))
    elif v == 2:
        blocks.append(SUB("Meeting Notice Summary"))
        blocks.append(P(f"Notice posted for {date_text}. The body will consider {items[0]['title']} and {len(items) - 1} other items in the order shown below."))
    elif v == 3:
        blocks.append(H("How to Read This Packet"))
        blocks.append(P(f"Each tab follows the same order: background, attachment list and recommended action. The first tab covers {items[0]['title']}."))
    elif v == 4:
        blocks.append(H("Action Summary"))
        blocks.append(P(f"Action items for {date_text}: {items[0]['title']}; {items[1]['title'] if len(items) > 1 else 'general business'}; and the consent agenda."))
    elif v == 5:
        blocks.append(SUB("Agenda at a Glance"))
        blocks.append(P(f"Roll call; minutes; then {items[0]['title']} and the remaining reports; public comment before adjournment on {date_text}."))
    else:
        blocks.append(SUB("Staff Cover Note"))
        blocks.append(P(f"Staff assembled this packet for the {body_name} meeting of {date_text}. Begin with {items[0]['title']}; written comments received by noon are included."))
    blocks.append(H("Item 1: Call to Order and Roll Call"))
    blocks.append(P(
        f"Presiding officer for the {body_name} meeting of {date_text}: {chair}. Members: {members}. Absent: {', '.join(absent)}. "
        + _phrase(rng, [
            "The clerk will note any remote attendance under the adopted policy.",
            "Roll call will be taken at the start of the session.",
            "Quorum will be confirmed by the clerk before business begins.",
            "Members attending by remote means must announce their presence.",
        ]) + " " + _phrase(rng, [
            "The meeting room is open to the public.",
            "Copies of the attendance sheet are at the clerk's table.",
            "The presiding officer will read the notice of the meeting.",
            "Any changes to attendance will be recorded in the minutes.",
        ])
    ))
    blocks.append(H("Item 2: Minutes Approval"))
    min_text = [
        f"Draft minutes for the prior session are included for action on {date_text}.",
        f"The clerk circulated the minutes before the packet deadline for {date_text}.",
        f"Approval of the previous record is listed on the consent agenda for {date_text}.",
        f"The draft record is attached to this packet for {date_text}.",
        f"Members received the prior minutes with the packet for {date_text}.",
        f"The clerk will read the summary of actions for approval on {date_text}.",
    ]
    blocks.append(P(_phrase(rng, min_text) + " " + _phrase(rng, [
        "Staff recommends approval as written.",
        "Two corrections were received and noted on the attachment sheet.",
        "No corrections were submitted before the packet deadline.",
        "Approval is requested subject to any floor amendments.",
        "The record is presented for review only; no action is scheduled.",
        "The clerk will file the signed copy after the meeting.",
    ]) + " " + _phrase(rng, [
        "The vote on the minutes is recorded in the minutes.",
        "Members may ask to amend the record before the vote.",
        "A copy is available for public review.",
        "The record was checked against the roll call sheet.",
    ])))
    for idx, item in enumerate(items, 3):
        blocks.append(H(f"Item {idx}: {item['title']}"))
        detail = item["detail"]
        block = _phrase(rng, [
            f"Background: {detail}",
            f"Staff report: {detail}",
            f"Summary for the packet: {detail}",
            f"Item history: {detail}",
            f"Department note: {detail}",
        ]) + " " + _phrase(rng, [
            f"The project file includes the design notes and correspondence from {ent.get('vendor', 'the contractor')}.",
            f"Supporting papers were placed in the {ctx['dept']['name']} file.",
            "The attachment list includes the cost sheet and the latest schedule.",
            "Correspondence from the contractor is attached to this tab.",
            "The department added the inspection notes and the location map.",
        ])
        blocks.append(P(block))
        if v in (1, 2, 4, 6):
            blocks.append(TABLE(["Element", "Detail"], [
                ["Item", item["title"]],
                ["Location", ent.get("address", ent.get("street", ""))],
                ["Reference", ent.get("permit", ent.get("project_id", ent.get("case", "")))],
                ["Contractor contact", ent.get("vendor", "")],
                ["Estimate", money(rng, 45000, 850000)],
                ["Discussion", item.get("debate", "")],
                ["Staff note", varied_note(rng)],
            ]))
        blocks.append(P(
            _phrase(rng, [
                f"The body will take up {item['title'].lower()} on {date_text}.",
                f"Action requested on {date_text}: the body may {item.get('action', 'act on the item')}.",
                f"This tab asks the body to consider {item['title'].lower()} at the meeting.",
                f"The recommended action is to {item.get('action', 'approve the item')} on {date_text}.",
            ]) + " " + _phrase(rng, [
                "Funds are available in the adopted account.",
                "The finance office confirmed the line item is within budget.",
                "No additional appropriation is requested at this meeting.",
                "The department will encumber the amount after the vote.",
                "The fiscal note is attached to the packet.",
            ]) + " " + item.get("debate", "")
        ))
        blocks.append(P(
            _phrase(rng, [
                f"Staff contact for Item {idx} ({item['title']}): {ent.get('staff_name', ctx['dept'].get('officer', 'staff'))}, {ctx['dept']['name']}.",
                f"Questions on Item {idx}, {item['title'].lower()}, go to {ent.get('staff_name', ctx['dept'].get('officer', 'staff'))} in the {ctx['dept']['name']}.",
                f"{item['title']} was prepared by {ctx['dept']['name']} staff for {date_text}.",
                f"Contact {ctx['dept'].get('email', '')} about Item {idx} on {item['title'].lower()}.",
            ]) + " " + _phrase(rng, [
                "Written comments received before the meeting will be added to the packet supplement.",
                "Members may submit questions to the clerk before the session.",
                "A copy of the backup material is available on request.",
                "The presentation slides will be filed after the meeting.",
                "Any late handout will be distributed at the table.",
            ])
        ))
    blocks.append(H("Appendix: Correspondence and Public Comment"))
    for i in range(1, 5):
        item = items[(i - 1) % len(items)]
        blocks.append(P(
            _phrase(rng, [
                f"Letter {i} for the packet of {date_text} concerns {item['title'].lower()}.",
                f"Public comment {i} received for {date_text} addresses {item['title'].lower()}.",
                f"Correspondence {i} in the packet relates to {item['title'].lower()}.",
                f"Resident note {i} for the meeting of {date_text} mentions {item['title'].lower()}.",
            ]) + " " + _phrase(rng, [
                "The writer asks about parking during the work.",
                "The neighbor raises driveway access and dust control.",
                "The shop owner asks about delivery hours and signs.",
                "The parent asks that the crosswalk stay open.",
                "The resident asks for storm drainage information.",
                "The writer asks about trees and restoration.",
            ]) + " " + _phrase(rng, PUBLIC_REPLIES)
        ))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    if ctx["is_long"]:
        blocks.extend(append_long_packet(ctx))
    return title, blocks



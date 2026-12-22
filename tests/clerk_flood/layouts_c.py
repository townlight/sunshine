# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for contracts, bids, purchasing, invoices, budgets and elections."""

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
from layout_common import head, varied_note
from prose import (
    BID_EVALUATION_NOTES,
    BILLING_LINE_ITEMS,
    CONTRACT_CLAUSES_SHORT,
    CONTRACT_SCOPE_BITS,
    INVOICE_NOTES,
    PO_LINE_ITEMS,
    pick,
    pick_many,
)


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


CAMPAIGN_ITEMS = [
    "Individual contribution - cash", "Individual contribution - check", "Committee contribution",
    "Printing and mailers", "Postage", "Campaign event food and room", "Yard signs and banners",
    "Newspaper advertising", "Online advertising", "Candidate filing fee", "Bank service charge",
    "Refund of contribution", "Transfer to another committee", "Raffle supplies", "Website hosting",
    "Volunteer supplies", "Fundraiser venue", "Thank-you cards and envelopes",
]
FILING_NOTES = [
    "The report covers activity for the reporting period shown and lists every receipt over the threshold.",
    "Supporting receipts are kept by the candidate and will be provided if the clerk requests them.",
    "Contributions from anonymous sources are not accepted; any unidentified amount was returned to the donor.",
    "The committee treasurer signed the report and certified that the figures match the bank statement.",
    "A late filing fee was paid after the deadline and the receipt is attached to this copy.",
    "The candidate filed an amendment to correct the spelling of one contributor's address.",
    "The report was filed electronically and the confirmation number is noted on the clerk's copy.",
    "A refund was issued after a check was returned by the bank and the amount is shown as a negative entry.",
    "The committee reported no activity for this period and signed the no-activity statement.",
    "The clerk reviewed the report for completeness and placed a copy in the public election file.",
]


def build_contract_bid(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    is_contract = kind == "contract"
    if is_contract:
        title = f"Contract {ent['number']}: {ent['title']}"
        ref = ent["number"]
        ctx["refs"].update({"vendor": ent["vendor"], "project": ent["project"], "contract": ent["number"]})
        subject = ent["title"]
        amount = ent.get("contract_amount", ent.get("amount", money(rng, 25000, 600000)))
    else:
        title = ent["bid_title"]
        ref = ent["number"]
        ctx["refs"].update({"vendor": ent["vendor"], "project": ent["project"], "bid": ent["number"]})
        subject = ent["bid_title"]
        amount = ent.get("contract_amount", ent.get("amount", money(rng, 25000, 600000)))
    blocks = head(ctx, title, ref)
    vendor, project = ent["vendor"], ent["project"]
    street = ent.get("street", "the project street")
    scope = choose(rng, CONTRACT_SCOPE_BITS).format(street=street, address=ent.get("address", "the site"))
    clauses = pick_many(rng, CONTRACT_CLAUSES_SHORT, 8)
    scope_paras = [
        f"The work covered by this {('agreement' if is_contract else 'invitation')} is to {scope}. "
        + f"The site is identified as {project} on {street}. The town has attached the plans and specifications to this record dated {date_text}.",
        f"The contractor shall furnish all labor, materials, tools and supervision needed to complete {scope}. "
        + f"Work shall follow the approved plan for {project} and shall be inspected by the town before any portion is covered. The record date is {date_text} and the reference is {ref}.",
        _p(rng, [
            f"Coordination for {ref}: the contractor shall schedule work with the {ctx['dept']['name']} and give two business days notice before starting on {street}.",
            f"Before mobilization on {street}, the contractor shall confirm the schedule with the {ctx['dept']['name']} and locate all utilities for {project}.",
            f"The town will mark utility locations for {project} and provide site access before the crew starts on {street}; the contractor shall give two days notice.",
            f"Work on {street} shall be coordinated through the {ctx['dept']['name']}, which will identify utility locations before the contractor moves equipment to {project}.",
        ]) + " " + _p(rng, [
            "The contractor shall keep a copy of the approved traffic control plan in the truck.",
            "Daily progress will be reported to the department inspector by the end of each shift.",
            "The crew shall maintain access to driveways and mailboxes during working hours.",
            "Any utility conflict must be reported before excavation continues.",
            "The contractor shall attend the weekly coordination meeting at the project office.",
        ]) + " " + _p(rng, [
            f"This coordination note is filed with the record dated {date_text}.",
            f"The note was entered in the project file on {date_text}.",
            f"Staff recorded this requirement on {date_text}.",
            f"A copy was sent to the contractor with the record dated {date_text}.",
        ]) + " " + _p(rng, [
            "The town will confirm the schedule in writing.",
            "The department may adjust the work hours for weather or traffic.",
            "The contractor shall give notice before any lane closure.",
            "Parking for residents shall remain open where practical.",
        ]),
    ]
    if is_contract:
        if v == 1:
            blocks.append(H("Agreement"))
            blocks.append(P(f"This agreement is between the {ctx['town']} and {vendor} for {subject.lower()} related to {project}. It is effective on {ent.get('contract_start', date_text)}."))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(P(_p(rng, [
                f"The contractor shall perform the work described in the scope and shall be paid {amount} subject to the terms of this contract. The term begins on the effective date and ends when the work is accepted for {project}.",
                f"For the price of {amount}, the contractor shall complete the scope of work and the town shall pay according to the payment terms. The agreement closes upon acceptance of {project}.",
                f"The contractor agrees to furnish the labor and materials described above for {amount}. Work begins on the effective date and continues until {project} is accepted.",
                f"Payment of {amount} is subject to completion and acceptance of the scope for {project}. The contract term runs from the effective date through final acceptance.",
                f"The town will pay {amount} for the completed scope under this agreement. The work shall be finished and accepted before the contract term ends for {project}.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(clauses[0] + f" This requirement was confirmed for {vendor} on {date_text}."))
            blocks.append(P(clauses[1] + f" The permit file for {project} is attached on {date_text}."))
            blocks.append(P(clauses[2] + f" Notice under this section goes to {vendor} and the {ctx['dept']['name']} at {ctx['dept'].get('email', '')}."))
            blocks.append(P(clauses[3] + f" Invoice reference for this agreement is {ref} ({date_text})."))
            blocks.append(P(clauses[4] + f" The site for this work is {street}, within {ctx['short']}."))
            blocks.append(P(_p(rng, [
                f"Insurance and indemnification: the contractor shall maintain insurance and indemnify the town as provided in the standard contract terms. A certificate naming the town was requested before work began on {project}.",
                f"The contractor shall carry general liability and auto coverage naming the town as additional insured; the certificate for {project} was requested before mobilization.",
                f"Before starting work on {project}, the contractor must file a certificate of insurance and agree to indemnify the town under the standard terms.",
                f"Indemnification and insurance terms in this agreement require the contractor to name the town and provide proof of coverage for {project}.",
                f"Insurance coverage for {project} shall include the town as additional insured, and the contractor accepts the indemnification clause of this contract.",
            ]) + " " + _p(rng, [
                "The certificate is kept in the contract file.",
                "Coverage must remain in force for the full term.",
                "The finance office checked the certificate before payment.",
                "A copy was forwarded to risk management.",
            ])))
            blocks.append(P(f"Disputes arising under contract {ref} for {project} dated {date_text} shall be submitted in writing to the {ctx['dept']['name']} within ten days of the event. "
                            f"The parties may agree to mediation before filing any claim in court. " + varied_note(rng)))
            blocks.append(TABLE(["Term", "Detail", "Reference"], [
                ["Contract", ref, "Agreement"], ["Contractor", vendor, "Vendor"],
                ["Project", project, "Project file"], ["Amount", amount, "Not to exceed"],
                ["Payment terms", "Net 30 upon invoice approval", "Finance"],
                ["Change orders", "Written approval required", "Department head"],
            ]))
            blocks.append(P(f"Change orders must be approved in writing by the {ctx['dept']['name']} and filed with the contract for {project}. "
                            f"No oral change is binding on the town. This agreement was signed on {date_text}. " + varied_note(rng)))
            blocks.append(SIG([f"Authorized signature, {ctx['town']}", f"Authorized signature, {vendor}", f"Contract {ref}"]))
        elif v == 2:
            blocks.append(TABLE(["Term", "Detail"], [
                ["Contract", ref], ["Contractor", vendor], ["Project", project], ["Amount", amount],
                ["Signed", ent.get("contract_start", date_text)], ["Payment terms", "Net 30 upon invoice approval"],
                ["Change orders", "Written approval required"], ["Retainage", "Five percent until acceptance"],
                ["Field note", varied_note(rng)],
            ]))
            blocks.append(P(f"Scope: {subject}. The contractor is responsible for permits, insurance and site restoration on {project} along {street}. "
                            f"This summary was prepared for the file on {date_text}."))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(P(f"Board or Council approval is recorded in the minutes. The finance office will encumber {amount} against {project} on {date_text}."))
            blocks.append(P(clauses[0] + f" Certificate due before mobilization on {project}."))
            blocks.append(P(clauses[3] + f" Payment reference: {ref}, dated {date_text}."))
            blocks.append(P(clauses[5] + f" The substantial completion date is stated in the {project} schedule attached to this contract."))
            blocks.append(P(f"The contractor shall keep daily records of work on {street}, including weather and crew size, and shall make them available to the town. "
                            f"Records for {project} are kept with this agreement dated {date_text}."))
            blocks.append(P(_p(rng, [
                f"Safety: the contractor shall maintain barricades and warning signs around the work zone for {project} and shall restore the site at the end of each day. Parking and access near {ent.get('address', 'the site')} must remain open for residents and emergency vehicles.",
                f"The contractor shall set barricades and warning signs at the work zone each day and clear the site before leaving. Access for residents and emergency vehicles must stay open near {ent.get('address', 'the site')}.",
                f"Pedestrian and vehicle safety: signs, cones and barriers are required around the work area for {project}. The contractor shall restore the surface daily and keep access open.",
                f"Barricades and warning signs shall be placed before work starts on {project}, and the site shall be cleaned each evening. Emergency access near {ent.get('address', 'the site')} shall not be blocked.",
                f"The contractor must maintain traffic controls and restore the work zone at the end of each shift. Residents and emergency vehicles shall have access near {ent.get('address', 'the site')}.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(f"Termination: the town may end the agreement for convenience on ten days written notice and shall pay for work accepted to that date. "
                            f"This clause applies to the work on {project} under contract {ref}."))
            blocks.append(P(f"Warranty: the contractor warrants the work for one year after acceptance and shall repair defects reported during that period. "
                            f"The warranty for {project} begins on the date of acceptance after {date_text}. " + varied_note(rng)))
        elif v == 3:
            blocks.append(SUB("Agreement Terms"))
            for i, clause in enumerate(clauses, 1):
                blocks.append(N(clause + f" (Reference {ref}, {project}, {date_text}.)"))
            blocks.append(P(f"The work for {project} includes {scope}. The town and {vendor} agree that the price of {amount} covers the base scope and the approved schedule."))
            for para in scope_paras[:2]:
                blocks.append(P(para))
            blocks.append(P(f"Pay requests shall be submitted monthly with a progress report for {project} and a copy of any inspection notice. "
                            f"Payment is not final approval of the work and does not waive the town's right to require correction on {date_text}."))
            blocks.append(P(f"The contractor shall give the town at least ten days notice before any anticipated delay on {street}. "
                            f"Approved delays will be documented by written change order to this contract for {project}. " + varied_note(rng)))
            blocks.append(P(f"Termination and default: if the contractor fails to perform, the town may cure the default through another contractor and charge the cost to {vendor}. "
                            f"This remedy is in addition to any other remedy allowed for contract {ref} dated {date_text}. " + varied_note(rng)))
            blocks.append(SIG([f"For the {ctx['town']}: {ctx['dept'].get('officer', 'Authorized officer')}", f"For {vendor}: {vendor}", f"Date: {date_text}"]))
        elif v == 4:
            blocks.append(H("Project Agreement"))
            blocks.append(P(f"Project: {project} on {street}. Contract number {ref}. Vendor: {vendor}. The amount is {amount} and the record date is {date_text}. " + varied_note(rng)))
            blocks.append(P(f"Scope summary: the work includes {scope}. All work shall conform to the approved plans and the town specifications for {project}."))
            for para in scope_paras:
                blocks.append(P(para))
            for clause in clauses[:3]:
                blocks.append(P(clause + f" See contract {ref} for {project}."))
            blocks.append(TABLE(["Milestone", "Target", "Payment"], [
                ["Notice to proceed", ent.get("contract_start", date_text), "None"],
                ["Mobilization", date_text, money(rng, 5000, 45000)],
                ["Substantial completion", date_text, money(rng, 10000, 90000)],
                ["Final acceptance", date_text, money(rng, 2000, 25000)],
            ]))
            blocks.append(P(_p(rng, [
                f"The payment schedule above is tied to the progress of {project} and to the town's acceptance of each stage. Changes to the schedule must be approved in writing by the {ctx['dept']['name']}.",
                f"Payments follow the milestones for {project} and require written acceptance of each stage. Any schedule change needs written approval from the {ctx['dept']['name']}.",
                f"Each payment is due after the town accepts the corresponding stage of {project}. The {ctx['dept']['name']} must approve any change to these milestones in writing.",
                f"The town will pay for {project} on acceptance of each milestone shown above. Schedule revisions require written approval by the {ctx['dept']['name']}.",
                f"Progress on {project} and acceptance of each stage govern payment under this schedule. No schedule change is effective without written approval from the {ctx['dept']['name']}.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(f"The contractor shall keep the work zone on {street} safe for pedestrians and shall maintain access to {ent.get('address', 'nearby properties')}. "
                            f"This obligation is part of contract {ref} dated {date_text}. " + varied_note(rng)))
        elif v == 5:
            blocks.append(SUB("Contract Record"))
            blocks.append(P(f"Contract {ref} was awarded to {vendor} for {project} on {date_text}. The contract amount is {amount}."))
            blocks.append(P(f"The scope of work is to {scope}. The contractor is responsible for obtaining all permits and for keeping the approved plans on site."))
            for para in scope_paras[1:]:
                blocks.append(P(para))
            blocks.append(P(clauses[0] + f" For {vendor}, the insurance file was checked on {date_text}."))
            blocks.append(P(clauses[2] + f" Written notice for {project} is sent to {vendor} with a copy to the {ctx['dept']['name']}."))
            blocks.append(P(clauses[4] + f" The site restoration requirement applies to all work on {street}."))
            blocks.append(P(f"The town may inspect the work at any reasonable time and may suspend work that does not follow the approved plan for {project}. "
                            f"A suspension is not a termination of contract {ref}. " + varied_note(rng)))
            blocks.append(P(f"Final payment is made only after the department accepts the work and the contractor provides lien waivers for {project}. "
                            f"This contract was recorded on {date_text}."))
            blocks.append(SIG([f"{ctx['dept'].get('officer', 'Department officer')}, {ctx['dept']['name']}", f"Contract {ref}"]))
        else:
            blocks.append(P(f"The {ctx['town']} engaged {vendor} for {subject.lower()} for {project}. The contract amount is {amount} and the record date is {date_text}."))
            blocks.append(P(f"Work to be performed: {scope}. The contractor shall comply with all local, state and federal requirements and this document is the contract of record for {project}."))
            for para in scope_paras:
                blocks.append(P(para))
            for clause in clauses:
                blocks.append(P(clause + f" This term is part of contract {ref} for {project}, dated {date_text}."))
            blocks.append(P(f"Records and audit: the contractor shall keep payroll and material records for {project} for three years and shall allow the town to review them on request. "
                            f"Final payment of {amount} is subject to acceptance by the {ctx['dept']['name']}."))
            blocks.append(META(f"Reference {ref}; related project {project}; vendor {vendor}; date {date_text}"))
    else:
        if v == 1:
            blocks.append(SUB("Invitation to Bid"))
            blocks.append(P(f"Sealed bids are invited for {subject} for {project} on {street}. Sealed bids will be received at the {ctx['dept']['name']} office until {ent.get('bid_due', date_text)} and publicly opened."))
            blocks.append(P(_p(rng, [
                f"Project: {project}. Estimated cost: {amount}. Bid deposit and performance bond requirements are stated in the bid documents for {ref}.",
                f"The work covers {project}; the engineer estimates the cost at {amount}. The required bid security and payment bond are described in {ref}.",
                f"Estimated construction cost for {project} is {amount}. Bidders must follow the deposit and bonding rules in the invitation {ref}.",
                f"Invitation {ref} is for {project} with an estimated cost of {amount}; see the bid form for the required deposit and performance bond.",
            ]) + " " + varied_note(rng)))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(N("Bid form and pricing schedule"))
            blocks.append(N("Scope of work and specifications"))
            blocks.append(N("Insurance and bonding requirements"))
            blocks.append(N("Evaluation criteria and required references"))
            blocks.append(N(f"Addenda acknowledgment for {project}"))
            blocks.append(P(f"Questions may be sent to {ctx['dept'].get('email', '')} before the deadline for {project}. The town reserves the right to reject any or all bids. "
                            f"Bids are due on {ent.get('bid_due', date_text)}."))
            blocks.append(P(f"Bidders shall visit the site on {street} before submitting a price. The work includes {scope} and must be complete within the time stated in the invitation for {project}."))
            blocks.append(P(clauses[0] + f" Bidders must include proof of coverage with the bid for {project}."))
            blocks.append(P(clauses[1] + f" Permits for {project} are obtained by the town before notice to proceed."))
            blocks.append(P(clauses[3] + f" Payment terms apply to the award for {project}."))
            blocks.append(P(f"All bids must be submitted on the town form and signed by an authorized representative of the bidder. "
                            f"Late bids will be returned unopened. This invitation for {project} was issued on {date_text}."))
        elif v == 2:
            blocks.append(TABLE(["Item", "Detail"], [
                ["Bid", ref], ["Project", project], ["Location", street], ["Issued", ent.get("bid_issued", date_text)],
                ["Due", ent.get("bid_due", date_text)], ["Estimated cost", amount], ["Contact", ctx["dept"].get("email", "")],
            ]))
            blocks.append(P(f"The town invites sealed bids for {project}, which includes {scope}. The invitation was issued on {ent.get('bid_issued', date_text)}."))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(P(_p(rng, [
                f"Bidders shall submit a bid bond, a certificate of insurance and a list of similar work completed in the last three years. Evaluation will consider price, experience and the schedule proposed for {project}.",
                f"Each bid must include a bid bond, proof of insurance and three years of comparable work. Staff will score price, experience and the schedule for {project}.",
                f"The bid envelope shall contain the bid bond, insurance certificate and references. The town will evaluate each bidder on price, experience and schedule for {project}.",
                f"Submit a bid bond and certificate of insurance with a list of similar projects from the past three years. Evaluation criteria for {project} are price, experience and proposed schedule.",
                f"Bidders must provide security, insurance and a work history of similar jobs. The town will compare price, experience and the schedule proposed for {project}.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(f"The bid form must include unit prices for every item in the schedule for {project}. "
                            f"Any addendum issued before {ent.get('bid_due', date_text)} must be acknowledged on the bid form."))
            blocks.append(P(clauses[2] + f" The contract for {project} will be awarded to the lowest responsible bidder."))
            blocks.append(P(clauses[4] + f" Site protection at {street} is the responsibility of the contractor."))
            blocks.append(P(f"The town may waive informalities in any bid if it serves the public interest. "
                            f"Bids received after the deadline of {ent.get('bid_due', date_text)} will not be considered for {project}."))
            blocks.append(P(f"Pre-bid meeting: staff will meet bidders at {ent.get('address', 'the site')} to review the scope. "
                            f"Written questions will be answered by addendum and posted with the bid file for {project}. " + varied_note(rng)))
        elif v == 3:
            blocks.append(H("Scope of Work and Specifications"))
            blocks.append(P(f"The work for {project} consists of {scope}. The contractor shall provide all labor, materials and equipment necessary to complete the project by the required date."))
            for i, para in enumerate(scope_paras, 1):
                blocks.append(P(f"Section {i}: {para}"))
            blocks.append(P(f"Materials: the contractor shall use materials that meet the town's standard specifications. "
                            f"Substitutions require written approval from the {ctx['dept']['name']} before delivery to {street}. " + varied_note(rng)))
            blocks.append(P(clauses[5] + f" The project schedule for {project} is attached to this bid packet dated {date_text}."))
            blocks.append(P(clauses[6] + f" Progress meetings for {project} will be held weekly at the {ctx['dept']['name']} office."))
            blocks.append(P(clauses[7] + f" This clause applies to the bid award for {project}."))
            blocks.append(P(f"Quality control: the contractor shall test compaction and provide results to the town before paving on {street}. "
                            f"Failing test sections must be removed and replaced at the contractor's cost for {project}. " + varied_note(rng)))
            blocks.append(P(f"Traffic control for {ref} dated {date_text}: the contractor shall submit a traffic control plan with the bid for {project}. "
                            f"The plan must keep access to {ent.get('address', 'adjacent properties')} and must provide notice to residents before lane closures. " + varied_note(rng)))
            blocks.append(P(_p(rng, [
                f"Cleanup: the contractor shall remove debris and restore any damaged lawn, sidewalk or pavement along {street} before final acceptance of {project}. The bid price shall include all cleanup costs.",
                f"Site cleanup: all rubble and construction debris shall be removed from {street}, and damaged pavement, sidewalk or lawn restored before acceptance of {project}. Include cleanup in the bid price.",
                f"Restoration: before final acceptance of {project}, the contractor shall repair any damaged sidewalk, lawn or pavement along {street} and remove all debris. The bid covers these cleanup costs.",
                f"The contractor shall clear debris and restore disturbed surfaces along {street} before the town accepts {project}; include all cleanup work in the bid amount.",
            ]) + " " + varied_note(rng)))
        elif v == 4:
            blocks.append(SUB("Bid Summary and Recommendation"))
            blocks.append(TABLE(["Bidder", "Bid amount", "Notes"], [
                [vendor, amount, "Recommended award"],
                [choose(rng, ["Alder Creek Builders", "Canyon Electric Inc.", "Tolland Excavating", "Stonewall Roofing"]), money(rng, 26000, 620000), "Reviewed"],
                [choose(rng, ["Redrock Roofing Co.", "Maple Lane Electric", "Pine Ridge Paving Co."]), money(rng, 27000, 640000), "Reviewed"],
            ]))
            blocks.append(P(_p(rng, [
                f"Staff recommends award of {subject} to {vendor} for {project}. The bid meets the specifications and the contractor has the required insurance on file. Record date: {date_text}.",
                f"Staff recommends {vendor} for {project} under {subject}. The bid complies with the specifications and insurance is on file. Dated {date_text}.",
                f"Award of {subject} for {project} is recommended to {vendor}; the bid meets the specification and the insurance certificate is current. Record date {date_text}.",
                f"The {ctx['dept']['name']} recommends {vendor} for {project}. The proposal for {subject} meets the specification and the contractor has insurance on file. Date: {date_text}.",
            ]) + " " + varied_note(rng)))
            for para in scope_paras[:2]:
                blocks.append(P(para))
            blocks.append(P(f"Bid review notes for {project}: {pick(rng, BID_EVALUATION_NOTES)} {pick(rng, BID_EVALUATION_NOTES)}"))
            blocks.append(P(_p(rng, [
                f"The bid opening for {project} was held on {ent.get('bid_due', date_text)}. Three bids were received and tabulated on the form kept in the {ctx['dept']['name']} file.",
                f"Three sealed bids for {project} were opened on {ent.get('bid_due', date_text)} and recorded on the tabulation form in the {ctx['dept']['name']} file.",
                f"On {ent.get('bid_due', date_text)} the bids for {project} were publicly opened; three responses were read and entered on the tab sheet.",
                f"The {ctx['dept']['name']} opened three bids for {project} on {ent.get('bid_due', date_text)} and attached the tabulation to this record.",
                f"Bid opening for {project} took place on {ent.get('bid_due', date_text)}; three bids were logged on the official tabulation form.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(_p(rng, [
                f"Staff checked the references and the bonding capacity of {vendor} before recommending the award for {project}. The contract will be prepared for signature after the award is approved on {date_text}.",
                f"References and bonding capacity for {vendor} were verified before the recommendation on {project}. A contract will be drafted after the vote on {date_text}.",
                f"The {ctx['dept']['name']} confirmed {vendor} has the required references and bond capacity. Staff recommends the award for {project} and will prepare the contract after {date_text}.",
                f"Before recommending {vendor} for {project}, staff checked prior work and bonding. The agreement will be ready for signature once the award is approved on {date_text}.",
                f"Staff reviewed {vendor}'s references and bonding for {project}. The contract file will be prepared for signature after the award action on {date_text}.",
            ]) + " " + varied_note(rng)))
            blocks.append(P(_p(rng, [
                f"Funding for {project} is in the adopted capital budget. The finance office confirmed that {amount} is available for the award of contract {ref}.",
                f"The adopted capital budget includes funding for {project}; finance verified {amount} is available for {ref}.",
                f"Money for {project} is appropriated in the capital budget. The finance office confirmed {amount} is available to award contract {ref}.",
                f"Authorized funds for {project} total {amount} in the adopted capital budget, as confirmed by finance for contract {ref}.",
                f"The finance office reports {amount} available for {project} under the adopted capital budget; the award would be contract {ref}.",
            ]) + " " + varied_note(rng)))
        elif v == 5:
            blocks.append(H("Bidder Instructions and Evaluation"))
            blocks.append(P(f"Bidders for {project} must submit the bid form, the unit price schedule and the required certificates in a sealed envelope marked with bid number {ref}. "
                            f"Bids are due at the {ctx['dept']['name']} office by {ent.get('bid_due', date_text)}. " + varied_note(rng)))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(P(f"Evaluation: the town will review each bid for completeness, price, experience and schedule for {project}. "
                            f"Staff will check at least two references before recommending an award. " + varied_note(rng)))
            blocks.append(P(f"Bid notes on file for {project}: {pick(rng, BID_EVALUATION_NOTES)} {pick(rng, BID_EVALUATION_NOTES)}"))
            blocks.append(P(clauses[0] + f" A certificate must accompany the bid for {project}."))
            blocks.append(P(clauses[1] + f" The town will issue permits for {project} after the award."))
            blocks.append(P(f"Addenda: any change to the bid documents for {project} will be issued in writing to all bidders on record. "
                            f"Bidders must check the town website before the deadline of {ent.get('bid_due', date_text)}. " + varied_note(rng)))
            blocks.append(P(f"Award: the town may reject any bid that is incomplete or that does not meet the specification for {project}. "
                            f"The successful bidder will be notified in writing and asked to sign contract {ref} on {date_text}."))
        else:
            blocks.append(P(f"Bid file for {subject} on {project} along {street}. Record date: {date_text}."))
            blocks.append(P(f"Scope: the work includes {scope}. The invitation states the due date of {ent.get('bid_due', date_text)} and the estimated cost of {amount}."))
            for para in scope_paras:
                blocks.append(P(para))
            blocks.append(P(f"The bid documents require a bid deposit, proof of insurance and a list of completed projects. "
                            f"Staff will evaluate the bids for {project} on price, experience and the proposed schedule. " + varied_note(rng)))
            blocks.append(P(clauses[1] + f" Permits for {project} remain the responsibility of the town."))
            blocks.append(P(clauses[6] + f" The successful bidder will attend weekly meetings for {project}."))
            blocks.append(P(f"All communication about this bid for {project} must be in writing to {ctx['dept'].get('email', '')}. "
                            f"Questions received after the deadline of {ent.get('bid_due', date_text)} may not be answered. " + varied_note(rng)))
            blocks.append(P(f"The bid opening will be public and the tabulation will be posted with this file for {project}. "
                            f"Staff will keep the bid envelopes for the appeal period after the award on {date_text}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_purchase_order(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Purchase Order {ent['number']}"
    date_text = ctx["date_text"] or ent["issued"]
    ctx["refs"].update({"po": ent["number"], "vendor": ent["vendor"], "project": ent["project"]})
    blocks = head(ctx, title, ent["number"])
    vendor, project, amount = ent["vendor"], ent["project"], ent["amount"]
    lines = pick_many(rng, PO_LINE_ITEMS, 3)
    note = pick(rng, INVOICE_NOTES)
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [
            ["PO number", ent["number"]], ["Vendor", vendor], ["Vendor ID", ent["vendor_id"]],
            ["Project / purpose", project], ["Amount", amount], ["Issued", date_text], ["Status", "Approved"],
        ]))
        blocks.append(P(f"Authorized by the {ctx['dept']['name']}. The finance office will match the invoice to this purchase order before payment. Date: {date_text}."))
        blocks.append(P(f"Line items for {project}: {lines[0]}; {lines[1]}; and {lines[2]}. {note}"))
    elif v == 2:
        blocks.append(P(_p(rng, [
            f"Please supply the goods or services for {project} as quoted. This purchase order authorizes {amount} payable to {vendor} on {date_text}.",
            f"This order confirms {amount} for {vendor} for the work or supplies described under {project}, dated {date_text}.",
            f"Authorization is given to {vendor} for {project} up to {amount} as of {date_text}.",
            f"The city approves {amount} payable to {vendor} for {project} under this purchase order dated {date_text}.",
        ])))
        blocks.append(P(f"Reference the PO number {ent['number']} on all invoices and packing slips. Deliver to the address shown in the vendor file or to the project site. Items: {lines[0]}; {lines[1]}."))
        blocks.append(P(f"Purchasing note: {note} This order is recorded for {project} on {date_text}."))
        blocks.append(SIG([f"Approved by {ctx['dept']['officer']}, {ctx['dept']['name']}"]))
    elif v == 3:
        blocks.append(H("Line Items"))
        blocks.append(TABLE(["Line", "Description", "Qty", "Amount"], [
            ["1", lines[0], str(rng.randrange(1, 8)), money(rng, 200, 21000)],
            ["2", lines[1], str(rng.randrange(1, 4)), money(rng, 150, 12000)],
            ["3", lines[2], "1", "Included"],
        ]))
        blocks.append(P(f"Vendor: {vendor}. Project: {project}. PO {ent['number']} issued {date_text}. {note}"))
    elif v == 4:
        blocks.append(SUB("Encumbrance Notice"))
        blocks.append(P(_p(rng, [
            f"PO {ent['number']} encumbers {amount} in the account for {project}. Vendor {vendor} may invoice after delivery or at the billing milestones stated in the contract. Notice dated {date_text}.",
            f"Purchase order {ent['number']} reserves {amount} for {project}. {vendor} may submit an invoice after delivery or at the contract billing milestones. Dated {date_text}.",
            f"This notice encumbers {amount} against {project} under PO {ent['number']}. Invoices from {vendor} are payable after delivery or the stated milestone. Notice date {date_text}.",
            f"The finance office encumbered {amount} for {project} on PO {ent['number']}. {vendor} may bill upon delivery or at a contract milestone. Date: {date_text}.",
            f"Encumbrance notice for {ent['number']}: {amount} is reserved for {project}. {vendor} shall invoice after delivery or at the contract milestone. Issued {date_text}.",
        ]) + " " + varied_note(rng)))
        blocks.append(P(f"This purchase order does not authorize work outside the scope of the project. Item list: {lines[0]}, {lines[1]}. {note}"))
    elif v == 5:
        blocks.append(P(f"Purchase order {ent['number']} to {vendor} for {project}. Authorized amount {amount}. Issued {date_text}."))
        blocks.append(B(f"Vendor ID: {ent['vendor_id']}"))
        blocks.append(B(f"Project: {project}"))
        blocks.append(B(f"Items: {lines[0]}; {lines[1]}"))
        blocks.append(B("Terms: net 30 unless the vendor agreement states otherwise"))
        blocks.append(P(f"Purchasing note for {ent['number']}: {note} This order relates to {project} and was issued on {date_text}."))
    else:
        blocks.append(SUB("Purchasing Record"))
        blocks.append(P(_p(rng, [
            f"Request: {project}. Selected vendor: {vendor}. Quoted amount: {amount}. Purchase order {ent['number']} was issued on {date_text} and sent by email to the vendor contact.",
            f"Purchase order {ent['number']} was issued to {vendor} for {project} in the amount of {amount} on {date_text}.",
            f"On {date_text} the city issued {ent['number']} to {vendor} for {project} at the quoted amount of {amount}.",
            f"Staff selected {vendor} for {project} and issued purchase order {ent['number']} dated {date_text} for {amount}.",
            f"Purchase order {ent['number']} for {project} was sent to {vendor} by email on {date_text}; the quote was {amount}.",
        ]) + " " + _p(rng, [
            "A copy is filed with the project and finance records.",
            "The vendor was asked to reference the order on the invoice.",
            "Delivery is expected at the site shown on the order.",
            "The department confirmed the funds are available.",
        ]) + " " + _p(rng, [
            "The line detail was checked against the quote.",
            "The finance office will match the invoice to this order.",
            "A receiving report is required before payment.",
            "The vendor contact was copied on the confirmation.",
        ])))
        blocks.append(P(f"The purchase order is filed with the project and finance records. Line detail: {lines[0]}; {lines[1]}; {lines[2]}. {note} " + _p(rng, [
            "The order was recorded in the purchasing log.",
            "A copy was sent to accounts payable.",
            "The quote is attached to the file.",
            "The department will confirm delivery.",
        ])))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_invoice(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Invoice {ent['number']}"
    date_text = ctx["date_text"] or ent["date"]
    ctx["refs"].update({"vendor": ent["vendor"], "po": ent["po"], "project": ent["project"]})
    blocks = head(ctx, title, ent["po"])
    vendor, amount = ent["vendor"], ent["amount"]
    lines = pick_many(rng, BILLING_LINE_ITEMS + PO_LINE_ITEMS, 3)
    note = pick(rng, INVOICE_NOTES)
    if v == 1:
        blocks.append(SUB("Remit To"))
        blocks.append(P(f"{vendor}\n{ent['address']}\nContact: {ent['vendor_contact']}\nEmail: {ent['vendor_email']}\nPhone: {ent['vendor_phone']}"))
        blocks.append(TABLE(["Description", "Amount"], [
            [f"{lines[0]} for {ent['project']}", money(rng, 500, 18000)],
            [lines[1], money(rng, 200, 9000)],
            ["Tax", "$0.00"], ["Total due", amount],
        ]))
        blocks.append(P(f"Please reference invoice {ent['number']} and PO {ent['po']} issued on {date_text}. Payment terms are net 30. {note}"))
    elif v == 2:
        blocks.append(P(f"Invoice {ent['number']} from {vendor} to the {ctx['town']} for {ent['project']}. Amount due: {amount}. Purchase order: {ent['po']}. Invoice date: {date_text}."))
        blocks.append(P(f"Line detail: {lines[0]}; {lines[1]}. This invoice is submitted for payment on {date_text}. Please remit to the address on file. Thank you for your prompt payment."))
        blocks.append(P(f"Billing note: {note}"))
        blocks.append(SIG([f"{ent['vendor_contact']}, {vendor}"]))
    elif v == 3:
        blocks.append(H("Invoice Detail"))
        blocks.append(TABLE(["Date", "Item", "Reference", "Amount"], [
            [date_text, lines[0], ent["po"], money(rng, 400, 15000)],
            [date_text, lines[1], ent["po"], money(rng, 150, 7000)],
            [date_text, lines[2], ent["number"], "Included"],
        ]))
        blocks.append(P(f"Vendor: {vendor}. Project: {ent['project']}. Invoice number {ent['number']} dated {date_text}. {note}"))
    elif v == 4:
        blocks.append(P(_p(rng, [
            f"To: Accounts Payable, {ctx['town']}. Re: Invoice {ent['number']} against purchase order {ent['po']}. Date: {date_text}.",
            f"Accounts Payable, {ctx['town']}: payment request for invoice {ent['number']} under PO {ent['po']}, dated {date_text}.",
            f"Re: invoice {ent['number']} / purchase order {ent['po']} for {ctx['town']}. Date: {date_text}.",
            f"To the finance office: enclosed invoice {ent['number']} against {ent['po']} for {ctx['town']}, dated {date_text}.",
            f"Invoice {ent['number']} for {ctx['town']} accounts payable; PO {ent['po']}; date {date_text}.",
            f"Payment request from accounts payable: invoice {ent['number']}, PO {ent['po']}, dated {date_text}.",
        ])))
        blocks.append(P(f"Dear Finance Office: Enclosed is invoice {ent['number']} for {amount} for work under {ent['project']}. The work was completed and inspected as required. Items include {lines[0]} and {lines[1]}. Please process for payment under the terms of our agreement."))
        blocks.append(P(f"Note: {note} Sincerely, {ent['vendor_contact']}, {vendor}."))
    elif v == 5:
        blocks.append(TABLE(["Field", "Value"], [
            ["Invoice", ent["number"]], ["Vendor", vendor], ["PO", ent["po"]],
            ["Project", ent["project"]], ["Amount", amount], ["Date", date_text], ["Status", "Submitted"],
            ["Line items", "; ".join(lines)],
        ]))
        blocks.append(P(f"The finance office will match this invoice to the receiving record and purchase order {ent['po']} before payment. Item detail: {lines[0]}; {lines[1]}. {note}"))
    else:
        blocks.append(P(f"Invoice summary for {ent['project']}: {vendor} billed {amount} on {date_text}. The invoice is filed against PO {ent['po']}. Items: {lines[0]}; {lines[1]}."))
        blocks.append(P(f"Any discrepancy should be reported to {ctx['dept']['email']}. Payment is subject to the town's normal approval process. {note}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_election_filing(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ent["date"]
    is_campaign = kind == "campaign_finance_filing"
    title = f"Campaign Finance Report {ent['number']}" if is_campaign else f"Election Filing {ent['number']}"
    ctx["refs"].update({"election": ent["number"], "candidate": ent["candidate"], "year": ent["year"]})
    blocks = head(ctx, title, ent["number"])
    candidate = ent["candidate"]
    lines = pick_many(rng, CAMPAIGN_ITEMS, 4)
    note = pick(rng, FILING_NOTES)
    if v == 1:
        blocks.append(P(f"Filing for {ent['title']}. Candidate or committee: {candidate}. Election year: {ent['year']}. Date received: {date_text}."))
        blocks.append(TABLE(["Field", "Value"], [
            ["Filing number", ent["number"]], ["Type", ent["title"]],
            ["Filed", date_text], ["Candidate", candidate], ["Period", str(ent["year"])],
        ]))
        blocks.append(P(f"This filing is part of the public election record for {ctx['short']} dated {date_text} under reference {ent['number']}. It is available for inspection in the clerk's office. {note}"))
    elif v == 2:
        blocks.append(SUB("Statement of Contributions and Expenditures"))
        rows = [[choose(rng, lines), money(rng, 25, 2500), choose(rng, ["Cash", "Check", "Card"]), str(ent["year"])] for _ in range(6)]
        blocks.append(TABLE(["Item", "Amount", "Method", "Year"], rows))
        blocks.append(P(f"Prepared for {candidate} and filed on {date_text}. Total reported activity is shown in the table; supporting receipts are on file with the filer. {note}"))
        blocks.append(P(f"Report summary for {ent['number']} dated {date_text}: the committee reported activity in the categories listed above for the {ent['year']} cycle. {pick(rng, FILING_NOTES)}"))
    elif v == 3:
        blocks.append(P(f"To the {ctx['dept']['name']}: I am filing the enclosed {ent['title'].lower()} for {candidate} on {date_text}. I certify that the information is true to the best of my knowledge."))
        blocks.append(P(f"Signature: {candidate}. Date: {date_text}. Filing reference {ent['number']}. {note}"))
        blocks.append(P(f"Items reported: {lines[0]}; {lines[1]}; {lines[2]}. {pick(rng, FILING_NOTES)}"))
    elif v == 4:
        blocks.append(TABLE(["Date", "Activity", "Amount"], [
            [date_text, choose(rng, lines), money(rng, 40, 900)],
            [date_text, choose(rng, lines), money(rng, 25, 1500)],
            [date_text, choose(rng, lines), money(rng, 10, 300)],
        ]))
        blocks.append(P(f"Filer: {candidate}. Report {ent['number']} received {date_text}. For questions contact {ctx['dept'].get('email', '')}. {note}"))
    elif v == 5:
        blocks.append(SUB("Nomination or Notice"))
        blocks.append(P(f"Notice is given that {candidate} has filed for office or filed the required report ({ent['title']}) on {date_text}. The filing was received by the {ctx['dept']['name']} for the {ent['year']} election cycle."))
        blocks.append(P(f"The filing is open to public inspection. Copies are available under the public records rules. {note}"))
    else:
        blocks.append(N(f"Filer: {candidate}"))
        blocks.append(N(f"Filing: {ent['title']}"))
        blocks.append(N(f"Year: {ent['year']}"))
        blocks.append(N(f"Receipt date: {date_text}"))
        blocks.append(N(f"Items: {lines[0]}; {lines[1]}"))
        blocks.append(P(f"This record is retained with the other election filings for the same year. {note} Date received: {date_text}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks

# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Hand-written sentence pools used to vary generated document prose."""

from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORDING = HERE / "wording"


def load_wording(name: str):
    return json.loads((WORDING / name).read_text(encoding="utf-8"))


def pick(rng: random.Random, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def pick_many(rng: random.Random, options: list[str], count: int) -> list[str]:
    if count <= len(options):
        return rng.sample(options, count)
    result = list(options)
    while len(result) < count:
        result.extend(options)
    return result[:count]


MEETING_OPENERS = [
    "The meeting was called to order at {time} by {chair}, who led the roll call.",
    "{chair} opened the meeting at {time} and confirmed that a quorum was present.",
    "At {time}, {chair} called the session to order and asked the clerk to record the roll.",
    "The presiding officer, {chair}, began the meeting at {time} and noted that notice had been posted.",
    "{chair} convened the meeting at {time}; the clerk read the notice and confirmed the posting date.",
    "The body met in the {room} at {time} with {chair} presiding and took the roll.",
]
MEETING_ATTEND = [
    "Present were {attendees}. Absent: {absent}.",
    "The roll call recorded {attendees} as present and {absent} as absent.",
    "Members answering to the roll were {attendees}; {absent} was excused.",
    "Those present included {attendees}, with {absent} not answering the roll.",
    "The clerk recorded the following attendance: {attendees}. Absent from the room: {absent}.",
    "Quorum was established with {attendees}. The clerk noted that {absent} was away.",
]
MOTION_PHRASES = [
    "On a motion by {mover} and a second by {seconder}, the body voted {vote} to {action}.",
    "{mover} moved to {action}; {seconder} seconded. The roll call was {vote} and the motion carried.",
    "A motion from {mover}, seconded by {seconder}, to {action} passed on a {vote} vote.",
    "After discussion, {mover} offered a motion to {action}. It was seconded by {seconder} and carried {vote}.",
    "{seconder} seconded {mover}'s motion to {action}; the vote was recorded as {vote} in favor.",
    "The chair recognized {mover}, who moved to {action}. With {seconder} seconding, the vote was {vote}.",
]
PUBLIC_COMMENTS = [
    "A resident from {street} asked how long the work on {project} would block the driveway and whether notice would go out before paving.",
    "A neighbor near {address} told the body that dust from the {project} site had been settling on parked cars and asked for a water truck.",
    "Two residents spoke about traffic on {street} during the {project} detours; both asked for a lower speed limit while the detour is active.",
    "A shop owner near {street} asked whether deliveries would still be allowed during construction and requested a loading zone sign.",
    "A parent from {street} asked the body to keep the crosswalk open during the school year and to check the timing of the pedestrian signal.",
    "A resident asked about the status of case {case} and whether the owner had been given time to correct the condition.",
    "A speaker asked the body to explain the increase in the utility rate and how the low-income payment plan would work.",
    "A member of the public asked when the {project} reports would be posted and whether the cost estimate would be updated.",
    "A resident from {street} raised concerns about storm drainage near the culvert and asked for the inspection log.",
    "A neighbor asked whether the town had received a bid from a local contractor for {project} and how the award would be scored.",
    "A speaker asked the body to look at the noise from the generator at {address} and to confirm whether a permit was required.",
    "A resident thanked the crew for the snow removal on {street} and asked for a schedule for the plow route next winter.",
]
PUBLIC_REPLIES = [
    "Staff answered that the contractor would distribute door hangers at least 48 hours before any driveway closure.",
    "The engineer replied that the dust control plan requires watering twice a day during dry weather and that the crew would log each application.",
    "The public works lead explained that the detour would remain in place for about two weeks and that signs had been ordered.",
    "The clerk said the request would be logged and that the resident would receive a written reply within the response period.",
    "The department head agreed to check the signal timing and report back at the next meeting.",
    "The body directed staff to send the resident a copy of the inspection log and the contact name for the contractor.",
    "Staff explained that the rate change was adopted by ordinance and that the customer service office would mail a notice before the first bill.",
    "The chair asked staff to bring back a cost estimate and a schedule for the drainage check at the next session.",
    "The body asked the attorney to review the notice before any further correspondence goes out.",
    "Staff noted that the bid opening was public and that the tabulation would be placed in the project file once reviewed.",
]
AGENDA_ACTIONS = [
    "approve the minutes of the previous meeting",
    "receive the staff report on {project}",
    "authorize the advertisement for bids on {project}",
    "approve change order number {change_no} for {project}",
    "refer permit {permit} to the inspector for a written report",
    "accept the bid tabulation for {project}",
    "approve invoice {invoice} from {vendor}",
    "set a public hearing on the rate ordinance",
    "direct staff to schedule a site visit at {address}",
    "approve the purchase order for {project}",
    "receive the report on case {case} and direct a compliance check",
    "approve the design contract for {project}",
    "adopt the resolution supporting the grant application",
    "authorize the clerk to send notice to the abutters of {address}",
]

PERMIT_NOTES = [
    "The applicant submitted revised plans on {date_text} showing the stair location moved to the side wall.",
    "Plan review returned one comment about the guardrail height; the designer replied with a revised sheet the same week.",
    "The zoning office confirmed that the parcel is in district {zoning} and that the proposed footprint meets the setback line.",
    "The contractor asked for a footing inspection before the gravel was compacted; the inspector asked for the grade certificate first.",
    "A neighbor emailed about construction hours; staff confirmed the work must stay within the hours printed on the permit card.",
    "The owner requested a revision to add a window in the rear wall; the revision was logged against the same permit number.",
    "The plumbing line was moved to avoid the existing sewer main; the change was marked on sheet A-2 and initialed by the reviewer.",
    "The electrical service upgrade needed a load calculation; the electrician sent the sheet and it was attached to the file.",
    "The permit card was posted in the front window and the inspector checked it during the first site visit.",
    "The site plan shows a temporary driveway across the lawn; staff asked for a gravel pad so mud would not reach the street.",
    "The applicant paid the fee on {date_text} and the receipt was placed in the paper file with the plan set.",
    "A stop-work note was considered because the footing was poured early; the contractor produced the stamped approval sheet and the note was cleared.",
    "The fire department asked that the address numbers be visible from the street before the final inspection.",
    "The surveyor's drawing shows the corner pin at the rear of the lot; the inspector compared it with the assessor sketch.",
    "A window replacement at the front of the building needed approval because the district rule covers street-facing changes.",
    "The solar array layout was checked against the setback from the side lot line and found to fit within the allowed area.",
    "The owner asked whether a shed under the size limit needed a permit; staff confirmed that this permit covers the larger structure only.",
    "The deck ledger attachment was described in the plan notes, and the inspector asked for a photo before the framing inspection.",
    "The tenant finish plan changed the exit door swing; the building official asked for the revised door schedule.",
    "The roof replacement removed two layers of shingles and the dumpster was placed on the driveway without blocking the sidewalk.",
]
INSPECTION_OBSERVATIONS = [
    "The footing trenches were clean and the forms matched the approved plan; steel chairs were in place at the required spacing.",
    "Framing members were straight and the header over the wide opening had the specified number of plies.",
    "The rough electrical boxes were set at the height shown on the plan and the grounding bond was visible at the panel.",
    "The plumbing vents were stubbed through the roof line and the water lines were supported at the required intervals.",
    "The insulation was installed with the vapor barrier facing the heated side and the attic hatch had a weather strip.",
    "The handrail at the new stair was solid, but the spacing between balusters was wider than the code limit.",
    "The contractor had not installed the joist hangers on the rear addition, so the inspection was marked for correction.",
    "The deck guardrail was missing two fasteners and the top rail had not been trimmed to the approved height.",
    "The final grading sloped toward the house on one side; the inspector asked for a swale before the certificate could issue.",
    "The electrical panel had the required breaker labels and the smoke alarms were wired together as shown.",
    "The water heater pressure relief line ran to the floor drain and the expansion tank was strapped to the wall.",
    "The ramp slope was within the limit, but the landing at the door needed a level area of the full width.",
    "The roof flashing at the chimney looked new and the shingles were laid straight across the valley.",
    "The plumbing test held pressure for the required time and the cleanout was accessible at the side yard.",
    "The furnace flue clearance was tight against the framing; the installer was asked to add a shield and call back.",
]
INSPECTION_FOLLOWUPS = [
    "A re-inspection was scheduled for the following week and the contractor was told to call the office after the items are fixed.",
    "The inspector left a correction card at the door and emailed the contractor a short list of items to complete.",
    "No follow-up was needed; the next stage may proceed and the card was updated in the permit file.",
    "The office sent the correction notice by email and noted that a re-inspection fee may apply if the second visit fails.",
    "The owner asked for a copy of the report; staff confirmed the copy would go out with the inspection record.",
    "The inspector asked the contractor to send photos of the repair before the next visit so the office can update the file.",
    "A note was added to the permit so the final inspector would check the correction items first.",
    "The file was flagged for a check at the final inspection because one item could not be fully viewed from grade.",
]
CASE_OBSERVATIONS = [
    "The site visit confirmed tall grass reaching the curb and two abandoned tires near the side fence.",
    "The inspector photographed the trailer parked on the lawn with an expired plate and no visible tie-down.",
    "The porch stair treads were missing and the railing at the landing was loose at the post.",
    "The trash bags and broken furniture had been at the curb for more than a week and had not been tagged for pickup.",
    "The sign measured taller than the limit and had been placed within the sight triangle at the corner.",
    "The fence at the rear of the lot was installed on the setback line and exceeded the height allowed in the district.",
    "The contractor had begun work without the permit card posted and the foundation forms were already set.",
    "The owner showed a receipt for the repair and asked for a second look at the drainage pipe on Monday.",
    "The inspector noted that a temporary barrier had been placed at the stream bank but silt had still reached the culvert.",
    "The complaint describes a strong odor from the property; the inspector found standing liquid near the rear drain.",
    "The vehicle had been moved behind the garage and the grass had been cut back from the fence line.",
    "The property owner said the shed predates the current bylaw and provided an old tax card to support the claim.",
]
CASE_ACTIONS = [
    "A written notice was mailed to the owner of record and a copy was placed in the case file.",
    "The owner was given ten days to correct the condition and told that a fine could follow if it remained.",
    "The department sent a second letter by certified mail after the first notice was returned.",
    "The owner called to say the repair was scheduled and asked for an extra week; staff agreed and noted the call.",
    "The officer photographed the property on the second visit and marked the condition as corrected.",
    "The case was referred to the legal office for review after the deadline passed with no response.",
    "An inspection appointment was left on the door tag and the owner called back the next morning.",
    "Staff confirmed with the zoning office that the structure is nonconforming and closed the notice on that basis.",
    "The owner submitted a permit application and the case was held open until the permit review is complete.",
    "The inspector found that the property had been cleaned and closed the case with a compliance note.",
]
CONTRACT_CLAUSES_SHORT = [
    "The contractor shall carry general liability and auto coverage and shall name the town as an additional insured.",
    "The contractor shall obtain all permits needed for the work and shall keep the permit card posted at the site.",
    "The town may require the contractor to correct defective work within ten days of written notice.",
    "Payment shall be made on approved invoices, net 30, and the town may withhold retainage as stated in the schedule.",
    "The contractor shall protect trees and utilities near the work zone and shall keep the site clear of debris.",
    "Time is of the essence; the work shall be substantially complete by the date in the project schedule unless extended in writing.",
    "The contractor shall provide weekly progress notes and shall attend the regular project meeting at the town office.",
    "The town may terminate the agreement for cause after a written cure period of seven days.",
    "The contractor shall restore any disturbed pavement, lawn or sidewalk to the condition shown in the plans.",
    "The contractor shall pay all workers the wages required by law and shall keep payroll records for inspection.",
]
CONTRACT_SCOPE_BITS = [
    "remove and replace the damaged pavement section along {street}",
    "replace the failed culvert barrel and reset the headwall stones",
    "relocate the water main and reconnect the service lines on {street}",
    "rebuild the sidewalk and install new curb ramps at the crossing near {address}",
    "line the existing water main and restore the road surface after testing",
    "install the new playground surface, drainage layer and border timbers",
    "repair the roof flashing, replace damaged panels and seal the parapet",
    "clean the storm drain, repair the outfall and reseed the disturbed bank",
    "install the metering equipment, test the connection and train the utility operator",
    "strip and resurface the parking lot, restripe the stalls and replace the signs",
    "repair the bridge deck, replace the rail posts and repave the approaches",
    "remove the leaning trees, chip the limbs and repair the damaged fence line",
]
BID_EVALUATION_NOTES = [
    "The bid form was complete and the unit prices matched the extension sheet.",
    "The bidder listed the required insurance limits and included the certificate in the envelope.",
    "Two references were contacted and both described work completed on schedule.",
    "The bidder's equipment list showed a paver and roller that meet the specification.",
    "One addendum was issued and the bidder acknowledged it on the signature page.",
    "The required bid bond was included and the surety letter was dated before the deadline.",
    "The bidder requested a clarification on the traffic control quantity and answered in writing.",
    "The bid included an alternate for the sidewalk ramp that was priced separately as requested.",
    "The contractor's safety plan listed a responsible person and a weekly toolbox talk.",
    "The bid package was received before the deadline stamp and the envelope was logged in the bid folder.",
]
LEGAL_SECTIONS = [
    "The question presented is whether the town may {action} under the current ordinance and the state records statute.",
    "The file for {address} and case {case} was reviewed together with the notices sent by the inspector.",
    "The governing body should document its findings in a written decision and send a copy to the affected party.",
    "The applicable procedure requires notice and an opportunity to be heard before the action becomes final.",
    "The town's authority is limited by the terms of the adopted bylaw and by the deadline stated in the notice.",
    "If the affected party appeals, the record should include the inspection notes, the photographs and the correspondence.",
    "Counsel should be consulted before releasing any document that contains advice given to the governing body.",
    "The contract language limits the town's exposure and the insurance requirement should be confirmed before work begins.",
    "The state statute allows the town to charge a copying fee and requires a written response within the stated time.",
    "The proposed action carries limited risk if staff follows the notice steps and keeps a complete file.",
    "A short written memo to the file will be enough to show that the body considered the comments before voting.",
    "The town may ask the applicant for more information, but the request must be sent in writing and logged.",
]
FIRE_CONDITIONS = [
    "Smoke was visible from the rear of the building when the first engine arrived.",
    "The alarm panel showed a fault on the second floor and the crew checked each room.",
    "The fire was confined to a single closet and the wall behind it was opened to check for extension.",
    "The chimney flue had a heavy buildup and the owner was given a referral for a cleaning and inspection.",
    "The cooking area was clear and the suppression hood had been serviced earlier in the year.",
    "Crews stretched a line to the side door and ventilated the stairwell before entering.",
    "The owner had already used two extinguishers and the drywall was hot to the touch.",
    "No smoke was showing on arrival, but the detector in the hallway was still sounding.",
    "The fire spread into the attic through a gap at the chimney and the roof crew was called to assist.",
    "The vehicle fire was knocked down quickly and the fuel spill was contained with absorbent.",
]
POLICE_NARRATIVE_BITS = [
    "Dispatch sent {officer} to {location} after a caller reported {incident_type_lower} and gave a description of the person involved.",
    "On arrival the officer spoke with the reporting party, who said the issue began about an hour earlier near the mailbox.",
    "The officer checked the area and noted that the gate was open and a light was on inside the side window.",
    "A neighbor provided a statement and said they saw a vehicle leave toward {street} shortly before the call.",
    "The officer photographed the damaged section and collected two pieces of mail as evidence for the report.",
    "The reporting party declined ambulance transport and signed a short statement before the officer cleared the scene.",
    "The officer located the person described a few blocks away and confirmed the identification with the dispatcher.",
    "The officer issued a written warning and explained the process for filing a complaint with the court.",
    "A witness gave a phone number and asked that the contact information be kept out of the public copy of the report.",
    "The officer reviewed the body camera log and noted that the camera was activated when the officer stepped out of the vehicle.",
    "The vehicle was towed by a local company and the driver was given the case number for the insurance claim.",
    "The officer walked the property line with the owner and recorded the measurements of the damaged fence section.",
    "The officer confirmed that no one was injured and that the property owner would send an estimate to the department.",
    "The report was completed the same shift and forwarded to the records clerk for indexing.",
    "The officer asked the fire department to check a smoke alarm that was still chirping in the hallway.",
    "The officer noted that the street light near the corner was out and sent a work request to public works.",
]
POLICE_DISPOSITIONS = [
    "The matter was closed after the reporting party declined to pursue charges.",
    "The report was forwarded to the investigations unit for review of the video index entry.",
    "The officer cleared the scene and marked the case as cleared by contact.",
    "A copy of the report was provided to the involved parties with the witness contact removed.",
    "The case remains open pending a follow-up interview with the neighbor who saw the vehicle.",
    "The property owner signed a no-trespass notice and the officer logged it with the report.",
    "The officer issued a citation and set a court date in the summons.",
    "The report was reviewed by the shift supervisor and approved for the records system.",
]
HOUSING_NOTES = [
    "The household provided pay stubs for the last two months and a signed landlord statement.",
    "The inspection found the roof leak over the kitchen and a loose handrail at the back steps.",
    "The applicant asked for a ramp at the front door because a family member uses a walker.",
    "The contractor's estimate came in under the grant cap and the work scope was approved.",
    "The file was placed on the waitlist while the program budget is reviewed.",
    "A tenant reported that the heat had been out for two days and the landlord had not returned the call.",
    "The home repair grant was closed after the final inspection and the payment was sent to {vendor}.",
    "The applicant sent a letter asking why the application was denied and the file was forwarded for review.",
]
LIBRARY_NOTES = [
    "The event drew a full room and the sign-in sheet was filed with the program report.",
    "The trustee packet included the circulation summary and the budget request for the coming year.",
    "A visitor asked for large print books and the librarian noted the request for the next order.",
    "The meeting room was booked for the book sale and the friends group brought in two tables.",
    "The historical collection received a box of photographs and the item was logged in the finding aid.",
    "The summer reading program used the side lawn and the staff set out extra chairs.",
    "A borrower reported a damaged book and the item was withdrawn from the shelf list.",
    "The board discussed the roof repair and asked the librarian to get two more estimates.",
]
UTILITY_NOTES = [
    "The reading was taken from the outside meter and the photo showed a clear dial face.",
    "The prior bill was based on an estimate, so this statement includes the catch-up usage.",
    "The customer asked about a leak on the irrigation line and a field check was scheduled.",
    "A payment posted two days after the due date and the late notice was reversed.",
    "The meter was replaced after the touch pad stopped transmitting and the final read was recorded.",
    "The account was moved to the new owner on the closing date and the deposit was transferred.",
    "The sewer charge is based on winter water use and was adjusted when the customer sent a pool fill receipt.",
    "A service order was opened for low pressure and the crew flushed the hydrant on {street}.",
    "The budget plan was offered after the balance exceeded two months of average usage.",
    "The meter reading route changed this cycle and the reader noted a locked gate at the first visit.",
]
BILLING_LINE_ITEMS = [
    "Monthly base charge", "Electric usage - first tier", "Electric usage - second tier",
    "Water usage per thousand gallons", "Sewer charge based on winter average", "Meter reading fee",
    "Late payment charge", "Leak adjustment credit", "Street light charge", "Solid waste collection",
    "Reconnection fee", "Hydrant flush charge", "Budget billing adjustment", "Prior balance transfer",
    "Paper statement fee", "Returned payment charge", "Line extension surcharge", "Meter test fee",
]
PO_LINE_ITEMS = [
    "Aggregate base course, delivered to the job site", "Traffic control signs and barricades",
    "Asphalt tack coat and paving materials", "Ductile iron pipe and gaskets",
    "Catch basin grates and frames", "Portland cement concrete for curb and gutter",
    "Sign posts and reflective sheeting", "Engineering review and construction inspection hours",
    "Temporary fencing and silt fence", "Portable toilet rental for the work zone",
    "Equipment rental - mini excavator with operator", "Topsoil, seed and erosion blanket",
    "Survey crew for layout and as-built notes", "Bridge rail timber and galvanized bolts",
    "Water main valves and valve boxes", "Labor for punch list and cleanup",
    "Mailing and printing of project notices", "Meter vault riser assembly",
]
INVOICE_NOTES = [
    "Work was completed as described in the approved scope and inspected by the department.",
    "This invoice covers the period from the previous statement through the service date shown.",
    "Payment is requested on the attached purchase order; the delivery ticket is on file with the department.",
    "The amount shown reflects the contract unit prices and the approved quantity for this draw.",
    "The vendor requests a remittance advice with the payment so the account can be credited correctly.",
    "A revised invoice replaces the earlier copy because the sales tax line was removed.",
    "The crew returned to finish the punch list items noted in the inspection report.",
    "The materials were delivered to the site in two loads and signed for by the crew lead.",
    "The invoice includes the approved change order and the credit for unused material.",
    "Please send the payment to the vendor address shown; questions can go to the contact listed above.",
]
LICENSE_NOTES = [
    "The holder confirmed that the information on the application is current and complete.",
    "A fire inspection is required before the license can be renewed for the next term.",
    "The license must be posted at the entrance and shown on request to the inspector.",
    "A change in manager or corporate structure requires a new filing within thirty days.",
    "The fee was received and the receipt is attached to the file copy.",
    "The police department reviewed the application and had no objection.",
    "The renewal notice was mailed to the address on record and no change was reported.",
    "A public hearing notice was posted at the town office and on the bulletin board.",
    "The kennel inspection is due before the license period ends and will be scheduled by the animal control officer.",
    "The certificate expires at the end of the calendar year unless renewed with the clerk.",
]
LEGAL_TONE = [
    "Based on the documents reviewed, the town has a reasonable basis to proceed provided that the following steps are documented.",
    "The file does not show that the required notice was sent before the deadline, which raises a procedural risk.",
    "The safer course is to send a corrected notice and reset the response time rather than rely on the earlier letter.",
    "The statute does not require the town to create a new record, but it does require a written response to the requester.",
    "The governing body may approve the action by majority vote after the public comment period closes.",
    "The record should include the date and method of notice, the inspector's photographs and any reply from the owner.",
    "If the matter is appealed, the court will look at whether the decision was supported by the written findings.",
    "The contract's indemnification clause should remain in place unless the town obtains equivalent protection elsewhere.",
    "Because the document contains advice from counsel, parts of it may be withheld, but the factual attachments should be released.",
    "The recommended next step is to place the memo in the litigation hold folder and send a copy only to the officers with a need to know.",
]

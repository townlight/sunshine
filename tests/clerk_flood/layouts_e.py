# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for licences, utility records, annual reports, elections and assessor cards."""

from __future__ import annotations

from docbuild import (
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
    BILLING_LINE_ITEMS,
    LICENSE_NOTES,
    UTILITY_NOTES,
    pick_many,
)
from stories import active_projects


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


ASSESSOR_NOTES = [
    "The owner reported a new deck and the sketch was updated after the building permit closed.",
    "A sale of the property was recorded this year and the card was flagged for review of the price.",
    "The abatement application was filed with the board and a hearing date was set.",
    "The assessor compared the building area with the permit file and found the finished basement was omitted.",
    "The property is enrolled in the current use program for forest land and the acreage was verified.",
    "An inspection of the exterior found the condition rating should move from fair to average.",
    "The owner sent photographs of the new siding and the building description was amended.",
    "The board granted a partial abatement for a water damage claim and the value was reduced for one year.",
    "The parcel line was confirmed against the plan recorded with the registry and no change was made.",
    "The card was reviewed as part of the triennial revaluation and the land value was updated.",
    "A barn on the property was removed and the outbuilding value was taken off the card.",
    "The assessor noted that the house is used as a seasonal dwelling and changed the use code.",
]
ANNUAL_SECTIONS = [
    ("Town Clerk", "recorded births, marriages and deaths; issued dog licenses and business certificates; posted the warrants for the Annual and Special Town Meeting; kept the minutes and the official records of the town"),
    ("Selectboard", "met regularly, signed warrants, approved road work and contracts, and reviewed the budget with the Finance Committee"),
    ("Town Accountant", "reviewed receipts and expenditures against the budget, prepared the annual financial statements and reported any transfers approved by the Selectboard"),
    ("Treasurer", "deposited and reconciled receipts, managed the general fund, water account, cemetery funds and trust funds, and reported the balances at year end"),
    ("Tax Collector", "mailed real estate and personal property tax bills, collected payments and referred delinquent accounts as permitted by law"),
    ("Assessors", "reviewed property values, processed abatement applications and updated property cards for sales and new construction"),
    ("Finance Committee", "reviewed the annual budget and the warrant articles and made recommendations to the voters at Town Meeting"),
    ("Board of Health", "conducted food service, well and septic inspections, investigated complaints and issued permits for septic repairs"),
    ("Highway Department", "maintained roads, cleaned culverts, removed trees, sanded in winter and managed the road project files"),
    ("Police Department", "responded to calls for service, traffic stops and well-being checks and kept the police log at the station"),
    ("Fire Department", "responded to fire and rescue calls, inspected chimneys and alarms and provided mutual aid to neighboring towns"),
    ("Water Department", "collected water samples, sent them to the laboratory, read meters and updated service records"),
    ("Library Trustees", "held programs, managed the collection, reviewed the budget request and kept the library open to residents"),
    ("Council on Aging", "provided meal delivery, transportation vouchers and programs for older residents"),
    ("Conservation Commission", "reviewed wetland filings, conducted site visits and issued orders of condition"),
    ("Cemetery Commission", "maintained the cemetery grounds and recorded burial permits and plot assignments"),
]
ASSESSOR_BUILDING_USE = ["Single family", "Seasonal dwelling", "Farm building", "Two family", "Commercial", "Mixed use"]
ASSESSOR_CONDITION = ["average", "good", "fair", "poor", "excellent"]
ASSESSOR_HEAT = ["oil", "propane", "electric", "wood", "heat pump"]
ASSESSOR_STORIES = ["one", "one and a half", "two", "two and a half", "three"]


def build_license(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    if kind == "liquor_license":
        title = f"Liquor License File {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"], "holder": ent["holder"]})
    elif kind == "business_certificate":
        title = f"Business Certificate {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"], "business": ent["name"]})
    else:
        title = f"Dog License {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"number": ent["number"], "address": ent["address"], "dog": ent["dog"]})
    blocks = head(ctx, title, ref)
    notes = [n for n in pick_many(rng, LICENSE_NOTES, 3)]
    if kind == "dog_license":
        fields = [("License", ent["number"]), ("Owner", ent["owner"]), ("Dog", ent["dog"]),
                  ("Breed", ent["breed"]), ("Address", ent["address"]), ("Year", str(ent["year"])),
                  ("Status", ent["status"])]
    elif kind == "business_certificate":
        fields = [("Certificate", ent["number"]), ("Business", ent["name"]), ("Owner", ent["owner"]),
                  ("Address", ent["address"]), ("Filed", ent["filed"]), ("Year", str(ent["year"]))]
    else:
        fields = [("License", ent["number"]), ("Holder", ent["holder"]), ("Address", ent["address"]),
                  ("Type", ent["type"]), ("Status", ent["status"]), ("Year", str(ent["year"]))]
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [[k, val] for k, val in fields]))
        blocks.append(P(f"This record is issued or filed by the {ctx['dept']['name']} on {date_text}. Please keep the certificate or license available for inspection."))
        blocks.append(P(f"Office notes: {notes[0]} {notes[1]}"))
    elif v == 2:
        blocks.append(P(f"Record {ref} dated {date_text}: " + "; ".join(f"{k}: {val}" for k, val in fields) + ". " + varied_note(rng)))
        blocks.append(P(f"The applicant certified that the information provided is complete and accurate. Renewal is required as stated in the local rules. {notes[0]}"))
        blocks.append(P(f"Additional note for {ref}: {notes[1]} {notes[2]}"))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P(f"A copy of this record is on file with the town and may be inspected on request. Record date: {date_text}. {varied_note(rng)}"))
        blocks.append(P(f"Filing notes: {notes[0]} {notes[1]} {varied_note(rng)}"))
    elif v == 4:
        blocks.append(SUB("Notice to Applicant"))
        blocks.append(P(_p(rng, [
            f"Your application for {title.lower()} has been recorded on {date_text}. Reference {ref}. Status: {fields[-1][1]}.",
            f"This office received the {title.lower()} application on {date_text}; the file reference is {ref} and the current status is {fields[-1][1]}.",
            f"The record for {title.lower()} was entered on {date_text} under reference {ref}. Status: {fields[-1][1]}.",
            f"Reference {ref}: the {title.lower()} application was processed on {date_text} and now shows {fields[-1][1]}.",
        ])))
        blocks.append(P(f"If any information on this record changes, please notify the office in writing within 30 days. {notes[0]} {notes[1]}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Action", "By"], [
            [date_text, "Application received", ctx["dept"]["officer"]],
            [date_text, "Fee received", ctx["dept"]["officer"]],
            [date_text, "Record issued", ctx["dept"]["officer"]],
            [date_text, varied_note(rng), ctx["dept"]["officer"]],
        ]))
        blocks.append(P(f"Applicant or holder record {ref}. " + "; ".join(f"{k}: {val}" for k, val in fields[:3]) + f". {notes[0]} {notes[1]} {varied_note(rng)}"))
    else:
        blocks.append(H("Public Record Summary"))
        blocks.append(P(f"Reference {ref} dated {date_text}. " + ". ".join(f"{k} is {val}" for k, val in fields) + "."))
        blocks.append(P(f"This summary is provided for the public record on {date_text}. Contact {ctx['dept']['email']} with questions. {notes[1]} {notes[2]} {varied_note(rng)}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_utility(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    if kind == "utility_account_record":
        title = f"Utility Account Record {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"account": ent["number"], "address": ent["address"]})
        address, holder, usage, balance = ent["address"], ent["holder"], ent["usage"], ent["balance"]
    else:
        title = f"Water Quality Report {ent['number']}" if kind == "water_monitoring" else f"Water Service Record {ent['number']}"
        ref = ent.get("number", "WTR")
        ctx["refs"].update({"address": ent.get("address", ent.get("site", "")), "number": ref})
        address = ent.get("address", ent.get("site", ""))
        holder = ent.get("holder", "Water customer")
        usage = ent.get("usage", "6,000 gallons")
        balance = ent.get("balance", "$0.00")
    blocks = head(ctx, title, ref)
    notes = pick_many(rng, UTILITY_NOTES, 3)
    lines = pick_many(rng, BILLING_LINE_ITEMS, 3)
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [
            ["Account / record", ref], ["Service address", address], ["Customer / site", holder],
            ["Usage / result", usage], ["Balance / status", ent.get("result", balance)],
        ]))
        blocks.append(P(f"This record is maintained by the utility office on {date_text}. Customers should report leaks or meter problems promptly. {notes[0]}"))
        blocks.append(P(f"Billing detail for {address}: {lines[0]}; {lines[1]}. {notes[1]}"))
    elif v == 2:
        blocks.append(P(f"Billing period summary for {address} dated {date_text}. Account {ref}. Usage recorded: {usage}. Current balance: {balance}. Please pay by the due date on the statement."))
        blocks.append(P(f"If you believe the reading is wrong, contact the utility office at {ctx['dept']['phone']} before the due date. {notes[0]}"))
        blocks.append(TABLE(["Line", "Amount"], [
            [lines[0], money(rng, 18, 92)], [lines[1], money(rng, 25, 160)], ["Total", balance],
        ]))
        blocks.append(P(f"Service note recorded on {date_text}: {notes[1]} {notes[2]}"))
    elif v == 3:
        blocks.append(H("Monitoring Results"))
        rows = [[choose(rng, ["Lead", "Copper", "Nitrate", "Coliform bacteria", "Turbidity", "Chlorine residual"]),
                 choose(rng, ["below action level", "within range", "detected below limit", "resample required"]),
                 str(ent.get("year", ctx["doc_date"].year))] for _ in range(5)]
        blocks.append(TABLE(["Analyte", "Result", "Year"], rows))
        blocks.append(P(f"Site: {address}. Record {ref} dated {date_text}. Results are from the approved laboratory and are kept with the water department records. {notes[0]}"))
        blocks.append(P(f"Laboratory note for {ref}: {notes[1]} {notes[2]}"))
    elif v == 4:
        blocks.append(P(f"To the utility customer at {address}: We have reviewed account {ref} on {date_text}. The usage of {usage} was recorded for the period shown. The balance is {balance}."))
        blocks.append(P(f"If this is not your account or the information is wrong, please contact {ctx['dept']['email']} so we can correct the record. {notes[0]} {notes[1]}"))
        blocks.append(P(f"Account history note for {ref}: {lines[0]}; {lines[1]}. {notes[2]}"))
    elif v == 5:
        blocks.append(TABLE(["Date", "Reading / sample", "Note"], [
            [date_text, usage, "Current"], [date_text, choose(rng, ["Prior reading", "Lab result", "Field check"]), "Verified"],
        ]))
        blocks.append(P(f"Account {ref} at {address} dated {date_text}. " + (f"Result: {ent.get('result', 'normal')}." if "result" in ent else "Billing history is attached.")))
        blocks.append(P(f"Field note: {notes[0]} {notes[1]}"))
    else:
        blocks.append(SUB("Customer Service Note"))
        blocks.append(P(f"Account {ref}, service address {address}, dated {date_text}. The customer asked about usage of {usage} and balance {balance}. Staff reviewed the account and found no adjustment needed at this time."))
        blocks.append(P(f"Service notes: {notes[0]} {notes[1]} {notes[2]}"))
        blocks.append(P(f"A copy of this note is filed with the account record for {ref}. Charges reviewed: {lines[0]}; {lines[1]}."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


ANNUAL_DEPARTMENTS = [
    ("Town Clerk", "recorded deeds, vital statistics, dog licenses, business certificates and town meeting actions", "recording fees and license receipts"),
    ("Selectboard", "signed warrants, approved contracts, set meeting agendas and reviewed road and utility projects", "general government appropriations"),
    ("Town Accountant", "balanced the general ledger, prepared warrant reports and reconciled fund balances", "accounting and audit services"),
    ("Treasurer", "received tax payments, invested trust funds and reconciled bank statements each month", "treasurer receipts and interest"),
    ("Tax Collector", "billed real estate and personal property taxes, processed payments and referred delinquent accounts", "tax collections and abatements"),
    ("Assessors", "reviewed property values, processed abatements and updated cards for sales and new construction", "assessing operations"),
    ("Finance Committee", "reviewed the annual budget and every town meeting article and issued written recommendations", "finance committee expenses"),
    ("Board of Health", "inspected food service, wells, septic systems and nuisance complaints", "health inspections and clinics"),
    ("Highway Department", "patched pavement, cleaned culverts, plowed snow and maintained the road project files", "highway maintenance and winter operations"),
    ("Police Department", "answered calls for service, conducted traffic patrols and kept the daily police log", "police patrol and records"),
    ("Fire Department", "responded to fires and rescue calls, inspected alarms and provided mutual aid", "fire suppression and prevention"),
    ("Water Department", "collected samples, read meters, flushed hydrants and repaired service lines", "water operations and testing"),
    ("Library Trustees", "ran programs, bought books, maintained the building and kept circulation records", "library operations and collection"),
    ("Council on Aging", "delivered meals, issued transportation vouchers and ran senior center programs", "aging services and transportation"),
    ("Conservation Commission", "reviewed wetland filings, visited sites and issued orders of condition", "conservation administration"),
    ("Cemetery Commission", "maintained grounds, recorded burials and assigned plots", "cemetery care and records"),
    ("Planning Board", "reviewed subdivisions, site plans and zoning amendments", "planning board operations"),
    ("Zoning Board of Appeals", "heard variance and special permit applications and issued written decisions", "zoning appeal expenses"),
    ("Building Department", "issued building, wiring and plumbing permits and inspected construction", "permit review and inspections"),
    ("Animal Control", "answered dog complaints, picked up strays and inspected kennels", "animal control operations"),
    ("Historical Commission", "surveyed historic structures and maintained the local history collection", "historical records and surveys"),
    ("Town Counsel", "advised the Selectboard on contracts, records requests, zoning appeals and litigation holds", "legal services"),
    ("Town Moderator", "presided at Annual and Special Town Meeting and ruled on motions from the floor", "moderator expenses"),
    ("Board of Registrars", "registered voters, maintained the voter list and staffed the polls", "election administration"),
    ("Trustees of Trust Funds", "reviewed the cemetery and scholarship trust accounts and reported balances", "trust fund income"),
    ("Capital Planning Committee", "ranked road, building and equipment requests for the five year capital plan", "capital planning"),
    ("Community Preservation Committee", "reviewed open space, historic and housing proposals for town meeting action", "community preservation"),
    ("Tree Warden", "inspected public shade trees, ordered removals and supervised plantings", "tree maintenance"),
    ("Veterans Agent", "assisted veterans with benefit applications and recorded graves", "veterans services"),
    ("Emergency Management", "updated the emergency plan, checked shelters and ran the storm radio drill", "emergency preparedness"),
]


def _annual_long_sections(ctx: dict) -> list[tuple]:
    """Real annual report material: department narratives and financial schedules."""
    rng = ctx["rng"]
    year = ctx["doc_date"].year
    blocks: list[tuple] = [("pagebreak", None), H("DEPARTMENT REPORTS AND FINANCIAL SCHEDULES")]
    sections = list(ANNUAL_DEPARTMENTS)
    for extra_index, extra_name in enumerate([
        "Water Fund Detail", "Sewer Fund Detail", "Highway Garage Detail", "Library Building Detail",
        "Cemetery Trust Detail", "Scholarship Trust Detail", "Ambulance Account Detail",
        "Recreation Account Detail", "Snow Removal Account Detail", "Road Repair Account Detail",
        "Police Vehicle Account Detail", "Fire Equipment Account Detail", "Town Hall Utilities Detail",
        "Insurance Account Detail", "Retirement Contribution Detail", "Health Insurance Detail",
        "Fuel Account Detail", "Technology Account Detail", "Records Preservation Detail",
        "Conservation Land Detail",
    ]):
        sections.append((extra_name, "reported receipts and expenditures against the adopted account", "account detail"))
    while len(sections) < 80:
        base = ANNUAL_DEPARTMENTS[len(sections) % len(ANNUAL_DEPARTMENTS)]
        sections.append((f"{base[0]} Schedule {len(sections) - 29}", base[1], base[2]))
    for index, (name, duty, fund) in enumerate(sections[:80]):
        blocks.append(SUB(f"{name} - {year}"))
        blocks.append(P(
            f"The {name} {duty} during {year}. The annual return was filed with the town clerk and checked against the treasurer's books before this report was printed."
        ))
        blocks.append(P(
            f"Receipts and expenditures for {fund} are shown below for the fiscal year. Balances are stated after year end adjustments and unpaid warrants, and the detailed vouchers remain on file in the town office."
        ))
        rows = []
        for line in range(1, 19):
            month = ["July", "August", "September", "October", "November", "December",
                     "January", "February", "March", "April", "May", "June"][(line - 1) % 12]
            rows.append([f"{month} {1 + (line - 1) // 12}", money(rng, 500, 38000), money(rng, 300, 34000), money(rng, 0, 18000)])
        blocks.append(TABLE(["Month", "Appropriation", "Expenditure", "Balance"], rows))
    return blocks


def build_annual_report(ctx: dict) -> tuple[str, list[tuple]]:
    rng, v = ctx["rng"], ctx["variant"]
    year = ctx["doc_date"].year
    if year < 1999 or year > 2027:
        year = 2025
    title = f"Annual Town Report of {ctx['town']} for the Year {year}"
    blocks = head(ctx, title, f"Year {year}")
    projects = active_projects(ctx["world"], ctx["doc_date"], window_days=800) or ctx["world"]["projects"][:2]
    proj_names = ", ".join(p["name"] for p in projects[:2])
    blocks.append(P(f"To the inhabitants of {ctx['town']}: the following is the compiled report of officers and departments for the year {year}. "
                    f"This volume was prepared in {year} and covers the warrants, accounts and department work recorded during the year."))
    if v in (1, 4):
        blocks.append(H("TOWN OFFICERS AND COMMITTEES"))
        blocks.append(P(f"Moderator, Selectboard, Town Clerk, Treasurer, Tax Collector, Assessors, Finance Committee, Board of Health, Planning Board, Zoning Board of Appeals, Conservation Commission, Highway Department, Police and Fire Departments, Librarian, Cemetery Commission, Council on Aging. "
                        f"These officers served the town during {year}."))
    for heading, text in ANNUAL_SECTIONS:
        body = (f"During {year}, the {heading} {text}. The office submitted its report for the year {year} to the town clerk "
                f"and the figures were reviewed with the town accountant. Work related to {proj_names} was recorded in the department file for {year}.")
        if v == 1:
            blocks.append(H(heading))
            blocks.append(P(body))
        elif v == 2:
            blocks.append(N(f"{heading} ({year}): {body}"))
        elif v == 3:
            blocks.append(P(body + f" Contact for {year}: {ctx['dept'].get('email', '')}."))
        elif v == 4:
            blocks.append(SUB(heading))
            blocks.append(P(body + f" A copy of the {heading} record for {year} is available at the town office."))
        elif v == 5:
            blocks.append(H(heading))
            blocks.append(B(body))
        else:
            blocks.append(P(f"{heading} - {year}. {body} Further detail appears in the department records for {year}."))
    blocks.append(TABLE(["Department", "Appropriation", "Expenditure"], [
        [heading, money(rng, 1000, 90000), money(rng, 900, 88000)] for heading, _ in ANNUAL_SECTIONS[:10]
    ]))
    blocks.append(P(f"The table above summarizes the appropriations and expenditures reported for {year} in {ctx['short']}. "
                    f"A more detailed schedule appears in the town accountant's report for the year {year}."))
    if v in (1, 2, 6):
        blocks.append(P(f"Vital statistics for {year}: births, marriages and deaths were recorded by the town clerk. "
                        f"Dog licenses and business certificates issued during {year} are listed in the clerk's report."))
    else:
        blocks.append(P(f"Tax collection for {year}: the collector reported on receipts and on accounts referred for further action. "
                        f"The treasurer's balances for {year} were reconciled with the accountant."))
    if ctx["is_long"]:
        blocks.extend(_annual_long_sections(ctx))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_election_results(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    year = ent["year"]
    date_text = ctx["date_text"] or ent.get("date", "")
    title = f"Election Results {year}"
    ctx["refs"].update({"election": ent["candidate"], "year": year, "address": ent["address"]})
    blocks = head(ctx, title, str(year))
    pool = list(ctx["world"].get("people", [])) or [ent["candidate"]]
    names = [ent["candidate"], pool[(ctx["doc_date"].day + 3) % len(pool)], pool[(ctx["doc_date"].month + 11) % len(pool)]]
    votes = [rng.randrange(180, 520), rng.randrange(180, 520), rng.randrange(180, 520)]
    offices = ["Selectboard", "Assessor", "Planning Board"]
    if v == 1:
        blocks.append(H("Results"))
        blocks.append(TABLE(["Candidate / Question", "Votes"], [[n, str(c)] for n, c in zip(names, votes)]))
        blocks.append(P(f"Total ballots cast: {sum(votes)}. The results were certified by the Town Clerk for the election held in {year} and are on file."))
        blocks.append(P(f"Turnout in {year} was {choose(rng, [38, 41, 47, 52, 56])} percent of registered voters. Ballots were counted at Town Hall on {date_text}."))
    elif v == 2:
        blocks.append(P(f"At the election held in {year}, the following results were recorded: " + "; ".join(f"{n} received {c} votes" for n, c in zip(names, votes)) + "."))
        blocks.append(P(f"These results are unofficial until certified and recorded in the minutes for {year}. The clerk certified the count on {date_text}."))
    elif v == 3:
        for n, c in zip(names, votes):
            blocks.append(B(f"{n}: {c}"))
        blocks.append(P(f"Election year {year}. Ballot counts were read aloud and recorded on {date_text}. Total ballots: {sum(votes)}."))
    elif v == 4:
        blocks.append(TABLE(["Precinct", "Ballots", "Turnout"], [["1", str(sum(votes)), f"{choose(rng, [38, 41, 47, 52])} percent"]]))
        blocks.append(P(f"Town election {year}. Winning candidate: {names[votes.index(max(votes))]}. The count was completed on {date_text}."))
    elif v == 5:
        blocks.append(SUB("Certification"))
        blocks.append(P(f"I certify that the attached tabulation is the result of the election held in {year}. Clerk: {ctx['dept']['officer']}. Date: {date_text}."))
        blocks.append(TABLE(["Office", "Winner", "Votes"], [[offices[i], names[i], str(votes[i])] for i in range(3)]))
    else:
        blocks.append(P(f"Summary for the {year} election: {len(names)} races or questions were counted on {date_text}. Results are posted at Town Hall and filed with the clerk."))
        blocks.append(TABLE(["Name", "Votes", "Result"], [[n, str(c), "Elected" if c == max(votes) else "Not elected"] for n, c in zip(names, votes)]))
        blocks.append(P(f"The clerk recorded a total of {sum(votes)} ballots in {year}. Write-in votes are listed in the official return kept at Town Hall."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_assessor_card(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Assessor Property Card: {ent['address']}"
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    ctx["refs"].update({"address": ent["address"], "parcel": ent["parcel"], "owner": ent["owner"]})
    blocks = head(ctx, title, ent["parcel"])
    year_built = 1920 + (abs(hash(ent["parcel"])) % 90) if False else 1935 + (ctx["doc_date"].year + len(ent["parcel"]) * 7) % 80
    fields = [("Parcel", ent["parcel"]), ("Address", ent["address"]), ("Owner", ent["owner"]),
              ("Zoning", ent["zoning"]), ("Acres", str(ent["acres"])), ("Year built", str(year_built))]
    notes = pick_many(rng, ASSESSOR_NOTES, 3)
    use = choose(rng, ASSESSOR_BUILDING_USE)
    condition = choose(rng, ASSESSOR_CONDITION)
    heat = choose(rng, ASSESSOR_HEAT)
    stories = choose(rng, ASSESSOR_STORIES)
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [[k, val] for k, val in fields]))
        blocks.append(P(f"Assessment history is recorded below as of {date_text}. Abatements, if any, are noted in the margin of the card. {notes[0]}"))
        blocks.append(TABLE(["Year", "Land value", "Building value", "Total"], [
            [str(y), money(rng, 40000, 180000), money(rng, 60000, 240000), money(rng, 100000, 420000)] for y in (2024, 2025, 2026, 2027)
        ]))
        blocks.append(P(f"Card note dated {date_text}: {notes[1]} {notes[2]}"))
    elif v == 2:
        blocks.append(P(", ".join(f"{k}: {val}" for k, val in fields) + f". Record date: {date_text}."))
        blocks.append(P(f"Sketch and measurements are attached. The property is classified for assessment purposes based on use and zoning ({ent['zoning']}). {notes[0]} {notes[1]}"))
        blocks.append(P(f"Review note for {ent['parcel']} on {date_text}: {notes[2]}"))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P(f"Property card updated following review on {date_text}. Owners may request an abatement within the statutory period. {notes[0]} {notes[1]}"))
        blocks.append(P(f"Assessor note for {ent['address']}: {notes[2]}"))
    elif v == 4:
        blocks.append(SUB("Building Description"))
        blocks.append(P(f"Use: {use}. Stories: {stories}. Heating: {heat}. Condition: {condition}. This description was verified on {date_text} for parcel {ent['parcel']}."))
        blocks.append(P(f"Parcel {ent['parcel']} at {ent['address']}, owner {ent['owner']}, {ent['acres']} acres, zoning {ent['zoning']}. {notes[0]} {notes[1]}"))
        blocks.append(P(f"Additional card note for {date_text}: {notes[2]}"))
    elif v == 5:
        blocks.append(TABLE(["Year", "Event", "Note"], [
            ["2019", "Sale", money(rng, 180000, 420000)], ["2024", "Revaluation", "Values updated"],
            ["2026", "Review", "Card verified"], [str(ctx["doc_date"].year), "Card note", notes[0][:60]],
        ]))
        blocks.append(P(f"Property: {ent['address']} ({ent['parcel']}). Owner: {ent['owner']}. Please report errors to the Assessors at {ctx['dept']['email']}. Record date: {date_text}. {notes[1]} {notes[2]}"))
    else:
        blocks.append(P(f"Assessor card summary for {ent['address']} dated {date_text}: parcel {ent['parcel']}, {ent['acres']} acres, zoning {ent['zoning']}, owner of record {ent['owner']}."))
        blocks.append(P(f"This card is one record in the assessor file and is used for property tax valuation. It does not convey title. {notes[0]} {notes[1]}"))
        blocks.append(P(f"Building description: {use}, {stories} stories, {heat} heat, condition {condition}. {notes[2]}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def hash_text(value: str) -> int:
    import hashlib

    return int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest()[:4], "big")

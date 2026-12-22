# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Layouts for finance, filings, utility, report and property records."""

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
    meta = ctx["town"] + ", " + ctx["state"]
    if ctx["date_text"]:
        meta += "  |  " + ctx["date_text"]
    if ref:
        meta += "  |  " + ref
    return [T(title), SUB(ctx["dept"]["name"]), META(meta)]


def build_contract_bid(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    if kind == "contract":
        title = f"Contract {ent['number']}: {ent['title']}"
        ref = ent["number"]
        ctx["refs"].update({"vendor": ent["vendor"], "project": ent["project"], "contract": ent["number"]})
        subject = ent["title"]
    else:
        title = ent["title"]
        ref = ent["number"]
        ctx["refs"].update({"vendor": ent["vendor"], "project": ent["project"], "bid": ent["number"]})
        subject = ent["title"]
    blocks = _head(ctx, title, ref)
    vendor, project = ent["vendor"], ent["project"]
    amount = ent.get("amount", money(rng, 25000, 600000))
    if v == 1:
        blocks.append(H("Agreement"))
        blocks.append(P(f"This agreement is between the {ctx['town']} and {vendor} for {subject.lower()} related to {project}."))
        blocks.append(P(f"The contractor shall perform the work described in the scope and shall be paid {amount} subject to the terms of this contract. The term begins on the effective date and ends when the work is accepted."))
        blocks.append(P("Insurance and indemnification: the contractor shall maintain insurance and indemnify the town as provided in the standard contract terms."))
        blocks.append(SIG([f"Authorized signature, {ctx['town']}", f"Authorized signature, {vendor}", f"Contract {ref}"]))
    elif v == 2:
        blocks.append(TABLE(["Term", "Detail"], [
            ["Contract", ref],
            ["Contractor", vendor],
            ["Project", project],
            ["Amount", amount],
            ["Payment terms", "Net 30 upon invoice approval"],
            ["Change orders", "Written approval required"],
        ]))
        blocks.append(P(f"Scope: {subject}. The contractor is responsible for permits, insurance, and site restoration."))
        blocks.append(P(f"Board or Council approval is recorded in the minutes. The finance office will encumber {amount} against {project}."))
    elif v == 3:
        blocks.append(SUB("Invitation to Bid"))
        blocks.append(P(f"Sealed bids are invited for {subject}. Sealed bids will be received at the {ctx['dept']['name']} office until the due date and publicly opened."))
        blocks.append(P(f"Project: {project}. Estimated cost: {amount}. Bid deposit and performance bond requirements are stated in the bid documents."))
        blocks.append(N("Bid form and pricing schedule"))
        blocks.append(N("Scope of work and specifications"))
        blocks.append(N("Insurance and bonding requirements"))
        blocks.append(N("Evaluation criteria"))
        blocks.append(P(f"Questions may be sent to {ctx['dept']['email']}. The town reserves the right to reject any or all bids."))
    elif v == 4:
        blocks.append(SUB("Bid Summary and Recommendation"))
        blocks.append(TABLE(["Bidder", "Bid amount", "Notes"], [
            [vendor, amount, "Recommended award"],
            [choose(rng, ["Alder Creek Builders", "Canyon Electric Inc.", "Tolland Excavating", "Stonewall Roofing"]), money(rng, 26000, 620000), "Reviewed"],
            [choose(rng, ["Redrock Roofing Co.", "Maple Lane Electric", "Pine Ridge Paving Co."]), money(rng, 27000, 640000), "Reviewed"],
        ]))
        blocks.append(P(f"Staff recommends award of {subject} to {vendor} for {project}. The bid meets the specifications and the contractor has the required insurance on file."))
    elif v == 5:
        blocks.append(H("Purchase Authorization"))
        blocks.append(P(f"Project: {project}. Vendor: {vendor}. Amount: {amount}. Contract or bid reference: {ref}."))
        blocks.append(P("Funding source: adopted capital or operating budget. Required approvals are recorded on the purchase order."))
        blocks.append(B("Goods or services must be delivered as specified."))
        blocks.append(B("Invoices must reference the contract number."))
        blocks.append(B("Retainage applies as stated in the contract."))
    else:
        blocks.append(P(f"The {ctx['town']} engaged {vendor} for {subject.lower()} for {project}. The contract amount is {amount}. Work will be performed at the site identified in the project file."))
        blocks.append(P("The contractor shall comply with all local, state, and federal requirements. This document is the contract of record for the project."))
        blocks.append(META(f"Reference {ref}; related project {project}; vendor {vendor}"))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_purchase_order(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Purchase Order {ent['number']}"
    ctx["refs"].update({"po": ent["number"], "vendor": ent["vendor"], "project": ent["project"]})
    blocks = _head(ctx, title, ent["number"])
    vendor, project, amount = ent["vendor"], ent["project"], ent["amount"]
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [
            ["PO number", ent["number"]],
            ["Vendor", vendor],
            ["Vendor ID", ent["vendor_id"]],
            ["Project / purpose", project],
            ["Amount", amount],
            ["Issued", ctx["date_text"] or ent["issued"]],
            ["Status", "Approved"],
        ]))
        blocks.append(P(f"Authorized by the {ctx['dept']['name']}. The finance office will match the invoice to this purchase order before payment."))
    elif v == 2:
        blocks.append(P(f"Please supply the goods or services for {project} as quoted. This purchase order authorizes {amount} payable to {vendor}."))
        blocks.append(P("Reference the PO number on all invoices and packing slips. Deliver to the address shown in the vendor file or to the project site."))
        blocks.append(SIG([f"Approved by {ctx['dept']['officer']}, {ctx['dept']['name']}"]))
    elif v == 3:
        blocks.append(H("Line Items"))
        blocks.append(TABLE(["Line", "Description", "Qty", "Amount"], [
            ["1", choose(rng, ["Materials and supplies", "Professional services", "Equipment rental", "Repair parts"]), "1", amount],
            ["2", "Freight or delivery", "1", "Included"],
        ]))
        blocks.append(P(f"Vendor: {vendor}. Project: {project}. PO {ent['number']}."))
    elif v == 4:
        blocks.append(SUB("Encumbrance Notice"))
        blocks.append(P(f"PO {ent['number']} encumbers {amount} in the account for {project}. Vendor {vendor} may invoice after delivery or at the billing milestones stated in the contract."))
        blocks.append(P("This purchase order does not authorize work outside the scope of the project."))
    elif v == 5:
        blocks.append(P(f"Purchase order {ent['number']} to {vendor} for {project}. Authorized amount {amount}. Issued {ent['issued']}."))
        blocks.append(B(f"Vendor ID: {ent['vendor_id']}"))
        blocks.append(B(f"Project: {project}"))
        blocks.append(B("Terms: net 30 unless the vendor agreement states otherwise"))
    else:
        blocks.append(SUB("Purchasing Record"))
        blocks.append(P(f"Request: {project}."))
        blocks.append(P(f"Selected vendor: {vendor}. Quoted amount: {amount}. Purchase order {ent['number']} issued and sent by email to the vendor contact."))
        blocks.append(P("The purchase order is filed with the project and finance records. A copy is available to the vendor on request."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_invoice(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Invoice {ent['number']}"
    ctx["refs"].update({"vendor": ent["vendor"], "po": ent["po"], "project": ent["project"]})
    blocks = _head(ctx, title, ent["po"])
    vendor, amount = ent["vendor"], ent["amount"]
    if v == 1:
        blocks.append(SUB("Remit To"))
        blocks.append(P(f"{vendor}\n{ent['address']}\nContact: {ent['vendor_contact']}\nEmail: {ent['vendor_email']}\nPhone: {ent['vendor_phone']}"))
        blocks.append(TABLE(["Description", "Amount"], [
            [f"Goods / services for {ent['project']}", amount],
            ["Tax", "$0.00"],
            ["Total due", amount],
        ]))
        blocks.append(P(f"Please reference invoice {ent['number']} and PO {ent['po']}. Payment terms are net 30."))
    elif v == 2:
        blocks.append(P(f"Invoice {ent['number']} from {vendor} to the {ctx['town']} for {ent['project']}. Amount due: {amount}. Purchase order: {ent['po']}."))
        blocks.append(P("This invoice is submitted for payment. Please remit to the address on file. Thank you for your prompt payment."))
        blocks.append(SIG([f"{ent['vendor_contact']}, {vendor}"]))
    elif v == 3:
        blocks.append(H("Invoice Detail"))
        blocks.append(TABLE(["Date", "Item", "Reference", "Amount"], [
            [ctx["date_text"] or "recent", choose(rng, ["Materials", "Labor", "Equipment", "Service call", "Delivery"]), ent["po"], amount],
        ]))
        blocks.append(P(f"Vendor: {vendor}. Project: {ent['project']}. Invoice number {ent['number']}."))
    elif v == 4:
        blocks.append(P(f"To: Accounts Payable, {ctx['town']}"))
        blocks.append(P(f"Re: Invoice {ent['number']} against purchase order {ent['po']}"))
        blocks.append(P(f"Dear Finance Office: Enclosed is invoice {ent['number']} for {amount} for work under {ent['project']}. The work was completed and inspected as required. Please process for payment under the terms of our agreement."))
        blocks.append(P(f"Sincerely, {ent['vendor_contact']}, {vendor}"))
    elif v == 5:
        blocks.append(TABLE(["Field", "Value"], [
            ["Invoice", ent["number"]],
            ["Vendor", vendor],
            ["PO", ent["po"]],
            ["Project", ent["project"]],
            ["Amount", amount],
            ["Status", "Submitted"],
        ]))
        blocks.append(P("The finance office will match this invoice to the receiving record and the purchase order before payment."))
    else:
        blocks.append(P(f"Invoice summary for {ent['project']}: {vendor} billed {amount}. The invoice is filed against PO {ent['po']}. Any discrepancy should be reported to {ctx['dept']['email']}."))
        blocks.append(P("Payment is subject to the town's normal approval process."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_budget_register(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    is_budget = kind == "budget"
    if is_budget:
        title = ent["title"]
        ref = f"FY {ent['year']}"
        ctx["refs"].update({"project": ent["project"], "vendor": ent["vendor"]})
    else:
        title = f"Payment Register {ent['month']}"
        ref = ent["month"]
        ctx["refs"].update({"po": ent["po"], "vendor": ent["vendor"], "project": ent["project"]})
    blocks = _head(ctx, title, ref)
    if v == 1:
        rows = [[ent.get("month", str(ent.get("year", 2027))), choose(rng, ["General fund", "Capital projects", "Water utility", "Streets fund", "Library fund"]),
                 money(rng, 500, 95000), money(rng, 100, 80000)] for _ in range(8)]
        blocks.append(TABLE(["Period", "Fund", "Budget", "Actual"], rows))
        blocks.append(P("Figures are presented for the adopted budget and the year-to-date actual columns. This schedule is provided with the finance report."))
    elif v == 2:
        blocks.append(P(f"Summary for {ref}: the finance office reports the following major categories. The full detail is in the attached table."))
        blocks.append(TABLE(["Category", "Amount"], [
            ["Personnel services", money(rng, 400000, 2500000)],
            ["Operating supplies", money(rng, 50000, 420000)],
            ["Capital outlay", money(rng, 80000, 950000)],
            ["Debt service", money(rng, 20000, 300000)],
        ]))
        blocks.append(P(f"Related project: {ent.get('project', 'general operations')}. Prepared by {ctx['dept']['name']}."))
    elif v == 3:
        rows = [[f"V-{i:03d}", ent.get("vendor", choose(rng, ["Northgate Asphalt LLC", "Summit Office Supply Inc.", "Fenn's Hardware"])),
                 ent.get("po", f"PO-{i:04d}"), money(rng, 200, 45000), choose(rng, ["Paid", "Pending", "Approved"])] for i in range(1, 11)]
        blocks.append(H("Transaction Detail"))
        blocks.append(TABLE(["Voucher", "Vendor", "PO", "Amount", "Status"], rows))
        blocks.append(P(f"Register reference {ref}. Amounts include only approved disbursements."))
    elif v == 4:
        blocks.append(TABLE(["Fund", "Opening", "Revenue", "Expense", "Closing"], [
            ["General", money(rng, 100000, 500000), money(rng, 50000, 250000), money(rng, 40000, 220000), money(rng, 90000, 480000)],
            ["Capital", money(rng, 50000, 300000), money(rng, 10000, 90000), money(rng, 30000, 180000), money(rng, 60000, 310000)],
            ["Utility", money(rng, 20000, 150000), money(rng, 15000, 90000), money(rng, 12000, 80000), money(rng, 25000, 140000)],
        ]))
        blocks.append(P("Balances are shown for internal review. Contact the finance office with questions about specific lines."))
    elif v == 5:
        blocks.append(P(f"The attached register lists payments for {ref}. Each line shows the voucher, vendor, purchase order, project, and amount."))
        blocks.append(B(f"Project: {ent.get('project', 'general government')}"))
        blocks.append(B(f"Vendor: {ent.get('vendor', 'multiple vendors')}"))
        blocks.append(B(f"Prepared by: {ctx['dept']['officer']}"))
        blocks.append(P("Supporting invoices are filed by voucher number."))
    else:
        blocks.append(H("Notes to Schedule"))
        blocks.append(N("Amounts are rounded to the nearest dollar in this summary."))
        blocks.append(N(f"Reference: {ref}."))
        blocks.append(N("Encumbrances are shown separately from actual payments."))
        blocks.append(P(f"This schedule is part of the finance file for {ref} and relates to {ent.get('project', 'the annual budget')}."))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Fund and Line Item Detail"))
        for section in range(1, 10):
            rows = [[f"{section}-{i}", choose(rng, ["Personnel", "Supplies", "Contractual", "Capital", "Debt"]),
                     money(rng, 1000, 90000), money(rng, 500, 88000)] for i in range(1, 18)]
            blocks.append(SUB(f"Schedule {section}"))
            blocks.append(TABLE(["Line", "Category", "Budget", "Actual"], rows))
            blocks.append(P("Figures are unaudited and subject to year-end adjustment."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_election_filing(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    is_campaign = kind == "campaign_finance_filing"
    title = (f"Campaign Finance Report {ent['number']}" if is_campaign else f"Election Filing {ent['number']}")
    ctx["refs"].update({"election": ent["number"], "candidate": ent["candidate"], "year": ent["year"]})
    blocks = _head(ctx, title, ent["number"])
    candidate = ent["candidate"]
    if v == 1:
        blocks.append(P(f"Filing for {ent['title']}. Candidate or committee: {candidate}. Election year: {ent['year']}."))
        blocks.append(TABLE(["Field", "Value"], [
            ["Filing number", ent["number"]],
            ["Type", ent["title"]],
            ["Filed", ctx["date_text"] or ent["date"]],
            ["Candidate", candidate],
        ]))
        blocks.append(P("This filing is part of the public election record and is available for inspection in the clerk's office."))
    elif v == 2:
        blocks.append(SUB("Statement of Contributions and Expenditures"))
        rows = [[choose(rng, ["Individual contribution", "Committee contribution", "Printing", "Postage", "Event expense", "Advertising"]),
                 money(rng, 25, 2500), choose(rng, ["Cash", "Check", "Card"]), ent["year"]] for _ in range(6)]
        blocks.append(TABLE(["Item", "Amount", "Method", "Year"], rows))
        blocks.append(P(f"Prepared for {candidate}. Total reported activity is shown in the table; supporting receipts are on file with the filer."))
    elif v == 3:
        blocks.append(P(f"To the {ctx['dept']['name']}: I am filing the enclosed {ent['title'].lower()} for {candidate}. I certify that the information is true to the best of my knowledge."))
        blocks.append(P(f"Signature: {candidate}. Date: {ctx['date_text'] or ent['date']}."))
        blocks.append(P("Filing reference " + ent["number"] + "."))
    elif v == 4:
        blocks.append(TABLE(["Date", "Activity", "Amount"], [
            [ctx["date_text"] or ent["date"], choose(rng, ["Printing", "Postage", "Venue", "Supplies"]), money(rng, 40, 900)],
            [ctx["date_text"] or ent["date"], choose(rng, ["Contribution", "Refund", "Transfer"]), money(rng, 25, 1500)],
        ]))
        blocks.append(P(f"Filer: {candidate}. Report {ent['number']}. For questions contact {ctx['dept']['email']}."))
    elif v == 5:
        blocks.append(SUB("Nomination or Notice"))
        blocks.append(P(f"Notice is given that {candidate} has filed for office or filed the required report ({ent['title']}). The filing was received by the {ctx['dept']['name']} for the {ent['year']} election cycle."))
        blocks.append(P("The filing is open to public inspection. Copies are available under the public records rules."))
    else:
        blocks.append(N(f"Filer: {candidate}"))
        blocks.append(N(f"Filing: {ent['title']}"))
        blocks.append(N(f"Year: {ent['year']}"))
        blocks.append(N(f"Receipt date: {ctx['date_text'] or ent['date']}"))
        blocks.append(P("This record is retained with the other election filings for the same year."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_license(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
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
    blocks = _head(ctx, title, ref)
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
        blocks.append(P(f"This record is issued or filed by the {ctx['dept']['name']}. Please keep the certificate or license available for inspection."))
    elif v == 2:
        blocks.append(P(f"Record {ref}: " + "; ".join(f"{k}: {val}" for k, val in fields) + "."))
        blocks.append(P("The applicant certified that the information provided is complete and accurate. Renewal is required as stated in the local rules."))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P("A copy of this record is on file with the town and may be inspected on request."))
    elif v == 4:
        blocks.append(SUB("Notice to Applicant"))
        blocks.append(P(f"Your application for {title.lower()} has been recorded. Reference {ref}. Status: {fields[-1][1]}."))
        blocks.append(P("If any information on this record changes, please notify the office in writing within 30 days."))
    elif v == 5:
        blocks.append(TABLE(["Date", "Action", "By"], [
            [ctx["date_text"] or "recorded", "Application received", ctx["dept"]["officer"]],
            [ctx["date_text"] or "recorded", "Fee received", ctx["dept"]["officer"]],
            [ctx["date_text"] or "recorded", "Record issued", ctx["dept"]["officer"]],
        ]))
        blocks.append(P(f"Applicant or holder record {ref}. " + "; ".join(f"{k}: {val}" for k, val in fields[:3]) + "."))
    else:
        blocks.append(H("Public Record Summary"))
        blocks.append(P(f"Reference {ref}. " + ". ".join(f"{k} is {val}" for k, val in fields) + "."))
        blocks.append(P("This summary is provided for the public record. Contact " + ctx["dept"]["email"] + " with questions."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_utility(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    if kind == "utility_account_record":
        title = f"Utility Account Record {ent['number']}"
        ref = ent["number"]
        ctx["refs"].update({"account": ent["number"], "address": ent["address"]})
        address, holder, usage, balance = ent["address"], ent["holder"], ent["usage"], ent["balance"]
    else:
        title = (f"Water Quality Report {ent['number']}" if kind == "water_monitoring" else f"Water Service Record {ent['number']}")
        ref = ent.get("number", "WTR")
        ctx["refs"].update({"address": ent.get("address", ent.get("site", "")), "number": ref})
        address = ent.get("address", ent["site"])
        holder = ent.get("holder", "Water customer")
        usage = ent.get("usage", "6,000 gallons")
        balance = ent.get("balance", "$0.00")
    blocks = _head(ctx, title, ref)
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [
            ["Account / record", ref],
            ["Service address", address],
            ["Customer / site", holder],
            ["Usage / result", usage],
            ["Balance / status", ent.get("result", balance)],
        ]))
        blocks.append(P("This record is maintained by the utility office. Customers should report leaks or meter problems promptly."))
    elif v == 2:
        blocks.append(P(f"Billing period summary for {address}. Account {ref}. Usage recorded: {usage}. Current balance: {balance}. Please pay by the due date on the statement."))
        blocks.append(P("If you believe the reading is wrong, contact the utility office at " + ctx["dept"]["phone"] + " before the due date."))
        blocks.append(TABLE(["Line", "Amount"], [
            ["Base charge", money(rng, 18, 32)],
            ["Usage charge", money(rng, 25, 160)],
            ["Total", balance],
        ]))
    elif v == 3:
        blocks.append(H("Monitoring Results"))
        rows = [[choose(rng, ["Lead", "Copper", "Nitrate", "Coliform bacteria", "Turbidity", "Chlorine residual"]),
                 choose(rng, ["below action level", "within range", "detected below limit", "resample required"]),
                 choose(rng, ["2025", "2026", "2027"])] for _ in range(5)]
        blocks.append(TABLE(["Analyte", "Result", "Year"], rows))
        blocks.append(P(f"Site: {address}. Record {ref}. Results are from the approved laboratory and are kept with the water department records."))
    elif v == 4:
        blocks.append(P(f"To the utility customer at {address}: We have reviewed account {ref}. The usage of {usage} was recorded for the period shown. The balance is {balance}."))
        blocks.append(P("If this is not your account or the information is wrong, please contact the office so we can correct the record."))
        blocks.append(P(f"Utility office: {ctx['dept']['email']}."))
    elif v == 5:
        blocks.append(TABLE(["Date", "Reading / sample", "Note"], [
            [ctx["date_text"] or "recorded", usage, "Current"],
            [ctx["date_text"] or "recorded", choose(rng, ["Prior reading", "Lab result", "Field check"]), "Verified"],
        ]))
        blocks.append(P(f"Account {ref} at {address}. " + (f"Result: {ent.get('result', 'normal')}." if "result" in ent else "Billing history is attached.")))
    else:
        blocks.append(SUB("Customer Service Note"))
        blocks.append(P(f"Account {ref}, service address {address}. The customer asked about usage of {usage} and balance {balance}. Staff reviewed the account and found no adjustment needed at this time."))
        blocks.append(P("A copy of this note is filed with the account record."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_annual_report(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    year = ctx["doc_date"].year
    if year < 1999 or year > 2027:
        year = 2025
    title = f"Annual Town Report of {ctx['town']} for the Year {year}"
    blocks = _head(ctx, title, f"Year {year}")
    blocks.append(T("TOWN OFFICERS AND COMMITTEES"))
    blocks.append(P("Moderator, Selectboard, Town Clerk, Treasurer, Tax Collector, Assessors, Finance Committee, Board of Health, Planning Board, Zoning Board of Appeals, Conservation Commission, Highway Department, Police and Fire Departments, Librarian, Cemetery Commission, Council on Aging."))
    sections = [
        ("Town Clerk", f"Annual Town Meeting was held in {year} with {choose(rng, ['112', '96', '131', '87'])} voters present. Births, marriages and deaths were recorded. Dog licenses and business certificates were issued."),
        ("Selectboard", f"The Selectboard met regularly and approved road repairs, culvert work, and building needs. The board authorized work on {ent['project']}."),
        ("Town Accountant", "Expenditures were reviewed against the budget. The balance in the general fund remained within the appropriation. The full schedule of receipts and expenditures follows."),
        ("Treasurer", "Receipts were deposited and reconciled. The treasurer reports balances for the general fund, water account, cemetery funds, and trust funds."),
        ("Tax Collector", "Real estate and personal property tax bills were mailed. Delinquent accounts were referred as permitted by law."),
        ("Assessors", f"Property valuations were reviewed. Abatement applications were processed. Property cards were updated for {ent['address']}."),
        ("Finance Committee", "The committee reviewed the annual budget and made recommendations to Town Meeting."),
        ("Board of Health", "Inspections of food establishments, wells, and septic systems were conducted. Complaints were investigated and closed."),
        ("Highway Department", f"Roads were maintained, trees removed, culverts cleaned, and winter sanding completed. Project files were kept for {ent['project']}."),
        ("Police Department", "The department responded to calls for service, traffic stops, and well-being checks. The police log is kept at the station."),
        ("Fire Department", "Fire and rescue responses included chimney fires, alarm activations, and mutual aid calls."),
        ("Water Department", "Water samples were collected and sent to the laboratory. Meter readings were taken and service records updated."),
        ("Library Trustees", "The library held programs, book sales, and summer reading activities."),
        ("Council on Aging", "Programs and services were provided to older residents."),
        ("Conservation Commission", f"Wetland filings and site visits were completed for properties including {ent['address']}."),
        ("Cemetery Commission", "Plots were maintained and burial permits recorded."),
    ]
    if v == 1:
        for heading, text in sections:
            blocks.append(H(heading))
            blocks.append(P(text))
    elif v == 2:
        for i, (heading, text) in enumerate(sections, 1):
            blocks.append(N(f"{heading}: {text}"))
    elif v == 3:
        rows = [[heading, text[:90] + "..."] for heading, text in sections[:8]]
        blocks.append(TABLE(["Department", "Report summary"], rows))
        for heading, text in sections[8:]:
            blocks.append(H(heading))
            blocks.append(P(text))
    elif v == 4:
        blocks.append(P("To the inhabitants of " + ctx["town"] + ": the following is the compiled report of officers and departments for the year."))
        for heading, text in sections:
            blocks.append(SUB(heading))
            blocks.append(P(text))
    elif v == 5:
        for heading, text in sections[:10]:
            blocks.append(H(heading))
            blocks.append(B(text))
        blocks.append(P("Remaining department reports follow in the appendix."))
    else:
        blocks.append(SUB("Table of Contents"))
        for heading, _ in sections:
            blocks.append(B(heading))
        for heading, text in sections:
            blocks.append(H(heading))
            blocks.append(P(text + " Further detail appears in the department records."))
    if v in (1, 2, 6):
        blocks.append(TABLE(["Department", "Appropriation", "Expenditure"], [
            [heading, money(rng, 1000, 90000), money(rng, 900, 88000)] for heading, _ in sections[:10]
        ]))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("STATISTICAL TABLES"))
        for section in range(1, 45):
            blocks.append(SUB(f"Table {section}: {choose(rng, ['Receipts', 'Expenditures', 'Warrant articles', 'Tax abatements', 'Vital statistics', 'Water accounts', 'Cemetery plots'])}"))
            rows = [[str(r), choose(rng, ["General fund", "Water", "Cemetery", "Trust", "Highway"]),
                     money(rng, 100, 45000), money(rng, 50, 44000)] for r in range(1, 45)]
            blocks.append(TABLE(["Line", "Fund", "Appropriated", "Spent"], rows))
            blocks.append(P(f"Table {section} covers the fiscal year {year}. Figures are from the town accountant's books."))
        blocks.append(H("DEPARTMENT DETAIL"))
        for section in range(1, 20):
            blocks.append(SUB(f"Department note {section}"))
            for para in range(4):
                blocks.append(P(f"Note {section}.{para + 1}: During {year}, the department reported activity for {choose(rng, ['road maintenance', 'water testing', 'library programs', 'pole inspections', 'culvert cleaning', 'permit reviews'])}. The full record is filed with the town clerk and the department. Questions may be directed to the office."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_election_results(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    year = ent["year"]
    title = f"Election Results {year}"
    ctx["refs"].update({"election": ent["candidate"], "year": year, "address": ent["address"]})
    blocks = _head(ctx, title, str(year))
    names = [ent["candidate"], choose(rng, ["Marta Quinn", "Eli Tanner", "Ruth Ames", "Doris Fenn", "Walter Pike", "Ben Tolland"]),
             choose(rng, ["Gordon Hale", "Nell Barrow", "Hugh Barstow", "Peggy Rowan"])]
    votes = [rng.randrange(180, 520) for _ in names]
    if v == 1:
        blocks.append(H("Results"))
        blocks.append(TABLE(["Candidate / Question", "Votes"], [[n, str(c)] for n, c in zip(names, votes)]))
        blocks.append(P(f"Total ballots cast: {sum(votes)}. The results were certified by the Town Clerk and are on file."))
    elif v == 2:
        blocks.append(P(f"At the election held in {year}, the following results were recorded. " + "; ".join(f"{n} received {c} votes" for n, c in zip(names, votes)) + "."))
        blocks.append(P("These results are unofficial until certified and recorded in the minutes."))
    elif v == 3:
        for n, c in zip(names, votes):
            blocks.append(B(f"{n}: {c}"))
        blocks.append(P(f"Election year {year}. Ballot counts were read aloud and recorded."))
    elif v == 4:
        blocks.append(TABLE(["Precinct", "Ballots", "Turnout"], [["1", str(sum(votes)), f"{choose(rng, [38, 41, 47, 52])} percent"]]))
        blocks.append(P(f"Town election {year}. Winning candidate: {names[votes.index(max(votes))]}."))
    elif v == 5:
        blocks.append(SUB("Certification"))
        blocks.append(P(f"I certify that the attached tabulation is the result of the election held in {year}. Clerk: {ctx['dept']['officer']}."))
        blocks.append(TABLE(["Office", "Winner", "Votes"], [["Selectboard", names[0], str(votes[0])], ["Assessor", names[1], str(votes[1])]]))
    else:
        blocks.append(P(f"Summary for the {year} election: {len(names)} races or questions were counted. Results are posted at Town Hall and filed with the clerk."))
        rows = [[n, str(c), "Elected" if c == max(votes) else "Not elected"] for n, c in zip(names, votes)]
        blocks.append(TABLE(["Name", "Votes", "Result"], rows))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def build_assessor_card(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v = ctx["ent"], ctx["rng"], ctx["variant"]
    title = f"Assessor Property Card: {ent['address']}"
    ctx["refs"].update({"address": ent["address"], "parcel": ent["parcel"], "owner": ent["owner"]})
    blocks = _head(ctx, title, ent["parcel"])
    fields = [("Parcel", ent["parcel"]), ("Address", ent["address"]), ("Owner", ent["owner"]),
              ("Zoning", ent["zoning"]), ("Acres", str(ent["acres"])), ("Year built", str(1950 + (hash_text(ent["parcel"]) % 65)))]
    if v == 1:
        blocks.append(TABLE(["Field", "Value"], [[k, val] for k, val in fields]))
        blocks.append(P("Assessment history is recorded below. Abatements, if any, are noted in the margin of the card."))
        blocks.append(TABLE(["Year", "Land value", "Building value", "Total"], [
            [str(y), money(rng, 40000, 180000), money(rng, 60000, 240000), money(rng, 100000, 420000)] for y in (2024, 2025, 2026, 2027)
        ]))
    elif v == 2:
        blocks.append(P(", ".join(f"{k}: {val}" for k, val in fields) + "."))
        blocks.append(P(f"Sketch and measurements are attached. The property is classified for assessment purposes based on use and zoning ({ent['zoning']})."))
    elif v == 3:
        for k, val in fields:
            blocks.append(B(f"{k}: {val}"))
        blocks.append(P("Property card updated following review. Owners may request an abatement within the statutory period."))
    elif v == 4:
        blocks.append(SUB("Building Description"))
        blocks.append(P(f"Use: {choose(rng, ['Single family', 'Seasonal dwelling', 'Farm building', 'Two family', 'Commercial'])}. Stories: {choose(rng, ['1', '1.5', '2'])}. Heating: {choose(rng, ['oil', 'propane', 'electric', 'wood'])}. Condition: {choose(rng, ['average', 'good', 'fair', 'poor'])}."))
        blocks.append(P(f"Parcel {ent['parcel']} at {ent['address']}, owner {ent['owner']}, {ent['acres']} acres, zoning {ent['zoning']}."))
    elif v == 5:
        blocks.append(TABLE(["Year", "Event", "Note"], [
            ["2019", "Sale", money(rng, 180000, 420000)],
            ["2024", "Revaluation", "Values updated"],
            ["2026", "Review", "Card verified"],
        ]))
        blocks.append(P(f"Property: {ent['address']} ({ent['parcel']}). Owner: {ent['owner']}. Please report errors to the Assessors at {ctx['dept']['email']}."))
    else:
        blocks.append(P(f"Assessor card summary for {ent['address']}: parcel {ent['parcel']}, {ent['acres']} acres, zoning {ent['zoning']}, owner of record {ent['owner']}."))
        blocks.append(P("This card is one record in the assessor file and is used for property tax valuation. It does not convey title."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks


def hash_text(value: str) -> int:
    import hashlib

    return int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest()[:4], "big")

# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Budget and payment register layouts."""

from __future__ import annotations

from docbuild import (
    PAGEBREAK,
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


def _p(rng, options: list[str]) -> str:
    return options[rng.randrange(len(options))]


def build_budget_register(ctx: dict) -> tuple[str, list[tuple]]:
    ent, rng, v, kind = ctx["ent"], ctx["rng"], ctx["variant"], ctx["kind"]
    date_text = ctx["date_text"] or ctx["doc_date"].isoformat()
    is_budget = kind == "budget"
    if is_budget:
        title = ent["title"]
        ref = f"FY {ent['year']}"
        ctx["refs"].update({"project": ent["project"], "vendor": ent["vendor"]})
    else:
        title = f"Payment Register {ent['month']}"
        ref = ent["month"]
        ctx["refs"].update({"po": ent["po"], "vendor": ent["vendor"], "project": ent["project"]})
    blocks = head(ctx, title, ref)
    if v == 1:
        rows = [[ent.get("month", str(ent.get("year", 2027))),
                 choose(rng, ["General fund", "Capital projects", "Water utility", "Streets fund", "Library fund"]),
                 money(rng, 500, 95000), money(rng, 100, 80000)] for _ in range(8)]
        blocks.append(TABLE(["Period", "Fund", "Budget", "Actual"], rows))
        blocks.append(P(_p(rng, [
            f"Figures on {date_text} show the adopted budget and year-to-date actual columns for {ctx['short']}. This schedule is provided with the finance report.",
            f"The schedule dated {date_text} compares appropriations with spending to date for {ctx['short']} and accompanies the finance report.",
            f"On {date_text} the finance office reported budget and actual figures for {ctx['short']}; the schedule is part of the monthly report.",
            f"This table presents the adopted budget against year-to-date actuals for {ctx['short']} as of {date_text}.",
        ]) + " " + _p(rng, [
            "Variances over ten percent will be explained in a memorandum to the governing body.",
            "Departments will provide written explanations for accounts that are over budget.",
            "The finance office will report any significant variance at the next meeting.",
            "The figures are unaudited and subject to year-end adjustment.",
        ])))
        blocks.append(P(_p(rng, [
            f"The finance office prepared this schedule on {date_text}.",
            f"Staff compiled the table on {date_text} from the general ledger.",
            f"Prepared by the finance office for the report dated {date_text}.",
            f"This schedule was assembled on {date_text} for the governing body.",
        ]) + " " + _p(rng, [
            "Questions about the figures may be sent to the finance office.",
            "The supporting vouchers are on file with the accountant.",
            "The complete detail is kept in the monthly financial report.",
            "The governing body will review the schedule at its next session.",
        ])))
    elif v == 2:
        blocks.append(P(f"Summary for {ref} dated {date_text}: the finance office reports the following major categories for {ctx['short']}. The full detail is in the attached table. " + varied_note(rng)))
        blocks.append(TABLE(["Category", "Amount"], [
            ["Personnel services", money(rng, 400000, 2500000)], ["Operating supplies", money(rng, 50000, 420000)],
            ["Capital outlay", money(rng, 80000, 950000)], ["Debt service", money(rng, 20000, 300000)],
        ]))
        blocks.append(P(f"Related project: {ent.get('project', 'general operations')}. Prepared by {ctx['dept']['name']} on {date_text}. Figures are subject to year-end adjustment."))
    elif v == 3:
        rows = [[f"V-{i:03d}", ent.get("vendor", choose(rng, ["Northgate Asphalt LLC", "Summit Office Supply Inc.", "Fenn's Hardware"])),
                 ent.get("po", f"PO-{i:04d}"), money(rng, 200, 45000), choose(rng, ["Paid", "Pending", "Approved"])] for i in range(1, 11)]
        blocks.append(H("Transaction Detail"))
        blocks.append(TABLE(["Voucher", "Vendor", "PO", "Amount", "Status"], rows))
        blocks.append(P(f"Register reference {ref} dated {date_text}. Amounts include only approved disbursements and are tied to purchase orders on file with the finance office."))
    elif v == 4:
        funds = rng.sample(["General", "Capital", "Utility", "Water", "Sewer", "Cemetery", "Library", "Highway", "Trust", "Insurance"], 4)
        blocks.append(TABLE(["Fund", "Opening", "Revenue", "Expense", "Closing"],
                            [[f, money(rng, 20000, 500000), money(rng, 10000, 250000),
                              money(rng, 12000, 220000), money(rng, 15000, 480000)] for f in funds]
                            + [["Note", varied_note(rng), "", "", ""]]))
        blocks.append(P(_p(rng, [
            f"Balances are shown for internal review as of {date_text}. Contact the finance office at {ctx['dept'].get('email', '')} with questions about specific lines in {ref}.",
            f"These balances are unaudited figures for internal review on {date_text}; write to {ctx['dept'].get('email', '')} about {ref}.",
            f"Internal review figures as of {date_text} are listed above for {ref}. Questions may go to {ctx['dept'].get('email', '')}.",
            f"The finance office prepared these balances for review on {date_text}. Email {ctx['dept'].get('email', '')} about any line in {ref}.",
            f"Balances as of {date_text} are shown for management review of {ref}; contact {ctx['dept'].get('email', '')} for details.",
        ]) + " " + _p(rng, [
            "The full ledger detail is kept in the finance office.",
            "Year-end adjustments may change the closing figures.",
            "Supporting vouchers are available for inspection.",
            "The figures were reconciled with the bank statements.",
        ])))
    elif v == 5:
        blocks.append(P(f"The attached register lists payments for {ref} on {date_text}. Each line shows the voucher, vendor, purchase order, project and amount. " + varied_note(rng)))
        blocks.append(B(f"Project: {ent.get('project', 'general government')}"))
        blocks.append(B(f"Vendor: {ent.get('vendor', 'multiple vendors')}"))
        blocks.append(B(f"Prepared by: {ctx['dept']['officer']}"))
        blocks.append(P(f"Supporting invoices are filed by voucher number for {ref}. This register was reviewed on {date_text}. " + varied_note(rng)))
    else:
        blocks.append(H("Notes to Schedule"))
        blocks.append(N("Amounts are rounded to the nearest dollar in this summary."))
        blocks.append(N(f"Reference: {ref} dated {date_text}."))
        blocks.append(N("Encumbrances are shown separately from actual payments."))
        blocks.append(P(f"This schedule is part of the finance file for {ref} on {date_text} and relates to {ent.get('project', 'the annual budget')}. " + varied_note(rng)))
    if ctx["is_long"]:
        blocks.append(PAGEBREAK())
        blocks.append(H("Appendix: Fund and Line Item Detail"))
        for section in range(1, 12):
            rows = [[f"{section}-{i}", choose(rng, ["Personnel", "Supplies", "Contractual", "Capital", "Debt"]),
                     money(rng, 1000, 90000), money(rng, 500, 88000)] for i in range(1, 22)]
            blocks.append(SUB(f"Schedule {section}"))
            blocks.append(TABLE(["Line", "Category", "Budget", "Actual"], rows))
            blocks.append(P(f"Schedule {section} for {ref} dated {date_text} shows unaudited figures subject to year-end adjustment."))
    blocks.append(SIG(signature_block(ctx["profile"], ctx["dept"], rng)))
    return title, blocks



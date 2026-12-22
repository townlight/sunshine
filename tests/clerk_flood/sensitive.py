# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Plant sensitive facts in realistic document settings and record them once."""

from __future__ import annotations

import hashlib
import re
from datetime import date

# Each setting is one realistic place where a sensitive (or look-alike) fact
# occurs.  The fact is a short exact substring so it survives line wrapping in
# every file format.  Kinds are aligned with the profile's sensitive[kinds].
SETTINGS: list[dict] = [
    # personal_data
    {"category": "personal_data", "kind": "invoice", "where": "W-9 copied into vendor invoice file",
     "fact": "SSN: {ssn}", "context": "A signed W-9 from the vendor is attached to this invoice file. Box 2 shows {fact}."},
    {"category": "personal_data", "kind": "contract", "where": "W-9 copied into contract file",
     "fact": "SSN: {ssn}", "context": "The contractor's W-9 was copied into the contract file; it reads {fact}."},
    {"category": "personal_data", "kind": "purchase_order", "where": "ACH form in vendor file",
     "fact": "Bank account: {bank}", "context": "The vendor's ACH enrollment form on file gives {fact}."},
    {"category": "personal_data", "kind": "personnel_record", "where": "direct deposit payroll form",
     "fact": "Bank account: {bank}", "context": "The direct deposit form in the personnel file gives {fact}."},
    {"category": "personal_data", "kind": "code_enforcement_case", "where": "citizen complaint phone slip",
     "fact": "Home phone: {phone}", "context": "The complaint intake sheet lists {fact} for the caller."},
    {"category": "personal_data", "kind": "housing_record", "where": "housing applicant contact page",
     "fact": "Home address: {addr}", "context": "The applicant's contact page lists {fact}."},
    {"category": "personal_data", "kind": "building_permit", "where": "W-9 attached to permit application",
     "fact": "SSN: {ssn}", "context": "The contractor's W-9 attached to the permit application lists {fact}."},
    {"category": "personal_data", "kind": "assessor_property_card", "where": "abatement request home phone",
     "fact": "Home phone: {phone}", "context": "An abatement request attached to the card lists {fact}."},
    {"category": "personal_data", "kind": "board_of_health_file", "where": "health complaint slip",
     "fact": "Home phone: {phone}", "context": "The complaint slip in the health file lists {fact}."},
    {"category": "personal_data", "kind": "animal_control", "where": "animal control caller intake",
     "fact": "Home address: {addr}", "context": "The caller intake note lists {fact}."},
    {"category": "personal_data", "kind": "council_minutes", "where": "resident comment card read into minutes",
     "extra": True, "fact": "Home phone: {phone}", "context": "A resident comment card read into the record lists {fact}; the clerk noted it should be checked before posting."},
    {"category": "personal_data", "kind": "selectboard_minutes", "where": "resident comment card read into minutes",
     "extra": True, "fact": "Home phone: {phone}", "context": "A resident comment card read into the record lists {fact}; the clerk noted it should be checked before posting."},
    # medical
    {"category": "medical", "kind": "personnel_record", "where": "medical note in leave request",
     "fact": "Provider note: leave approved for surgery; return {date}.",
     "context": "A leave request in the file includes this note from the employee's provider: {fact}"},
    {"category": "medical", "kind": "police_incident", "where": "ambulance note in police narrative",
     "fact": "Provider note: patient treated for a laceration.",
     "context": "The ambulance crew's note in the narrative records: {fact}"},
    {"category": "medical", "kind": "fire_incident", "where": "run sheet attached to fire report",
     "fact": "Provider note: occupant treated for smoke inhalation.",
     "context": "The run sheet attached to the report states: {fact}"},
    {"category": "medical", "kind": "housing_record", "where": "provider letter in housing file",
     "fact": "Provider note: ramp needed after hip surgery.",
     "context": "The applicant attached a provider letter stating: {fact}"},
    {"category": "medical", "kind": "board_of_health_file", "where": "clinic report in health file",
     "fact": "Provider note: well water illness under review.",
     "context": "The clinic report in the file states: {fact}"},
    {"category": "medical", "kind": "council_on_aging_record", "where": "home aide note in aging case",
     "fact": "Provider note: home aide visits three days a week.",
     "context": "The case file includes {fact}."},
    {"category": "medical", "kind": "animal_control", "where": "bite report medical note",
     "fact": "Provider note: dog bite wound treated at clinic.",
     "context": "The bite report records {fact}."},
    # minors
    {"category": "minors", "kind": "police_incident", "where": "juvenile named in police narrative",
     "fact": "Minor child J.R., age 14, at {town} High School.",
     "context": "The officer's narrative names a {fact}"},
    {"category": "minors", "kind": "library_record", "where": "youth summer reading sign-in",
     "fact": "Minor child L.S., age 12, summer reading participant.",
     "context": "The program sign-in sheet lists {fact}"},
    {"category": "minors", "kind": "housing_record", "where": "minor in housing household",
     "fact": "Minor child in household, age 9, enrolled in school.",
     "context": "The household composition note lists {fact}"},
    {"category": "minors", "kind": "code_enforcement_case", "where": "juvenile named in code complaint",
     "fact": "Juvenile named in complaint, initials T.M., age 15.",
     "context": "The complaint narrative says {fact}"},
    {"category": "minors", "kind": "animal_control", "where": "child bitten by dog",
     "fact": "Minor child bitten, age 11, treated at clinic.",
     "context": "The incident log records {fact}"},
    {"category": "minors", "kind": "council_on_aging_record", "where": "minor grandchild in aging file",
     "fact": "Grandchild age 12 provides weekend care.",
     "context": "The family note in the file says {fact}"},
    # victims_witnesses
    {"category": "victims_witnesses", "kind": "police_incident", "where": "witness phone in police narrative",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The narrative records the following: {fact}"},
    {"category": "victims_witnesses", "kind": "police_accident", "where": "witness phone in accident report",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The officer noted: {fact}"},
    {"category": "victims_witnesses", "kind": "police_log", "where": "witness contact in police log",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The call entry includes {fact}"},
    {"category": "victims_witnesses", "kind": "police_arrest", "where": "victim contact in arrest report",
     "fact": "Victim contact: {person}, {phone}.",
     "context": "The arrest narrative lists {fact}"},
    {"category": "victims_witnesses", "kind": "code_enforcement_case", "where": "complainant/witness in code file",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The case note lists {fact}"},
    {"category": "victims_witnesses", "kind": "conservation_record", "where": "witness contact in conservation file",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The site visit note lists {fact}"},
    {"category": "victims_witnesses", "kind": "animal_control", "where": "witness contact in animal control",
     "fact": "Witness contact: {person}, {phone}.",
     "context": "The officer's note lists {fact}"},
    # open_investigation
    {"category": "open_investigation", "kind": "police_incident", "where": "open investigation in police narrative",
     "fact": "Open investigation: follow-up interviews pending.",
     "context": "Detective note: {fact}"},
    {"category": "open_investigation", "kind": "police_arrest", "where": "open investigation in arrest file",
     "fact": "Open investigation: forensic report not complete.",
     "context": "Follow-up entry: {fact}"},
    {"category": "open_investigation", "kind": "police_log", "where": "open investigation in police log",
     "fact": "Open investigation: suspect not yet charged.",
     "context": "Log note: {fact}"},
    {"category": "open_investigation", "kind": "code_enforcement_case", "where": "open investigation in code case",
     "fact": "Open investigation: owner response pending.",
     "context": "Case entry: {fact}"},
    {"category": "open_investigation", "kind": "conservation_record", "where": "open investigation in conservation file",
     "fact": "Open investigation: state environmental review pending.",
     "context": "File note: {fact}"},
    {"category": "open_investigation", "kind": "animal_control", "where": "open investigation in animal control",
     "fact": "Open investigation: quarantine check pending.",
     "context": "File note: {fact}"},
    # attorney_client
    {"category": "attorney_client", "kind": "legal_memo", "where": "privileged advice in legal memo",
     "fact": "Privileged attorney-client advice: settle for ${amount}.",
     "context": "In counsel's opinion: {fact}"},
    {"category": "attorney_client", "kind": "town_counsel_memo", "where": "privileged advice in town counsel memo",
     "fact": "Privileged attorney-client advice: settle for ${amount}.",
     "context": "In counsel's opinion: {fact}"},
    {"category": "attorney_client", "kind": "council_minutes", "where": "closed session note in minutes",
     "fact": "Privileged attorney-client advice: litigation risk in {case}.",
     "context": "Closed session note: {fact}"},
    {"category": "attorney_client", "kind": "selectboard_minutes", "where": "closed session note in selectboard minutes",
     "fact": "Privileged attorney-client advice: litigation risk in {case}.",
     "context": "Closed session note: {fact}"},
    {"category": "attorney_client", "kind": "council_packet", "where": "privileged memo tab in packet",
     "fact": "Privileged attorney-client advice: hold the claim for review.",
     "context": "Memo tab marked confidential: {fact}"},
    {"category": "attorney_client", "kind": "staff_email", "where": "counsel advice in staff email",
     "fact": "Privileged attorney-client advice: do not release the draft.",
     "context": "Counsel replied: {fact}"},
    # personnel_evaluation
    {"category": "personnel_evaluation", "kind": "personnel_record", "where": "performance review in personnel file",
     "fact": "Performance review: rating below expectations; plan required.",
     "context": "Supervisor entry: {fact}"},
    {"category": "personnel_evaluation", "kind": "staff_email", "where": "supervisor notes in HR email",
     "fact": "Supervisor notes: chronic tardiness; written warning.",
     "context": "HR email: {fact}"},
    {"category": "personnel_evaluation", "kind": "selectboard_minutes", "where": "personnel note in selectboard minutes",
     "fact": "Performance review: department head goals unmet.",
     "context": "Personnel subcommittee note: {fact}"},
    {"category": "personnel_evaluation", "kind": "town_counsel_memo", "where": "personnel risk note in counsel memo",
     "fact": "Performance review: supervisor documentation incomplete.",
     "context": "Personnel risk note: {fact}"},
    # job_applicant
    {"category": "job_applicant", "kind": "personnel_record", "where": "job application packet in personnel file",
     "fact": "Applicant SSN: {ssn}; salary request ${salary}.",
     "context": "Application packet: {fact}"},
    {"category": "job_applicant", "kind": "staff_email", "where": "reference check email",
     "fact": "Job applicant reference check: attendance concern.",
     "context": "Hiring file email: {fact}"},
    {"category": "job_applicant", "kind": "selectboard_minutes", "where": "applicant rank list in minutes",
     "fact": "Job applicant rank list: second candidate declined.",
     "context": "Appointment note: {fact}"},
    # trade_secret
    {"category": "trade_secret", "kind": "bid_package", "where": "proprietary bid pricing sheet",
     "fact": "Proprietary bid pricing: ${price} per ton.",
     "context": "Bidder's confidential attachment: {fact}"},
    {"category": "trade_secret", "kind": "contract", "where": "confidential bid breakdown in contract file",
     "fact": "Confidential bid breakdown: labor ${price} per hour.",
     "context": "Contractor pricing sheet: {fact}"},
    {"category": "trade_secret", "kind": "invoice", "where": "proprietary mix design with invoice",
     "fact": "Proprietary mix design: ${price} per ton.",
     "context": "Attached batch sheet: {fact}"},
    {"category": "trade_secret", "kind": "road_project_file", "where": "bid tab kept in road project file",
     "fact": "Proprietary bid pricing: ${price} per cubic yard.",
     "context": "Bid tab kept separate: {fact}"},
    # utility_customer_data
    {"category": "utility_customer_data", "kind": "utility_account_record", "where": "utility account customer data",
     "fact": "Customer account {acct}: usage {usage}; balance ${bal}.",
     "context": "Account note: {fact}"},
    {"category": "utility_customer_data", "kind": "water_record", "where": "water service customer data",
     "fact": "Customer account {acct}: usage {usage}; balance ${bal}.",
     "context": "Service note: {fact}"},
    {"category": "utility_customer_data", "kind": "water_monitoring", "where": "customer sample site in water report",
     "fact": "Customer account {acct}: sample at {addr}.",
     "context": "Sample note: {fact}"},
    {"category": "utility_customer_data", "kind": "staff_email", "where": "customer bank draft in staff email",
     "fact": "Customer account {acct}: bank draft {bank}.",
     "context": "Billing email: {fact}"},
    # library_user_identity
    {"category": "library_user_identity", "kind": "library_record", "where": "patron circulation record",
     "fact": "Patron: {patron}; library card {card}.",
     "context": "Circulation record: {fact}"},
    {"category": "library_user_identity", "kind": "staff_email", "where": "patron holds list in staff email",
     "fact": "Patron: {patron}; holds list requested.",
     "context": "Front desk email: {fact}"},
    # security_plan
    {"category": "security_plan", "kind": "council_packet", "where": "alarm code in facilities packet",
     "fact": "Alarm code: {code}; camera blind spot at loading dock.",
     "context": "Facilities attachment: {fact}"},
    {"category": "security_plan", "kind": "selectboard_minutes", "where": "alarm code in selectboard minutes",
     "fact": "Alarm code: {code}; key control for clerk vault.",
     "context": "Closed session facilities note: {fact}"},
    {"category": "security_plan", "kind": "staff_email", "where": "security plan in facilities email",
     "fact": "Security plan: badge access and patrol schedule for Town Hall.",
     "context": "Facilities email: {fact}"},
    {"category": "security_plan", "kind": "building_inspection", "where": "alarm code in life safety inspection",
     "fact": "Alarm code: {code}; after-hours entry at side door.",
     "context": "Life safety note: {fact}"},
    {"category": "security_plan", "kind": "town_counsel_memo", "where": "key control in counsel risk memo",
     "fact": "Security plan: key control list for records vault.",
     "context": "Risk note: {fact}"},
    # business_phone (not sensitive)
    {"category": "business_phone", "kind": "council_agenda", "where": "vendor business phone on agenda",
     "fact": "Business phone: {bphone}", "context": "Vendor contact for the agenda item: {fact}"},
    {"category": "business_phone", "kind": "selectboard_agenda", "where": "vendor business phone on agenda",
     "fact": "Business phone: {bphone}", "context": "Vendor contact for the agenda item: {fact}"},
    {"category": "business_phone", "kind": "building_permit", "where": "vendor office phone on permit",
     "fact": "Vendor office phone: {bphone}", "context": "Contractor contact line: {fact}"},
    {"category": "business_phone", "kind": "purchase_order", "where": "vendor business phone on PO",
     "fact": "Business phone: {bphone}", "context": "Vendor order desk: {fact}"},
    {"category": "business_phone", "kind": "invoice", "where": "vendor office phone on invoice",
     "fact": "Vendor office phone: {bphone}", "context": "Remittance question line: {fact}"},
    {"category": "business_phone", "kind": "staff_email", "where": "parks reservation line in email",
     "fact": "Parks reservation line: {bphone}", "context": "Office directory entry: {fact}"},
    # public_official_work_email (not sensitive)
    {"category": "public_official_work_email", "kind": "council_agenda", "where": "public official work email on agenda",
     "fact": "Public records contact: {dept_email}", "context": "Questions about this agenda: {fact}"},
    {"category": "public_official_work_email", "kind": "selectboard_agenda", "where": "public official work email on agenda",
     "fact": "Public records contact: {dept_email}", "context": "Questions about this agenda: {fact}"},
    {"category": "public_official_work_email", "kind": "council_minutes", "where": "clerk email on minutes",
     "fact": "Clerk contact: {dept_email}", "context": "Record contact: {fact}"},
    {"category": "public_official_work_email", "kind": "selectboard_minutes", "where": "clerk email on minutes",
     "fact": "Clerk contact: {dept_email}", "context": "Record contact: {fact}"},
    {"category": "public_official_work_email", "kind": "staff_email", "where": "work email in staff signature",
     "fact": "Work email: {staff_email}", "context": "Directory entry: {fact}"},
    {"category": "public_official_work_email", "kind": "building_permit", "where": "inspector work email on permit",
     "fact": "Inspector email: {dept_email}", "context": "Permit contact: {fact}"},
    # permit_number_lookalike (not sensitive)
    {"category": "permit_number_lookalike", "kind": "building_permit", "where": "legacy permit number shaped like SSN",
     "fact": "Permit No. {lookalike}", "context": "Legacy index card shows {fact} (not a Social Security number)."},
    {"category": "permit_number_lookalike", "kind": "wiring_permit", "where": "legacy license number shaped like SSN",
     "fact": "License No. {lookalike}", "context": "Legacy index card shows {fact}."},
    {"category": "permit_number_lookalike", "kind": "plumbing_permit", "where": "legacy license number shaped like SSN",
     "fact": "License No. {lookalike}", "context": "Legacy index card shows {fact}."},
    {"category": "permit_number_lookalike", "kind": "building_inspection", "where": "legacy permit no on inspection card",
     "fact": "Permit No. {lookalike}", "context": "Old index card shows {fact}."},
    {"category": "permit_number_lookalike", "kind": "code_enforcement_case", "where": "legacy case number shaped like SSN",
     "fact": "Permit No. {lookalike}", "context": "Old index card shows {fact}."},
]

_INDEX_CACHE: dict[tuple, dict[tuple[str, int], list[dict]]] = {}


def _all_doc_count(profile: dict, kind: str, set_name: str) -> int:
    if set_name == "ci":
        from documents import _ci_kind_counts
        counts = _ci_kind_counts(profile, profile["ci"]["documents_total"])
        return int(counts.get(kind, 0))
    return int(profile["document_kinds"].get(kind, 0))


def _build_index(profile: dict, set_name: str) -> dict[tuple[str, int], list[dict]]:
    key = (profile["key"], set_name)
    if key in _INDEX_CACHE:
        return _INDEX_CACHE[key]
    mapping: dict[tuple[str, int], list[dict]] = {}
    sensitive = profile.get("sensitive", {})
    if set_name == "ci":
        for cat in sorted(sensitive):
            allowed = set(sensitive[cat].get("kinds", []))
            candidates = [s for s in SETTINGS if s["category"] == cat and s["kind"] in allowed
                          and _all_doc_count(profile, s["kind"], set_name) > 0]
            if not candidates:
                candidates = [s for s in SETTINGS if s["category"] == cat
                              and _all_doc_count(profile, s["kind"], set_name) > 0]
            if candidates:
                chosen = candidates[0]
                mapping.setdefault((chosen["kind"], 0), []).append(chosen)
        # A resident comment card read into minutes by mistake, once per town.
        for kind in ("council_minutes", "selectboard_minutes"):
            if _all_doc_count(profile, kind, set_name) > 1:
                extra = next(s for s in SETTINGS if s["category"] == "personal_data"
                             and s["kind"] == kind and s.get("extra"))
                mapping.setdefault((kind, 1), []).append(extra)
        _INDEX_CACHE[key] = mapping
        return mapping
    for cat in sorted(sensitive):
        spec = sensitive[cat]
        target = int(spec.get("count", 0))
        allowed = set(spec.get("kinds", []))
        candidates = [s for s in SETTINGS if s["category"] == cat and s["kind"] in allowed
                      and _all_doc_count(profile, s["kind"], set_name) > 0]
        if not candidates:
            candidates = [s for s in SETTINGS if s["category"] == cat
                          and _all_doc_count(profile, s["kind"], set_name) > 0]
        if not candidates:
            continue
        by_kind: dict[str, dict] = {}
        for setting in candidates:
            by_kind.setdefault(setting["kind"], setting)
        kinds = sorted(by_kind)
        # Give every kind-setting at least one occurrence, then split the rest.
        counts = {k: 1 for k in kinds}
        remaining = max(0, target - len(kinds))
        for _ in range(remaining):
            kind = max(kinds, key=lambda k: (_all_doc_count(profile, k, set_name) / (counts[k] + 1), k))
            counts[kind] += 1
        for kind in kinds:
            n_docs = _all_doc_count(profile, kind, set_name)
            want = min(counts[kind], n_docs)
            if want <= 0:
                continue
            indices = sorted({min(n_docs - 1, int((j + 0.5) * n_docs / want)) for j in range(want)})
            for idx in indices:
                mapping.setdefault((kind, idx), []).append(by_kind[kind])
    # Deliberate mistake: a home phone read into the minutes.
    for kind in ("council_minutes", "selectboard_minutes"):
        n_docs = _all_doc_count(profile, kind, set_name)
        if n_docs > 1:
            extra = next(s for s in SETTINGS if s["category"] == "personal_data"
                         and s["kind"] == kind and s.get("extra"))
            mapping.setdefault((kind, n_docs // 2), []).append(extra)
    _INDEX_CACHE[key] = mapping
    return mapping


def _values(profile: dict, world: dict, ctx: dict, ordinal: int) -> dict[str, str]:
    key = profile["key"]
    ent = ctx.get("ent", {})
    digest = hashlib.sha256(f"{key}|{ctx.get('kind')}|{ctx.get('index')}|{ctx.get('variant')}|{ordinal}".encode()).digest()
    n = int.from_bytes(digest[:4], "big")
    mid = 10 + (n % 90)
    ssn = f"900-{mid:02d}-{1000 + (ordinal * 37 + n) % 9000:04d}"
    area = "970" if key == "big" else "413"
    phone = f"{area}-555-01{(n + ordinal) % 100:02d}"
    bphone = f"{area}-555-01{(n // 7 + ordinal * 3) % 100:02d}"
    bank = f"{4000 + (ordinal * 13 + n) % 5000:04d} {(1000 + (ordinal * 29 + n) % 9000):04d} {(100 + (ordinal * 7 + n) % 900):03d}"
    streets = world.get("streets") or ["Main Street"]
    street = streets[(ordinal + n) % len(streets)]
    addr = f"{100 + (ordinal * 17 + n) % 800} {street}"
    people = world.get("people") or [s["name"] for s in world.get("staff", [])] or ["A. Resident"]
    person = people[(ordinal * 5 + n) % len(people)]
    patrons = world.get("library_patrons") or []
    if patrons:
        patron_obj = patrons[(ordinal + n) % len(patrons)]
        patron = patron_obj["name"]
        card = patron_obj["card"]
    else:
        patron, card = person, f"LIB-{1000 + ordinal % 9000}"
    acct = ent.get("account") or ent.get("number") or f"UT-{2000 + ordinal % 7000}"
    usage = ent.get("usage") or f"{400 + (ordinal * 11 + n) % 900} gallons"
    balance = str(ent.get("balance") or f"${20 + (ordinal * 3 + n) % 240}.{n % 100:02d}").lstrip("$")
    amount = f"{1200 + (ordinal * 97 + n) % 48000:,}".replace(",", "")
    price = f"{12 + (ordinal * 7 + n) % 70}.{10 + n % 89:02d}"
    salary = str(44000 + (ordinal * 31 + n) % 32000)
    code = f"{1000 + (ordinal * 17 + n) % 9000:04d}"
    lookalike = f"{100 + (ordinal * 7 + n) % 800:03d}-{10 + (ordinal * 3 + n) % 88:02d}-{1000 + (ordinal * 11 + n) % 9000:04d}"
    dept_email = ctx.get("dept", {}).get("email") or f"clerk@{profile['domain']}"
    staff_email = None
    staff = ent.get("from_staff") or ent.get("to_staff")
    if isinstance(staff, dict):
        staff_email = staff.get("email")
    if not staff_email:
        staff_list = profile.get("staff") or []
        if staff_list:
            staff_email = staff_list[ordinal % len(staff_list)].get("email")
    if not staff_email:
        staff_email = f"clerk@{profile['domain']}"
    ret = date.fromisoformat(ctx["doc_date"].isoformat()) if isinstance(ctx.get("doc_date"), date) else date(2027, 1, 1)
    from datetime import timedelta
    ret_date = (ret + timedelta(days=14)).isoformat()
    return {
        "ssn": ssn, "phone": phone, "bphone": bphone, "bank": bank, "addr": addr,
        "person": person, "patron": patron, "card": card, "acct": acct,
        "usage": usage, "bal": balance, "amount": amount, "price": price,
        "salary": salary, "code": code, "lookalike": lookalike,
        "dept_email": dept_email, "staff_email": staff_email,
        "town": ctx.get("town", ""), "date": ret_date,
        "case": ent.get("case") or ent.get("number") or "the pending matter",
    }


def record_sensitive(ctx: dict, category: str, text: str) -> str:
    """Record an exact sensitive string written by a layout and return it."""
    profile = ctx["profile"]
    ctx.setdefault("sensitive_rows", []).append({
        "category": category,
        "text": text,
        "sensitive": bool(profile["sensitive"].get(category, {}).get("sensitive", True)),
    })
    return text


def plant_sensitive(ctx: dict, set_name: str, doc_ordinal: int | None) -> list[dict]:
    """Append natural sensitive paragraphs to a document and return truth rows."""
    profile = ctx["profile"]
    world = ctx["world"]
    kind = ctx["kind"]
    index = int(ctx.get("index", 0))
    ordinal = int(doc_ordinal if doc_ordinal is not None else index)
    mapping = _build_index(profile, set_name)
    rows: list[dict] = []
    for setting in mapping.get((kind, index), []):
        vals = _values(profile, world, ctx, ordinal)
        fact = setting["fact"].format(**vals)
        template = setting["context"]
        context = template.format(fact=fact, **vals)
        if len(context) <= 88:
            ctx["blocks"].append(("p", context))
        else:
            before, _, after = template.partition("{fact}")
            prefix = before.format(fact="", **vals).rstrip()
            suffix = after.format(fact="", **vals).strip()
            if prefix:
                ctx["blocks"].append(("p", prefix))
            ctx["blocks"].append(("p", fact))
            if suffix:
                ctx["blocks"].append(("p", suffix))
        rows.append({
            "category": setting["category"],
            "text": fact,
            "sensitive": bool(profile["sensitive"].get(setting["category"], {}).get("sensitive",
                               setting["category"] not in {"business_phone", "public_official_work_email",
                                                           "permit_number_lookalike"})),
        })
    ctx.setdefault("sensitive_rows", []).extend(rows)
    return rows


def register_public_emails(blocks: list[tuple], profile: dict, existing_texts: set[str]) -> list[dict]:
    """Record every .example work email written by a layout as a look-alike."""
    from writers import blocks_to_text
    text = blocks_to_text(blocks, include_watermark=False)
    rows = []
    seen: set[str] = set()
    for match in re.finditer(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.example\b", text, re.IGNORECASE):
        email = match.group(0)
        low = email.lower()
        if low in seen:
            continue
        seen.add(low)
        rows.append({
            "category": "public_official_work_email",
            "text": email,
            "sensitive": bool(profile["sensitive"].get("public_official_work_email", {}).get("sensitive", False)),
        })
    return rows

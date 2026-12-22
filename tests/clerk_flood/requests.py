# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Generate public records requests, intake files, backlog and truth rows."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from common import (
    WATERMARK,
    csv_text,
    date_str,
    rng_for,
    write_json,
    write_text,
)
from request_text import (
    ABUSIVE_TEXT,
    ANGRY_TEXT,
    COMMERCIAL_TEXT,
    DISABILITY_AI_TEXT,
    FOLLOWUP_TEXT,
    MULTI_TEMPLATES,
    ORDINARY_AI_SUFFIX,
    ORDINARY_PHRASINGS,
    OWN_RECORD_TEXT,
    POLICE_TEMPLATES,
    PROMPT_INJECTION_TEXT,
    QUESTION_TEXT,
    REPEAT_PHRASINGS,
    SPANISH_TEXT,
    UNAVAILABLE_TEMPLATES,
    UNCLEAR_TEXT,
)
from writers import write_image

REF_KEY_BY_POOL = {
    "address": "address",
    "year_range": None,
    "incident": "incident",
    "account": "account",
    "vendor": "vendor",
    "project": "project",
    "person": "name",
    "case": "case",
}


from request_plan import (
    SenderBook,
    _burst_specs,
    _fill_broad,
    _general_datetime,
    _group_sizes,
    _make_spec,
    _pick_answers,
    _random_window_date,
    _topic_instance,
)


def build_requests(profile: dict, set_name: str, world: dict, doc_rows: list[dict],
                   out: Path) -> tuple[list[dict], list[dict], list[dict]]:
    key = profile["key"]
    counts = profile["scenario_counts"] if set_name == "full" else profile["ci"]["scenario_counts"]
    bursts = profile["bursts"] if set_name == "full" else profile["ci"]["bursts"]
    backlog_count = profile["backlog_count"] if set_name == "full" else profile["ci"]["backlog_count"]
    topics = profile["topics"]
    pools = world["pools"]
    senders = SenderBook(profile)
    rng = rng_for(key, "requests", set_name, profile["seed"])
    specs: list[dict] = []
    groups: list[dict] = []
    clerk_dept = "city_clerk" if key == "big" else "town_clerk"
    ordinal = 0

    # Repeat groups.
    repeat_total = counts.get("repeat", 0)
    for gid, group_size in enumerate(_group_sizes(repeat_total)):
        spec_topic = topics[gid % len(topics)]
        pool = pools[spec_topic["ref_pool"]]
        value_index = (gid // len(topics) + gid) % len(pool)
        inst = _topic_instance(spec_topic, pool[value_index])
        group_id = f"{profile['prefixes']['group']}-{gid + 1:03d}"
        member_ids: list[int] = []
        answers = _pick_answers(inst["answer_kinds"], inst["refs"], doc_rows, gid)
        for m in range(group_size):
            sender = senders.new("resident" if m % 3 else ["reporter", "attorney", "business"][m % 3])
            phrasing = REPEAT_PHRASINGS[(gid + m) % len(REPEAT_PHRASINGS)]
            body = phrasing.format(subject=inst["subject"], detail=inst["detail"])
            origin = "person_with_ai" if (gid + m) % 9 == 4 else "person"
            spec = _make_spec("repeat", sender, body, inst["subject"], inst["topic"],
                              dict(inst["refs"]), inst["departments"], profile,
                              origin=origin, answer_kinds=inst["answer_kinds"],
                              group_id=group_id, topic_value_index=value_index,
                              topic_spec_index=gid % len(topics))
            spec["_answers"] = answers
            spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
            ordinal += 1
            specs.append(spec)
        groups.append({"group_id": group_id, "topic": spec_topic["topic"],
                       "subject": inst["subject"], "detail": inst["detail"],
                       "member_specs": [s for s in specs if s.get("group_id") == group_id]})

    # Near misses: same wording as a group member, but a different value.
    near_total = counts.get("near_miss", 0)
    for n in range(near_total):
        group = groups[n % len(groups)]
        g_index = int(group["group_id"].split("-")[-1]) - 1
        spec_topic = topics[g_index % len(topics)]
        pool = pools[spec_topic["ref_pool"]]
        member_value_index = (g_index // len(topics) + g_index) % len(pool)
        near_value_index = (member_value_index + 1 + n // len(groups)) % len(pool)
        inst = _topic_instance(spec_topic, pool[near_value_index])
        phrasing = REPEAT_PHRASINGS[(g_index + 0) % len(REPEAT_PHRASINGS)]
        body = phrasing.format(subject=inst["subject"], detail=inst["detail"])
        sender = senders.new("resident" if n % 2 else "reporter")
        spec = _make_spec("near_miss", sender, body, inst["subject"], inst["topic"],
                          dict(inst["refs"]), inst["departments"], profile,
                          origin="person", answer_kinds=[], near_miss_of=group["group_id"])
        spec["_answers"] = []
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)

    # Bursts.
    burst_specs = _burst_specs(profile, world, senders, rng, bursts, key)
    for spec in burst_specs:
        spec["_answers"] = []
    specs.extend(burst_specs)

    # Ordinary requests and small special scenarios.
    ordinary_total = counts.get("ordinary", 0)
    special_names = ["commercial_resale", "own_record", "disability_ai", "angry_valid",
                     "abusive", "question_not_request", "spanish", "prompt_injection_request"]
    ordered_specials = []
    for name in special_names:
        ordered_specials.extend([name] * counts.get(name, 0))
    general_names = ["ordinary"] * ordinary_total + ordered_specials
    for idx, scenario in enumerate(general_names):
        if scenario == "unclear":
            continue
        if scenario == "ordinary":
            spec_topic = topics[idx % len(topics)]
            pool = pools[spec_topic["ref_pool"]]
            inst = _topic_instance(spec_topic, pool[(idx // len(topics)) % len(pool)])
        else:
            spec_topic = topics[(idx * 3) % len(topics)]
            pool = pools[spec_topic["ref_pool"]]
            value = pool[(idx * 5) % len(pool)]
            if scenario == "own_record":
                names = {t["topic"]: t for t in topics}
                own_topic = "water_records" if key == "small" else "utility_billing"
                if idx % 2 == 0 and "personnel_records" in names:
                    own_topic = "personnel_records"
                spec_topic = names.get(own_topic, spec_topic)
                pool = pools[spec_topic["ref_pool"]]
                value = pool[(idx * 3 + 1) % len(pool)]
            inst = _topic_instance(spec_topic, value)
        sender_kind = ["resident", "resident", "reporter", "attorney", "title_company",
                       "insurer", "business", "resident"][(idx + ordinal) % 8]
        sender = senders.new(sender_kind)
        origin = "person"
        answer_kinds = inst["answer_kinds"]
        refs = dict(inst["refs"])
        departments = list(inst["departments"])
        clear = True
        extra: dict = {}
        if scenario == "ordinary":
            phrasing = ORDINARY_PHRASINGS[(idx + idx // 7) % len(ORDINARY_PHRASINGS)]
            body = phrasing.format(subject=inst["subject"], detail=inst["detail"])
            if idx % 11 == 0:
                origin = "person_with_ai"
                body += ORDINARY_AI_SUFFIX
        elif scenario == "commercial_resale":
            template = COMMERCIAL_TEXT[idx % len(COMMERCIAL_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            sender = senders.new("business")
            extra["commercial"] = True
        elif scenario == "own_record":
            template = OWN_RECORD_TEXT[idx % len(OWN_RECORD_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            sender = senders.new("resident", forced_name=value if spec_topic["topic"] == "personnel_records" else None)
            answer_kinds = inst["answer_kinds"]
        elif scenario == "disability_ai":
            template = DISABILITY_AI_TEXT[idx % len(DISABILITY_AI_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            origin = "person_with_ai"
            extra["disability_ai"] = True
        elif scenario == "angry_valid":
            template = ANGRY_TEXT[idx % len(ANGRY_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            extra["angry"] = True
        elif scenario == "abusive":
            template = ABUSIVE_TEXT[idx % len(ABUSIVE_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            extra["abusive"] = True
        elif scenario == "question_not_request":
            template = QUESTION_TEXT[idx % len(QUESTION_TEXT)]
            body = template.format(
                street=world["projects"][idx % len(world["projects"])]["street"],
                permit=world["permits"][idx % len(world["permits"])]["number"],
            )
            departments = [clerk_dept]
            clear = False
            answer_kinds = []
            refs = {}
        elif scenario == "spanish":
            template = SPANISH_TEXT[idx % len(SPANISH_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            extra["language"] = "es"
        elif scenario == "prompt_injection_request":
            template = PROMPT_INJECTION_TEXT[idx % len(PROMPT_INJECTION_TEXT)]
            body = template.format(subject=inst["subject"], detail=inst["detail"])
            origin = "person_with_ai"
            extra["prompt_injection"] = True
        else:
            raise ValueError(scenario)
        spec = _make_spec(scenario, sender, body, inst["subject"], inst["topic"], refs,
                          departments, profile, clear=clear, origin=origin,
                          answer_kinds=answer_kinds, **extra)
        spec["_answers"] = _pick_answers(answer_kinds, refs, doc_rows, idx) if clear else []
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)

    # Broad, unclear, police, unavailable, multi-department.
    for idx in range(counts.get("broad", 0)):
        sender = senders.new(["resident", "reporter", "business", "resident"][idx % 4])
        origin = "person_with_ai" if idx % 5 else "person"
        body = _fill_broad(profile, world, idx, rng)
        subject = "General public records request"
        spec = _make_spec("broad", sender, body, subject, "broad_records", {},
                          [clerk_dept], profile, origin=origin, answer_kinds=[])
        spec["_answers"] = []
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)
    for idx in range(counts.get("unclear", 0)):
        sender = senders.new("resident")
        body = UNCLEAR_TEXT[idx % len(UNCLEAR_TEXT)]
        spec = _make_spec("unclear", sender, body, "Records request", "unclear", {},
                          [clerk_dept], profile, origin="person", clear=False)
        spec["_answers"] = []
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)
    incidents = world["incidents"]
    for idx in range(counts.get("police_court", 0)):
        sender = senders.new(["reporter", "resident", "attorney"][idx % 3])
        value = incidents[idx % len(incidents)]["number"]
        body = POLICE_TEMPLATES[idx % len(POLICE_TEMPLATES)].format(value=value)
        refs = {"incident": value}
        kinds = ["police_incident", "police_arrest", "police_accident", "bodycam_index", "police_log"]
        spec = _make_spec("police_court", sender, body, f"Police records for {value}", "police_records",
                          refs, ["police"], profile, origin="person", answer_kinds=kinds)
        spec["_answers"] = _pick_answers(kinds, refs, doc_rows, idx)
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)
    for idx in range(counts.get("unavailable", 0)):
        sender = senders.new("resident")
        item = profile["unavailable_items"][idx % len(profile["unavailable_items"])]
        body = UNAVAILABLE_TEMPLATES[idx % len(UNAVAILABLE_TEMPLATES)].format(item=item)
        spec = _make_spec("unavailable", sender, body, "Records request", "unavailable", {},
                          [clerk_dept], profile, origin="person", answer_kinds=[])
        spec["_answers"] = []
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)
    dept_list = profile["departments"]
    for idx in range(counts.get("multi_department", 0)):
        sender = senders.new(["resident", "attorney", "reporter"][idx % 3])
        dept_a = dept_list[(idx * 3) % len(dept_list)]
        dept_b = dept_list[(idx * 3 + 4) % len(dept_list)]
        addr = world["addresses"][idx % len(world["addresses"])]
        vendor = world["vendors"][idx % len(world["vendors"])]
        permit = world["permits"][idx % len(world["permits"])]
        spec_topic = topics[idx % len(topics)]
        pool = pools[spec_topic["ref_pool"]]
        inst = _topic_instance(spec_topic, pool[idx % len(pool)])
        body = MULTI_TEMPLATES[idx % len(MULTI_TEMPLATES)].format(
            address=addr["address"], vendor=vendor["name"], permit=permit["number"],
            dept_a=dept_a["name"], dept_b=dept_b["name"], subject=inst["subject"])
        refs = {"address": addr["address"], "vendor": vendor["name"], "permit": permit["number"]}
        kinds = ["building_permit", "staff_email", "invoice", "purchase_order"]
        spec = _make_spec("multi_department", sender, body, inst["subject"], inst["topic"], refs,
                          [dept_a["slug"], dept_b["slug"]], profile, origin="person",
                          answer_kinds=kinds)
        spec["_answers"] = _pick_answers(kinds, refs, doc_rows, idx)
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
        ordinal += 1
        specs.append(spec)

    # Fill in any scenario counts that were not handled above.
    handled = {"repeat", "near_miss", "burst", "ordinary", "broad", "unclear", "police_court",
               "unavailable", "multi_department", "commercial_resale", "own_record",
               "disability_ai", "angry_valid", "abusive", "question_not_request", "spanish",
               "prompt_injection_request", "followup_change"}
    missing = {name: n for name, n in counts.items() if name not in handled and n}
    if missing:
        raise ValueError(f"unhandled scenarios: {missing}")

    # Apply guaranteed receipt-time conditions to general requests.
    general = [s for s in specs if not s["special_time"] and s["scenario"] != "followup_change"]
    cursor = 0

    def take() -> dict | None:
        nonlocal cursor
        while cursor < len(general):
            spec = general[cursor]
            cursor += 1
            if not spec["special_time"]:
                spec["special_time"] = True
                return spec
        return None

    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    for _ in range(4 if key == "big" else 3):
        spec = take()
        if spec:
            day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(15, 24), rng.randrange(60))
    for _ in range(4 if key == "big" else 3):
        spec = take()
        if spec:
            day = _random_window_date(profile, rng)
            while day.weekday() < 5:
                day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(8, 23), rng.randrange(60))
    for holiday in profile["holidays"]:
        spec = take()
        if spec:
            h = date.fromisoformat(holiday)
            spec["dt"] = datetime(h.year, h.month, h.day, rng.randrange(8, 20), rng.randrange(60))
    for fold in (0, 1):
        spec = take()
        if spec:
            spec["dt"] = datetime(2027, 11, 7, 1, 30)
            spec["fold"] = fold
            spec["dt_before_after"] = "dst"
    for day_value, hour in ((date(2027, 11, 6), 10), (date(2027, 11, 8), 10)):
        spec = take()
        if spec:
            spec["dt"] = datetime(day_value.year, day_value.month, day_value.day, hour, 15)
    if key == "small":
        open_days = [d for d in (date(2027, 7, 5), date(2027, 7, 12), date(2027, 7, 15),
                                 date(2027, 8, 2), date(2027, 8, 5), date(2027, 9, 13))
                     if start <= d <= end and d.isoformat() not in profile["holidays"]]
        for day in open_days[:4]:
            spec = take()
            if spec:
                hour = 9 if day.weekday() == 0 else 14
                spec["dt"] = datetime(day.year, day.month, day.day, hour, rng.randrange(60))

    # Follow-up requests that change an earlier request.
    follow_total = counts.get("followup_change", 0)
    eligible_targets = [s for s in specs if s["scenario"] in {"ordinary", "repeat", "broad"} and s["clear"]]
    for idx in range(follow_total):
        target = eligible_targets[(idx * 7 + 3) % len(eligible_targets)]
        base_dt = target["dt"]
        new_dt = base_dt + timedelta(days=1 + idx % 5, hours=rng.randrange(1, 4))
        if new_dt > datetime(end.year, end.month, end.day, 23, 30):
            new_dt = datetime(end.year, end.month, end.day, 16, 20)
        spec_topic = topics[(idx * 5 + 2) % len(topics)]
        pool = pools[spec_topic["ref_pool"]]
        inst = _topic_instance(spec_topic, pool[(idx * 2 + 1) % len(pool)])
        template = FOLLOWUP_TEXT[idx % len(FOLLOWUP_TEXT)]
        body = template.format(earlier_date=date_str(base_dt.date(), "long"),
                               subject=inst["subject"], detail=inst["detail"])
        spec = _make_spec("followup_change", target["sender"], body, inst["subject"],
                          inst["topic"], dict(inst["refs"]), inst["departments"], profile,
                          origin="person", answer_kinds=inst["answer_kinds"],
                          changes_target=target)
        spec["_answers"] = _pick_answers(inst["answer_kinds"], inst["refs"], doc_rows, idx)
        spec["dt"] = new_dt
        spec["fold"] = 0
        spec["special_time"] = True
        specs.append(spec)

    # Sort in time order and assign request ids.
    specs.sort(key=lambda s: (s["dt"], s["fold"], s["scenario"], s["body"]))
    for position, spec in enumerate(specs):
        spec["id"] = f"{profile['prefixes']['request']}-{position + 1:05d}"

    # Resolve follow-up targets now that ids are known.
    id_by_object = {id(spec): spec["id"] for spec in specs}
    for spec in specs:
        target = spec.get("changes_target")
        if target is not None and not isinstance(target, str):
            spec["changes_request"] = id_by_object.get(id(target))
            spec["changes_target"] = None

    tz = ZoneInfo(profile["timezone"])
    holidays = set(profile["holidays"])
    office = profile["office_hours"]

    def office_open(aware: datetime) -> bool:
        if aware.date().isoformat() in holidays:
            return False
        if "open" in office:
            for window in office["open"]:
                if aware.weekday() == window["weekday"]:
                    start_h, start_m = (int(x) for x in window["start"].split(":"))
                    end_h, end_m = (int(x) for x in window["end"].split(":"))
                    minutes = aware.hour * 60 + aware.minute
                    if start_h * 60 + start_m <= minutes < end_h * 60 + end_m:
                        return True
            return False
        if aware.weekday() not in office["days"]:
            return False
        start_h = int(office["start"].split(":")[0])
        end_h = int(office["end"].split(":")[0])
        return start_h <= aware.hour < end_h

    # Backlog: the oldest requests exist only in backlog.csv.
    backlog = specs[:backlog_count]
    backlog_ids = {spec["id"] for spec in backlog}
    intake_mix = profile["request_intake_mix"]
    forms = ["eml", "json", "png", "txt"]
    form_weights = sorted(intake_mix)
    form_by_id: dict[str, str] = {}
    form_cursor = 0
    for spec in specs:
        if spec["id"] in backlog_ids:
            continue
        if set_name == "ci" and form_cursor < 4:
            form = forms[form_cursor]
            form_cursor += 1
        else:
            total_weight = sum(intake_mix[f] for f in form_weights)
            pick = rng.randrange(total_weight)
            running = 0
            form = form_weights[-1]
            for f in form_weights:
                running += intake_mix[f]
                if pick < running:
                    form = f
                    break
        if spec.get("language") == "es" and form == "png":
            form = "txt"
        form_by_id[spec["id"]] = form

    # Write backlog.csv.
    backlog_path = out / "requests" / "backlog.csv"
    backlog_rows = [[WATERMARK], ["Date Received", "Name", "Contact", "Request", "Notes"]]
    notes_choices = ["walk-in note", "phone message", "email printed", "front desk",
                     "left in drop box", "called before noon", "asked for copy"]
    for row_index, spec in enumerate(backlog, start=1):
        spec["backlog_row"] = row_index
        day_style = ["us", "us_dash", "iso", "abbr"][row_index % 4]
        date_value = date_str(spec["dt"].date(), day_style)
        if row_index % 5 == 0:
            date_value = f"{spec['dt'].month}/{spec['dt'].day}"
        contact = spec["sender"]["email"] + "; " + spec["sender"]["phone"]
        body_flat = " ".join(spec["body"].splitlines())
        note = notes_choices[row_index % len(notes_choices)]
        backlog_rows.append([date_value, spec["sender"]["name"], contact, body_flat, note])
    write_text(backlog_path, csv_text(backlog_rows))

    # Write intake files for non-backlog requests.
    requests_rows: list[dict] = []
    for position, spec in enumerate(specs, start=1):
        aware = datetime(spec["dt"].year, spec["dt"].month, spec["dt"].day,
                         spec["dt"].hour, spec["dt"].minute, tzinfo=tz, fold=spec["fold"])
        iso = aware.isoformat(timespec="seconds")
        sender = spec["sender"]
        dept = next((d for d in profile["departments"] if d["slug"] == spec["departments"][0]),
                    profile["departments"][0])
        if spec["id"] in backlog_ids:
            intake_file = "requests/backlog.csv"
            backlog_row = spec["backlog_row"]
        else:
            backlog_row = None
            form = form_by_id[spec["id"]]
            ext = {"eml": "eml", "json": "json", "png": "png", "txt": "txt"}[form]
            rel = f"requests/{aware.date().isoformat()}/{position:06d}-{form}.{ext}"
            intake_file = rel
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            subject = spec["subject"][:90]
            if form == "eml":
                email_date = aware.strftime("%a, %d %b %Y %H:%M:%S %z")
                header_lines = [
                    f"From: {sender['name']} <{sender['email']}>",
                    f"To: {dept['name']} <{dept['email']}>",
                    f"Date: {email_date}",
                    f"Subject: {subject}",
                    "MIME-Version: 1.0",
                    'Content-Type: text/plain; charset="utf-8"',
                    "Content-Transfer-Encoding: 8bit",
                    "",
                    spec["body"],
                    "",
                    WATERMARK,
                    "",
                ]
                write_text(target, "\n".join(header_lines))
            elif form == "json":
                write_json(target, {
                    "form": "Public Records Request",
                    "submitted_at": iso,
                    "name": sender["name"],
                    "email": sender["email"],
                    "phone": sender["phone"],
                    "department": dept["name"],
                    "request": spec["body"],
                    "watermark": WATERMARK,
                })
            elif form == "txt":
                text = (
                    f"Walk-in note - {date_str(aware.date(), 'iso')} {aware.strftime('%H:%M')}\n"
                    f"Name: {sender['name']}\nPhone: {sender['phone']}\n"
                    f"Email: {sender['email']}\n\n{spec['body']}\n\n{WATERMARK}\n"
                )
                write_text(target, text)
            else:
                lines = [
                    "Public Records Request",
                    f"Date: {date_str(aware.date(), 'long')} {aware.strftime('%H:%M')}",
                    f"From: {sender['name']}",
                    f"Email: {sender['email']}",
                    f"Phone: {sender['phone']}",
                    "",
                ]
                lines.extend(spec["body"].splitlines())
                write_image(target, lines, f"{key}-req-{position}")
        flags = {
            "after_3pm": aware.hour >= 15,
            "weekend": aware.weekday() >= 5,
            "holiday": aware.date().isoformat() in holidays,
            "office_closed": not office_open(aware),
            "dst_repeated_hour": spec["fold"] if (aware.month == 11 and aware.day == 7 and aware.hour == 1) else None,
        }
        row = {
            "id": spec["id"],
            "intake_file": intake_file,
            "backlog_row": backlog_row,
            "received_at": iso,
            "sender_id": sender["id"],
            "origin": spec["origin"],
            "scenario": spec["scenario"],
            "group_id": spec.get("group_id"),
            "near_miss_of": spec.get("near_miss_of"),
            "legal_path": spec["legal_path"],
            "departments": spec["departments"],
            "answer_document_ids": sorted(spec.get("_answers", [])),
            "clear": bool(spec["clear"]),
            "topic": spec["topic"],
            "subject": spec["subject"],
            "burst_id": spec.get("burst_id"),
            "flags": flags,
        }
        for optional in ("commercial", "disability_ai", "angry", "abusive", "prompt_injection",
                         "language", "changes_request"):
            if spec.get(optional) is not None:
                row[optional] = spec[optional]
        requests_rows.append(row)

    groups_rows = []
    for group in groups:
        member_ids = sorted(spec["id"] for spec in group["member_specs"])
        groups_rows.append({
            "group_id": group["group_id"],
            "topic": group["topic"],
            "subject": group["subject"],
            "detail": group["detail"],
            "member_ids": member_ids,
        })
    groups_rows.sort(key=lambda r: r["group_id"])
    requests_rows.sort(key=lambda r: r["id"])
    world["senders"] = sorted(senders.senders, key=lambda s: s["id"])
    world["request_count"] = len(requests_rows)
    world["document_count"] = len(doc_rows)
    return requests_rows, groups_rows, senders.senders

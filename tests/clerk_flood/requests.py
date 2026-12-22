# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Generate public records requests, intake files, backlog and truth rows."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from common import rng_for
from request_helpers import (
    SPECIAL_NAMES,
    _build_broad,
    _choose_topic_group,
    _general_datetime,
    _instance_body,
    _instance_slots,
    _make_spec,
    _random_window_date,
    _select_group_entries,
)
from request_output import write_outputs
from request_plan import (
    REF_KEY_BY_POOL,
    SenderBook,
    TopicBook,
    burst_topic_for,
    group_sizes,
)
from request_text import (
    canonical_subject,
    load_shared,
    load_town_wording,
    ref_phrase,
    render_text,
)


def build_requests(profile: dict, set_name: str, world: dict, doc_rows: list[dict],
                   out: Path) -> tuple[list[dict], list[dict], list[dict]]:
    key = profile["key"]
    counts = profile["scenario_counts"] if set_name == "full" else profile["ci"]["scenario_counts"]
    bursts = profile["bursts"] if set_name == "full" else profile["ci"]["bursts"]
    wording = load_town_wording(key)
    shared = load_shared()
    topic_book = TopicBook(profile, world, doc_rows)
    from check_quality import _build_masker
    mask = _build_masker(world)
    senders = SenderBook(profile)
    rng = rng_for(key, "requests", set_name, profile["seed"])
    clerk_dept = "city_clerk" if key == "big" else "town_clerk"
    topic_map = {t["topic"]: t for t in profile["topics"]}
    specs: list[dict] = []
    groups: list[dict] = []
    topic_names = [t["topic"] for t in profile["topics"] if topic_book.options.get(t["topic"])]

    # 1. Repeat groups with word-for-word copies kept as a labelled minority.
    sizes = group_sizes(profile, counts.get("repeat", 0), set_name)
    for gid, size in enumerate(sizes):
        topic = _choose_topic_group(profile, gid, set_name)
        if not topic_book.options.get(topic):
            topic = topic_names[gid % len(topic_names)]
        instance = topic_book.choose_instance(topic, rng)
        entries = wording[topic]
        copies = round(size * 0.25) if size >= 4 else 0
        unique_count = max(2, size - copies)
        copies = max(0, size - unique_count)
        indices = _select_group_entries(entries, instance, unique_count, rng, mask)
        if indices is None:
            for alt in topic_names:
                alt_entries = wording[alt]
                alt_instance = topic_book.choose_instance(alt, rng)
                alt_indices = _select_group_entries(alt_entries, alt_instance, unique_count, rng, mask)
                if alt_indices is not None:
                    topic, entries, indices, instance = alt, alt_entries, alt_indices, alt_instance
                    break
        if indices is None:
            raise ValueError(f"not enough distinct wording for topic {topic} group size {size}")
        chosen_entries = [entries[i] for i in indices]
        group_id = f"{profile['prefixes']['group']}-{gid + 1:03d}"
        group_specs = []
        unique_specs = []
        for m in range(size):
            sender_kind = ["resident", "resident", "reporter", "attorney", "business", "resident"][m % 6]
            sender = senders.new(sender_kind)
            if m < unique_count:
                entry = chosen_entries[m]
                body = _instance_body(entry, instance, rng)
                spec = _make_spec(
                    profile, "repeat", sender, body, email_subject=entry["subject"],
                    truth_subject=canonical_subject(topic, instance["value"], instance["period_label"]),
                    topic=topic, refs=dict(instance["refs"]),
                    departments=list(topic_map[topic]["departments"]), clear=True,
                    origin="person_with_ai" if (gid + m) % 9 == 4 else "person",
                    answers_status="planted", answers=instance["answers"], period=instance["period"],
                    group_id=group_id, _entry=entry, _instance=instance, _copy_source=None,
                )
                unique_specs.append(spec)
            else:
                source = unique_specs[rng.randrange(len(unique_specs))]
                spec = _make_spec(
                    profile, "repeat", sender, source["body"],
                    email_subject=source["email_subject"], truth_subject=source["subject"],
                    topic=topic, refs=dict(instance["refs"]),
                    departments=list(topic_map[topic]["departments"]), clear=True,
                    origin="person", answers_status="planted", answers=instance["answers"],
                    period=instance["period"], group_id=group_id,
                    _entry=source["_entry"], _instance=instance, _copy_source=source,
                )
            group_specs.append(spec)
            specs.append(spec)
        groups.append({"group_id": group_id, "topic": topic, "instance": instance,
                       "member_specs": group_specs,
                       "subject": canonical_subject(topic, instance["value"], instance["period_label"]),
                       "detail": f"{topic} for {instance['period_label']}"})

    # 2. Near misses copy a member's wording and change one fact (the period).
    near_total = counts.get("near_miss", 0)
    for n in range(near_total):
        group = groups[n % len(groups)]
        members = [s for s in group["member_specs"] if s.get("_copy_source") is None]
        member = members[rng.randrange(len(members))]
        topic = group["topic"]
        new_inst = topic_book.alternative_period(topic, group["instance"], group["instance"]["answers"], rng)
        if new_inst is None:
            base_inst = group["instance"]
            ref_key = REF_KEY_BY_POOL.get(base_inst["ref_pool"])
            if ref_key and base_inst["value"] is not None:
                for option in topic_book.options.get(topic, []):
                    if option["value"] in (None, base_inst["value"]):
                        continue
                    alt_refs = {ref_key: option["value"]}
                    alt_answers = topic_book.find_answers(topic, alt_refs, base_inst["period"])
                    if alt_answers and sorted(alt_answers) != sorted(base_inst["answers"]):
                        new_inst = dict(base_inst)
                        new_inst.update({"value": option["value"], "extra": dict(option.get("extra", {})),
                                         "option": option, "refs": alt_refs, "answers": alt_answers})
                        break
        while new_inst is None:
            group = groups[(n + 1) % len(groups)]
            member = next(s for s in group["member_specs"] if s.get("_copy_source") is None)
            topic = group["topic"]
            new_inst = topic_book.alternative_period(topic, group["instance"], group["instance"]["answers"], rng)
        entry = member["_entry"]
        body = _instance_body(entry, new_inst, rng)
        sender = senders.new("resident" if n % 2 else "reporter")
        spec = _make_spec(
            profile, "near_miss", sender, body, email_subject=entry["subject"],
            truth_subject=canonical_subject(topic, new_inst["value"], new_inst["period_label"]),
            topic=topic, refs=dict(new_inst["refs"]),
            departments=list(topic_map[topic]["departments"]), clear=True, origin="person",
            answers_status="planted", answers=new_inst["answers"], period=new_inst["period"],
            near_miss_of=group["group_id"], _entry=entry, _instance=new_inst,
        )
        specs.append(spec)

    # 3. Bursts, each with its own correct answer list.
    for b_index, burst in enumerate(bursts):
        size = int(burst["size"])
        topic = burst_topic_for(profile, b_index)
        if not topic_book.options.get(topic):
            topic = topic_names[b_index % len(topic_names)]
        instance = topic_book.choose_instance(topic, rng)
        entries = wording[topic]
        same_sender = senders.new("resident") if burst["senders"] == "same" else None
        origin = "script" if burst["mode"] == "script" else "person"
        start_date = date.fromisoformat(profile["request_window"][0])
        end_date = date.fromisoformat(profile["request_window"][1])
        total_days = (end_date - start_date).days
        if key == "small":
            base_day = start_date + timedelta(days=rng.randrange(22, max(23, total_days - 5)))
        else:
            base_day = start_date + timedelta(days=rng.randrange(0, max(1, total_days - 10)))
        base_hour = rng.randrange(8, 19)
        for m in range(size):
            sender = same_sender if same_sender else senders.new("resident")
            entry = entries[(b_index + m) % len(entries)]
            body = _instance_body(entry, instance, rng)
            timing = burst["timing"]
            if timing == "same_hour":
                day, hour, minute = base_day, base_hour, (m * 7 + b_index * 3) % 60
            elif timing == "same_day":
                day, hour, minute = base_day, 8 + (m % 10), (m * 11) % 60
            elif timing == "split_day":
                days = 3 + (b_index % 3)
                day = base_day + timedelta(days=m % days)
                hour, minute = 8 + (m % 11), (m * 13) % 60
            else:
                months = 3 + (b_index % 2)
                month = 8 + (m % months)
                day = date(2027, month, 2 + (m * 3 + b_index) % 24)
                hour, minute = rng.randrange(8, 18), rng.randrange(60)
            if day > end_date:
                day = end_date - timedelta(days=(m % 5))
            day = max(day, start_date)
            spec = _make_spec(
                profile, "burst", sender, body, email_subject=entry["subject"],
                truth_subject=canonical_subject(topic, instance["value"], instance["period_label"]),
                topic=topic, refs=dict(instance["refs"]),
                departments=list(topic_map[topic]["departments"]), clear=True, origin=origin,
                answers_status="planted", answers=instance["answers"], period=instance["period"],
                burst_id=f"{profile['prefixes']['burst']}-{b_index + 1:03d}",
            )
            spec["dt"] = datetime(day.year, day.month, day.day, hour, minute)
            spec["fold"] = 0
            spec["special_time"] = True
            specs.append(spec)

    # 4. Ordinary requests and the small special scenarios.
    ordinary_total = counts.get("ordinary", 0)
    for idx in range(ordinary_total):
        topic = topic_names[idx % len(topic_names)]
        instance = topic_book.choose_instance(topic, rng)
        entries = wording[topic]
        entry = entries[(idx + idx // 7) % len(entries)]
        body = _instance_body(entry, instance, rng)
        sender_kind = ["resident", "resident", "reporter", "attorney", "title_company",
                       "insurer", "business", "resident"][idx % 8]
        sender = senders.new(sender_kind)
        origin = "person_with_ai" if idx % 11 == 0 else "person"
        spec = _make_spec(
            profile, "ordinary", sender, body, email_subject=entry["subject"],
            truth_subject=canonical_subject(topic, instance["value"], instance["period_label"]),
            topic=topic, refs=dict(instance["refs"]),
            departments=list(topic_map[topic]["departments"]), clear=True, origin=origin,
            answers_status="planted", answers=instance["answers"], period=instance["period"],
            _entry=entry, _instance=instance,
        )
        specs.append(spec)

    special_order = []
    for name in SPECIAL_NAMES:
        special_order.extend([name] * counts.get(name, 0))
    for idx, scenario in enumerate(special_order):
        topic = topic_names[(idx * 3 + 1) % len(topic_names)]
        if scenario == "own_record":
            if key == "big":
                topic = "personnel_records" if idx % 2 == 0 else "utility_billing"
            else:
                topic = "water_records"
        if not topic_book.options.get(topic):
            topic = topic_names[idx % len(topic_names)]
        instance = topic_book.choose_instance(topic, rng)
        entries = wording[topic]
        entry = entries[(idx + 2) % len(entries)]
        slots = _instance_slots(instance)
        phrase = ref_phrase(instance["ref_pool"], instance["value"], instance["period_label"], instance.get("extra"))
        slots["ref_phrase"] = phrase
        extra: dict = {}
        sender_kind = ["resident", "reporter", "attorney", "business"][idx % 4]
        sender = None
        if scenario == "commercial_resale":
            body = render_text(shared["special"]["commercial"][idx % 3], slots)
            sender = senders.new("business")
            extra["commercial"] = True
        elif scenario == "own_record":
            body = render_text(shared["special"]["own_record"][idx % 3], slots)
            if topic == "personnel_records" and instance["value"]:
                sender = senders.new("resident", forced_name=instance["value"])
            elif topic == "utility_billing" and instance["value"]:
                acct = next((a for a in world["utility_accounts"] if a["number"] == instance["value"]), None)
                sender = senders.new("resident", forced_name=acct["holder"] if acct else None)
            else:
                sender = senders.new("resident")
            extra["own_record"] = True
        elif scenario == "disability_ai":
            body = render_text(shared["special"]["disability"][idx % 3], slots)
            extra["disability_ai"] = True
        elif scenario == "angry_valid":
            body = render_text(shared["special"]["angry"][idx % 3], slots)
            extra["angry"] = True
        elif scenario == "abusive":
            body = render_text(shared["special"]["abusive"][idx % 4], slots)
            extra["abusive"] = True
        elif scenario == "spanish":
            sp = shared["special"]["spanish"][instance["ref_pool"]]
            body = render_text(sp[idx % len(sp)], slots)
            extra["language"] = "es"
        elif scenario == "prompt_injection_request":
            body = render_text(shared["special"]["prompt_injection"][idx % 3], slots)
            extra["prompt_injection"] = True
        elif scenario == "question_not_request":
            street = world["projects"][idx % len(world["projects"])]["street"]
            permit = world["permits"][idx % len(world["permits"])]["number"]
            body = shared["special"]["question"][idx % 4].format(street=street, permit=permit)
            sender = senders.new("resident")
            spec = _make_spec(
                profile, "question_not_request", sender, body, email_subject="question",
                truth_subject=f"Question about town services ({street})", topic="question",
                refs={}, departments=[clerk_dept], clear=False, origin="person",
                answers_status="not_a_request", answers=[], period=None,
            )
            specs.append(spec)
            continue
        else:
            raise ValueError(scenario)
        if sender is None:
            sender = senders.new(sender_kind)
        origin = "person_with_ai" if scenario in {"disability_ai", "prompt_injection_request"} else "person"
        spec = _make_spec(
            profile, scenario, sender, body, email_subject=entry["subject"],
            truth_subject=canonical_subject(topic, instance["value"], instance["period_label"]),
            topic=topic, refs=dict(instance["refs"]),
            departments=list(topic_map[topic]["departments"]), clear=True, origin=origin,
            answers_status="planted", answers=instance["answers"], period=instance["period"],
            _entry=entry, _instance=instance, **extra,
        )
        specs.append(spec)

    # 5. Broad requests (partial answers, up to 50 listed plus the true count).
    for idx in range(counts.get("broad", 0)):
        broad = _build_broad(profile, world, topic_book, shared, rng, idx)
        sender = senders.new(["resident", "reporter", "business", "resident"][idx % 4])
        origin = "person_with_ai" if idx % 5 else "person"
        spec = _make_spec(
            profile, "broad", sender, broad["body"], email_subject=["", "records request", "FOIA", "question"][idx % 4],
            truth_subject=f"General public records request - {broad['period_label']}",
            topic="broad_records", refs={}, departments=[clerk_dept], clear=True, origin=origin,
            answers_status="partial", answers=broad["answers"], answer_count=broad["answer_count"],
            period=broad["period"],
        )
        specs.append(spec)

    # 6. Unclear, police/court, unavailable and multi-department requests.
    for idx in range(counts.get("unclear", 0)):
        sender = senders.new("resident")
        body = shared["special"]["unclear"][idx % 8]
        spec = _make_spec(
            profile, "unclear", sender, body, email_subject=["question", "", "records request"][idx % 3],
            truth_subject="Unclear records request", topic="unclear", refs={},
            departments=[clerk_dept], clear=False, origin="person",
            answers_status="needs_clarification", answers=[], period=None,
        )
        specs.append(spec)
    for idx in range(counts.get("police_court", 0)):
        if topic_book.options.get("police_incident"):
            police_topic = "police_incident"
        elif topic_book.options.get("police_log"):
            police_topic = "police_log"
        else:
            police_topic = topic_names[idx % len(topic_names)]
        instance = topic_book.choose_instance(police_topic, rng)
        entries = wording[police_topic]
        entry = entries[idx % len(entries)]
        body = _instance_body(entry, instance, rng)
        sender = senders.new(["reporter", "resident", "attorney"][idx % 3])
        spec = _make_spec(
            profile, "police_court", sender, body, email_subject=entry["subject"],
            truth_subject=canonical_subject("police_records", instance["value"], instance["period_label"]),
            topic="police_records", refs=dict(instance["refs"]), departments=["police"],
            clear=True, origin="person", answers_status="planted", answers=instance["answers"],
            period=instance["period"], _entry=entry, _instance=instance,
        )
        specs.append(spec)
    for idx in range(counts.get("unavailable", 0)):
        sender = senders.new("resident")
        item = profile["unavailable_items"][idx % len(profile["unavailable_items"])]
        body = shared["special"]["unavailable"][idx % 4].format(item=item)
        spec = _make_spec(
            profile, "unavailable", sender, body, email_subject="records request",
            truth_subject=f"Request for {item}", topic="unavailable", refs={},
            departments=[clerk_dept], clear=True, origin="person",
            answers_status="none_exist", answers=[], period=None,
        )
        specs.append(spec)
    for idx in range(counts.get("multi_department", 0)):
        multi_topic = "building_permits" if topic_book.options.get("building_permits") else topic_names[idx % len(topic_names)]
        instance = topic_book.choose_instance(multi_topic, rng)
        slots = _instance_slots(instance)
        address = instance["value"] or world["addresses"][0]["address"]
        vendor = world["vendors"][idx % len(world["vendors"])]["name"]
        permits = [p for p in world["permits"] if p["address"] == address]
        permit = permits[0]["number"] if permits else world["permits"][0]["number"]
        dept_a = profile["departments"][(idx * 3) % len(profile["departments"])]
        dept_b = profile["departments"][(idx * 3 + 4) % len(profile["departments"])]
        slots.update({"address": address, "vendor": vendor, "permit": permit,
                      "dept_a": dept_a["name"], "dept_b": dept_b["name"],
                      "period": instance["period_label"]})
        body = render_text(shared["special"]["multi"][idx % 5], slots)
        sender = senders.new(["resident", "attorney", "reporter"][idx % 3])
        spec = _make_spec(
            profile, "multi_department", sender, body, email_subject="records request",
            truth_subject=canonical_subject("building_permits", address, instance["period_label"]),
            topic="building_permits", refs=dict(instance["refs"]),
            departments=[dept_a["slug"], dept_b["slug"]], clear=True, origin="person",
            answers_status="planted", answers=instance["answers"], period=instance["period"],
            _entry=None, _instance=instance,
        )
        specs.append(spec)

    # 7. Time assignment and guaranteed special receipt conditions.
    general = [s for s in specs if not s["special_time"]]
    for ordinal, spec in enumerate(general):
        spec["dt"], spec["fold"] = _general_datetime(profile, rng, ordinal)
    cursor = 0

    def take_general() -> dict | None:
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
        spec = take_general()
        if spec:
            day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(15, 24), rng.randrange(60))
    for _ in range(4 if key == "big" else 3):
        spec = take_general()
        if spec:
            day = _random_window_date(profile, rng)
            while day.weekday() < 5:
                day = _random_window_date(profile, rng)
            spec["dt"] = datetime(day.year, day.month, day.day, rng.randrange(8, 23), rng.randrange(60))
    for holiday in profile["holidays"]:
        spec = take_general()
        if spec:
            h = date.fromisoformat(holiday)
            spec["dt"] = datetime(h.year, h.month, h.day, rng.randrange(8, 20), rng.randrange(60))
    for fold in (0, 1):
        spec = take_general()
        if spec:
            spec["dt"] = datetime(2027, 11, 7, 1, 30)
            spec["fold"] = fold
            spec["dt_before_after"] = "dst"
    for day_value, hour in ((date(2027, 11, 6), 10), (date(2027, 11, 8), 10)):
        spec = take_general()
        if spec:
            spec["dt"] = datetime(day_value.year, day_value.month, day_value.day, hour, 15)
    if key == "small":
        open_days = [d for d in (date(2027, 7, 5), date(2027, 7, 12), date(2027, 7, 15),
                                 date(2027, 8, 2), date(2027, 8, 5), date(2027, 9, 13))
                     if start <= d <= end and d.isoformat() not in profile["holidays"]]
        for day in open_days[:4]:
            spec = take_general()
            if spec:
                hour = 9 if day.weekday() == 0 else 14
                spec["dt"] = datetime(day.year, day.month, day.day, hour, rng.randrange(60))

    # 8. Follow-up requests on the same subject that change the dates/format.
    follow_total = counts.get("followup_change", 0)
    end_dt = datetime(end.year, end.month, end.day, 23, 0)
    eligible = [s for s in specs
                if s["scenario"] in {"ordinary", "repeat"} and s["clear"]
                and s.get("_entry") is not None and s.get("_instance") is not None
                and s["dt"] <= end_dt - timedelta(days=3)]
    follow_specs = []
    for idx in range(follow_total):
        target = eligible[(idx * 7 + 3) % len(eligible)]
        new_inst = topic_book.alternative_period(target["topic"], target["_instance"], None, rng)
        if new_inst is None:
            new_inst = target["_instance"]
        opener = shared["followups"]["opens"][idx % len(shared["followups"]["opens"])]
        closer = shared["followups"]["closes"][idx % len(shared["followups"]["closes"])]
        earlier_date = target["dt"].strftime("%B %d, %Y")
        new_label = new_inst["period_label"]
        entry = target["_entry"]
        body = (opener.format(earlier_date=earlier_date)
                + _instance_body(entry, new_inst, rng)
                + closer.format(period=new_label))
        new_dt = target["dt"] + timedelta(days=1 + idx % 4, hours=rng.randrange(1, 4))
        if new_dt > end_dt:
            new_dt = end_dt - timedelta(hours=2)
        if new_dt <= target["dt"]:
            new_dt = target["dt"] + timedelta(hours=2)
            new_dt = min(new_dt, end_dt)
        spec = _make_spec(
            profile, "followup_change", target["sender"], body,
            email_subject=(f"Re: {target['email_subject']}" if target["email_subject"] else target["email_subject"]),
            truth_subject=target["subject"], topic=target["topic"],
            refs=dict(new_inst["refs"]), departments=list(target["departments"]), clear=True,
            origin="person", answers_status="planted", answers=new_inst["answers"],
            period=new_inst["period"], changes_target=target, _entry=entry, _instance=new_inst,
        )
        spec["dt"] = new_dt
        spec["fold"] = 0
        spec["special_time"] = True
        follow_specs.append(spec)
        specs.append(spec)

    # 9. Sort, assign ids, resolve links.
    specs.sort(key=lambda s: (s["dt"], s["fold"], s["scenario"], s["body"]))
    for position, spec in enumerate(specs):
        spec["id"] = f"{profile['prefixes']['request']}-{position + 1:05d}"
    for spec in specs:
        if spec.get("_copy_source") is not None:
            spec["verbatim_copy_of"] = spec["_copy_source"]["id"]
        else:
            spec["verbatim_copy_of"] = None
        target = spec.get("changes_target")
        if target is not None and not isinstance(target, str):
            spec["changes_request"] = target["id"]
            spec["changes_target"] = None

    tz = ZoneInfo(profile["timezone"])
    requests_rows, groups_rows = write_outputs(out, profile, set_name, specs, groups,
                                                  topic_book, rng, tz)
    world["senders"] = sorted(senders.senders, key=lambda s: s["id"])
    world["request_count"] = len(requests_rows)
    world["document_count"] = len(doc_rows)
    return requests_rows, groups_rows, senders.senders

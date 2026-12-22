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
    _instance_body,
    _instance_slots,
    _make_spec,
    _query_for_instance,
    _select_group_entries,
)
from request_output import prepare_forms, write_outputs
from request_plan import (
    REF_KEY_BY_POOL,
    SenderBook,
    TopicBook,
    burst_topic_for,
    group_sizes,
)
from request_sync import (
    _alt_positions,
    _group_departments,
    _multi_kinds,
    sync_groups_from_specs,
)
from request_text import (
    canonical_subject,
    load_shared,
    load_town_wording,
    ref_phrase,
    render_text,
)
from request_times import assign_times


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
    used_keys: set = set()
    near_keys: set = set()

    def add_key(topic: str, instance: dict) -> None:
        used_keys.add(topic_book.instance_key(topic, instance))

    def pick_instance(topic: str, *, allow_reuse: bool = False) -> dict:
        try:
            return topic_book.choose_unique_instance(topic, rng, used_keys)
        except ValueError:
            if set_name == "ci" and allow_reuse:
                for _ in range(200):
                    inst = topic_book.choose_instance(topic, rng)
                    if topic_book.instance_key(topic, inst) not in near_keys:
                        return inst
                return topic_book.choose_instance(topic, rng)
            raise

    def instance_fields(instance: dict) -> dict:
        return {
            "thing": instance.get("thing"),
            "_period_label": instance["period_label"],
            "_answer_queries": _query_for_instance(instance),
        }
    # 1. Repeat groups with word-for-word copies kept as a labelled minority.
    sizes = group_sizes(profile, counts.get("repeat", 0), set_name)
    for gid, size in enumerate(sizes):
        topic = _choose_topic_group(profile, gid, set_name)
        if not topic_book.options.get(topic):
            topic = topic_names[gid % len(topic_names)]
        fixed_period = None
        fixed_value = None
        if gid == 0 and key == "big" and topic == "water_main" and set_name == "full":
            fixed_period = (date(2026, 1, 1), date(2026, 12, 31))
            fixed_value = "Water Main Replacement on Alder Street"
        instance = topic_book.choose_unique_instance(topic, rng, used_keys, fixed_period=fixed_period,
                                                      fixed_value=fixed_value)
        add_key(topic, instance)
        entries = wording[topic]
        copies = round(size * 0.25) if size >= 4 else 0
        unique_count = max(2, size - copies)
        copies = max(0, size - unique_count)
        indices = _select_group_entries(entries, instance, unique_count, rng, mask)
        if indices is None:
            for alt in topic_names:
                alt_entries = wording[alt]
                alt_instance = topic_book.choose_unique_instance(alt, rng, used_keys)
                alt_indices = _select_group_entries(alt_entries, alt_instance, unique_count, rng, mask)
                if alt_indices is not None:
                    topic, entries, indices, instance = alt, alt_entries, alt_indices, alt_instance
                    add_key(topic, instance)
                    break
        if indices is None:
            raise ValueError(f"not enough distinct wording for topic {topic} group size {size}")
        chosen_entries = [entries[i] for i in indices]
        group_id = f"{profile['prefixes']['group']}-{gid + 1:03d}"
        alt_thing_pos = _alt_positions(size, 0.0)
        alt_period_pos = _alt_positions(size, 0.5)
        group_specs = []
        unique_specs = []
        unique_specs_by_flags: dict[tuple[bool, bool], list[dict]] = {}
        for m in range(size):
            sender_kind = ["resident", "resident", "reporter", "attorney", "business", "resident"][m % 6]
            sender = senders.new(sender_kind)
            alt_thing = m in alt_thing_pos
            alt_period = m in alt_period_pos
            if m < unique_count:
                entry = chosen_entries[m]
                body = _instance_body(entry, instance, rng, alt_thing=alt_thing, alt_period=alt_period,
                                      variant_index=m)
                spec = _make_spec(
                    profile, "repeat", sender, body, email_subject=entry["subject"],
                    truth_subject=canonical_subject(topic, instance["value"], instance["period_label"]),
                    topic=topic, refs=dict(instance["refs"]),
                    departments=list(topic_map[topic]["departments"]), clear=True,
                    origin="person_with_ai" if (gid + m) % 9 == 4 else "person",
                    answers_status="planted", answers=instance["answers"], period=instance["period"],
                    group_id=group_id, _entry=entry, _instance=instance, _copy_source=None,
                    **instance_fields(instance),
                )
                unique_specs.append(spec)
                unique_specs_by_flags.setdefault((alt_thing, alt_period), []).append(spec)
            else:
                fits = unique_specs_by_flags.get((alt_thing, alt_period))
                if not fits and alt_period:
                    fits = [s for s in unique_specs if (s["body"] and instance["period_label"] not in s["body"])]
                if not fits and alt_thing:
                    fits = unique_specs_by_flags.get((alt_thing, False)) or unique_specs_by_flags.get((alt_thing, True))
                source = fits[(m - unique_count) % len(fits)] if fits else unique_specs[(m - unique_count) % len(unique_specs)]
                spec = _make_spec(
                    profile, "repeat", sender, source["body"],
                    email_subject=source["email_subject"], truth_subject=source["subject"],
                    topic=topic, refs=dict(instance["refs"]),
                    departments=list(topic_map[topic]["departments"]), clear=True,
                    origin="person", answers_status="planted", answers=instance["answers"],
                    period=instance["period"], group_id=group_id,
                    _entry=source["_entry"], _instance=instance, _copy_source=source,
                    **instance_fields(instance),
                )
            group_specs.append(spec)
            specs.append(spec)
        groups.append({"group_id": group_id, "topic": topic, "instance": instance,
                       "member_specs": group_specs,
                       "subject": canonical_subject(topic, instance["value"], instance["period_label"]),
                       "detail": f"{topic} for {instance['period_label']}"})

    # 2. Near misses: at least 60% change the thing/person/address/project, the
    #    rest change the period.  A near miss must never land inside a group.
    near_total = counts.get("near_miss", 0)
    thing_groups = [g for g in groups if g["instance"].get("value") is not None and g["topic"] != "water_main"]
    need_thing = (near_total * 3 + 4) // 5
    for n in range(near_total):
        group = None
        member = None
        new_inst = None
        if n < need_thing and thing_groups:
            for offset in range(len(thing_groups)):
                cand_group = thing_groups[(n + offset) % len(thing_groups)]
                cand_topic = cand_group["topic"]
                base_inst = cand_group["instance"]
                ref_key = REF_KEY_BY_POOL.get(base_inst["ref_pool"])
                options = [o for o in topic_book.options.get(cand_topic, [])
                           if o["value"] is not None and o["value"] != base_inst["value"]]
                rng.shuffle(options)
                for option in options:
                    refs = {ref_key: option["value"]} if ref_key else {}
                    trial = dict(base_inst)
                    trial.update({"value": option["value"], "thing": option["value"],
                                  "extra": dict(option.get("extra", {})), "option": option,
                                  "refs": refs})
                    key = topic_book.instance_key(cand_topic, trial)
                    if key not in used_keys:
                        answers = topic_book.find_answers(cand_topic, refs, base_inst["period"])
                        if answers and sorted(answers) != sorted(base_inst["answers"]):
                            trial["answers"] = answers
                            trial["alt_slots"] = topic_book._alt_slots(base_inst["ref_pool"], option["value"])
                            trial["alt_variants"] = topic_book._alt_variants(base_inst["ref_pool"], option["value"])
                            new_inst = trial
                            group = cand_group
                            break
                    alt = topic_book.alternative_period(cand_topic, trial, base_inst["answers"], rng)
                    if alt is not None and topic_book.instance_key(cand_topic, alt) not in used_keys:
                        alt["alt_slots"] = topic_book._alt_slots(base_inst["ref_pool"], option["value"])
                        alt["alt_variants"] = topic_book._alt_variants(base_inst["ref_pool"], option["value"])
                        if sorted(alt["answers"]) != sorted(base_inst["answers"]):
                            new_inst = alt
                            group = cand_group
                            break
                if new_inst is not None:
                    break
        if new_inst is None:
            attempts = 0
            while attempts < 500 and new_inst is None:
                attempts += 1
                cand_group = groups[(n + attempts) % len(groups)]
                base_inst = cand_group["instance"]
                topic = cand_group["topic"]
                cand = topic_book.alternative_period(topic, base_inst, base_inst["answers"], rng)
                if cand is not None and topic_book.instance_key(topic, cand) not in used_keys:
                    new_inst = cand
                    group = cand_group
            if new_inst is None:
                raise ValueError(f"could not build period near miss {n}")
        members = [s for s in group["member_specs"] if s.get("_copy_source") is None]
        member = members[rng.randrange(len(members))]
        topic = group["topic"]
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
            **instance_fields(new_inst),
        )
        add_key(topic, new_inst)
        near_keys.add(topic_book.instance_key(topic, new_inst))
        specs.append(spec)

    # 3. Bursts: each member asks for a different thing or period, so the flood
    #    does not collapse into one group.
    for b_index, burst in enumerate(bursts):
        size = int(burst["size"])
        topic = burst_topic_for(profile, b_index)
        if not topic_book.options.get(topic):
            topic = topic_names[b_index % len(topic_names)]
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
            instance = pick_instance(topic, allow_reuse=True)
            add_key(topic, instance)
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
                **instance_fields(instance),
            )
            spec["dt"] = datetime(day.year, day.month, day.day, hour, minute)
            spec["fold"] = 0
            spec["special_time"] = True
            specs.append(spec)

    # 4. Ordinary requests and the small special scenarios.
    ordinary_total = counts.get("ordinary", 0)
    for idx in range(ordinary_total):
        topic = topic_names[idx % len(topic_names)]
        instance = pick_instance(topic, allow_reuse=True)
        add_key(topic, instance)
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
            _entry=entry, _instance=instance, **instance_fields(instance),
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
        instance = None
        chosen_topic = topic
        for offset in range(len(topic_names)):
            cand_topic = topic_names[(topic_names.index(topic) + offset) % len(topic_names)]
            try:
                instance = topic_book.choose_unique_instance(cand_topic, rng, used_keys)
                chosen_topic = cand_topic
                break
            except ValueError:
                continue
        if instance is None:
            chosen_topic = topic
            instance = topic_book.choose_instance(topic, rng)
        topic = chosen_topic
        add_key(topic, instance)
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
            _entry=entry, _instance=instance, **instance_fields(instance), **extra,
        )
        specs.append(spec)

    # 5. Broad requests (partial answers: one query per list item, union as answers).
    for idx in range(counts.get("broad", 0)):
        broad = None
        for _ in range(40):
            broad = _build_broad(profile, world, topic_book, shared, rng, idx)
            bkey = ("broad_records", broad["thing"], tuple(broad["queries"][0]["period"]) if broad["queries"] else None)
            if bkey not in used_keys:
                used_keys.add(bkey)
                break
        sender = senders.new(["resident", "reporter", "business", "resident"][idx % 4])
        origin = "person_with_ai" if idx % 5 else "person"
        spec = _make_spec(
            profile, "broad", sender, broad["body"],
            email_subject=["", "records request", "FOIA", "question"][idx % 4],
            truth_subject=f"General public records request - {broad['period_label']}",
            topic="broad_records", refs={}, departments=[clerk_dept], clear=True, origin=origin,
            answers_status="partial", answers=broad["answers"], answer_count=broad["answer_count"],
            period=broad["period"], thing=broad["thing"], period_label=broad["period_label"],
            answer_queries=broad["queries"],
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
        instance = topic_book.choose_unique_instance(police_topic, rng, used_keys)
        add_key(police_topic, instance)
        entries = wording[police_topic]
        entry = entries[idx % len(entries)]
        body = _instance_body(entry, instance, rng)
        sender = senders.new(["reporter", "resident", "attorney"][idx % 3])
        spec = _make_spec(
            profile, "police_court", sender, body, email_subject=entry["subject"],
            truth_subject=canonical_subject(police_topic, instance["value"], instance["period_label"]),
            topic=police_topic, refs=dict(instance["refs"]), departments=["police"],
            clear=True, origin="person", answers_status="planted", answers=instance["answers"],
            period=instance["period"], _entry=entry, _instance=instance,
            **instance_fields(instance),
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
        if key == "big":
            multi_topic = "building_permits" if topic_book.options.get("building_permits") else topic_names[0]
        else:
            multi_topic = "road_projects" if topic_book.options.get("road_projects") else topic_names[0]
        instance = pick_instance(multi_topic, allow_reuse=(set_name == "ci"))
        add_key(multi_topic, instance)
        slots = _instance_slots(instance)
        value = instance["value"] or world["addresses"][0]["address"]
        kinds = list(instance.get("answer_kinds") or _multi_kinds(profile))
        depts = _group_departments(profile, kinds)
        dept_names = [next((d["name"] for d in profile["departments"] if d["slug"] == s), s) for s in depts]
        refs = dict(instance.get("refs", {}))
        ref_label_key = "address" if "address" in refs or key == "big" else "project"
        ref_value = refs.get(ref_label_key, value)
        slots.update({"address": value, "project": value, "dept_a": dept_names[0],
                      "dept_b": dept_names[1] if len(dept_names) > 1 else dept_names[0],
                      "period": instance["period_label"]})
        templates = shared["special"].get(f"multi_{key}") or shared["special"]["multi"]
        body = render_text(templates[idx % len(templates)], slots)
        query = {"kinds": kinds, "refs": {ref_label_key: ref_value},
                 "period": [instance["period"][0].isoformat(), instance["period"][1].isoformat()]}
        answers = topic_book.find_docs(kinds, {ref_label_key: ref_value}, instance["period"])
        sender = senders.new(["resident", "attorney", "reporter"][idx % 3])
        spec = _make_spec(
            profile, "multi_department", sender, body, email_subject="records request",
            truth_subject=canonical_subject(multi_topic, value, instance["period_label"]),
            topic=multi_topic, refs={ref_label_key: ref_value},
            departments=depts, clear=True, origin="person",
            answers_status="planted", answers=answers, period=instance["period"],
            thing=value, period_label=instance["period_label"], answer_queries=[query],
            _entry=None, _instance=instance,
        )
        specs.append(spec)

    assign_times(profile, set_name, specs, rng)

    # 8. Follow-up requests: same sender, new subject and new period/thing.
    follow_total = counts.get("followup_change", 0)
    end = date.fromisoformat(profile["request_window"][1])
    end_dt = datetime(end.year, end.month, end.day, 23, 0)
    eligible = [s for s in specs
                if s["scenario"] in {"ordinary", "repeat"} and s["clear"]
                and s.get("_entry") is not None and s.get("_instance") is not None
                and s["dt"] <= end_dt - timedelta(days=3)]
    for idx in range(follow_total):
        target = None
        new_inst = None
        for offset in range(len(eligible)):
            cand_target = eligible[(idx * 7 + 3 + offset) % len(eligible)]
            if not cand_target.get("_instance"):
                continue
            for attempt in range(24):
                cand = topic_book.alternative_period(cand_target["topic"], cand_target["_instance"], None, rng)
                if cand is None:
                    break
                key = topic_book.instance_key(cand_target["topic"], cand)
                if (key not in used_keys
                        and key != topic_book.instance_key(cand_target["topic"], cand_target["_instance"])
                        and cand["answers"]):
                    target, new_inst = cand_target, cand
                    break
            if new_inst is not None:
                break
        if target is None or new_inst is None:
            continue
        add_key(target["topic"], new_inst)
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
            new_dt = min(target["dt"] + timedelta(hours=2), end_dt)
        spec = _make_spec(
            profile, "followup_change", target["sender"], body,
            email_subject=(f"Re: {target['email_subject']}" if target["email_subject"] else target["email_subject"]),
            truth_subject=canonical_subject(target["topic"], new_inst["value"], new_inst["period_label"]),
            topic=target["topic"], refs=dict(new_inst["refs"]),
            departments=list(target["departments"]), clear=True, origin="person",
            answers_status="planted", answers=new_inst["answers"], period=new_inst["period"],
            changes_target=target, _entry=entry, _instance=new_inst, **instance_fields(new_inst),
        )
        spec["dt"] = new_dt
        spec["fold"] = 0
        spec["special_time"] = True
        specs.append(spec)

    sync_groups_from_specs(profile, specs, groups)

    # 9. Sort, choose forms (walk-ins aligned to open hours), re-sort, assign ids.
    tz = ZoneInfo(profile["timezone"])
    time_key = lambda s: (s["dt"], s["fold"], s["scenario"], s["body"])
    specs.sort(key=time_key)
    prepare_forms(profile, set_name, specs, rng, tz)
    specs.sort(key=time_key)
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
    requests_rows, groups_rows = write_outputs(out, profile, set_name, specs, groups,
                                                  topic_book, rng, tz)
    world["senders"] = sorted(senders.senders, key=lambda s: s["id"])
    world["request_count"] = len(requests_rows)
    world["document_count"] = len(doc_rows)
    return requests_rows, groups_rows, senders.senders

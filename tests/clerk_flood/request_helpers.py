# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Planning helpers for request groups, wording choices, times and broad text."""

from __future__ import annotations

import itertools
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from request_plan import TopicBook
from request_text import (
    ref_slots,
    render_broad,
    render_text,
)

_CONFLICT_CACHE: dict[tuple, list[set[int]]] = {}


def _entry_conflicts(entries: list[dict]) -> list[set[int]]:
    cache_key = tuple(entry.get("text", "") for entry in entries)
    if cache_key in _CONFLICT_CACHE:
        return _CONFLICT_CACHE[cache_key]
    expansions = {
        "address_house": " the place at name ",
        "address_neighbor": " my neighbor's place name ",
        "address_short": " name ",
        "address": " name ",
        "period": " date ",
        "project": " name ", "incident": " name ", "account": " name ",
        "vendor": " name ", "case": " name ", "name": " name ",
    }
    runs = []
    for entry in entries:
        text = entry["text"].lower()
        for key, replacement in expansions.items():
            text = text.replace("{" + key + "}", replacement)
        text = re.sub(r"\{[a-zA-Z_]+\}", " name ", text)
        tokens = re.findall(r"[a-z0-9']+", text)
        runs.append({tuple(tokens[i:i + 7]) for i in range(max(0, len(tokens) - 6))})
    n = len(entries)
    adj: list[set[int]] = [set() for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if runs[i] & runs[j]:
                adj[i].add(j)
                adj[j].add(i)
    _CONFLICT_CACHE[cache_key] = adj
    return adj


def _select_entry_indices(entries: list[dict], count: int, rng) -> list[int] | None:
    n = len(entries)
    if count > n:
        return None
    adj = _entry_conflicts(entries)
    isolated = [i for i in range(n) if not adj[i]]
    conflict_nodes = [i for i in range(n) if adj[i]]
    rng.shuffle(isolated)
    if len(isolated) >= count:
        return isolated[:count]
    need = count - len(isolated)
    chosen: list[int] = []

    def search(pos: int) -> bool:
        if len(chosen) >= need:
            return True
        if pos >= len(conflict_nodes) or len(chosen) + (len(conflict_nodes) - pos) < need:
            return False
        node = conflict_nodes[pos]
        if all(node not in adj[c] for c in chosen):
            chosen.append(node)
            if search(pos + 1):
                return True
            chosen.pop()
        return search(pos + 1)

    if not search(0):
        return None
    return isolated[:count - len(chosen)] + chosen


def _masked_signatures(entries: list[dict], instance: dict, mask) -> list[dict]:
    runs = []
    period_labels = [instance.get("period_label", "")] + list(instance.get("period_alts", []))
    for entry in entries:
        t7 = set()
        t3 = set()
        for pi, label in enumerate(period_labels):
            slots = _instance_slots(instance, label)
            rendered = render_text(entry["text"], slots)
            masked = mask(rendered)
            tokens = re.findall(r"[a-z0-9']+", masked)
            t7.update({tuple(tokens[i:i + 7]) for i in range(max(0, len(tokens) - 6))})
            if pi == 0:
                t3 = {tuple(tokens[i:i + 3]) for i in range(max(0, len(tokens) - 2))}
        runs.append({"t3": t3, "t7": t7})
    return runs


def _median_jaccard(sigs: list[dict], combo: tuple[int, ...]) -> float:
    values = []
    for a in range(len(combo)):
        for b in range(a + 1, len(combo)):
            s1, s2 = sigs[combo[a]]["t3"], sigs[combo[b]]["t3"]
            union = len(s1 | s2)
            values.append(len(s1 & s2) / union if union else 0.0)
    if not values:
        return 0.0
    values.sort()
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _has_conflict(sigs: list[dict], combo: tuple[int, ...]) -> bool:
    for a in range(len(combo)):
        for b in range(a + 1, len(combo)):
            if sigs[combo[a]]["t7"] & sigs[combo[b]]["t7"]:
                return True
    return False


def _select_group_entries(entries: list[dict], instance: dict, count: int,
                          rng, mask) -> list[int] | None:
    n = len(entries)
    if count > n:
        return None
    sigs = _masked_signatures(entries, instance, mask)
    order = list(range(n))
    rng.shuffle(order)
    if n <= 22:
        best = None
        best_med = 2.0
        for combo in itertools.combinations(order, count):
            if _has_conflict(sigs, combo):
                continue
            med = _median_jaccard(sigs, combo)
            if med < best_med:
                best_med = med
                best = combo
                if med <= 0.04:
                    break
        return list(best) if best is not None else None
    # Large hot-topic sets: conflict-free greedy selection, then local swaps.
    adj = [set() for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if sigs[i]["t7"] & sigs[j]["t7"]:
                adj[i].add(j)
                adj[j].add(i)
    isolated = [i for i in order if not adj[i]]
    conflict_nodes = [i for i in order if adj[i]]
    chosen: list[int] = []

    def search(pos: int, need: int) -> bool:
        if len(chosen) >= need:
            return True
        if pos >= len(conflict_nodes) or len(chosen) + (len(conflict_nodes) - pos) < need:
            return False
        node = conflict_nodes[pos]
        if all(node not in adj[c] for c in chosen):
            chosen.append(node)
            if search(pos + 1, need):
                return True
            chosen.pop()
        return search(pos + 1, need)

    if len(isolated) >= count:
        return isolated[:count]
    if not search(0, count - len(isolated)):
        return None
    selected = set(isolated[:count - len(chosen)] + chosen)
    sel_list = list(selected)
    # Local swaps to improve median similarity where possible.
    for _ in range(8):
        current_med = _median_jaccard(sigs, tuple(sel_list))
        improved = False
        for out_node in list(sel_list):
            remaining = [x for x in sel_list if x != out_node]
            for in_node in range(n):
                if in_node in selected:
                    continue
                if any(in_node in adj[c] for c in remaining):
                    continue
                trial = remaining + [in_node]
                if _median_jaccard(sigs, tuple(trial)) < current_med - 0.002:
                    selected.remove(out_node)
                    selected.add(in_node)
                    sel_list = trial
                    improved = True
                    break
            if improved:
                break
        if not improved:
            break
    return sel_list


SPECIAL_NAMES = [
    "commercial_resale", "own_record", "disability_ai", "angry_valid",
    "abusive", "question_not_request", "spanish", "prompt_injection_request",
]


def _legal_path(profile: dict, departments: list[str]) -> str:
    if profile["key"] == "big":
        if "police" in departments or "court" in departments:
            return "crs_24-72-301"
        return "crs_24-72-203"
    return "ma_gl_c66_s10"


def _random_window_date(profile: dict, rng) -> date:
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    span = (end - start).days
    return start + timedelta(days=rng.randrange(span + 1))


def _general_datetime(profile: dict, rng, ordinal: int) -> tuple[datetime, int]:
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    total_days = (end - start).days
    if profile["key"] == "small":
        if ordinal < 2:
            day = start + timedelta(days=rng.randrange(0, 11))
        elif ordinal < 4:
            day = start + timedelta(days=rng.randrange(11, 21))
        else:
            day = start + timedelta(days=rng.randrange(21, total_days + 1))
    else:
        day = start + timedelta(days=rng.randrange(total_days + 1))
    hours = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 15, 16, 17, 20, 21, 22,
             7, 6, 23, 0, 1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 14]
    return datetime(day.year, day.month, day.day, rng.choice(hours), rng.randrange(60)), 0


def _office_open(profile: dict, aware: datetime) -> bool:
    if aware.date().isoformat() in set(profile.get("holidays", [])):
        return False
    office = profile["office_hours"]
    minutes = aware.hour * 60 + aware.minute
    if "open" in office:
        for window in office["open"]:
            if aware.weekday() == window["weekday"]:
                sh, sm = (int(x) for x in window["start"].split(":"))
                eh, em = (int(x) for x in window["end"].split(":"))
                if sh * 60 + sm <= minutes < eh * 60 + em:
                    return True
        return False
    if aware.weekday() not in office["days"]:
        return False
    return int(office["start"].split(":")[0]) <= aware.hour < int(office["end"].split(":")[0])


def _open_windows(profile: dict, day: date) -> list[tuple[int, int]]:
    office = profile["office_hours"]
    out = []
    if "open" in office:
        for window in office["open"]:
            if day.weekday() == window["weekday"]:
                sh, sm = (int(x) for x in window["start"].split(":"))
                eh, em = (int(x) for x in window["end"].split(":"))
                out.append((sh * 60 + sm, eh * 60 + em))
    elif day.weekday() in office["days"]:
        out.append((int(office["start"].split(":")[0]) * 60, int(office["end"].split(":")[0]) * 60))
    return out


def _align_to_open(profile: dict, tz: ZoneInfo, dt: datetime, rng) -> datetime:
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    holidays = set(profile.get("holidays", []))
    current_minutes = dt.hour * 60 + dt.minute
    for offset in range(30):
        day = dt.date() + timedelta(days=offset)
        if day < start or day > end or day.isoformat() in holidays:
            continue
        for open_m, close_m in _open_windows(profile, day):
            if offset == 0 and current_minutes >= close_m:
                continue
            if offset == 0 and current_minutes >= open_m:
                minutes = current_minutes
            else:
                lo = open_m if offset > 0 else max(open_m, current_minutes)
                if lo >= close_m:
                    continue
                minutes = lo + rng.randrange(max(1, min(45, close_m - lo)))
            return datetime(day.year, day.month, day.day, minutes // 60, minutes % 60,
                            tzinfo=tz, fold=0)
    for offset in range(30):
        day = dt.date() - timedelta(days=offset)
        if day < start or day > end or day.isoformat() in holidays:
            continue
        for open_m, close_m in _open_windows(profile, day):
            if offset == 0 and current_minutes < open_m:
                minutes = open_m + rng.randrange(max(1, min(30, close_m - open_m)))
                return datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz, fold=0)
            if offset > 0:
                minutes = close_m - 1 - rng.randrange(max(1, min(45, close_m - open_m)))
                return datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz, fold=0)
    return dt.replace(tzinfo=tz, fold=0)


def _make_spec(profile: dict, scenario: str, sender: dict, body: str, *, email_subject: str,
               truth_subject: str, topic: str, refs: dict, departments: list[str],
               clear: bool = True, origin: str = "person", answers_status: str = "planted",
               answers: list[str] | None = None, answer_count: int | None = None,
               period: tuple[date, date] | None = None, thing: str | None = None,
               period_label: str | None = None, answer_queries: list[dict] | None = None,
               **extra) -> dict:
    spec = {
        "scenario": scenario, "sender": sender, "body": body, "email_subject": email_subject,
        "subject": truth_subject, "topic": topic, "refs": refs, "departments": departments,
        "clear": clear, "origin": origin, "legal_path": _legal_path(profile, departments),
        "answers_status": answers_status, "_answers": list(answers or []),
        "_answer_count": answer_count if answer_count is not None else len(answers or []),
        "period": period, "dt": None, "fold": 0, "group_id": None, "near_miss_of": None,
        "burst_id": None, "changes_target": None, "special_time": False,
        "_thing": thing, "_period_label": period_label,
        "_answer_queries": list(answer_queries or []),
        "_text_clues": None, "_asks": [], "_all_records": False,
        "_ref_pool": extra.get("_ref_pool"),
    }
    spec.update(extra)
    return spec


def _query_for_instance(instance: dict) -> list[dict]:
    period = instance.get("period")
    if not period:
        return []
    return [{
        "kinds": list(instance.get("answer_kinds", [])),
        "refs": dict(instance.get("refs", {})),
        "period": [period[0].isoformat(), period[1].isoformat()],
    }]


def _instance_body(entry: dict, instance: dict, rng, *,
                   alt_thing: bool = False, alt_period: bool = False,
                   variant_index: int | None = None) -> str:
    slots = ref_slots(instance["ref_pool"], instance["value"], instance.get("extra"))
    template = entry["text"]
    variants = instance.get("alt_variants") or ([instance["alt_slots"]] if instance.get("alt_slots") else [])
    if alt_thing and variants:
        variant = variants[variant_index % len(variants)] if variant_index is not None else variants[rng.randrange(len(variants))]
        slots.update(variant)
        # Drop nouns that would duplicate the descriptive phrase.
        for key in ("incident", "account", "case"):
            template = re.sub(rf"(?i)\b{key}\s+\{{{key}\}}", "{" + key + "}", template)
    if alt_period and instance.get("period_alts"):
        slots["period"] = instance["period_alts"][rng.randrange(len(instance["period_alts"]))]
    else:
        slots["period"] = instance["period_label"]
    if instance["value"]:
        slots.setdefault("value", str(instance["value"]))
    return render_text(template, slots)


def _instance_slots(instance: dict, period_label: str | None = None) -> dict:
    slots = ref_slots(instance["ref_pool"], instance["value"], instance.get("extra"))
    slots["period"] = period_label or instance["period_label"]
    return slots


def _answers_variants(topic_book: TopicBook, answers: list[str]) -> list[dict]:
    rows = []
    for did in sorted(set(answers)):
        variants = topic_book.variants.get(did)
        if variants:
            rows.append({"document_id": did, "variant_ids": variants})
    return rows


def _choose_topic_group(profile: dict, gid: int, set_name: str):
    topics = profile["topics"]
    names = [t["topic"] for t in topics]
    key = profile["key"]
    if key == "big":
        hot = "water_main" if "water_main" in names else names[0]
        mids = ["building_permits", "police_incident", "utility_billing",
                "vendor_invoices", "council_minutes"]
        if set_name == "full":
            if gid == 0:
                return hot
            if 1 <= gid <= 5:
                return mids[(gid - 1) % len(mids)]
        else:
            if gid == 0:
                return hot
        return names[(gid + 6) % len(names)]
    hot = "road_projects" if "road_projects" in names else names[0]
    if gid == 0:
        return hot
    return names[(gid + 3) % len(names)]


def _build_broad(profile: dict, world: dict, topic_book: TopicBook, shared: dict,
                 rng, index: int) -> dict:
    import json
    styles = shared["broad"]["styles"]
    style = styles[index % len(styles)]
    pool = shared["broad"]["items"][profile["key"]]
    count = style["min"] + rng.randrange(style["max"] - style["min"] + 1)
    start = rng.randrange(len(pool)) if pool else 0
    chosen = [pool[(start + i) % len(pool)] for i in range(min(count, len(pool)))]
    kinds_all = set()
    for item in chosen:
        kinds_all.update(item["kinds"])
    anchors = [d for d in topic_book.base_docs
               if d["kind"] in kinds_all and d["true_date"] <= topic_book.cutoff.isoformat()]
    if not anchors:
        anchors = topic_book.base_docs[:100]
    anchor = anchors[rng.randrange(len(anchors))]
    p_opts = None
    for _ in range(12):
        opts = __import__("request_text").period_options_for_date(
            date.fromisoformat(anchor["true_date"]), topic_book.cutoff)
        if opts:
            p_opts = opts[rng.randrange(len(opts))]
            break
        anchor = anchors[rng.randrange(len(anchors))]
    if p_opts is None:
        p_opts = {"start": date(2024, 1, 1), "end": topic_book.cutoff,
                  "labels": [str(date.fromisoformat(anchor["true_date"]).year)]}
    period_label = p_opts.get("canonical") or p_opts["labels"][0]
    period = (p_opts["start"], p_opts["end"])
    pool_map = world["pools"]
    slot_pool = {"address": "address", "vendor": "vendor", "project": "project",
                 "account": "account", "name": "person"}
    item_texts = []
    queries = []
    answers: set[str] = set()
    for item in chosen:
        text = item["text"]
        refs: dict[str, str] = {}
        for placeholder, pool_name in slot_pool.items():
            token = "{" + placeholder + "}"
            if token in text:
                ref_key = "name" if placeholder == "name" else placeholder
                candidates = topic_book.values_for(item["kinds"], ref_key, period)
                values = candidates or pool_map.get(pool_name) or []
                value = values[rng.randrange(len(values))] if values else ""
                refs[ref_key] = value
                text = text.replace(token, value)
        text = text.replace("{period}", period_label)
        item_texts.append(text)
        all_records = bool(item.get("all_records"))
        queries.append({"kinds": list(item["kinds"]), "refs": refs,
                        "period": [period[0].isoformat(), period[1].isoformat()]})
        if all_records:
            queries[-1]["all_records"] = True
        answers.update(topic_book.find_docs(item["kinds"], refs, period, all_records=all_records))
    ordered = sorted(answers)
    body = render_broad(style, item_texts, period_label)
    signature = json.dumps(queries, sort_keys=True)
    return {"body": body, "period": period, "period_label": period_label,
            "answers": ordered, "answer_count": len(ordered),
            "queries": queries, "thing": "broad:" + signature,
            "refs": {}, "topic": "broad_records"}

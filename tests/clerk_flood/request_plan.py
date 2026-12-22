# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Planning helpers: topic options, periods, answers, groups, senders and bursts."""

from __future__ import annotations

import random
from datetime import date, timedelta

from common import rng_for, sender_email, slugify
from request_text import (
    choose_label,
    period_options_for_date,
)

REF_KEY_BY_POOL = {
    "address": "address",
    "incident": "incident",
    "account": "account",
    "vendor": "vendor",
    "project": "project",
    "person": "name",
    "case": "case",
    "year_range": None,
}


class SenderBook:
    def __init__(self, profile: dict):
        self.profile = profile
        self.senders: list[dict] = []
        self.seen: set[str] = set()
        self.area = "970" if profile["key"] == "big" else "413"
        self.prefix = profile["prefixes"]["sender"]

    def new(self, kind: str = "resident", forced_name: str | None = None) -> dict:
        profile = self.profile
        idx = len(self.senders)
        rng = rng_for(profile["key"], "sender", idx)
        if kind == "business" and not forced_name:
            name = profile["org_names"][idx % len(profile["org_names"])]
            local = slugify(name).replace("-", ".")
            domain = ["example.com", "example.org", "example.net"][idx % 3]
            base_email = f"{local}@{domain}"
        elif forced_name:
            name = forced_name
            base_email = sender_email(name, ["example.com", "example.org", "example.net"][idx % 3])
        else:
            first = profile["first_names"][idx % len(profile["first_names"])]
            last = profile["last_names"][(idx * 7 + idx // len(profile["first_names"])) % len(profile["last_names"])]
            name = f"{first} {last}"
            base_email = sender_email(name, ["example.com", "example.org", "example.net"][idx % 3])
        email = base_email
        n = 2
        while email in self.seen:
            local, domain = base_email.split("@")
            email = f"{local}.{n}@{domain}"
            n += 1
        self.seen.add(email)
        sender = {
            "id": f"{self.prefix}-{idx + 1:04d}",
            "name": name,
            "email": email,
            "phone": f"{self.area}-555-01{rng.randrange(100):02d}",
            "type": kind,
        }
        self.senders.append(sender)
        return sender


class TopicBook:
    """Per-topic valid reference values, periods and answer documents."""

    def __init__(self, profile: dict, world: dict, doc_rows: list[dict]):
        self.profile = profile
        self.world = world
        self.key = profile["key"]
        self.cutoff = date.fromisoformat(profile["request_window"][0]) - timedelta(days=1)
        self.topics = {t["topic"]: t for t in profile["topics"]}
        self.base_docs = [
            d for d in doc_rows
            if not d.get("duplicate_of") and not d.get("version_of")
            and not d.get("empty") and not d.get("malformed")
        ]
        self.docs_by_id = {d["id"]: d for d in doc_rows}
        self.options: dict[str, list[dict]] = {}
        self._build_options()
        self.variants = self._build_variants()

    def _build_variants(self) -> dict[str, list[str]]:
        children: dict[str, list[str]] = {}
        for doc in self.docs_by_id.values():
            for key in ("duplicate_of", "version_of"):
                src = doc.get(key)
                if src:
                    children.setdefault(src, []).append(doc["id"])
        result = {}
        for did in self.docs_by_id:
            seen: set[str] = set()
            stack = list(children.get(did, []))
            while stack:
                child = stack.pop()
                if child in seen:
                    continue
                seen.add(child)
                stack.extend(children.get(child, []))
            if seen:
                result[did] = sorted(seen)
        return result

    def _build_options(self) -> None:
        for name, spec in self.topics.items():
            kinds = set(spec.get("answer_kinds", []))
            pool_name = spec["ref_pool"]
            ref_key = REF_KEY_BY_POOL.get(pool_name)
            docs = [d for d in self.base_docs if d["kind"] in kinds and d["true_date"] <= self.cutoff.isoformat()]
            options: list[dict] = []
            if ref_key is None:
                if docs:
                    options.append({"value": None, "anchors": docs, "extra": {}})
            else:
                by_value: dict[str, list[dict]] = {}
                for doc in docs:
                    value = doc.get("world_refs", {}).get(ref_key)
                    if value:
                        by_value.setdefault(value, []).append(doc)
                valid_values = []
                for value in self.world["pools"].get(pool_name, []):
                    if value in by_value:
                        valid_values.append(value)
                if not valid_values:
                    valid_values = sorted(by_value)
                for value in valid_values:
                    extra = {}
                    if pool_name == "case":
                        case = next((c for c in self.world.get("cases", []) if c["number"] == value), None)
                        if case:
                            extra["address"] = case["address"]
                    options.append({"value": value, "anchors": by_value.get(value, []), "extra": extra})
            self.options[name] = options

    def find_answers(self, topic: str, refs: dict, period: tuple[date, date] | None) -> list[str]:
        spec = self.topics[topic]
        kinds = set(spec.get("answer_kinds", []))
        start, end = period if period else (None, None)
        result = []
        for doc in self.base_docs:
            if doc["kind"] not in kinds:
                continue
            if refs and not all(doc.get("world_refs", {}).get(k) == v for k, v in refs.items()):
                continue
            if start is not None:
                d = doc["true_date"]
                if d < start.isoformat() or d > end.isoformat():
                    continue
            result.append(doc["id"])
        return sorted(result)

    def _period_for_anchor(self, anchor_date: date, rng: random.Random) -> dict | None:
        options = period_options_for_date(anchor_date, self.cutoff)
        if not options:
            return None
        return options[rng.randrange(len(options))]

    def choose_instance(self, topic: str, rng: random.Random) -> dict:
        options = self.options.get(topic) or []
        if not options:
            raise ValueError(f"no request options for topic {topic}")
        option = options[rng.randrange(len(options))]
        anchors = option["anchors"]
        if not anchors:
            anchors = [d for d in self.base_docs if d["kind"] in set(self.topics[topic].get("answer_kinds", []))]
        anchor = anchors[rng.randrange(len(anchors))]
        p_opt = self._period_for_anchor(date.fromisoformat(anchor["true_date"]), rng)
        if p_opt is None:
            anchor = min(anchors, key=lambda d: d["true_date"])
            p_opt = self._period_for_anchor(date.fromisoformat(anchor["true_date"]), rng)
        if p_opt is None:
            p_opt = {"start": date(2023, 1, 1), "end": self.cutoff, "labels": [str(anchor["true_date"][:4])]}
        refs = {}
        ref_key = REF_KEY_BY_POOL.get(self.topics[topic]["ref_pool"])
        if ref_key and option["value"] is not None:
            refs[ref_key] = option["value"]
        period = (p_opt["start"], p_opt["end"])
        answers = self.find_answers(topic, refs, period)
        if not answers:
            answers = [anchor["id"]]
        return {
            "topic": topic,
            "ref_pool": self.topics[topic]["ref_pool"],
            "value": option["value"],
            "extra": dict(option.get("extra", {})),
            "option": option,
            "period": period,
            "period_label": choose_label(p_opt, rng),
            "refs": refs,
            "answers": answers,
            "anchor_id": anchor["id"],
        }

    def alternative_period(self, topic: str, instance: dict, avoid_answers: list[str] | None,
                           rng: random.Random) -> dict | None:
        option = instance["option"]
        anchors = option["anchors"] or []
        candidates = []
        seen_periods = {(instance["period"][0], instance["period"][1])}
        for anchor in anchors:
            p_opts = period_options_for_date(date.fromisoformat(anchor["true_date"]), self.cutoff)
            for p_opt in p_opts:
                key = (p_opt["start"], p_opt["end"])
                if key in seen_periods:
                    continue
                seen_periods.add(key)
                answers = self.find_answers(topic, instance["refs"], key)
                if not answers:
                    continue
                if avoid_answers is not None and sorted(answers) == sorted(avoid_answers):
                    continue
                candidates.append((p_opt, answers))
        if not candidates:
            return None
        p_opt, answers = candidates[rng.randrange(len(candidates))]
        updated = dict(instance)
        updated["period"] = (p_opt["start"], p_opt["end"])
        updated["period_label"] = choose_label(p_opt, rng)
        updated["answers"] = answers
        return updated


def group_sizes(profile: dict, total: int, set_name: str) -> list[int]:
    if set_name == "ci":
        if total <= 2:
            return [total]
        first = max(2, total * 2 // 3)
        second = total - first
        return [first, second] if second >= 2 else [total]
    if profile["key"] == "big" and total >= 200:
        sizes = [64] + [20] * 5
        remaining = total - sum(sizes)
        pattern = [6, 5, 4, 3, 2, 5, 6, 4, 3, 5]
        i = 0
        while remaining > 0:
            take = min(pattern[i % len(pattern)], remaining)
            if remaining - take == 1:
                if take < 6:
                    take += 1
                elif take > 2:
                    take -= 1
            if remaining - take == 1 and take > 2:
                take -= 1
            if take < 2:
                break
            sizes.append(take)
            remaining -= take
            i += 1
        return [s for s in sizes if s >= 2]
    if profile["key"] == "small" and total >= 40:
        sizes = [24, 6, 5, 5, 5, 5, 4, 4, 2]
        diff = total - sum(sizes)
        if diff > 0:
            sizes.extend([4] * (diff // 4) + ([diff % 4] if diff % 4 >= 2 else []))
        elif diff < 0:
            sizes[0] = max(20, sizes[0] + diff)
        return [s for s in sizes if s >= 2]
    base = max(2, total // 8)
    sizes = []
    remaining = total
    while remaining > 0:
        take = min(base, remaining)
        if remaining - take == 1:
            take -= 1
        if take <= 0:
            break
        sizes.append(take)
        remaining -= take
    return sizes or [total]


def burst_topic_for(profile: dict, b_index: int) -> str:
    topics = profile["topics"]
    names = [t["topic"] for t in topics]
    if profile["key"] == "big":
        order = ["building_permits", "council_minutes", "police_incident", "utility_billing"]
    else:
        order = ["building_permits", "selectboard_minutes", "police_log", "water_records"]
    for name in order:
        if name in names and order.index(name) == b_index % len(order):
            return name
    return order[b_index % len(order)] if order[b_index % len(order)] in names else names[b_index % len(names)]

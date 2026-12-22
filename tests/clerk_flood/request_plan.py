# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Planning helpers for request senders, topics, timings and bursts."""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from common import rng_for, sender_email, slugify
from request_text import BROAD_TEMPLATES, BURST_TEXTS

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


def _fill(value: str, world: dict, rng: random.Random) -> str:
    addresses = world["addresses"]
    vendors = world["vendors"]
    projects = world["projects"]
    accounts = world["utility_accounts"]
    replacements = {
        "{address}": addresses[rng.randrange(len(addresses))]["address"],
        "{vendor}": vendors[rng.randrange(len(vendors))]["name"],
        "{account}": accounts[rng.randrange(len(accounts))]["number"],
        "{street}": projects[rng.randrange(len(projects))]["street"],
        "{project}": projects[rng.randrange(len(projects))]["name"],
    }
    for key, val in replacements.items():
        value = value.replace(key, val)
    return value


def _topic_instance(spec: dict, value: str) -> dict:
    subject = spec["subject"].format(value=value)
    detail = spec["detail"].format(value=value)
    return {"topic": spec.get("topic", "burst_topic"), "subject": subject, "detail": detail,
            "departments": list(spec["departments"]), "answer_kinds": list(spec.get("answer_kinds", [])),
            "ref_pool": spec["ref_pool"], "ref_value": value,
            "refs": {REF_KEY_BY_POOL[spec["ref_pool"]]: value} if REF_KEY_BY_POOL[spec["ref_pool"]] else {}}


def _legal_path(profile: dict, departments: list[str]) -> str:
    if profile["key"] == "big":
        if "police" in departments or "court" in departments:
            return "crs_24-72-301"
        return "crs_24-72-203"
    return "ma_gl_c66_s10"


def _pick_answers(answer_kinds: list[str], refs: dict, doc_rows: list[dict], offset: int) -> list[str]:
    candidates = [
        d for d in doc_rows
        if d["kind"] in answer_kinds and not d["image_only"] and not d["malformed"] and not d["empty"]
    ]
    if not candidates:
        return []
    if refs:
        matched = [
            d for d in candidates
            if any(d["world_refs"].get(k) == v for k, v in refs.items())
        ]
        if matched:
            candidates = matched
        else:
            return []
    start = offset % len(candidates)
    return [d["id"] for d in candidates[start : start + 2]]


def _group_sizes(total: int) -> list[int]:
    groups = max(2, total // 8)
    if total <= 16:
        groups = max(2, total // 4)
    base = total // groups
    rem = total % groups
    sizes = [base + 1] * rem + [base] * (groups - rem)
    return [s for s in sizes if s > 0]


def _random_window_date(profile: dict, rng: random.Random, latest_margin: int = 0) -> date:
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1]) - timedelta(days=latest_margin)
    span = (end - start).days
    return start + timedelta(days=rng.randrange(max(0, span) + 1))


def _general_datetime(profile: dict, rng: random.Random, ordinal: int) -> tuple[datetime, int]:
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    total_days = (end - start).days
    if profile["key"] == "small":
        if ordinal < 2:
            day = start + timedelta(days=rng.randrange(0, 13))
        elif ordinal < 4:
            day = start + timedelta(days=rng.randrange(13, 25))
        else:
            day = start + timedelta(days=rng.randrange(25, total_days + 1))
    else:
        day = start + timedelta(days=rng.randrange(total_days + 1))
    hours = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 15, 16, 17, 20, 21, 22,
             7, 6, 23, 0, 1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 14]
    hour = rng.choice(hours)
    minute = rng.randrange(60)
    return datetime(day.year, day.month, day.day, hour, minute), 0


def _make_spec(scenario: str, sender: dict, body: str, subject: str, topic: str,
               refs: dict, departments: list[str], profile: dict, *,
               clear: bool = True, origin: str = "person",
               answer_kinds: list[str] | None = None, **extra) -> dict:
    spec = {
        "scenario": scenario,
        "sender": sender,
        "body": body,
        "subject": subject,
        "topic": topic,
        "refs": refs,
        "departments": departments,
        "clear": clear,
        "origin": origin,
        "legal_path": _legal_path(profile, departments),
        "answer_kinds": answer_kinds or [],
        "dt": None,
        "fold": 0,
        "group_id": None,
        "near_miss_of": None,
        "burst_id": None,
        "changes_target": None,
        "special_time": False,
    }
    spec.update(extra)
    return spec


def _burst_specs(profile: dict, world: dict, senders: SenderBook, rng: random.Random,
                 bursts: list[dict], key: str) -> list[dict]:
    specs: list[dict] = []
    start = date.fromisoformat(profile["request_window"][0])
    end = date.fromisoformat(profile["request_window"][1])
    total_days = (end - start).days
    for b_index, burst in enumerate(bursts):
        size = int(burst["size"])
        spec_topic = profile["burst_topics"][b_index % len(profile["burst_topics"])]
        pool = world["pools"][spec_topic["ref_pool"]]
        value = pool[b_index % len(pool)]
        inst = _topic_instance(spec_topic, value)
        if burst["senders"] == "same":
            sender = senders.new("resident")
        else:
            sender = None
        origin = "script" if burst["mode"] == "script" else "person"
        if profile["key"] == "small":
            base_day = start + timedelta(days=rng.randrange(22, max(23, total_days - 5)))
        else:
            base_day = start + timedelta(days=rng.randrange(0, max(1, total_days - 10)))
        base_hour = rng.randrange(8, 19)
        for m in range(size):
            send = sender if sender else senders.new("resident")
            body = BURST_TEXTS[(b_index + m) % len(BURST_TEXTS)].format(
                subject=inst["subject"], detail=inst["detail"])
            timing = burst["timing"]
            if timing == "same_hour":
                day = base_day
                hour = base_hour
                minute = (m * 7 + b_index * 3) % 60
            elif timing == "same_day":
                day = base_day
                hour = 8 + (m % 10)
                minute = (m * 11) % 60
            elif timing == "split_day":
                days = 3 + (b_index % 3)
                day = base_day + timedelta(days=m % days)
                hour = 8 + (m % 11)
                minute = (m * 13) % 60
            else:  # split_month
                months = 3 + (b_index % 2)
                month_offset = m % months
                month = 8 + month_offset
                day = date(2027, month, 2 + (m * 3 + b_index) % 24)
                hour = rng.randrange(8, 18)
                minute = rng.randrange(60)
            if day > end:
                day = end - timedelta(days=(m % 5))
            day = max(day, start)
            spec = _make_spec(
                "burst", send, body, inst["subject"], inst["topic"], dict(inst["refs"]),
                inst["departments"], profile, origin=origin, answer_kinds=[],
                burst_id=f"{profile['prefixes']['burst']}-{b_index + 1:03d}",
            )
            spec["dt"] = datetime(day.year, day.month, day.day, hour, minute)
            spec["fold"] = 0
            spec["special_time"] = True
            specs.append(spec)
    return specs


def _fill_broad(profile: dict, world: dict, idx: int, rng: random.Random) -> str:
    items = profile["broad_items"]
    count = 12 + rng.randrange(7)
    start = rng.randrange(len(items))
    chosen = []
    for i in range(count):
        item = _fill(items[(start + i) % len(items)], world, rng)
        chosen.append(f"{i + 1}. {item}")
    template = BROAD_TEMPLATES[(idx + rng.randrange(6)) % len(BROAD_TEMPLATES)]
    return template.format(items="\n".join(chosen))

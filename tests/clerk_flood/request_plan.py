# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Planning helpers: topic options, periods, answers, groups, senders and bursts."""

from __future__ import annotations

import random
from datetime import date, timedelta

from common import rng_for, sender_email, slugify
from request_meta import (
    MEETING_KINDS,
    text_has_thing,
)
from request_text import (
    period_option_for,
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

    def __init__(self, profile: dict, world: dict, doc_rows: list[dict], root=None):
        self.profile = profile
        self.world = world
        self.root = root
        self._text_cache: dict[str, str] = {}
        self.profile_kinds = set(profile.get("document_kinds", {}))
        self.key = profile["key"]
        self.cutoff = date.fromisoformat(profile["request_window"][0]) - timedelta(days=1)
        self.topics = {t["topic"]: t for t in profile["topics"]}
        self.base_docs = [
            d for d in doc_rows
            if not d.get("duplicate_of") and not d.get("version_of")
            and not d.get("empty") and not d.get("malformed")
        ]
        self.docs_by_id = {d["id"]: d for d in doc_rows}
        self.by_kind: dict[str, list[dict]] = {}
        self.by_kind_ref: dict[tuple[str, str, str], list[dict]] = {}
        for doc in self.base_docs:
            self.by_kind.setdefault(doc["kind"], []).append(doc)
            for rk, rv in (doc.get("world_refs") or {}).items():
                if isinstance(rv, str):
                    self.by_kind_ref.setdefault((doc["kind"], rk, rv), []).append(doc)
        self._find_cache: dict[tuple, list[str]] = {}
        self._candidate_cache: dict[tuple, list[tuple[dict, dict, dict]]] = {}
        self.options: dict[str, list[dict]] = {}
        self._build_options()
        self.variants = self._build_variants()

    def _alt_variants(self, ref_pool: str, value: str | None) -> list[dict[str, str]]:
        return self._filter_variants(ref_pool, value, self._raw_alt_variants(ref_pool, value))

    def _filter_variants(self, ref_pool: str, value: str | None,
                         variants: list[dict[str, str]]) -> list[dict[str, str]]:
        from request_meta import resolve_thing_clue
        if not value or ref_pool == "year_range":
            return []
        kept = []
        for variant in variants:
            phrase = variant.get("value") or next(iter(variant.values()), "")
            if resolve_thing_clue(phrase, ref_pool, self.world) == [value]:
                kept.append(variant)
        return kept

    def _raw_alt_variants(self, ref_pool: str, value: str | None) -> list[dict[str, str]]:
        if not value:
            return []
        world = self.world
        if ref_pool == "address":
            addr = next((a for a in world.get("addresses", []) if a["address"] == value), None)
            if addr:
                street = " ".join(value.split()[1:]) if value.split()[0].isdigit() else value
                owner = addr.get("owner", "the owner")
                parcel = addr.get("parcel", "")
                bases = [
                    (f"the {owner} property on {street} (parcel {parcel})",
                     f"the {parcel} parcel on {street}",
                     f"the property at parcel {parcel} on {street}",
                     f"my neighbor's place on {street}, parcel {parcel}"),
                    (f"the {owner} parcel at {parcel} on {street}",
                     f"parcel {parcel} on {street}",
                     f"the parcel at {parcel} owned by {owner}",
                     f"my neighbor's parcel {parcel} on {street}"),
                    (f"the {street} property owned by {owner} (parcel {parcel})",
                     f"the {owner} holding at {parcel}",
                     f"the building lot at {parcel} on {street}",
                     f"my neighbor's lot at {parcel} on {street}"),
                    (f"the lot on {street} in the name of {owner}, parcel {parcel}",
                     f"the {owner} lot at {parcel} on {street}",
                     f"the {owner} property along {street} ({parcel})",
                     f"my neighbor's place at {parcel} held by {owner}"),
                    (f"parcel {parcel} owned by {owner} along {street}",
                     f"the holding at {parcel} belonging to {owner}",
                     f"the holding at {parcel} on {street}",
                     f"my neighbor's holding at {parcel} on {street}"),
                    (f"the property of {owner} on {street}, lot {parcel}",
                     f"the {owner} lot at {parcel}",
                     f"the premises at {parcel} of {owner}",
                     f"my neighbor's premises at {parcel} on {street}"),
                    (f"the place owned by {owner} at {parcel} on {street}",
                     f"the {owner} place at {parcel}",
                     f"the {owner} premises fronting {street} ({parcel})",
                     f"my neighbor's place fronting {street} at {parcel}"),
                    (f"the land of {owner} on {street}, parcel {parcel}",
                     f"the {owner} land at {parcel}",
                     f"the parcel of {owner} fronting {street} ({parcel})",
                     f"my neighbor's land at {parcel} on {street}"),
                    (f"the {owner} address on record at {street}, parcel {parcel}",
                     f"the {owner} record at {parcel}",
                     f"the property record for {owner} at {parcel}",
                     f"my neighbor's record at {parcel} on {street}"),
                    (f"the {parcel} parcel on {street} held by {owner}",
                     f"the {parcel} parcel at {street}",
                     f"the property at parcel {parcel} in {owner}'s name",
                     f"my neighbor's parcel {parcel} at {street}"),
                ]
                return [{"address": a, "address_short": b, "address_house": c, "address_neighbor": d, "value": a}
                        for a, b, c, d in bases]
        if ref_pool == "incident":
            inc = next((i for i in world.get("incidents", []) if i["number"] == value), None)
            if inc:
                typ, loc, day = inc["type"].lower(), inc["location"], inc["date"]
                texts = [
                    f"the {typ} at {loc} on {day}",
                    f"the report about {typ} from {loc} dated {day}",
                    f"a {typ} reported at {loc} on {day}",
                    f"the {day} report from {loc} concerning {typ}",
                    f"the {loc} case involving {typ} logged {day}",
                    f"a call about {typ} at {loc} on {day}",
                    f"the {typ} call from {loc} on {day}",
                    f"the {loc} report of {typ} from {day}",
                    f"the {day} call concerning {typ} at {loc}",
                    f"the file on {typ} near {loc} logged {day}",
                    f"the {typ} matter reported from {loc} on {day}",
                    f"the {loc} incident involving {typ} on {day}",
                ]
                return [{"incident": t, "value": t} for t in texts]
        if ref_pool == "account":
            acct = next((a for a in world.get("utility_accounts", []) if a["number"] == value), None)
            if acct:
                holder, addr = acct["holder"], acct["address"]
                texts = [
                    f"the {holder} utility account at {addr}",
                    f"the utility account for {holder} at {addr}",
                    f"the {holder} account on {addr}",
                    f"the water and sewer account at {addr}",
                    f"the {holder} billing account at {addr}",
                    f"the service account in the name of {holder} at {addr}",
                    f"the account billed to {holder} for {addr}",
                    f"the utility billing record for {holder} at {addr}",
                    f"the metered account at {addr} held by {holder}",
                    f"the {holder} customer record for {addr}",
                ]
                return [{"account": t, "value": t} for t in texts]
        if ref_pool == "case":
            case = next((c for c in world.get("cases", []) if c["number"] == value), None)
            if case:
                addr, opened = case["address"], case["opened"]
                texts = [
                    f"the code enforcement case at {addr} opened {opened}",
                    f"the code case for {addr} from {opened}",
                    f"the enforcement file for {addr} opened {opened}",
                    f"the code compliance file on {addr}",
                    f"the property standards case at {addr} started {opened}",
                    f"the enforcement matter concerning {addr} opened {opened}",
                    f"the code file for the property at {addr}",
                    f"the case opened {opened} about {addr}",
                    f"the compliance record for {addr} from {opened}",
                    f"the inspection and enforcement file on {addr}",
                ]
                return [{"case": t, "value": t} for t in texts]
        if ref_pool == "project":
            proj = next((p for p in world.get("projects", []) if p["name"] == value), None)
            if proj:
                street = proj["street"]
                texts = [
                    f"the {street} project",
                    f"the construction work on {street}",
                    f"the capital job along {street}",
                    f"the project on {street}",
                    f"the street work on {street}",
                ]
                return [{"project": t, "value": t} for t in texts]
        return []

    def _alt_slots(self, ref_pool: str, value: str | None) -> dict[str, str]:
        variants = self._alt_variants(ref_pool, value)
        return variants[0] if variants else {}

    def _doc_text(self, doc: dict) -> str:
        if not self.root:
            return ""
        from quality_extract import _doc_text
        return _doc_text(self.root, doc, self._text_cache)

    def find_docs(self, kinds: list[str], refs: dict,
                  period: tuple[date, date] | None, all_records: bool = False) -> list[str]:
        kinds = [k for k in dict.fromkeys(kinds) if k]
        cache_key = (tuple(sorted(kinds)), tuple(sorted((str(k), str(v)) for k, v in refs.items())),
                     (period[0].isoformat(), period[1].isoformat()) if period else None, all_records)
        if cache_key in self._find_cache:
            return self._find_cache[cache_key]
        kind_set = set(kinds)
        start, end = period if period else (None, None)
        ref_items = sorted(refs.items())
        result = []
        for kind in sorted(kind_set):
            for doc in self.by_kind.get(kind, []):
                if start is not None:
                    d = doc["true_date"]
                    if d < start.isoformat() or d > end.isoformat():
                        continue
                if not ref_items:
                    result.append(doc["id"])
                    continue
                ref_ok = True
                for ref_key, ref_val in ref_items:
                    doc_refs = doc.get("world_refs") or {}
                    if doc_refs.get(ref_key) == ref_val:
                        continue
                    # text-only mention: use document reference AND collapsed text match.
                    asks_meeting = any(k in MEETING_KINDS for k in kind_set)
                    if doc.get("kind") in MEETING_KINDS and asks_meeting:
                        text = self._doc_text(doc)
                        if text_has_thing(text, ref_key, ref_val, self.world):
                            continue
                    if all_records and text_has_thing(self._doc_text(doc), ref_key, ref_val, self.world):
                        continue
                    ref_ok = False
                    break
                if ref_ok:
                    result.append(doc["id"])
        result.sort()
        self._find_cache[cache_key] = result
        return result

    def values_for(self, kinds: list[str], ref_key: str, period: tuple[date, date]) -> list[str]:
        result = []
        start, end = period[0].isoformat(), period[1].isoformat()
        for kind in kinds:
            for doc in self.by_kind.get(kind, []):
                if not (start <= doc["true_date"] <= end):
                    continue
                value = (doc.get("world_refs") or {}).get(ref_key)
                if value and value not in result:
                    result.append(value)
        return result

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
                if ref_key == "project" and self.key == "big":
                    if name == "water_main":
                        valid_values = [v for v in valid_values
                                        if next((p for p in self.world.get("projects", [])
                                                 if p["name"] == v and "Water Main" in p["name"]), None)]
                    elif name in {"road_project", "bids_contracts"}:
                        valid_values = [v for v in valid_values
                                        if next((p for p in self.world.get("projects", [])
                                                 if p["name"] == v and "Water Main" not in p["name"]), None)]
                for value in valid_values:
                    extra = {}
                    if pool_name == "case":
                        case = next((c for c in self.world.get("cases", []) if c["number"] == value), None)
                        if case:
                            extra["address"] = case["address"]
                    if pool_name == "project":
                        project = next((p for p in self.world.get("projects", []) if p["name"] == value), None)
                        if project:
                            extra["street"] = project["street"]
                    options.append({"value": value, "anchors": by_value.get(value, []), "extra": extra})
            self.options[name] = options

    def find_answers(self, topic: str, refs: dict, period: tuple[date, date] | None) -> list[str]:
        spec = self.topics[topic]
        return self.find_docs(spec.get("answer_kinds", []), refs, period)

    def _period_for_anchor(self, anchor_date: date, rng: random.Random) -> dict | None:
        options = period_options_for_date(anchor_date, self.cutoff)
        if not options:
            return None
        return options[rng.randrange(len(options))]

    def instance_key(self, topic: str, instance: dict) -> tuple:
        period = instance.get("period")
        pkey = (period[0].isoformat(), period[1].isoformat()) if period else None
        return (topic, instance.get("thing"), pkey)

    def _candidates(self, topic: str, fixed_period=None, fixed_value=None) -> list[tuple[dict, dict, dict]]:
        cache_key = (topic, fixed_period, fixed_value)
        if cache_key in self._candidate_cache:
            return self._candidate_cache[cache_key]
        options = self.options.get(topic) or []
        if fixed_value is not None:
            options = [o for o in options if o.get("value") == fixed_value]
        candidates: list[tuple[dict, dict, dict]] = []
        for option in options:
            anchors = option["anchors"] or self.base_docs
            if not anchors:
                continue
            periods: list[dict] = []
            if fixed_period is not None:
                periods = [period_option_for(fixed_period[0], fixed_period[1])]
            else:
                seen_periods = set()
                for anchor in anchors:
                    for p_opt in period_options_for_date(date.fromisoformat(anchor["true_date"]), self.cutoff):
                        pk = (p_opt["start"], p_opt["end"])
                        if pk not in seen_periods:
                            seen_periods.add(pk)
                            periods.append(p_opt)
                if not periods:
                    periods = [period_option_for(date(2023, 1, 1), self.cutoff)]
            for p_opt in periods:
                candidates.append((option, p_opt, anchors[0]))
        self._candidate_cache[cache_key] = candidates
        return candidates

    def _instance_from(self, topic: str, option: dict, p_opt: dict, anchor: dict) -> dict:
        refs = {}
        ref_key = REF_KEY_BY_POOL.get(self.topics[topic]["ref_pool"])
        if ref_key and option["value"] is not None:
            refs[ref_key] = option["value"]
        period = (p_opt["start"], p_opt["end"])
        answers = self.find_answers(topic, refs, period)
        if not answers:
            matching = [d for d in self.by_kind.get("", [])]
            for kind in self.topics[topic].get("answer_kinds", []):
                matching.extend(self.by_kind.get(kind, []))
            matching = [d for d in matching if period[0].isoformat() <= d["true_date"] <= period[1].isoformat()]
            answers = [matching[0]["id"]] if matching else [anchor["id"]]
        canon = p_opt.get("canonical") or p_opt["labels"][0]
        alts = p_opt.get("alts") or [x for x in p_opt["labels"] if x != canon]
        return {
            "topic": topic,
            "ref_pool": self.topics[topic]["ref_pool"],
            "value": option["value"],
            "thing": option["value"] if ref_key else None,
            "extra": dict(option.get("extra", {})),
            "option": option,
            "period": period,
            "period_label": canon,
            "period_alts": alts,
            "refs": refs,
            "answers": answers,
            "answer_kinds": list(self.topics[topic].get("answer_kinds", [])),
            "alt_slots": self._alt_slots(self.topics[topic]["ref_pool"], option["value"]),
            "alt_variants": self._alt_variants(self.topics[topic]["ref_pool"], option["value"]),
            "anchor_id": anchor["id"],
        }

    def choose_instance(self, topic: str, rng: random.Random, *,
                        fixed_period: tuple[date, date] | None = None,
                        fixed_value: str | None = None) -> dict:
        candidates = self._candidates(topic, fixed_period, fixed_value)
        if not candidates:
            raise ValueError(f"no request options for topic {topic}")
        option, p_opt, anchor = candidates[rng.randrange(len(candidates))]
        return self._instance_from(topic, option, p_opt, anchor)

    def choose_unique_instance(self, topic: str, rng: random.Random, used_keys: set,
                               forbid_keys: set | None = None, *,
                               fixed_period: tuple[date, date] | None = None,
                               fixed_value: str | None = None,
                               tries: int = 400) -> dict:
        forbid = forbid_keys or set()
        candidates = self._candidates(topic, fixed_period, fixed_value)
        if not candidates:
            raise ValueError(f"no request options for topic {topic}")
        order = list(range(len(candidates)))
        rng.shuffle(order)
        for idx in order:
            option, p_opt, anchor = candidates[idx]
            key = (topic, option["value"] if REF_KEY_BY_POOL.get(self.topics[topic]["ref_pool"]) else None,
                   (p_opt["start"].isoformat(), p_opt["end"].isoformat()))
            if key in used_keys or key in forbid:
                continue
            inst = self._instance_from(topic, option, p_opt, anchor)
            if not inst["answers"]:
                continue
            return inst
        raise ValueError(f"could not find a unique request instance for topic {topic}")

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
        canon = p_opt.get("canonical") or p_opt["labels"][0]
        updated["period_label"] = canon
        updated["period_alts"] = p_opt.get("alts") or [x for x in p_opt["labels"] if x != canon]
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
        order = ["building_permits", "police_incident", "utility_billing", "vendor_invoices"]
    else:
        order = ["building_permits", "selectboard_minutes", "police_log", "water_records"]
    for name in order:
        if name in names and order.index(name) == b_index % len(order):
            return name
    return order[b_index % len(order)] if order[b_index % len(order)] in names else names[b_index % len(names)]

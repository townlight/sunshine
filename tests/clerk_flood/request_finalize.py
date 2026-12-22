# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Final request pass: per-template answers, text clues, groups, verbatim links."""

from __future__ import annotations

from request_meta import (
    find_exact_substring,
    find_thing_clue,
    normalize_request_text,
    thing_aliases,
)
from request_text import ref_slots

EXEMPT_THING_SCENARIOS = {"broad", "unavailable"}
NO_TEMPLATE_ANSWERS = {"unclear", "question_not_request", "unavailable", "broad"}


def _resolve_asks(meta: dict, topic: str, topic_map: dict) -> list[str]:
    asks = meta.get("asks", [])
    if asks == "topic":
        return list(topic_map.get(topic, {}).get("answer_kinds", []))
    return list(asks or [])


def _period_clue(body: str, spec: dict) -> str | None:
    if spec.get("period") is None:
        return None
    labels: list[str] = []
    if spec.get("_period_label"):
        labels.append(str(spec["_period_label"]))
    instance = spec.get("_instance") or {}
    for key in ("period_label",):
        if instance.get(key):
            labels.append(str(instance[key]))
    for label in instance.get("period_alts") or []:
        labels.append(str(label))
    for label in instance.get("labels") or []:
        labels.append(str(label))
    matches = []
    for label in dict.fromkeys(labels):
        exact = find_exact_substring(body, label)
        if exact:
            matches.append(exact)
    if not matches:
        return None
    return max(matches, key=len)


def _thing_clue(body: str, spec: dict, ref_pool: str, value: str, world: dict) -> str | None:
    instance = spec.get("_instance") or {}
    extra = instance.get("extra") or {}
    phrases: list[str] = [str(value)]
    if ref_pool and value:
        phrases.extend(str(v) for v in ref_slots(ref_pool, value, extra).values() if v)
    for variant in instance.get("alt_variants") or []:
        phrases.extend(str(v) for v in variant.values() if v)
    for phrase in spec.get("_clue_phrases") or []:
        if phrase:
            phrases.append(str(phrase))
    phrases.extend(thing_aliases(ref_pool, value, world))
    return find_thing_clue(body, ref_pool, value, world, phrases)


def finalize_specs(profile: dict, world: dict, topic_book, specs: list[dict],
                   topic_map: dict) -> None:
    for spec in specs:
        scenario = spec.get("scenario")
        meta = spec.get("_meta") or spec.get("_entry")
        topic = spec.get("topic")
        ref_pool = spec.get("_ref_pool") or topic_map.get(topic, {}).get("ref_pool")
        spec["_ref_pool"] = ref_pool
        body = spec.get("body") or ""

        if scenario in {"unclear", "question_not_request"}:
            spec["_text_clues"] = {"thing": None, "period": None}
            spec["clear"] = False
            spec["_answers"] = []
            spec["_answer_count"] = 0
            continue
        if scenario == "unavailable":
            phrase = spec.get("_clue_phrase") or ""
            exact = find_exact_substring(body, phrase) if phrase else None
            spec["_text_clues"] = {"thing": exact, "period": None}
            spec["clear"] = True
            spec["answers_status"] = "none_exist"
            spec["_answers"] = []
            spec["_answer_count"] = 0
            continue

        if meta is not None and meta.get("names_period") is False:
            spec["period"] = None
            spec["_period_label"] = None
        period = spec.get("period")
        asks = _resolve_asks(meta, topic, topic_map) if meta is not None else []
        all_records = bool(meta.get("all_records")) if meta is not None else False
        if meta is not None and meta.get("asks") == "topic" and ref_pool == "project":
            # "The project records for X" means every kind of record that names X.
            asks, all_records = sorted(profile["document_kinds"]), True
        spec["_asks"] = asks
        spec["_all_records"] = all_records
        period_clue = _period_clue(body, spec)

        thing = spec.get("_thing")
        if scenario == "broad":
            spec["_text_clues"] = {"thing": None, "period": period_clue}
            spec["answers_status"] = "partial"
            spec["_answer_count"] = len(spec.get("_answers", []))
            spec["_all_records"] = False
            spec["_asks"] = sorted({k for q in spec.get("_answer_queries", [])
                                    for k in q.get("kinds", [])})
            continue

        thing_clue = None
        if thing is not None and ref_pool and ref_pool != "year_range" and scenario not in EXEMPT_THING_SCENARIOS:
            thing_clue = _thing_clue(body, spec, ref_pool, str(thing), world)
            if thing_clue is None and spec.get("clear") and scenario not in EXEMPT_THING_SCENARIOS:
                # A text that fits more than one thing is unclear.
                spec["clear"] = False
                spec["answers_status"] = "needs_clarification"
                spec["_answers"] = []
                spec["_answer_count"] = 0
                spec["group_id"] = None
                spec["_text_clues"] = {"thing": None, "period": period_clue}
                continue
        spec["_text_clues"] = {"thing": thing_clue, "period": period_clue}

        if scenario in NO_TEMPLATE_ANSWERS:
            continue
        refs = dict(spec.get("refs") or {})
        if ref_pool == "year_range":
            refs = {}
        answers = topic_book.find_docs(asks, refs, period, all_records=all_records)
        spec["_answers"] = answers
        spec["_answer_count"] = len(answers)
        missing = list(meta.get("asks_missing", [])) if meta is not None else []
        if missing:
            spec["answers_status"] = "partial" if answers else "not_held"
        else:
            spec["answers_status"] = "planted" if answers else "none_exist"
        query = {
            "kinds": list(asks),
            "refs": refs,
            "period": ([period[0].isoformat(), period[1].isoformat()] if period else None),
        }
        if all_records:
            query["all_records"] = True
        spec["_answer_queries"] = [query]
        if refs and period and not all_records:
            # Asked for and held, but only with dates outside the asked period.
            spec["_kinds_outside_period"] = [
                kind for kind in asks
                if not topic_book.find_docs([kind], refs, period)
                and topic_book.find_docs([kind], refs, None)]


def set_group_relations(groups: list[dict]) -> None:
    for group in groups:
        members = group.get("member_specs") or []
        lists = [tuple(sorted(m.get("_answers", []))) for m in members]
        relation = "same_request" if lists and len(set(lists)) == 1 else "same_matter"
        group["relation"] = relation
        for member in members:
            member["_relation"] = relation


def recompute_verbatim(specs: list[dict]) -> None:
    earliest: dict[str, str] = {}
    for spec in specs:
        norm = normalize_request_text(spec.get("body") or "")
        if norm in earliest:
            spec["verbatim_copy_of"] = earliest[norm]
        else:
            spec["verbatim_copy_of"] = None
            earliest[norm] = spec["id"]

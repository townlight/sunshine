# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Shared request helpers: positions, departments and final group sync."""

from __future__ import annotations


def _alt_positions(size: int, offset: int) -> set[int]:
    needed = (size * 2 + 4) // 5
    return {min(size - 1, int((j + offset) * size / needed)) for j in range(needed)}


def _group_departments(profile: dict, kinds: list[str]) -> list[str]:
    depts = []
    for kind in kinds:
        slug = profile["kind_departments"].get(kind)
        if slug and slug not in depts:
            depts.append(slug)
    return sorted(depts)


def _multi_kinds(profile: dict) -> list[str]:
    if profile["key"] == "big":
        return ["building_permit", "building_inspection", "code_enforcement_case"]
    return ["building_permit", "wiring_permit", "plumbing_permit", "board_of_health_file", "septic_file"]


def sync_groups_from_specs(profile: dict, specs: list[dict], groups: list[dict]) -> None:
    """Make sure every request that shares (topic, thing, period) is grouped."""
    cluster_specs: dict[tuple, list[dict]] = {}
    for spec in specs:
        if spec.get("answers_status") not in {"planted", "partial"}:
            continue
        period = spec.get("period")
        pkey = (period[0].isoformat(), period[1].isoformat()) if period else None
        k = (spec["topic"], spec.get("_thing"), pkey)
        cluster_specs.setdefault(k, []).append(spec)
    existing_groups = {}
    for g in groups:
        inst = g["instance"]
        period = inst.get("period")
        pkey = (period[0].isoformat(), period[1].isoformat()) if period else None
        existing_groups[(g["topic"], inst.get("thing"), pkey)] = g
    next_gid = len(groups) + 1
    for k, cluster in sorted(cluster_specs.items(), key=lambda kv: str(kv[0])):
        if len(cluster) < 2:
            continue
        g = existing_groups.get(k)
        if g is None:
            group_id = f"{profile['prefixes']['group']}-{next_gid:03d}"
            next_gid += 1
            first = cluster[0]
            g = {"group_id": group_id, "topic": first["topic"], "instance": first.get("_instance") or {},
                 "member_specs": [], "subject": first["subject"],
                 "detail": f"{first['topic']} for {first.get('_period_label')}"}
            groups.append(g)
            existing_groups[k] = g
        member_ids = {id(s) for s in g["member_specs"]}
        base_answers = sorted(g["member_specs"][0].get("_answers", [])) if g["member_specs"] else sorted(cluster[0].get("_answers", []))
        for spec in cluster:
            if id(spec) not in member_ids:
                g["member_specs"].append(spec)
                member_ids.add(id(spec))
            spec["group_id"] = g["group_id"]
            # A shared key uses the same answer list.
            if g["member_specs"] and spec is not g["member_specs"][0]:
                spec["_answers"] = list(base_answers)
                spec["_answer_count"] = len(base_answers)


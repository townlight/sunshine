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


def _spec_key(spec: dict) -> tuple:
    period = spec.get("period")
    pkey = (period[0].isoformat(), period[1].isoformat()) if period else None
    return (spec.get("topic"), spec.get("_thing"), pkey)


def sync_groups_from_specs(profile: dict, specs: list[dict], groups: list[dict]) -> None:
    """Group every clear request that shares (topic, thing, period).

    Members keep their own template answers, so a group is same_request when
    every answer list is equal and same_matter otherwise.
    """
    existing_by_key: dict[tuple, dict] = {}
    max_num = 0
    for group in groups:
        gid = group.get("group_id", "")
        try:
            max_num = max(max_num, int(gid.rsplit("-", 1)[-1]))
        except ValueError:
            pass
        members = group.get("member_specs") or []
        if members:
            existing_by_key[_spec_key(members[0])] = group

    clusters: dict[tuple, list[dict]] = {}
    for spec in specs:
        if not spec.get("clear"):
            continue
        if spec.get("scenario") in {"unavailable", "unclear", "question_not_request"}:
            continue
        if spec.get("near_miss_of"):
            continue
        clusters.setdefault(_spec_key(spec), []).append(spec)

    new_groups: list[dict] = []
    for key, cluster in sorted(clusters.items(), key=lambda kv: str(kv[0])):
        if len(cluster) < 2:
            for spec in cluster:
                spec["group_id"] = None
            continue
        existing = existing_by_key.get(key)
        if existing is not None:
            group = existing
        else:
            max_num += 1
            first = cluster[0]
            group = {
                "group_id": f"{profile['prefixes']['group']}-{max_num:03d}",
                "topic": first.get("topic"),
                "instance": first.get("_instance") or {},
                "subject": first.get("subject"),
                "detail": f"{first.get('topic')} for {first.get('_period_label')}",
            }
        group["member_specs"] = list(cluster)
        for spec in cluster:
            spec["group_id"] = group["group_id"]
        new_groups.append(group)
    groups[:] = new_groups

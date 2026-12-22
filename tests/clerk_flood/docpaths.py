# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""File names and paths for generated documents."""

from __future__ import annotations

from datetime import timedelta

from common import date_str, rng_for, slugify
from docbuild import entity_for


def _descriptor(profile: dict, entry: dict, world: dict) -> tuple[str, str]:
    kind = entry["kind"]
    ent = entity_for(kind, world, entry["entity_index"],
                     rng_for(profile["key"], "desc", kind, entry["entity_index"]),
                     entry["date"])
    d = entry["date"]
    key = profile["key"]
    if entry.get("date_issue") == "missing":
        d = None
    elif entry.get("date_issue") == "wrong":
        d = d + timedelta(days=45)
    if key == "small":
        style = ["us_dash", "us_dash", "iso", "abbr", "compact"][(entry["kind_index"] + entry["variant"]) % 5]
        ds = date_str(d, style) if d is not None else "undated"
        if kind == "town_meeting_warrant":
            word = "ATM" if entry["kind_index"] % 2 == 0 else "STM"
            return f"{word} Warrant {ds}", f"{word.lower()}-warrant-{ds}"
        if kind == "town_meeting_minutes":
            word = "ATM" if entry["kind_index"] % 2 == 0 else "STM"
            return f"{word} minutes {ds}", f"{word.lower()}-minutes-{ds}"
        if kind in {"selectboard_agenda", "selectboard_minutes"}:
            word = "SB agenda" if kind.endswith("agenda") else "SB minutes"
            return f"{word} {ds}", f"sb-{entry['kind_index']}"
        if kind == "annual_town_report":
            return f"Annual Report {d.year}", f"annual-report-{d.year}"
        if kind == "staff_email":
            return f"email {ds} {entry['kind_index'] + 1:03d}", f"email-{ds}"
        if kind in {"wiring_permit", "plumbing_permit"} and ent.get("own_number"):
            return f"{kind.replace('_', ' ')} {ent['own_number']} {ds}", str(ent["own_number"])
        if kind == "assessor_property_card":
            return f"assessor card {ent['parcel']} {ds}", str(ent["parcel"])
        if "number" in ent:
            return f"{kind.replace('_', ' ')} {ent['number']} {ds}", str(ent["number"])
        if "permit" in ent:
            return f"permit {ent['permit']} {ds}", str(ent["permit"])
        return f"{kind.replace('_', ' ')} {ds}", f"{kind}-{entry['kind_index']}"
    ds = date_str(d, "iso") if d is not None else "undated"
    if kind in {"council_agenda", "council_minutes"}:
        return f"{kind.replace('_', ' ')} {ds}", f"{kind}-{ds}"
    if kind == "council_packet":
        return f"council packet {ds}", f"council-packet-{ds}"
    if kind in {"board_agenda", "board_minutes", "board_packet"}:
        return f"{kind.replace('_', ' ')} {ds}", f"{kind}-{ds}"
    if kind == "staff_email":
        return f"email-{ds}-{entry['kind_index'] + 1:03d}", f"email-{ds}"
    for ref_key in ("number", "permit", "inspection", "po", "vendor", "project", "employee_number",
                    "incident", "parcel", "address", "ordinance", "memo", "card", "month", "road_id"):
        if ent.get(ref_key):
            value = slugify(str(ent[ref_key]))[:36]
            return f"{kind.replace('_', '-')}-{value}-{ds}", f"{kind}-{value}"
    return f"{kind.replace('_', '-')}-{entry['kind_index'] + 1:04d}-{ds}", f"{kind}-{entry['kind_index']}"


def _make_paths(profile: dict, entries: list[dict], world: dict) -> None:
    used: set[str] = set()
    by_idx = {e["idx"]: e for e in entries}
    for entry in entries:
        stem, _ = _descriptor(profile, entry, world)
        stem = stem.replace("/", "-").replace("\\", "-")
        dept = profile["kind_departments"][entry["kind"]]
        if entry["duplicate_of_index"] is not None:
            source = by_idx[entry["duplicate_of_index"]]
            ext = source["file_type"]
            entry["file_type"] = ext
            entry["image_only"] = False
            entry["scanned"] = False
        elif entry["scan"] in {"png", "jpg", "tiff"}:
            ext = entry["scan"]
        else:
            ext = entry["format"]
        base = f"documents/{dept}/{stem}"
        candidate = f"{base}.{ext}"
        n = 2
        while candidate.lower() in used:
            candidate = f"{base}-{n}.{ext}"
            n += 1
        used.add(candidate.lower())
        entry["path"] = candidate
        entry["file_type"] = ext
        entry["image_only"] = entry["scan"] is not None
        entry["scanned"] = entry["scan"] is not None



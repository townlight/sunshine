# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Load hand-written request wording and render slots and period labels."""

from __future__ import annotations

import calendar
import json
import random
from datetime import date
from pathlib import Path

from docbuild import address_forms

HERE = Path(__file__).resolve().parent
WORDING = HERE / "wording"
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def load_json(name: str):
    return json.loads((WORDING / name).read_text(encoding="utf-8"))


def load_town_wording(key: str) -> dict:
    return load_json(f"{key}_requests.json")


def load_shared() -> dict:
    return {
        "broad": load_json("broad.json"),
        "followups": load_json("followups.json"),
        "special": load_json("special.json"),
        "emails": load_json("emails.json"),
    }


def period_options_for_date(anchor: date, cutoff: date) -> list[dict]:
    """Periods that contain anchor and end on or before cutoff."""
    options = []
    seen = set()

    def add(start: date, end: date, kind: str, parts: tuple) -> None:
        if end > cutoff or start > anchor or end < anchor:
            return
        key = (start, end)
        if key in seen:
            return
        seen.add(key)
        if kind == "full":
            canonical = f"calendar year {start.year}"
            labels = [canonical, f"{start.year}", f"the year {start.year}",
                      f"January through December {start.year}", f"all of {start.year}"]
        elif kind == "half":
            if start.month == 1:
                canonical = f"January through June {start.year}"
                labels = [canonical, f"the first half of {start.year}", f"January to June {start.year}",
                          f"the first six months of {start.year}", f"through June 30, {start.year}"]
            else:
                canonical = f"July through December {start.year}"
                labels = [canonical, f"the second half of {start.year}", f"July to December {start.year}",
                          f"the last six months of {start.year}", f"through December 31, {start.year}"]
        elif kind == "month":
            month = MONTHS[start.month - 1]
            canonical = f"the month of {month} {start.year}"
            labels = [canonical, f"{month} {start.year}", f"{month} of {start.year}"]
        else:
            canonical = f"{start.year} through {end.year}"
            labels = [canonical, f"{start.year} to {end.year}", f"{start.year}-{end.year}",
                      f"the {start.year}-{end.year} period"]
        options.append({"start": start, "end": end, "labels": labels, "kind": kind,
                        "canonical": canonical, "alts": [x for x in labels if x != canonical]})

    for year in range(max(1999, anchor.year - 3), anchor.year + 1):
        add(date(year, 1, 1), date(year, 12, 31), "full", (year,))
    for year in range(max(1999, anchor.year - 2), anchor.year + 1):
        for ms, me in ((1, 6), (7, 12)):
            add(date(year, ms, 1), date(year, me, calendar.monthrange(year, me)[1]), "half", (year, ms))
        add(date(year, anchor.month, 1),
            date(year, anchor.month, calendar.monthrange(year, anchor.month)[1]), "month", (year, anchor.month))
    for span in (2, 3):
        sy = anchor.year - span + 1
        if sy >= 1999:
            add(date(sy, 1, 1), date(anchor.year, 12, 31), "multi", (sy, anchor.year))
    return options


def choose_label(option: dict, rng: random.Random, *, alternate: bool = False) -> str:
    pool = option.get("alts") if alternate else [option.get("canonical", option["labels"][0])]
    pool = pool or option["labels"]
    return pool[rng.randrange(len(pool))]


def period_option_for(start: date, end: date) -> dict:
    """Build one canonical period option with alternate labels."""
    if start.month == 1 and end.month == 12 and start.day == 1 and end.day == 31 and start.year == end.year:
        return {"start": start, "end": end, "kind": "full", "canonical": f"calendar year {start.year}",
                "labels": [f"calendar year {start.year}", f"{start.year}", f"the year {start.year}",
                           f"January through December {start.year}", f"all of {start.year}"],
                "alts": [f"{start.year}", f"the year {start.year}", f"January through December {start.year}",
                         f"all of {start.year}"]}
    if start.month == 1 and end.month == 6:
        canonical = f"January through June {start.year}"
    elif start.month == 7 and end.month == 12:
        canonical = f"July through December {start.year}"
    else:
        canonical = f"{start.year} through {end.year}"
    return {"start": start, "end": end, "kind": "custom", "canonical": canonical,
            "labels": [canonical], "alts": []}


def ref_slots(ref_pool: str, value: str | None, extra: dict | None = None) -> dict:
    vals: dict[str, str] = {}
    extra = extra or {}
    if ref_pool == "address" and value:
        vals.update(address_forms(value))
    elif ref_pool == "incident" and value:
        vals["incident"] = value
    elif ref_pool == "account" and value:
        vals["account"] = value
    elif ref_pool == "vendor" and value:
        vals["vendor"] = value
    elif ref_pool == "project" and value:
        vals["project"] = value
    elif ref_pool == "person" and value:
        vals["name"] = value
    elif ref_pool == "case" and value:
        vals["case"] = value
    for key, item in extra.items():
        if key == "address" and item:
            vals.update(address_forms(str(item)))
        elif item is not None and key not in vals:
            vals[key] = str(item)
    return vals


def ref_phrase(ref_pool: str, value: str | None, period_label: str, extra: dict | None = None) -> str:
    extra = extra or {}
    if ref_pool == "address" and value:
        return f"the permit and inspection records for {value}"
    if ref_pool == "incident" and value:
        return f"the police records for incident {value}"
    if ref_pool == "account" and value:
        return f"the utility billing records for account {value}"
    if ref_pool == "vendor" and value:
        return f"the invoice and purchasing records for {value}"
    if ref_pool == "project" and value:
        return f"the project records for {value}"
    if ref_pool == "person" and value:
        return f"the personnel file and pay records for {value}"
    if ref_pool == "case" and value:
        return f"the code enforcement file for case {value}"
    if ref_pool == "year_range":
        return "the public meeting minutes, agendas and packets of the town"
    return "the public records of the town"


def render_text(template: str, slots: dict[str, str]) -> str:
    text = template
    for key, value in slots.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def canonical_subject(topic: str, value: str | None, period_label: str) -> str:
    label = topic.replace("_", " ")
    if value:
        return f"{label} - {value} - {period_label}"
    return f"{label} - {period_label}"


def render_list(style: str, items: list[str]) -> str:
    if style == "numbered":
        return "\n".join(f"{i}. {item}" for i, item in enumerate(items, 1))
    if style == "numbered_short":
        return "\n".join(f"{i}) {item}" for i, item in enumerate(items, 1))
    if style == "bullets":
        return "\n".join(f"- {item}" for item in items)
    if style == "dash":
        return "\n".join(f"- {item}" for item in items)
    if style == "lettered":
        return "\n".join(f"{chr(65 + i)}. {item}" for i, item in enumerate(items[:26]))
    if style == "semicolons":
        return "; ".join(items) + "."
    if style == "table":
        return "\n".join(f"Records sought | {item}" for item in items)
    if style == "subbullets":
        lines = []
        for i, item in enumerate(items, 1):
            lines.append(f"{i}. {item}")
            lines.append("   - any attachments, drafts or emails about this item")
        return "\n".join(lines)
    return "\n".join(items)


def render_broad(style: dict, items: list[str], period_label: str) -> str:
    intro = style["intro"].replace("{period}", period_label)
    outro = style["outro"].replace("{period}", period_label)
    return intro + render_list(style["list"], items) + outro

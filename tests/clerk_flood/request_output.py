# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Write backlog, intake files and request truth rows."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from common import WATERMARK, csv_text, date_str, write_json, write_text
from request_helpers import _align_to_open, _answers_variants, _office_open
from request_plan import TopicBook
from writers import write_image

LAST_REQUEST_TEXTS: dict[str, str] = {}


def prepare_forms(profile: dict, set_name: str, specs: list[dict], rng, tz: ZoneInfo) -> None:
    """Choose intake form and move walk-in/paper receipts into open hours before ids are assigned."""
    backlog_count = profile["backlog_count"] if set_name == "full" else profile["ci"]["backlog_count"]
    backlog_ids = {id(spec) for spec in specs[:backlog_count]}
    mix = profile["request_intake_mix"]
    forms = ["eml", "json", "png", "txt"]
    weights = sorted(mix)
    ci_for_forms = 0
    for spec in specs:
        if id(spec) in backlog_ids:
            spec["_form"] = "backlog"
            continue
        if spec["scenario"] in {"repeat", "near_miss", "burst", "unavailable", "unclear"} or spec["special_time"]:
            form = "eml" if rng.randrange(2) == 0 else "json"
        elif set_name == "ci" and ci_for_forms < 4:
            form = forms[ci_for_forms]
            ci_for_forms += 1
        else:
            total_weight = sum(mix[f] for f in weights)
            pick = rng.randrange(total_weight)
            running = 0
            form = weights[-1]
            for f in weights:
                running += mix[f]
                if pick < running:
                    form = f
                    break
        if spec.get("language") == "es" and form == "png":
            form = "txt"
        if form in {"png", "txt"}:
            if spec["special_time"]:
                form = "eml"
            else:
                aware = datetime(spec["dt"].year, spec["dt"].month, spec["dt"].day,
                                 spec["dt"].hour, spec["dt"].minute, tzinfo=tz, fold=spec["fold"])
                if not _office_open(profile, aware):
                    aligned = _align_to_open(profile, tz, aware, rng)
                    spec["dt"] = aligned.replace(tzinfo=None)
                    spec["fold"] = 0
        spec["_form"] = form


def write_outputs(out: Path, profile: dict, set_name: str, specs: list[dict],
                  groups: list[dict], topic_book: TopicBook, rng, tz: ZoneInfo):
    key = profile["key"]
    backlog_count = profile["backlog_count"] if set_name == "full" else profile["ci"]["backlog_count"]
    # 10. Backlog and intake forms.
    backlog = specs[:backlog_count]
    backlog_ids = {spec["id"] for spec in backlog}
    tz = ZoneInfo(profile["timezone"])
    for spec in specs:
        form = spec.get("_form")
        if form is None:
            form = "eml" if rng.randrange(2) == 0 else "json"
            spec["_form"] = form

    backlog_path = out / "requests" / "backlog.csv"
    backlog_rows = [[WATERMARK], ["Date Received", "Name", "Contact", "Request", "Notes"]]
    notes_choices = ["phone message", "email printed", "front desk",
                     "left in drop box", "called before noon", "asked for copy"]
    for row_index, spec in enumerate(backlog, start=1):
        spec["backlog_row"] = row_index
        day_style = ["us", "us_dash", "iso", "abbr"][row_index % 4]
        date_value = date_str(spec["dt"].date(), day_style)
        if row_index % 5 == 0:
            date_value = f"{spec['dt'].month}/{spec['dt'].day}"
        contact = spec["sender"]["email"] + "; " + spec["sender"]["phone"]
        body_flat = " ".join(spec["body"].splitlines())
        backlog_rows.append([date_value, spec["sender"]["name"], contact, body_flat,
                             notes_choices[row_index % len(notes_choices)]])
    write_text(backlog_path, csv_text(backlog_rows))

    requests_rows: list[dict] = []
    holidays = set(profile["holidays"])
    for position, spec in enumerate(specs, start=1):
        aware = datetime(spec["dt"].year, spec["dt"].month, spec["dt"].day,
                         spec["dt"].hour, spec["dt"].minute, tzinfo=tz, fold=spec["fold"])
        iso = aware.isoformat(timespec="seconds")
        sender = spec["sender"]
        dept = next((d for d in profile["departments"] if d["slug"] == spec["departments"][0]),
                    profile["departments"][0])
        if spec["id"] in backlog_ids:
            intake_file = "requests/backlog.csv"
            backlog_row = spec["backlog_row"]
        else:
            backlog_row = None
            form = spec["_form"]
            ext = {"eml": "eml", "json": "json", "png": "png", "txt": "txt"}[form]
            rel = f"requests/{aware.date().isoformat()}/{position:06d}-{form}.{ext}"
            intake_file = rel
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            subject = " ".join(str(spec["email_subject"]).splitlines())[:90]
            if form == "eml":
                email_date = aware.strftime("%a, %d %b %Y %H:%M:%S %z")
                header_lines = [
                    f"From: {sender['name']} <{sender['email']}>",
                    f"To: {dept['name']} <{dept['email']}>",
                    f"Date: {email_date}",
                    f"Subject: {subject}",
                    "MIME-Version: 1.0",
                    'Content-Type: text/plain; charset="utf-8"',
                    "Content-Transfer-Encoding: 8bit",
                    "", spec["body"], "", WATERMARK, "",
                ]
                write_text(target, "\n".join(header_lines))
            elif form == "json":
                write_json(target, {
                    "form": "Public Records Request", "submitted_at": iso,
                    "name": sender["name"], "email": sender["email"], "phone": sender["phone"],
                    "department": dept["name"], "request": spec["body"], "watermark": WATERMARK,
                })
            elif form == "txt":
                text = (
                    f"Walk-in note - {date_str(aware.date(), 'iso')} {aware.strftime('%H:%M')}\n"
                    f"Name: {sender['name']}\nPhone: {sender['phone']}\n"
                    f"Email: {sender['email']}\n\n{spec['body']}\n\n{WATERMARK}\n"
                )
                write_text(target, text)
            else:
                lines = [
                    "Public Records Request",
                    f"Date: {date_str(aware.date(), 'long')} {aware.strftime('%H:%M')}",
                    f"From: {sender['name']}", f"Email: {sender['email']}",
                    f"Phone: {sender['phone']}", "",
                ]
                lines.extend(spec["body"].splitlines())
                write_image(target, lines, f"{key}-req-{position}")
        flags = {
            "after_3pm": aware.hour >= 15,
            "weekend": aware.weekday() >= 5,
            "holiday": aware.date().isoformat() in holidays,
            "office_closed": not _office_open(profile, aware),
            "dst_repeated_hour": spec["fold"] if (aware.month == 11 and aware.day == 7 and aware.hour == 1) else None,
        }
        answers = sorted(spec.get("_answers", []))
        period = spec.get("period")
        row = {
            "id": spec["id"], "intake_file": intake_file, "backlog_row": backlog_row,
            "received_at": iso, "sender_id": sender["id"], "origin": spec["origin"],
            "scenario": spec["scenario"], "group_id": spec.get("group_id"),
            "near_miss_of": spec.get("near_miss_of"), "legal_path": spec["legal_path"],
            "departments": spec["departments"], "answer_document_ids": answers,
            "answer_document_count": int(spec.get("_answer_count", len(answers))),
            "answers_status": spec["answers_status"],
            "asked_kinds_only_outside_period": spec.get("_kinds_outside_period", []),
            "answer_document_variants": _answers_variants(topic_book, answers),
            "clear": bool(spec["clear"]), "topic": spec["topic"], "subject": spec["subject"],
            "burst_id": spec.get("burst_id"), "flags": flags,
            "requested_period": ([period[0].isoformat(), period[1].isoformat()] if period else None),
            "period_label": spec.get("_period_label"),
            "thing": spec.get("_thing"),
            "answer_queries": spec.get("_answer_queries", []),
            "verbatim_copy_of": spec.get("verbatim_copy_of"),
            "text_clues": spec.get("_text_clues") or {"thing": None, "period": None},
            "asks": sorted(spec.get("_asks", [])),
            "all_records": bool(spec.get("_all_records", False)),
        }
        for optional in ("commercial", "own_record", "disability_ai", "angry", "abusive",
                         "prompt_injection", "language", "changes_request"):
            if spec.get(optional) is not None:
                row[optional] = spec[optional]
        requests_rows.append(row)

    groups_rows = []
    for group in groups:
        member_ids = sorted(spec["id"] for spec in group["member_specs"])
        groups_rows.append({
            "group_id": group["group_id"], "topic": group["topic"],
            "subject": group["subject"], "detail": group["detail"], "member_ids": member_ids,
            "relation": group.get("relation", "same_request"),
        })
    groups_rows.sort(key=lambda r: r["group_id"])
    requests_rows.sort(key=lambda r: r["id"])
    LAST_REQUEST_TEXTS.clear()
    LAST_REQUEST_TEXTS.update({spec["id"]: spec["body"] for spec in specs})
    return requests_rows, groups_rows

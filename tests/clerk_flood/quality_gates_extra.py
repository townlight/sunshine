# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Extra quality gates for truth, wording and file naming (G4/G5, G10-G15)."""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from quality_extract import (
    IMAGE_EXTS,
    _doc_text,
    _request_body,
    _strip_watermark,
)
from request_meta import (
    MEETING_KINDS,
    text_has_thing,
)

# Short allow list: standard legal clauses and printed form labels.  Masked
# paragraphs that match one of these are not counted as clone paragraphs.
ALLOWED_PARAGRAPH_MARKERS = (
    "the contractor shall carry general liability and auto coverage",
    "the contractor shall obtain all permits needed for the work",
    "payment shall be made on approved invoices, net 30",
    "terminate the agreement for cause after a written cure period",
    "the contractor shall pay all workers the wages required by law",
    "record reference",
    "office copy. reference",
    "department ",
    "the contractor shall carry general liability",
    "the contractor shall obtain all permits needed",
    "require the contractor to correct defective work",
    "the contractor shall protect trees and utilities",
    "time is of the essence",
    "the contractor shall provide weekly progress notes",
    "terminate the agreement for cause after a written cure period",
    "the contractor shall restore any disturbed pavement",
    "the contractor shall pay all workers the wages required by law",
    "insurance and indemnification:",
    "warranty:",
    "termination and default:",
    "materials: the contractor shall use materials",
    "quality control: the contractor shall test compaction",
    "payment shall be made on approved invoices",
    "the work covered by this agreement is to",
    "the work covered by this invitation is to",
    "the contractor shall furnish all labor, materials, tools and supervision",
    "pay requests shall be submitted monthly",
    "waive informalities in any bid",
    "the bid form must include unit prices",
    "all bids must be submitted on the town form",
    "reject any bid that is incomplete",
    "the bid opening will be public",
    "the bid documents require a bid deposit",
    "all communication about this bid",
    "the contractor shall keep the work zone",
    "item | detail bid |",
    "term | detail contract |",
    "milestone | target | payment",
    "term | detail | reference",
    "sealed bids are invited for",
    "the town reserves the right to reject any or all bids",
    "bid form and pricing schedule",
    "shall keep daily records of work",
)

SENSITIVE_PATTERNS = (
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.example\b", re.IGNORECASE),
    re.compile(
        r"\b(?:Home address|Home phone|Witness(?:\s+(?:phone|contact))?\s*:|Victim contact|"
        r"Patron|Patron card|Library card|Bank account|Routing number|Diagnosis|"
        r"Provider note|Treating physician|Performance review|Supervisor notes|"
        r"Applicant SSN|Job applicant|Alarm code|Security plan|Key control|"
        r"Proprietary|Confidential bid|Privileged attorney-client|Attorney work product|"
        r"Minor child|Juvenile|Open investigation|Investigative file|Customer account)\b",
        re.IGNORECASE,
    ),
)


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _plain(text: str) -> str:
    return _collapse(text.replace("\\n", " ").replace("\\r", " ").replace("\\t", " "))


def _req_thing(req: dict) -> str | None:
    if "thing" in req:
        value = req.get("thing")
        if isinstance(value, (list, dict)):
            return json.dumps(value, sort_keys=True)
        return value
    subject = req.get("subject") or ""
    parts = subject.split(" - ")
    if len(parts) >= 3:
        return " - ".join(parts[1:-1])
    return None


def _req_period_label(req: dict) -> str:
    if req.get("period_label"):
        return str(req["period_label"])
    subject = req.get("subject") or ""
    parts = subject.split(" - ")
    return parts[-1] if len(parts) >= 2 else subject


def _group_key(req: dict) -> tuple:
    if "thing" in req:
        thing = req.get("thing")
        if isinstance(thing, (list, dict)):
            thing = json.dumps(thing, sort_keys=True)
    else:
        thing = req.get("subject")
    period = req.get("requested_period")
    if isinstance(period, list):
        period = tuple(period)
    return (req.get("topic"), thing, period)


def gate_masked_paragraphs(root: Path, docs: list[dict], world: dict, mask) -> tuple[bool, str]:
    text_docs = [
        d for d in docs
        if not d.get("empty") and not d.get("malformed") and not d.get("image_only")
        and not d.get("duplicate_of") and not d.get("version_of")
        and (root / d["path"]).suffix.lower() not in IMAGE_EXTS
    ]
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for doc in text_docs:
        by_kind[doc["kind"]].append(doc)
    cache: dict[str, str] = {}
    worst = 0.0
    worst_kind = ""
    worst_para = ""
    details = []
    for kind, items in sorted(by_kind.items()):
        if len(items) < 30:
            continue
        counts: Counter[str] = Counter()
        for doc in items:
            text = _strip_watermark(_doc_text(root, doc, cache))
            paras = {mask(p) for p in re.split(r"\n\s*\n", text)}
            for para in paras:
                if len(para) <= 120:
                    continue
                if any(marker in para for marker in ALLOWED_PARAGRAPH_MARKERS):
                    continue
                counts[para] += 1
        if not counts:
            continue
        para, count = counts.most_common(1)[0]
        frac = count / len(items)
        details.append((kind, round(frac, 3), count, len(items)))
        if frac > worst:
            worst, worst_kind, worst_para = frac, kind, para[:80]
    ok = worst <= 0.05
    return ok, (
        f"worst kind {worst_kind or 'none'} max masked paragraph share={worst:.3f} (<=0.05) "
        f"kinds={sorted(details, key=lambda x: -x[1])[:5]}"
        + (f"; sample={worst_para!r}" if worst > 0.05 else "")
    )


def gate_recomputed_groups(requests: list[dict], groups: list[dict]) -> tuple[bool, str]:
    req_by_id = {r["id"]: r for r in requests}
    group_by_id = {g["group_id"]: g for g in groups}
    clusters: dict[tuple, list[str]] = defaultdict(list)
    for req in requests:
        if not req.get("clear"):
            continue
        if req.get("scenario") in {"unavailable", "unclear", "question_not_request"}:
            continue
        if req.get("answers_status") not in {"planted", "partial", "not_held", "none_exist"}:
            continue
        if req.get("near_miss_of"):
            continue
        clusters[_group_key(req)].append(req["id"])
    clusters = {key: sorted(ids) for key, ids in clusters.items() if len(ids) >= 2}
    bad: set[str] = set()
    examples = []
    for key, ids in sorted(clusters.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        first = req_by_id[ids[0]]
        gid = first.get("group_id")
        if not gid or gid not in group_by_id:
            bad.update(ids)
            if len(examples) < 3:
                examples.append((ids[0], f"cluster of {len(ids)} has no group"))
            continue
        members = set(group_by_id[gid]["member_ids"])
        if members != set(ids):
            bad.update(ids)
            if len(examples) < 3:
                examples.append((ids[0], f"group {gid} has {len(members)} members, key has {len(ids)}"))
        for rid in ids:
            if req_by_id[rid].get("group_id") != gid:
                bad.add(rid)
    for req in requests:
        gid = req.get("group_id")
        if not gid:
            continue
        if gid not in group_by_id:
            bad.add(req["id"])
            continue
        key = _group_key(req)
        members = set(group_by_id[gid]["member_ids"])
        if req["id"] not in members or key not in clusters or set(clusters[key]) != members:
            bad.add(req["id"])
            if len(examples) < 3:
                examples.append((req["id"], f"group {gid} does not match its key"))
    ok = not bad
    return ok, (
        f"{len(bad)} requests outside their (topic, thing, period) group (0 allowed), "
        f"{len(clusters)} key clusters"
        + (f"; first={examples}" if examples else "")
    )


def _derive_queries(req: dict, profile: dict) -> list[dict]:
    if req.get("answer_queries"):
        return req["answer_queries"]
    topic = req.get("topic")
    spec = next((t for t in profile.get("topics", []) if t["topic"] == topic), None)
    if not spec:
        if topic == "police_records":
            spec = {"answer_kinds": ["police_incident", "police_arrest", "bodycam_index"],
                    "ref_pool": "incident"}
        else:
            return []
    ref_pool = spec.get("ref_pool")
    ref_key = {
        "address": "address", "incident": "incident", "account": "account",
        "vendor": "vendor", "project": "project", "person": "name", "case": "case",
        "year_range": None,
    }.get(ref_pool)
    refs = {}
    value = _req_thing(req)
    if ref_key and value:
        refs[ref_key] = value
    period = req.get("requested_period")
    return [{"kinds": list(spec.get("answer_kinds", [])), "refs": refs, "period": period}]


def _doc_matches_query(doc: dict, query: dict, get_text=None, world: dict | None = None) -> bool:
    if doc.get("duplicate_of") or doc.get("version_of"):
        return False
    if doc.get("empty") or doc.get("malformed"):
        return False
    if doc["kind"] not in query.get("kinds", []):
        return False
    period = query.get("period")
    if period:
        start, end = period[0], period[1]
        if not (start <= doc["true_date"] <= end):
            return False
    refs = query.get("refs") or {}
    if not refs:
        return True
    world_refs = doc.get("world_refs", {})
    if all(world_refs.get(key) == value for key, value in refs.items()):
        return True
    if get_text is None or world is None:
        return False
    meeting_ok = doc["kind"] in MEETING_KINDS and any(k in MEETING_KINDS for k in query.get("kinds", []))
    if not query.get("all_records") and not meeting_ok:
        return False
    text = get_text(doc)
    for key, value in refs.items():
        pool = {"name": "person"}.get(key, key)
        if not text_has_thing(text, pool, value, world):
            return False
    return True


def _doc_has_text_layer(root: Path, doc: dict) -> bool:
    if doc.get("image_only") or doc.get("empty") or doc.get("malformed"):
        return False
    return (root / doc["path"]).suffix.lower() not in IMAGE_EXTS


def gate_answer_truth(root: Path, docs: list[dict], requests: list[dict], profile: dict) -> tuple[bool, str]:
    docs_by_id = {d["id"]: d for d in docs}
    cache: dict[str, str] = {}
    world = json.loads((root / "truth" / "world.json").read_text(encoding="utf-8"))
    from quality_extract import _strip_watermark

    def get_text(doc: dict) -> str:
        return _strip_watermark(_doc_text(root, doc, cache))

    missing_thing = []
    wrong_date = []
    reverse = []
    for req in requests:
        if req.get("answers_status") not in {"planted", "partial"}:
            continue
        answers = sorted(set(req.get("answer_document_ids") or []))
        if not answers:
            continue
        queries = _derive_queries(req, profile)
        if not queries:
            missing_thing.append((req["id"], "no query"))
            continue
        truncated = (req.get("answers_status") == "partial"
                     and isinstance(req.get("answer_document_count"), int)
                     and req["answer_document_count"] > 50
                     and len(answers) <= 50)
        for did in answers:
            doc = docs_by_id.get(did)
            if doc is None:
                missing_thing.append((req["id"], f"missing doc {did}"))
                continue
            if not _doc_has_text_layer(root, doc):
                continue
            matched = False
            dated = False
            for query in queries:
                if not _doc_matches_query(doc, query, get_text, world):
                    continue
                dated = True
                matched = True
                break
            if not matched:
                if dated:
                    missing_thing.append((req["id"], did))
                else:
                    wrong_date.append((req["id"], did, doc["true_date"]))
        listed = set(answers)
        truncated_q = truncated
        for query in queries:
            for doc in docs:
                if doc["id"] in listed:
                    continue
                if _doc_matches_query(doc, query, get_text, world):
                    if truncated_q:
                        continue
                    reverse.append((req["id"], doc["id"]))
                    if len(reverse) >= 5:
                        break
            if len(reverse) >= 5:
                break
    ok = not missing_thing and not wrong_date and not reverse
    detail = (
        f"answer docs missing asked thing={len(missing_thing)} "
        f"wrong period={len(wrong_date)} unlisted matches={len(reverse)} (0 allowed)"
    )
    extra = (missing_thing + wrong_date + reverse)[:3]
    if extra:
        detail += f"; first={extra}"
    return ok, detail


def _sensitive_by_doc(rows: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        result[row["document_id"]].append(row)
    return result


def gate_sensitive_scan(root: Path, docs: list[dict], sensitive: list[dict]) -> tuple[bool, str]:
    by_doc = _sensitive_by_doc(sensitive)
    cache: dict[str, str] = {}
    hits = []
    checked = 0
    for doc in docs:
        if not _doc_has_text_layer(root, doc):
            continue
        raw = _strip_watermark(_doc_text(root, doc, cache))
        if not raw.strip():
            continue
        checked += 1
        text = _plain(raw)
        rows = sorted(by_doc.get(doc["id"], []), key=lambda r: -len(_collapse(r["text"])))
        working = text
        for row in rows:
            needle = _collapse(row["text"])
            if needle:
                working = working.replace(needle, " ")
        working = _collapse(working)
        for pattern in SENSITIVE_PATTERNS:
            for match in pattern.finditer(working):
                hits.append((doc["id"], match.group(0)))
                if len(hits) >= 10:
                    break
            if len(hits) >= 10:
                break
        if len(hits) >= 10:
            break
    ok = not hits
    return ok, f"{len(hits)} unregistered sensitive-looking strings in {checked} docs (0 allowed)" + (
        f"; first={hits[:5]}" if hits else ""
    )


def gate_duplicate_flags(docs: list[dict]) -> tuple[bool, str]:
    by_id = {d["id"]: d for d in docs}
    flag_keys = ("scanned", "image_only", "malformed", "empty", "prompt_injection", "date_issue", "long")
    bad = []
    for doc in docs:
        src_id = doc.get("duplicate_of")
        if not src_id:
            continue
        src = by_id.get(src_id)
        if src is None:
            bad.append((doc["id"], "missing source"))
            continue
        for key in flag_keys:
            if doc.get(key) != src.get(key):
                bad.append((doc["id"], key))
        if doc.get("kind") != src.get("kind"):
            bad.append((doc["id"], "kind"))
    ok = not bad
    return ok, f"{len(bad)} duplicate flag mismatches (0 allowed)" + (f"; first={bad[:5]}" if bad else "")


def _no_official_number(req: dict, body: str) -> bool:
    thing = _req_thing(req)
    if not thing:
        return True
    low = body.lower()
    th = str(thing).strip().lower()
    if re.match(r"^\d+\s+", th):
        number = th.split()[0]
        return re.search(rf"\b{re.escape(number)}\b", low) is None
    if re.search(r"\d", th):
        return th not in _collapse(low)
    return True


def gate_wording_variety(root: Path, requests: list[dict], groups: list[dict]) -> tuple[bool, str]:
    req_by_id = {r["id"]: r for r in requests}
    body_cache: dict[str, str] = {}

    def body(req: dict) -> str:
        if req["id"] not in body_cache:
            body_cache[req["id"]] = _request_body(root, req)
        return body_cache[req["id"]]

    no_number_low = []
    period_low = []
    for group in groups:
        members = [req_by_id[m] for m in group["member_ids"] if m in req_by_id]
        if len(members) < 5:
            continue
        no_num = 0
        alt_period = 0
        for req in members:
            text = body(req)
            if _no_official_number(req, text):
                no_num += 1
            label = _collapse(_req_period_label(req)).lower()
            if not label or label not in _collapse(text).lower():
                alt_period += 1
        if no_num / len(members) < 0.4:
            no_number_low.append((group["group_id"], round(no_num / len(members), 2), len(members)))
        if alt_period / len(members) < 0.4:
            period_low.append((group["group_id"], round(alt_period / len(members), 2), len(members)))
    near_changed = 0
    near_total = 0
    group_by_id = {g["group_id"]: g for g in groups}
    for req in requests:
        gid = req.get("near_miss_of")
        if not gid or gid not in group_by_id:
            continue
        near_total += 1
        members = [req_by_id[m] for m in group_by_id[gid]["member_ids"] if m in req_by_id]
        if not members:
            continue
        base = members[0]
        changed = (
            req.get("topic") != base.get("topic")
            or _req_thing(req) != _req_thing(base)
        )
        if changed:
            near_changed += 1
    near_frac = near_changed / near_total if near_total else 0.0
    ok = not no_number_low and not period_low and near_frac >= 0.6
    return ok, (
        f"groups>=5 low no-number={len(no_number_low)}, low alt-period={len(period_low)}; "
        f"near misses changing thing/topic={near_changed}/{near_total} ({near_frac:.2%}, >=60%)"
        + (f"; low={ (no_number_low + period_low)[:3] }" if (no_number_low or period_low) else "")
    )


def gate_paths_and_order(root: Path, docs: list[dict], requests: list[dict]) -> tuple[bool, str]:
    nested = []
    for doc in docs:
        parts = doc["path"].split("/")
        if len(parts) != 3 or parts[0] != "documents":
            nested.append(doc["path"])
    for req in requests:
        if req["intake_file"] == "requests/backlog.csv":
            continue
        parts = req["intake_file"].split("/")
        if len(parts) != 3 or parts[0] != "requests":
            nested.append(req["intake_file"])
    ordered = sorted(requests, key=lambda r: r["id"])
    bad_order = []
    for a, b in itertools.pairwise(ordered):
        if datetime.fromisoformat(b["received_at"]) < datetime.fromisoformat(a["received_at"]):
            bad_order.append((a["id"], b["id"]))
    ok = not nested and not bad_order
    return ok, (
        f"nested date paths={len(nested)} (0 allowed), id/time order breaks={len(bad_order)} (0 allowed)"
        + (f"; first={ (nested[:2] + bad_order[:2]) }" if (nested or bad_order) else "")
    )

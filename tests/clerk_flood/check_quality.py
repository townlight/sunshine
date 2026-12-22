# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Quality gates for a generated clerk flood set.

Usage:
    python tests/clerk_flood/check_quality.py <set dir>

Prints each gate's measured value and exits 1 if any gate fails.
Runs on any set directory that has a truth/ folder.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from quality_extract import (
    IMAGE_EXTS,
    _answer_variants,
    _build_masker,
    _doc_text,
    _entity_starts,
    _jaccard,
    _load_jsonl,
    _median,
    _ngrams,
    _office_open,
    _period_end_from_text,
    _request_body,
    _slot_normalize,
    _strip_watermark,
    _tokens_for_ngrams,
)

LONG_KINDS = {
    "council_minutes", "board_minutes", "selectboard_minutes", "town_meeting_minutes",
    "council_packet", "board_packet", "contract", "bid_package", "police_incident",
    "legal_memo", "town_counsel_memo",
}
STANDARD_CLAUSES: set[str] = set()


def run_checks(root: Path, text_override: dict[str, str] | None = None) -> tuple[bool, list[str]]:
    from world import load_profile

    root = Path(root)
    docs = _load_jsonl(root / "truth" / "documents.jsonl")
    requests = _load_jsonl(root / "truth" / "requests.jsonl")
    groups = _load_jsonl(root / "truth" / "groups.jsonl")
    world = json.loads((root / "truth" / "world.json").read_text(encoding="utf-8"))
    key = world.get("town", {}).get("key", "big")
    profile = load_profile(key)
    mask = _build_masker(world)
    docs_by_id = {d["id"]: d for d in docs}
    req_by_id = {r["id"]: r for r in requests}
    group_by_id = {g["group_id"]: g for g in groups}
    text_cache: dict[str, str] = {}
    body_cache: dict[str, str] = {}

    def body(req: dict) -> str:
        rid = req["id"]
        if rid not in body_cache:
            if text_override and rid in text_override:
                body_cache[rid] = text_override[rid]
            else:
                body_cache[rid] = _request_body(root, req)
        return body_cache[rid]

    request_texts = {req["id"]: body(req) for req in requests}

    def doc_text(doc: dict) -> str:
        return _strip_watermark(_doc_text(root, doc, text_cache))

    lines: list[str] = []
    failures: list[str] = []

    def report(name: str, ok: bool, detail: str) -> None:
        status = "PASS" if ok else "FAIL"
        lines.append(f"{name}: {status} - {detail}")
        if not ok:
            failures.append(name)

    # Gate 1: repeat wording diversity.
    worst_median = 0.0
    worst_run_share = 0.0
    group_stats: dict[str, dict] = {}
    for group in groups:
        texts = []
        seen_exact = set()
        for mid in group["member_ids"]:
            req = req_by_id.get(mid)
            if not req:
                continue
            raw = body(req)
            if not raw:
                continue
            exact = re.sub(r"\s+", " ", raw).strip().lower()
            if exact in seen_exact:
                continue
            seen_exact.add(exact)
            texts.append(_slot_normalize(raw, mask))
        ngrams = []
        for text in texts:
            tokens = _tokens_for_ngrams(text)
            ngrams.append((tokens, _ngrams(tokens, 3)))
        jac = [_jaccard(ngrams[i][1], ngrams[j][1])
               for i in range(len(ngrams)) for j in range(i + 1, len(ngrams))]
        med = _median(jac) if jac else 0.0
        run_counts: Counter[tuple[str, ...]] = Counter()
        for tokens, _ in ngrams:
            runs = {tuple(tokens[i:i + 7]) for i in range(max(0, len(tokens) - 6))}
            run_counts.update(runs)
        share = 0.0
        if len(ngrams) >= 2 and run_counts:
            shared_runs = [c for c in run_counts.values() if c >= 2]
            if shared_runs:
                share = max(shared_runs) / len(ngrams)
        worst_median = max(worst_median, med)
        worst_run_share = max(worst_run_share, share)
        group_stats[group["group_id"]] = {"median": med, "share": share, "texts": ngrams, "texts_raw": texts}
    ok1 = bool(groups) and worst_median <= 0.12 and worst_run_share <= 0.30
    report("gate1_repeat_diversity", ok1,
           f"worst group median 3-gram Jaccard={worst_median:.3f} (<=0.12), "
           f"worst 7-word run share={worst_run_share:.2f} (<=0.30)")

    # Gate 2: near misses look like members.
    near_total = 0
    near_hits = 0
    near_details = []
    for req in requests:
        gid = req.get("near_miss_of")
        if not gid or gid not in group_stats:
            continue
        near_raw = body(req)
        if not near_raw:
            continue
        near_total += 1
        near_text = _slot_normalize(near_raw, mask)
        near_ng = _ngrams(_tokens_for_ngrams(near_text), 3)
        stats = group_stats[gid]
        member_ngrams = [ng for _, ng in stats["texts"]]
        if not member_ngrams:
            continue
        closest = max(_jaccard(near_ng, ng) for ng in member_ngrams)
        if closest > stats["median"]:
            near_hits += 1
        else:
            near_details.append((req["id"], gid, round(closest, 3), round(stats["median"], 3)))
    near_frac = near_hits / near_total if near_total else 0.0
    ok2 = near_total > 0 and near_frac >= 0.5
    report("gate2_near_miss_similarity", ok2,
           f"{near_hits}/{near_total} ({near_frac:.2%}) near misses closer to a member than group median (>=50%)"
           + (f"; misses={near_details[:3]}" if near_details else ""))

    # Gate 3: dates of referenced world entities.
    starts = _entity_starts(world)
    lookup = {k.lower(): v for k, v in starts.items()}
    name_keys = sorted((k for k in starts if " " in k), key=lambda s: (-len(s), s))
    name_re = re.compile("|".join(re.escape(k) for k in name_keys), re.IGNORECASE) if name_keys else None
    id_re = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+")
    violations = []
    checked_docs = 0
    for doc in docs:
        if doc.get("date_issue") == "wrong":
            continue
        if doc.get("empty") or doc.get("malformed") or doc.get("image_only"):
            continue
        text = doc_text(doc)
        if not text.strip():
            continue
        checked_docs += 1
        true_date = date.fromisoformat(doc["true_date"])
        found: set[date] = set()
        if name_re is not None:
            for match in name_re.finditer(text):
                start = lookup.get(match.group(0).lower())
                if start is not None:
                    found.add(start)
        for match in id_re.finditer(text):
            start = lookup.get(match.group(0).lower())
            if start is not None:
                found.add(start)
        for start in found:
            if start > true_date:
                violations.append((doc["id"], doc["kind"], doc["true_date"], start.isoformat()))
                break
    ok3 = len(violations) == 0
    report("gate3_entity_dates", ok3,
           f"{len(violations)} documents mention a permit/case/project/PO/invoice that starts after "
           f"their true date (0 allowed), checked {checked_docs} docs"
           + (f"; first={violations[:3]}" if violations else ""))

    # Gate 4/5 (replaces both): masked paragraph repeats.
    from quality_gates_extra import gate_masked_paragraphs
    ok4, detail4 = gate_masked_paragraphs(root, docs, world, mask)
    report("gate4_masked_paragraphs", ok4, detail4)

    # Gate 6: every text-type document is at least 150 characters.
    text_docs = [d for d in docs
                 if not d.get("empty") and not d.get("malformed") and not d.get("image_only")
                 and (root / d["path"]).suffix.lower() not in IMAGE_EXTS]
    short_docs = []
    for doc in text_docs:
        length = len(doc_text(doc).strip())
        if length < 150:
            short_docs.append((doc["id"], doc["kind"], length))
    ok6 = not short_docs
    report("gate6_min_length", ok6,
           f"{len(short_docs)} text documents under 150 characters besides watermark (0 allowed)"
           + (f"; first={short_docs[:5]}" if short_docs else ""))

    # Gate 7: walk-in and paper receipts in open hours; future periods.
    tz = ZoneInfo(profile["timezone"])
    closed_intake = []
    for req in requests:
        intake = req["intake_file"]
        if intake == "requests/backlog.csv":
            continue
        suffix = Path(intake).suffix.lower()
        if suffix not in {".txt", ".png"}:
            continue
        aware = datetime.fromisoformat(req["received_at"]).astimezone(tz)
        if not _office_open(profile, aware):
            closed_intake.append((req["id"], intake, req["received_at"]))
    future_total = 0
    future_count = 0
    for req in requests:
        period = req.get("requested_period")
        if period:
            end = date.fromisoformat(period[1]) if isinstance(period, list) else date.fromisoformat(str(period))
            stamp = datetime.fromisoformat(req["received_at"]).date()
            future_total += 1
            if end > stamp:
                future_count += 1
            continue
        text = body(req)
        if not text:
            continue
        end = _period_end_from_text(text)
        if end is None:
            continue
        future_total += 1
        stamp = datetime.fromisoformat(req["received_at"]).date()
        if end > stamp:
            future_count += 1
    future_frac = future_count / future_total if future_total else 0.0
    ok7 = not closed_intake and future_frac <= 0.02
    report("gate7_intake_times_and_periods", ok7,
           f"closed-hours walk-in/paper receipts={len(closed_intake)} (0 allowed), "
           f"future-period requests={future_count}/{future_total} ({future_frac:.2%}, <=2%)"
           + (f"; closed={closed_intake[:3]}" if closed_intake else ""))

    # Gate 8: group sizes and answers_status.
    size_issues = []
    sizes = sorted((len(g["member_ids"]) for g in groups), reverse=True)
    is_ci = len(requests) <= 100
    if is_ci:
        pass
    elif key == "big":
        if not sizes or not (60 <= sizes[0] <= 90):
            size_issues.append(f"largest group={sizes[0] if sizes else 0} not in 60-90")
        mid = [s for s in sizes[1:] if 20 <= s <= 50]
        if len(mid) < 5:
            size_issues.append(f"only {len(mid)} groups of size 20-50 (need 5)")
        small_groups = [s for s in sizes[1:] if 2 <= s <= 6]
        if not small_groups:
            size_issues.append("no groups of size 2-6")
        outside = [s for s in sizes[1:] if s > 50 or s < 2]
        if outside:
            size_issues.append(f"unexpected group sizes {outside[:3]}")
    else:
        top = [s for s in sizes if 20 <= s <= 30]
        if len(top) != 1:
            size_issues.append(f"{len(top)} groups of size 20-30 (need 1)")
        rest = [s for s in sizes if not (20 <= s <= 30)]
        bad_rest = [s for s in rest if not (2 <= s <= 6)]
        if bad_rest:
            size_issues.append(f"small-town groups outside 2-6: {bad_rest[:3]}")
        if not rest:
            size_issues.append("no groups of size 2-6")
    status_issues = []
    valid_status = {"planted", "partial", "none_exist", "not_held", "needs_clarification", "not_a_request"}
    variants = _answer_variants(docs_by_id)
    for req in requests:
        status = req.get("answers_status")
        if status not in valid_status:
            status_issues.append((req["id"], "missing/invalid answers_status"))
            break
        answers = req.get("answer_document_ids") or []
        if status in {"planted", "partial"} and not answers:
            status_issues.append((req["id"], f"{status} with empty list"))
            break
        if status == "not_held" and answers:
            status_issues.append((req["id"], "not_held with answers"))
            break
        if status == "partial":
            count = req.get("answer_document_count")
            if not isinstance(count, int) or count < len(answers):
                status_issues.append((req["id"], "partial missing true count"))
                break
        if status in {"none_exist", "needs_clarification", "not_a_request"} and answers:
            status_issues.append((req["id"], f"{status} with answers"))
            break
        listed = {e["document_id"]: e["variant_ids"] for e in req.get("answer_document_variants", [])}
        for did in answers:
            expected = variants.get(did, [])
            if expected and sorted(listed.get(did, [])) != expected:
                status_issues.append((req["id"], f"variants not listed for {did}"))
                break
            if expected and did not in listed:
                status_issues.append((req["id"], f"variants missing for {did}"))
                break
        if status_issues:
            break
    if not status_issues:
        for group in groups:
            member_reqs = [req_by_id[m] for m in group["member_ids"] if m in req_by_id]
            if not member_reqs:
                status_issues.append((group["group_id"], "no members"))
                break
            sigs = {tuple(sorted(r.get("answer_document_ids", []))) for r in member_reqs}
            relation = group.get("relation")
            if relation == "same_request":
                if len(sigs) != 1:
                    status_issues.append((group["group_id"], "same_request members do not share answer list"))
                    break
            elif relation == "same_matter":
                if len(sigs) < 2:
                    status_issues.append((group["group_id"], "same_matter needs different answer lists"))
                    break
            else:
                status_issues.append((group["group_id"], "missing relation"))
                break
    if not status_issues:
        for req in requests:
            if (req.get("scenario") == "near_miss"
                    and (req.get("answers_status") not in {"planted", "partial"}
                         or not req.get("answer_document_ids"))):
                status_issues.append((req["id"], "near_miss has no own answers"))
                break
            if (req.get("scenario") == "burst"
                    and ((req.get("answers_status") in {"planted", "partial"}
                          and not req.get("answer_document_ids"))
                         or req.get("answers_status") in {"needs_clarification", "not_a_request"}
                         or (req.get("answers_status") in {"not_held", "none_exist"}
                             and req.get("answer_document_ids")))):
                status_issues.append((req["id"], "burst has no own answers"))
                break
            if req.get("scenario") == "unclear" and req.get("answers_status") != "needs_clarification":
                status_issues.append((req["id"], "unclear should need clarification"))
                break
            if req.get("scenario") == "question_not_request" and req.get("answers_status") != "not_a_request":
                status_issues.append((req["id"], "question should not be a request"))
                break
            if req.get("scenario") == "unavailable" and req.get("answers_status") != "none_exist":
                status_issues.append((req["id"], "unavailable should be none_exist"))
                break
            if req.get("scenario") == "broad" and req.get("answers_status") != "partial":
                status_issues.append((req["id"], "broad should be partial"))
                break
        for req in requests:
            if req.get("scenario") == "near_miss" and req.get("near_miss_of"):
                group = group_by_id[req["near_miss_of"]]
                group_answers = None
                for mid in group["member_ids"]:
                    if mid in req_by_id:
                        group_answers = sorted(req_by_id[mid].get("answer_document_ids", []))
                        break
                if group_answers is not None and sorted(req.get("answer_document_ids", [])) == group_answers:
                    status_issues.append((req["id"], "near miss shares its group's answers"))
                    break
    ok8 = not size_issues and not status_issues
    report("gate8_groups_and_truth", ok8,
           f"group sizes top={sizes[:8]} issues={size_issues[:3]}, "
           f"answers_status issues={status_issues[:3]}")

    # Gates 10-15: recomputed groups, answer truth, sensitive scan, duplicate flags,
    # wording variety and path/time order.
    from quality_gates_extra import (
        gate_answer_truth,
        gate_duplicate_flags,
        gate_paths_and_order,
        gate_recomputed_groups,
        gate_sensitive_scan,
        gate_wording_variety,
    )
    ok10, detail10 = gate_recomputed_groups(requests, groups)
    report("gate10_recomputed_groups", ok10, detail10)
    sensitive = _load_jsonl(root / "truth" / "sensitive.jsonl")
    ok11, detail11 = gate_answer_truth(root, docs, requests, profile)
    report("gate11_answer_truth", ok11, detail11)
    ok12, detail12 = gate_sensitive_scan(root, docs, sensitive)
    report("gate12_sensitive_scan", ok12, detail12)
    ok13, detail13 = gate_duplicate_flags(docs)
    report("gate13_duplicate_flags", ok13, detail13)
    ok14, detail14 = gate_wording_variety(root, requests, groups)
    report("gate14_wording_variety", ok14, detail14)
    ok15, detail15 = gate_paths_and_order(root, docs, requests)
    report("gate15_paths_and_order", ok15, detail15)

    from quality_gates_text import (
        gate_asked_kinds,
        gate_same_text,
        gate_text_clues,
        gate_verbatim_copies,
    )
    ok16, detail16 = gate_same_text(requests, request_texts)
    report("gate16_same_text_same_truth", ok16, detail16)
    ok17, detail17 = gate_text_clues(requests, world, profile, request_texts)
    report("gate17_text_clues", ok17, detail17)
    ok18, detail18 = gate_verbatim_copies(requests, request_texts)
    report("gate18_verbatim_copies", ok18, detail18)
    ok19, detail19 = gate_asked_kinds(root, requests, docs, groups, world, profile, request_texts)
    report("gate19_asked_kinds", ok19, detail19)

    # Gate 9: old tests cover the rest; nothing to measure here.
    lines.append("gate9_old_tests: covered by pytest tests/clerk_flood/test_clerk_flood.py")

    return (len(failures) == 0), lines


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: check_quality.py <set dir>", file=sys.stderr)
        return 2
    ok, lines = run_checks(Path(args[0]))
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

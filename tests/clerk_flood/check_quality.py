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
from collections import Counter, defaultdict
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


def run_checks(root: Path) -> tuple[bool, list[str]]:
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
            body_cache[rid] = _request_body(root, req)
        return body_cache[rid]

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

    # Gate 4: masked body clones.
    mask_for_clone = mask
    text_docs = [d for d in docs
                 if not d.get("empty") and not d.get("malformed") and not d.get("image_only")
                 and not d.get("duplicate_of") and not d.get("version_of")
                 and (root / d["path"]).suffix.lower() not in IMAGE_EXTS]
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for doc in text_docs:
        by_kind[doc["kind"]].append(doc)
    worst_clone = 0.0
    worst_clone_kind = ""
    clone_detail = []
    for kind, items in sorted(by_kind.items()):
        if len(items) < 50:
            continue
        counts: Counter[str] = Counter()
        for doc in items:
            counts[mask_for_clone(doc_text(doc))] += 1
        top = counts.most_common(1)[0][1] if counts else 0
        frac = top / len(items)
        clone_detail.append((kind, round(frac, 3), len(items)))
        if frac > worst_clone:
            worst_clone = frac
            worst_clone_kind = kind
    ok4 = worst_clone <= 0.05
    report("gate4_masked_clones", ok4,
           f"worst kind {worst_clone_kind or 'none'} max masked body share={worst_clone:.3f} (<=0.05); "
           f"kinds={sorted(clone_detail, key=lambda x: -x[1])[:5]}")

    # Gate 5: length and paragraph repetition.
    all_lengths = []
    long_lengths = []
    for doc in text_docs:
        text = doc_text(doc)
        length = len(text.strip())
        all_lengths.append(length)
        if doc["kind"] in LONG_KINDS:
            long_lengths.append(length)
    median_long = _median(long_lengths)
    all_sorted = sorted(all_lengths)
    p90 = all_sorted[round(0.9 * (len(all_sorted) - 1))] if all_sorted else 0
    para_violations = []
    for kind, items in sorted(by_kind.items()):
        if len(items) < 2:
            continue
        para_docs: dict[str, int] = Counter()
        for doc in items:
            text = doc_text(doc)
            paras = {p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) > 200}
            if kind in {"contract", "bid_package"}:
                paras = {p for p in paras if p not in STANDARD_CLAUSES}
            for para in paras:
                para_docs[para] += 1
        if not para_docs:
            continue
        repeated = [(p, c) for p, c in para_docs.items() if c >= 2]
        if not repeated:
            continue
        top_para, top_count = max(repeated, key=lambda pair: pair[1])
        frac = top_count / len(items)
        if frac > 0.03:
            para_violations.append((kind, round(frac, 3), top_count, len(items), top_para[:70]))
    ok5 = median_long >= 2500 and p90 >= 6000 and not para_violations
    report("gate5_length_and_paragraphs", ok5,
           f"median long-form text={median_long:.0f} (>=2500), overall p90={p90} (>=6000), "
           f"paragraph repeats>3% of kind={len(para_violations)}"
           + (f"; first={para_violations[:3]}" if para_violations else ""))

    # Gate 6: every text-type document is at least 150 characters.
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
    valid_status = {"planted", "partial", "none_exist", "needs_clarification", "not_a_request"}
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
            first = member_reqs[0]
            if first.get("answers_status") != "planted" or not first.get("answer_document_ids"):
                status_issues.append((group["group_id"], "repeat group has no planted answers"))
                break
            sigs = {tuple(sorted(r.get("answer_document_ids", []))) for r in member_reqs}
            if len(sigs) != 1:
                status_issues.append((group["group_id"], "repeat members do not share answer list"))
                break
            for member in member_reqs:
                if member.get("answers_status") != first.get("answers_status"):
                    status_issues.append((group["group_id"], "repeat members do not share answers_status"))
                    break
            if status_issues:
                break
    if not status_issues:
        for req in requests:
            if (req.get("scenario") in {"near_miss", "burst"}
                    and (req.get("answers_status") != "planted" or not req.get("answer_document_ids"))):
                status_issues.append((req["id"], f"{req['scenario']} has no own answers"))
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

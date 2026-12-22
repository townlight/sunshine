# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Text-based gates: same text, text clues, verbatim links and asked kinds (G16-G19)."""

from __future__ import annotations

import re

from quality_extract import _strip_watermark
from request_meta import (
    MEETING_KINDS,
    REF_KEY_BY_POOL,
    collapse_lower,
    normalize_request_text,
    resolve_thing_clue,
    text_has_thing,
)

# Small keyword table written apart from the wording files.  It maps words in
# the request text to record kinds the town holds.
REF_POOL_BY_KEY = {"address": "address", "incident": "incident", "account": "account",
                   "vendor": "vendor", "project": "project", "name": "person", "case": "case"}


def _rx(low: str, pattern: str) -> bool:
    return re.search(pattern, low) is not None


def kinds_named_in_text(text: str, profile: dict, world: dict | None = None) -> set[str]:
    low = collapse_lower(text)
    if world is not None:
        names = set()
        for proj in world.get("projects", []):
            if proj.get("name"):
                names.add(collapse_lower(proj["name"]))
        names |= {collapse_lower(a["address"]) for a in world.get("addresses", [])}
        for name in sorted(names, key=lambda s: -len(s)):
            low = low.replace(name, " ")
    low = re.sub(r"\bcontracts? and fees\b|\bbid protest\b", " ", low)
    spent = re.sub(r"\bpayment registers?\b", " ", low)
    present = set(profile.get("document_kinds", {}))
    found: set[str] = set()

    def add(kind: str) -> None:
        if kind in present:
            found.add(kind)

    generic_permit_text = low
    generic_permit_text = re.sub(r"\b(?:burial|kennel|dog|liquor|right-of-way|driveway)\s+permits?\b",
                                 " ", generic_permit_text)

    if _rx(low, r"\bbids?\b|\bbid documents?\b|\bbid tab(?:ulation)?\b|\bbid summary\b|"
                r"\bwinning bid\b|\bbid award\b|\bbid package\b|\binvitations? to bid\b|"
                r"\baward documents?\b|\bbid opening\b|\bbid form\b"):
        add("bid_package")
    if _rx(low, r"\bcontracts?\b|\bsigned agreement\b|\bcontract (?:award|amendment|records?)\b"):
        add("contract")
    if _rx(spent, r"\binvoices?\b|\bpay applications?\b|\bpayment records?\b|\bpayments?\b|"
                r"\bpaid\b|\bpayment history\b|\bbackup cost\b|\bcost sheet\b"):
        add("invoice")
    if _rx(low, r"\bpurchase orders?\b|\bpo\b"):
        add("purchase_order")

    # Meeting records.
    if _rx(low, r"\bcouncil\b") and _rx(low, r"\bminutes?\b|\bminute book\b|\bvot(?:e|es|ed)\b"):
        add("council_minutes")
    if _rx(low, r"\bselectboard\b") and _rx(low, r"\bminutes?\b|\bminute book\b|\bvot(?:e|es|ed)\b"):
        add("selectboard_minutes")
    if _rx(low, r"\btown meeting\b") and _rx(low, r"\bminutes?\b|\bmotions?\b|\bvot(?:e|es|ed)\b"):
        add("town_meeting_minutes")
    if _rx(low, r"\bcouncil\b") and _rx(low, r"\bagendas?\b"):
        add("council_agenda")
    if _rx(low, r"\bselectboard\b") and _rx(low, r"\bagendas?\b"):
        add("selectboard_agenda")
    if _rx(low, r"\bcouncil\b") and _rx(low, r"\bpackets?\b"):
        add("council_packet")
    if _rx(low, r"\bselectboard\b") and _rx(low, r"\bpackets?\b"):
        add("selectboard_agenda")
    if _rx(low, r"\btown meeting\b") and _rx(low, r"\bwarrants?\b") or _rx(low, r"\bfinance committee\b"):
        add("town_meeting_warrant")
    for kind, words in (("ordinance", r"\bordinances?\b"), ("budget", r"\bbudget (?:documents?|books?)\b"),
                        ("payment_register", r"\bpayment registers?\b"),
                        ("board_minutes", r"\bplanning board\b.*\bminutes\b"),
                        ("board_agenda", r"\bplanning board\b.*\bagendas?\b"),
                        ("board_packet", r"\bplanning board\b.*\bpackets?\b"),
                        ("election_results", r"\belection results\b"),
                        ("historical_record", r"\bhistorical commission\b"),
                        ("council_on_aging_record", r"\bcouncil on aging\b")):
        if _rx(low, words):
            add(kind)
    if _rx(low, r"\bresolutions?\b"):
        add("resolution")
    if _rx(low, r"\bcouncil (?:votes?|updates?|reports?)\b"):
        add("council_minutes")
        add("resolution")

    # Permits and inspections.
    if _rx(low, r"\bwiring\b.*\bpermits?\b|\bwiring permits?\b"):
        add("wiring_permit")
    if _rx(low, r"\bplumbing\b.*\bpermits?\b|\bplumbing permits?\b"):
        add("plumbing_permit")
    if _rx(low, r"\bbuilding\b.*\bpermits?\b|\bbuilding permit file\b"):
        add("building_permit")
    if (_rx(generic_permit_text,
            r"\bbuilding\s+permits?\b|\bpermit (?:file|applications?|records?|history|numbers?|status|modifications?|revisions?)\b|\bpermit and inspections?\b|"
            r"\b(?:all|what|any|every|issued)\s+permits?\b|\bpermits? and (?:inspection|inspections|inspection cards)\b")
            and ("wiring" not in low and "plumbing" not in low or "building" in low)):
        add("building_permit")
    if (_rx(low, r"\binspections?\b|\binspector\b|\bsign-offs?\b|\bplan review\b")
            and ("building" in low or "permit" in low)):
        add("building_inspection")
    if _rx(low, r"\bcode enforcement\b|\bcode case\b|\bcode compliance\b"):
        add("code_enforcement_case")

    # Police, fire, cameras.
    if _rx(low, r"\bpolice\b|\bincident report\b|\bpolice incident\b|\binc-[a-z0-9-]+"):
        add("police_incident")
    if _rx(low, r"\barrests?\b|\barrest report\b|\barrest paperwork\b"):
        add("police_arrest")
    if _rx(low, r"\bbody camera\b|\bbody worn camera\b|\bcamera index\b|\bvideo index\b|"
                r"\bcamera log\b|\bcamera assignment\b|\bcamera index\b"):
        add("bodycam_index")
    if _rx(low, r"\bpolice log\b|\bcall sheets?\b|\bofficer notes?\b"):
        add("police_log")
    if _rx(low, r"\bfire incident\b|\bfire report\b|\bfire reports\b"):
        add("fire_incident")

    # Other record kinds.
    if _rx(low, r"\butility (?:account|billing|records?)\b|\bbilling (?:statements?|history|records?)\b|"
                r"\bmeter readings?\b|\baccount acct-|\bwater and sewer (?:account|statement)|"
                r"\busage and billing history\b|\baccount record\b"):
        if "utility_account_record" in present:
            add("utility_account_record")
        elif "water_record" in present:
            add("water_record")
    if _rx(low, r"\bliquor\b"):
        add("liquor_license")
    if _rx(low, r"\blibrary\b|\btrustee minutes?\b"):
        add("library_record")
    if _rx(low, r"\bpersonnel\b|\bpay records?\b|\bpay rate\b|\bjob history\b|\bleave records?\b"):
        add("personnel_record")
    if _rx(low, r"\blegal memoranda?\b|\blegal memos?\b|\blegal opinions?\b|\bsettlement records?\b"):
        if "legal_memo" in present:
            add("legal_memo")
        else:
            add("town_counsel_memo")
    if _rx(low, r"\btown counsel\b"):
        add("town_counsel_memo")
    if (_rx(low, r"\bwater quality\b|\bwater monitoring\b|\bsampling results?\b|\blab reports?\b")
            and "water_monitoring" in present):
        add("water_monitoring")
    if _rx(low, r"\bwater testing\b|\bwater department\b|\bservice records?\b"):
        add("water_record")
    if _rx(low, r"\belections?\b|\bcandidate filings?\b|\bnomination\b"):
        add("election_filing")
    if _rx(low, r"\bcampaign finance\b|\bcampaign\b"):
        add("campaign_finance_filing")
    if _rx(low, r"\bhousing\b"):
        add("housing_record")
    if _rx(low, r"\bseptic\b|\btitle 5\b"):
        add("septic_file")
    if _rx(low, r"\bboard of health\b|\bhealth inspection\b|\bhealth records?\b"):
        add("board_of_health_file")
    if _rx(low, r"\bdog licenses?\b|\bkennel permits?\b"):
        add("dog_license")
    if _rx(low, r"\bbusiness certificates?\b|\bdba\b"):
        add("business_certificate")
    if _rx(low, r"\bassessor\b|\bproperty card\b|\babatement\b"):
        add("assessor_property_card")
    if _rx(low, r"\bcemetery\b"):
        add("cemetery_record")
    if _rx(low, r"\bconservation\b|\bwetland\b"):
        add("conservation_record")
    if _rx(low, r"\bzoning board\b|\bzba\b|\bboard of appeals\b|\bvariance\b|\bzoning\b"):
        add("zoning_zba")
    if _rx(low, r"\banimal control\b"):
        add("animal_control")
    if _rx(low, r"\bhighway department (?:file|record|records|project)\b|\broad project file\b|\bproject file\b"):
        add("road_project_file")
    if _rx(low, r"\bannual town report\b|\btown report\b|\bannual report\b"):
        add("annual_town_report")
    mail_text = low
    mail_text = re.sub(r"\b(?:by|via)\s+e-?mail\b", " ", mail_text)
    mail_text = re.sub(r"\b(?:please\s+)?e-?mail\s+(?:them|me|us|it|the|this|the records|the copies|copies)\b", " ", mail_text)
    mail_text = re.sub(r"\be-?mail only\b|\be-?mail is fine\b|\bprefers? e-?mail\b", " ", mail_text)
    if _rx(mail_text, r"\be-?mails?\b|\bcorrespondence\s+(?:between|with)\b"):
        add("staff_email")
    return found


def gate_same_text(requests: list[dict], texts: dict[str, str]) -> tuple[bool, str]:
    clusters: dict[str, list[dict]] = {}
    skipped = 0
    for req in requests:
        raw = texts.get(req["id"]) or ""
        if not raw.strip():
            skipped += 1
            continue
        norm = normalize_request_text(raw)
        clusters.setdefault(norm, []).append(req)

    def sig(req: dict) -> tuple:
        period = req.get("requested_period")
        return (
            req.get("topic"), req.get("thing"),
            tuple(period) if isinstance(period, list) else period,
            tuple(sorted(req.get("answer_document_ids") or [])),
            req.get("group_id"), bool(req.get("clear")),
        )

    problems = []
    repeated = 0
    for reqs in clusters.values():
        if len(reqs) < 2:
            continue
        repeated += 1
        if all(not r.get("clear") for r in reqs):
            continue
        sigs = {sig(r) for r in reqs}
        if len(sigs) > 1:
            problems.append((reqs[0]["id"], [r["id"] for r in reqs[:4]], len(sigs)))
    ok = not problems
    return ok, (f"{len(problems)} repeated texts with different truth (0 allowed), "
                f"{repeated} repeated texts, {skipped} unreadable/skipped"
                + (f"; first={problems[:3]}" if problems else ""))


def gate_text_clues(requests: list[dict], world: dict, profile: dict,
                    texts: dict[str, str]) -> tuple[bool, str]:
    topic_map = {t["topic"]: t for t in profile.get("topics", [])}
    problems = []
    skipped = 0
    for req in requests:
        if not req.get("clear"):
            continue
        raw = texts.get(req["id"]) or ""
        if not raw.strip():
            skipped += 1
            continue
        body = collapse_lower(raw)
        clues = req.get("text_clues")
        if not isinstance(clues, dict):
            problems.append((req["id"], "no text_clues"))
            continue
        pclue = clues.get("period")
        period = req.get("requested_period")
        if pclue is not None and collapse_lower(pclue) not in body:
            problems.append((req["id"], "period clue not in text"))
            continue
        if period is not None and not pclue:
            problems.append((req["id"], "missing period clue"))
            continue
        if period is None and pclue is not None:
            problems.append((req["id"], "period clue with null period"))
            continue
        tclue = clues.get("thing")
        if tclue is not None and collapse_lower(tclue) not in body:
            problems.append((req["id"], "thing clue not in text"))
            continue
        ref_pool = topic_map.get(req.get("topic"), {}).get("ref_pool")
        thing = req.get("thing")
        scenario = req.get("scenario")
        if scenario in {"broad", "unavailable"}:
            continue
        if ref_pool and ref_pool != "year_range" and thing is not None:
            if not tclue:
                problems.append((req["id"], "missing thing clue"))
                continue
            matches = resolve_thing_clue(tclue, ref_pool, world)
            if matches != [thing]:
                problems.append((req["id"], f"thing clue matches {matches[:3]}"))
                continue
    ok = not problems
    return ok, (f"{len(problems)} clear requests with bad clues (0 allowed), "
                f"{skipped} unreadable/skipped"
                + (f"; first={problems[:3]}" if problems else ""))


def gate_verbatim_copies(requests: list[dict], texts: dict[str, str]) -> tuple[bool, str]:
    ordered = sorted(requests, key=lambda r: (r.get("received_at", ""), r["id"]))
    earliest: dict[str, str] = {}
    expected: dict[str, str | None] = {}
    by_id = {r["id"]: r for r in requests}
    skipped = 0
    for req in ordered:
        raw = texts.get(req["id"]) or ""
        if not raw.strip():
            skipped += 1
            continue
        norm = normalize_request_text(raw)
        if norm in earliest:
            expected[req["id"]] = earliest[norm]
        else:
            expected[req["id"]] = None
            earliest[norm] = req["id"]
    problems = []
    for req in requests:
        if req["id"] not in expected:
            continue
        want = expected[req["id"]]
        got = req.get("verbatim_copy_of")
        if got != want:
            problems.append((req["id"], "points to", got, "want", want))
            continue
        if got is not None:
            target = by_id.get(got)
            if target is None:
                problems.append((req["id"], "missing target", got))
                continue
            cur_key = (req.get("received_at", ""), req["id"])
            tgt_key = (target.get("received_at", ""), target["id"])
            if tgt_key > cur_key or got == req["id"]:
                problems.append((req["id"], "points forward", got))
    ok = not problems
    return ok, (f"{len(problems)} wrong or forward verbatim links (0 allowed), "
                f"{skipped} unreadable/skipped"
                + (f"; first={problems[:3]}" if problems else ""))


def _doc_text_fn(root, cache):
    from quality_extract import _doc_text
    def get(doc):
        return _strip_watermark(_doc_text(root, doc, cache))
    return get


def gate_asked_kinds(root, requests: list[dict], docs: list[dict], groups: list[dict],
                     world: dict, profile: dict, texts: dict[str, str]) -> tuple[bool, str]:
    topic_map = {t["topic"]: t for t in profile.get("topics", [])}
    docs_by_id = {d["id"]: d for d in docs}
    base_docs = [d for d in docs
                 if not d.get("duplicate_of") and not d.get("version_of")
                 and not d.get("empty") and not d.get("malformed")]
    by_kind: dict[str, list[dict]] = {}
    for doc in base_docs:
        by_kind.setdefault(doc["kind"], []).append(doc)
    cache: dict[str, str] = {}
    get_text = _doc_text_fn(root, cache)
    problems = []
    skipped = 0

    def doc_about(doc: dict, ref_key: str | None, ref_pool: str | None,
                  value: str | None, all_rec: bool, meeting_ok: bool) -> bool:
        if not ref_key or value is None or ref_pool == "year_range":
            return True
        if (doc.get("world_refs") or {}).get(ref_key) == value:
            return True
        if text_has_thing(get_text(doc), ref_pool, value, world):
            if all_rec:
                return True
            if doc["kind"] in MEETING_KINDS and meeting_ok:
                return True
        return False

    def any_doc(kind: str, period, ref_key, ref_pool, value, all_rec, meeting_ok) -> bool:
        start, end = (period[0], period[1]) if isinstance(period, list) else (None, None)
        for doc in by_kind.get(kind, []):
            if start and not (start <= doc["true_date"] <= end):
                continue
            if doc_about(doc, ref_key, ref_pool, value, all_rec, meeting_ok):
                return True
        return False

    def query_has_doc(query: dict, want_kind: str) -> bool:
        if want_kind not in (query.get("kinds") or []):
            return False
        qkinds = query.get("kinds") or []
        qperiod = query.get("period")
        qrefs = query.get("refs") or {}
        all_rec = bool(query.get("all_records"))
        meeting_ok = any(k in MEETING_KINDS for k in qkinds)
        if not qrefs:
            return any_doc(want_kind, qperiod, None, None, None, all_rec, meeting_ok)
        for key, value in qrefs.items():
            ref_pool = REF_POOL_BY_KEY.get(key)
            if any_doc(want_kind, qperiod, key, ref_pool, value, all_rec, meeting_ok):
                return True
        return False

    for req in requests:
        if not req.get("clear"):
            continue
        if req.get("scenario") in {"unavailable", "question_not_request", "unclear"}:
            continue
        raw = texts.get(req["id"]) or ""
        if not raw.strip():
            skipped += 1
            continue
        named = kinds_named_in_text(raw, profile, world)
        if not named:
            continue
        answers = req.get("answer_document_ids") or []
        answer_kinds = {docs_by_id[d]["kind"] for d in answers if d in docs_by_id}
        missing = sorted(k for k in named if k not in answer_kinds)
        if not missing:
            continue
        queries = req.get("answer_queries") or []
        is_multi_item = req.get("topic") == "broad_records" or len(queries) > 1
        if is_multi_item:
            for kind in missing:
                asked = any(kind in (q.get("kinds") or []) for q in queries)
                if (any(query_has_doc(q, kind) for q in queries) if asked
                        else any_doc(kind, req.get("requested_period"), None, None, None, False, False)):
                    problems.append((req["id"], "lacks kind", kind))
                    break
            continue
        ref_pool = topic_map.get(req.get("topic"), {}).get("ref_pool")
        ref_key = REF_KEY_BY_POOL.get(ref_pool) if ref_pool else None
        value = req.get("thing") if ref_key else None
        period = req.get("requested_period")
        all_rec = bool(req.get("all_records"))
        for kind in missing:
            if any_doc(kind, period, ref_key, ref_pool, value, all_rec, kind in MEETING_KINDS):
                problems.append((req["id"], "lacks kind", kind))
                break

    req_by_id = {r["id"]: r for r in requests}
    for group in groups:
        if group.get("relation") != "same_request":
            continue
        lists = {tuple(sorted(req_by_id[m].get("answer_document_ids") or []))
                 for m in group.get("member_ids", []) if m in req_by_id}
        if len(lists) > 1:
            problems.append((group["group_id"], "same_request has different answer lists"))
    ok = not problems
    return ok, (f"{len(problems)} asked-kind or same_request problems (0 allowed), "
                f"{skipped} unreadable/skipped"
                + (f"; first={problems[:12]}" if problems else ""))

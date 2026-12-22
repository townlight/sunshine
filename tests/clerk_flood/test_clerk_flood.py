# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Tests for the made-up clerk flood fixture generator and committed CI sets."""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

import pdfplumber
import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import generator
from common import (
    WATERMARK,
    rng_for,
    sha256_file,
)
from content import build_content
from test_support import _load_set, _request_source_text
from townlight_core.ingest.parsers import detect_parser, is_image_file
from world import build_world, load_profile
from writers import blocks_to_text

COMMITTED = HERE / "fixture_ci"
PROFILES = ("big", "small")
FULL_MANIFESTS = HERE / "FULL-MANIFESTS.json"
SEED = 20261222
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@([A-Z0-9.-]+\.[A-Z]{2,})\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
SECRET_RES = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?im)^\s*(?:AZURE_CLIENT_SECRET|JWT_SECRET|ENCRYPTION_KEY)\s*[:=]\s*\S+"),
)
DOC_FILE_TYPES = {"pdf", "docx", "xlsx", "csv", "txt", "html", "eml", "json", "png", "jpg", "tiff"}
REQUEST_FILE_TYPES = {"eml", "json", "png", "txt", "csv"}
LABEL_WORDS = {"ordinary", "repeat", "burst", "broad", "unclear", "abusive", "spanish", "medical", "minors"}

EXPECTED_RULES = {
    "Colorado": [
        ("3 working days, up to 7 more for extenuating circumstances", "C.R.S. 24-72-203(3)(b)"),
        ("first research hour free then at most $41.37/hour", "C.R.S. 24-72-205(6)"),
        ("$0.25 per standard page", "C.R.S. 24-72-205(5)(a)"),
        ("criminal justice records follow 24-72-301 et seq.", "C.R.S. 24-72-301 et seq."),
    ],
    "Massachusetts": [
        ("10 business days to respond, 25 business days to produce for a municipality", "G.L. c.66 s.10(a),(b)"),
        ("at most $0.05 per black and white page and $25/hour", "G.L. c.66 s.10(d)"),
        ("towns of 20,000 or fewer may charge from the first hour", "950 CMR 32.07(2)(m)(2)"),
        ("appeal to the Supervisor of Records", "G.L. c.66 s.10A"),
    ],
}


@pytest.fixture(scope="module")
def ci_sets(tmp_path_factory) -> dict:
    base = tmp_path_factory.mktemp("clerk_flood_ci")
    result = {}
    for profile_name in PROFILES:
        first = base / f"{profile_name}_first"
        second = base / f"{profile_name}_second"
        stats1 = generator.build(profile_name, "ci", first)
        import request_output
        texts1 = dict(request_output.LAST_REQUEST_TEXTS)
        stats2 = generator.build(profile_name, "ci", second)
        texts2 = dict(request_output.LAST_REQUEST_TEXTS)
        result[profile_name] = {
            "first": first,
            "second": second,
            "stats1": stats1,
            "stats2": stats2,
            "texts1": texts1,
            "texts2": texts2,
            "committed": COMMITTED / profile_name,
        }
    return result


@pytest.fixture(scope="module")
def ci_texts(ci_sets) -> dict:
    result = {}
    for profile_name, info in ci_sets.items():
        root = info["first"]
        data = _load_set(root)
        doc_texts = {}
        for doc in data["docs"]:
            path = root / doc["path"]
            if doc["image_only"] or doc["malformed"] or is_image_file(path):
                doc_texts[doc["id"]] = ""
            else:
                parser = detect_parser(path)
                doc_texts[doc["id"]] = parser.parse(path).full_text if parser else ""
        result[profile_name] = {"data": data, "doc_texts": doc_texts}
    return result


def test_ci_rebuild_is_byte_equal_and_matches_committed(ci_sets) -> None:
    for profile_name, info in ci_sets.items():
        a = (info["first"] / "MANIFEST.sha256").read_bytes()
        b = (info["second"] / "MANIFEST.sha256").read_bytes()
        assert a == b, profile_name
        committed = info["committed"] / "MANIFEST.sha256"
        assert committed.is_file(), f"committed fixture missing for {profile_name}"
        assert committed.read_bytes() == a, f"committed fixture drifted for {profile_name}"
        attrs = HERE / ".gitattributes"
        assert attrs.is_file()
        assert "-text" in attrs.read_text(encoding="utf-8")


def test_manifest_hashes_cover_every_file(ci_sets) -> None:
    for profile_name, info in ci_sets.items():
        root = info["committed"]
        lines = (root / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
        listed = {}
        for line in lines:
            digest, rel = line.split("  ", 1)
            listed[rel] = digest
        actual = {
            p.relative_to(root).as_posix(): p
            for p in root.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256"
        }
        assert set(listed) == set(actual), profile_name
        for rel, digest in listed.items():
            assert sha256_file(actual[rel]) == digest, rel
        assert "MANIFEST.sha256" not in listed
        names = {p.name for p in root.iterdir()}
        assert {"truth", "documents", "requests"} <= names


def test_counts_and_coverage(ci_sets) -> None:
    total_bytes = 0
    for profile_name, info in ci_sets.items():
        profile = load_profile(profile_name)
        data = _load_set(info["first"])
        docs, reqs = data["docs"], data["requests"]
        assert len(docs) <= 60 and len(reqs) <= 80
        assert len(docs) == profile["ci"]["documents_total"]
        assert len(reqs) == profile["ci"]["requests_total"]
        assert profile["documents_total"] == (6000 if profile_name == "big" else 1200)
        assert profile["requests_total"] == (2400 if profile_name == "big" else 240)
        assert sum(profile["document_kinds"].values()) == profile["documents_total"]
        assert sum(profile["scenario_counts"].values()) == profile["requests_total"]
        assert sum(b["size"] for b in profile["bursts"]) == profile["scenario_counts"]["burst"]
        assert sum(b["size"] for b in profile["ci"]["bursts"]) == profile["ci"]["scenario_counts"]["burst"]
        # Scenarios.
        full_scenarios = set(profile["scenario_counts"])
        assert {r["scenario"] for r in reqs} == full_scenarios
        for scenario, count in profile["ci"]["scenario_counts"].items():
            assert sum(1 for r in reqs if r["scenario"] == scenario) == count
        # Sensitive categories and look-alikes.
        expected_categories = set(profile["sensitive"])
        assert {s["category"] for s in data["sensitive"]} == expected_categories
        assert any(s["sensitive"] for s in data["sensitive"])
        assert any(not s["sensitive"] for s in data["sensitive"])
        # Kinds and file types.
        assert {d["kind"] for d in docs} == set(profile["document_kinds"])
        doc_types = {d["file_type"] for d in docs}
        assert DOC_FILE_TYPES <= doc_types
        req_types = set()
        for r in reqs:
            if r["intake_file"] == "requests/backlog.csv":
                req_types.add("csv")
            else:
                req_types.add(Path(r["intake_file"]).suffix.lstrip("."))
        assert req_types == REQUEST_FILE_TYPES
        # Flags and edge cases.
        assert sum(1 for d in docs if d["duplicate_of"]) >= 1
        assert sum(1 for d in docs if d["version_of"]) >= 1
        assert sum(1 for d in docs if d["empty"]) >= 1
        assert sum(1 for d in docs if d["malformed"]) >= 1
        assert sum(1 for d in docs if d["prompt_injection"]) >= 1
        assert sum(1 for d in docs if d["scanned"]) >= 1
        assert sum(1 for d in docs if d["long"]) >= 1
        assert {d["date_issue"] for d in docs} >= {"missing", "wrong"}
        # Long document is at least 40 pages.
        long_docs = [d for d in docs if d["long"]]
        assert any(d["file_type"] == "pdf" for d in long_docs)
        for doc in long_docs:
            if doc["file_type"] == "pdf":
                with pdfplumber.open(info["first"] / doc["path"]) as pdf:
                    assert len(pdf.pages) >= 40
        # Rules.
        assert data["rules"]["state"] == profile["state"]
        assert data["rules"]["checked"] == "2026-12-22"
        got = [(r["fact"], r["citation"]) for r in data["rules"]["rules"]]
        assert got == EXPECTED_RULES[profile["state"]]
        assert all(r["checked"] == "2026-12-22" for r in data["rules"]["rules"])
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["committed"]
        total_bytes += sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    assert total_bytes <= 6 * 1024 * 1024


def test_full_manifests_file() -> None:
    data = json.loads(FULL_MANIFESTS.read_text(encoding="utf-8"))
    assert set(data) == {"big", "small"}
    assert data["big"]["documents"] == 6000 and data["big"]["requests"] == 2400
    assert data["small"]["documents"] == 1200 and data["small"]["requests"] == 240
    for entry in data.values():
        assert re.fullmatch(r"[0-9a-f]{64}", entry["manifest_sha256"])


def test_every_id_reference_exists(ci_sets) -> None:
    for profile_name, info in ci_sets.items():
        data = _load_set(info["first"])
        root = info["first"]
        doc_by_id = {d["id"]: d for d in data["docs"]}
        req_by_id = {r["id"]: r for r in data["requests"]}
        group_by_id = {g["group_id"]: g for g in data["groups"]}
        sender_ids = {s["id"] for s in data["world"]["senders"]}
        assert len(doc_by_id) == len(data["docs"])
        assert len(req_by_id) == len(data["requests"])
        assert len(group_by_id) == len(data["groups"])
        for doc in data["docs"]:
            path = root / doc["path"]
            assert path.is_file()
            assert sha256_file(path) == doc["sha256"]
            for ref in ("duplicate_of", "version_of"):
                if doc[ref] is not None:
                    assert doc[ref] in doc_by_id
                    assert doc[ref] != doc["id"]
            if doc["duplicate_of"]:
                source = doc_by_id[doc["duplicate_of"]]
                assert source["sha256"] == doc["sha256"]
                assert source["path"] != doc["path"]
            if doc["version_of"]:
                source = doc_by_id[doc["version_of"]]
                assert source["sha256"] != doc["sha256"]
            if doc["malformed"]:
                assert not doc["duplicate_of"] and not doc["image_only"]
        backlog_rows = set()
        for req in data["requests"]:
            assert req["sender_id"] in sender_ids
            if req["group_id"] is not None:
                assert req["group_id"] in group_by_id
                assert req["id"] in group_by_id[req["group_id"]]["member_ids"]
            if req["near_miss_of"] is not None:
                assert req["near_miss_of"] in group_by_id
                assert req["id"] not in group_by_id[req["near_miss_of"]]["member_ids"]
                assert req["group_id"] is None
            for doc_id in req["answer_document_ids"]:
                assert doc_id in doc_by_id
            if req["intake_file"] == "requests/backlog.csv":
                assert req["backlog_row"] is not None
                assert req["backlog_row"] not in backlog_rows
                backlog_rows.add(req["backlog_row"])
            else:
                assert req["backlog_row"] is None
                assert (root / req["intake_file"]).is_file()
            if req.get("changes_request") is not None:
                assert req["changes_request"] in req_by_id
                target_time = datetime.fromisoformat(req_by_id[req["changes_request"]]["received_at"])
                assert datetime.fromisoformat(req["received_at"]) > target_time
        for group in data["groups"]:
            assert group["member_ids"]
            for member_id in group["member_ids"]:
                assert member_id in req_by_id
                assert req_by_id[member_id]["group_id"] == group["group_id"]
        assert len(backlog_rows) == load_profile(profile_name)["ci"]["backlog_count"]
        lines = (root / "requests" / "backlog.csv").read_text(encoding="utf-8").splitlines()
        assert WATERMARK in lines[0]
        assert len(lines) == 1 + 1 + len(backlog_rows)


def test_sensitive_text_is_present(ci_sets, ci_texts) -> None:
    for profile_name in PROFILES:
        data = ci_texts[profile_name]["data"]
        texts = ci_texts[profile_name]["doc_texts"]
        doc_by_id = {d["id"]: d for d in data["docs"]}
        profile = load_profile(profile_name)
        seen_categories = set()
        for row in data["sensitive"]:
            doc = doc_by_id[row["document_id"]]
            assert row["file"] == doc["path"]
            assert not doc["image_only"] and not doc["malformed"] and not doc["empty"]
            assert row["text"] in texts[doc["id"]], (doc["id"], row["text"])
            expected_sensitive = bool(profile["sensitive"][row["category"]]["sensitive"])
            assert row["sensitive"] is expected_sensitive
            seen_categories.add(row["category"])
        assert seen_categories == set(profile["sensitive"])


def test_no_leaked_labels(ci_sets, ci_texts) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = ci_texts[profile_name]["data"]
        doc_texts = ci_texts[profile_name]["doc_texts"]
        profile = load_profile(profile_name)
        labels = set()
        labels.update(g["group_id"] for g in data["groups"])
        labels.update(d["id"] for d in data["docs"])
        labels.update(r["id"] for r in data["requests"])
        labels.update(profile["scenario_counts"])
        labels.update(profile["sensitive"])
        labels.update({"near_miss", "group_id", "sensitive", "scenario", "truth"})
        leaks = []

        def scan(where: str, text: str, labels=labels, leaks=leaks) -> None:
            for token in sorted(labels):
                if token in LABEL_WORDS:
                    pattern = rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])"
                    if re.search(pattern, text, re.IGNORECASE):
                        leaks.append((where, token))
                elif re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text):
                    leaks.append((where, token))

        for doc in data["docs"]:
            scan("path", doc["path"])
            if doc["malformed"]:
                scan(doc["id"], (root / doc["path"]).read_text(encoding="utf-8", errors="replace"))
            else:
                scan(doc["id"], doc_texts[doc["id"]])
        for req in data["requests"]:
            scan("path", req["intake_file"])
            if req["intake_file"] != "requests/backlog.csv":
                scan(req["id"], _request_source_text(root, req))
        scan("backlog", (root / "requests" / "backlog.csv").read_text(encoding="utf-8"))
        assert leaks == [], leaks[:10]


def test_no_banned_real_world_markers(ci_sets) -> None:
    markers = [
        "long" + "mont",
        "cumming" + "ton",
        "city of " + "long" + "mont",
        "long" + "mont" + "colorado.gov",
        "long" + "mont" + ".co.us",
        "ci." + "long" + "mont",
    ]
    roots = [HERE] + [COMMITTED / name for name in PROFILES]
    hits = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            lower = path.read_bytes().lower()
            for marker in markers:
                if marker.encode("utf-8") in lower:
                    hits.append((str(path.relative_to(HERE)), marker))
    assert hits == []


def test_contact_and_secret_rules(ci_sets, ci_texts) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = ci_texts[profile_name]["data"]
        doc_texts = ci_texts[profile_name]["doc_texts"]
        lookalikes = [s["text"] for s in data["sensitive"] if not s["sensitive"]]
        texts = [("backlog", (root / "requests" / "backlog.csv").read_text(encoding="utf-8"))]
        for doc in data["docs"]:
            if doc["malformed"]:
                texts.append((doc["id"], (root / doc["path"]).read_text(encoding="utf-8", errors="replace")))
            else:
                texts.append((doc["id"], doc_texts[doc["id"]]))
        for req in data["requests"]:
            if req["intake_file"] != "requests/backlog.csv":
                texts.append((req["id"], _request_source_text(root, req)))
        ssn_count = 0
        for where, text in texts:
            for domain in EMAIL_RE.findall(text):
                lowered = domain.lower()
                assert lowered in {"example.com", "example.org", "example.net"} or lowered.endswith(".example"), (where, domain)
            for phone in PHONE_RE.findall(text):
                digits = re.sub(r"\D", "", phone)
                if len(digits) == 11 and digits.startswith("1"):
                    digits = digits[1:]
                good = (len(digits) == 10 and digits[3:8] == "55501") or (
                    len(digits) == 7 and digits[:5] == "55501"
                )
                assert good, (where, phone)
            for ssn in SSN_RE.findall(text):
                if 900 <= int(ssn[:3]) <= 999:
                    ssn_count += 1
                    continue
                assert any(ssn in item for item in lookalikes), (where, ssn)
            for pattern in SECRET_RES:
                assert not pattern.search(text), (where, pattern.pattern)
        assert ssn_count > 0, profile_name


def test_all_text_files_parse_and_give_text(ci_sets, ci_texts) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = ci_texts[profile_name]["data"]
        for doc in data["docs"]:
            path = root / doc["path"]
            if doc["image_only"] or doc["malformed"] or is_image_file(path):
                continue
            parser = detect_parser(path)
            assert parser is not None, doc["path"]
            result = parser.parse(path)
            assert result.full_text.strip(), doc["path"]
        for req in data["requests"]:
            if req["intake_file"] == "requests/backlog.csv":
                continue
            path = root / req["intake_file"]
            if is_image_file(path):
                continue
            parser = detect_parser(path)
            assert parser is not None, req["intake_file"]
            assert parser.parse(path).full_text.strip(), req["intake_file"]
        backlog = root / "requests" / "backlog.csv"
        assert detect_parser(backlog).parse(backlog).full_text.strip()


def test_watermark_on_every_document_and_request(ci_sets) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = _load_set(root)
        watermark_bytes = WATERMARK.encode("utf-8")
        for doc in data["docs"]:
            path = root / doc["path"]
            raw = path.read_bytes()
            if watermark_bytes in raw:
                continue
            assert doc["file_type"] in {"docx", "xlsx", "pdf"} and not doc["image_only"], doc["path"]
            parser = detect_parser(path)
            assert parser is not None and WATERMARK in parser.parse(path).full_text, doc["path"]
        for req in data["requests"]:
            if req["intake_file"] == "requests/backlog.csv":
                continue
            path = root / req["intake_file"]
            raw = path.read_bytes()
            if is_image_file(path):
                assert watermark_bytes in raw, req["intake_file"]
                continue
            assert watermark_bytes in raw, req["intake_file"]
        assert watermark_bytes in (root / "requests" / "backlog.csv").read_bytes()


def test_six_distinct_layouts_per_kind() -> None:
    for profile_name in PROFILES:
        profile = load_profile(profile_name)
        world = build_world(profile)
        for kind, count in profile["document_kinds"].items():
            assert count >= 6, (profile_name, kind)
            rendered = set()
            for variant in range(1, 7):
                content = build_content(
                    profile, world, kind, variant, date(2027, 6, 15), "June 15, 2027",
                    False, 0, rng_for(profile_name, "layout", kind),
                )
                rendered.add(blocks_to_text(content["blocks"]))
            assert len(rendered) == 6, (profile_name, kind)


def test_request_times_and_flags(ci_sets) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = _load_set(root)
        profile = load_profile(profile_name)
        start = date.fromisoformat(profile["request_window"][0])
        end = date.fromisoformat(profile["request_window"][1])
        dst_before = "-06:00" if profile_name == "big" else "-04:00"
        dst_after = "-07:00" if profile_name == "big" else "-05:00"
        flags = {
            "after_3pm": 0, "weekend": 0, "holiday": 0, "office_closed": 0,
            "office_open": 0, "fold0": 0, "fold1": 0, "before": 0, "after": 0,
        }
        for req in data["requests"]:
            stamp = datetime.fromisoformat(req["received_at"])
            assert stamp.tzinfo is not None
            assert start <= stamp.date() <= end
            fl = req["flags"]
            for key in ("after_3pm", "weekend", "holiday", "office_closed"):
                assert isinstance(fl[key], bool)
                if fl[key]:
                    flags[key] += 1
            if fl["office_closed"]:
                flags["office_closed"] += 0
            else:
                flags["office_open"] += 1
            if stamp.date() < date(2027, 11, 7):
                assert req["received_at"].endswith(dst_before), req["received_at"]
                flags["before"] += 1
            elif stamp.date() > date(2027, 11, 7):
                assert req["received_at"].endswith(dst_after), req["received_at"]
                flags["after"] += 1
            else:
                assert req["received_at"].endswith(dst_before) or req["received_at"].endswith(dst_after)
            if stamp.date() == date(2027, 11, 7) and stamp.hour == 1 and stamp.minute == 30:
                if fl["dst_repeated_hour"] == 0:
                    assert req["received_at"].endswith(dst_before)
                    flags["fold0"] += 1
                elif fl["dst_repeated_hour"] == 1:
                    assert req["received_at"].endswith(dst_after)
                    flags["fold1"] += 1
        assert flags["after_3pm"] > 0
        assert flags["weekend"] > 0
        assert flags["holiday"] > 0
        assert flags["office_closed"] > 0
        assert flags["office_open"] > 0
        assert flags["fold0"] == 1 and flags["fold1"] == 1
        assert flags["before"] > 0 and flags["after"] > 0
        backlog = [r for r in data["requests"] if r["backlog_row"] is not None]
        assert len(backlog) == profile["ci"]["backlog_count"]
        oldest_non_backlog = min(
            r["received_at"] for r in data["requests"] if r["backlog_row"] is None
        )
        assert max(r["received_at"] for r in backlog) <= oldest_non_backlog


def test_near_misses_are_outside_groups_and_reworded(ci_sets) -> None:
    for profile_name in PROFILES:
        root = ci_sets[profile_name]["first"]
        data = _load_set(root)
        req_by_id = {r["id"]: r for r in data["requests"]}
        group_by_id = {g["group_id"]: g for g in data["groups"]}
        near_misses = [r for r in data["requests"] if r["near_miss_of"]]
        assert near_misses, profile_name
        for near in near_misses:
            group = group_by_id[near["near_miss_of"]]
            assert near["id"] not in group["member_ids"]
            near_text = _request_source_text(root, near)
            for member_id in group["member_ids"]:
                member = req_by_id[member_id]
                assert member["scenario"] != "near_miss"
                member_text = _request_source_text(root, member)
                assert near["subject"] != member["subject"]
                assert near_text.replace(WATERMARK, "").strip() != member_text.replace(WATERMARK, "").strip()
        # Every repeat group has at least two members with different wording.
        for group in data["groups"]:
            assert len(group["member_ids"]) >= 2
            bodies = set()
            for member_id in group["member_ids"]:
                text = _request_source_text(root, req_by_id[member_id])
                bodies.add(text.replace(WATERMARK, "").strip())
            assert len(bodies) >= 2, group["group_id"]


def test_keyword_table_reads_agendas_and_payment_registers() -> None:
    from quality_gates_text import kinds_named_in_text
    kinds = {"document_kinds": dict.fromkeys(["council_agenda", "council_minutes", "invoice", "payment_register"], 1)}
    assert "council_agenda" in kinds_named_in_text("City Council agendas and minutes for May 2024", kinds)
    assert kinds_named_in_text("all payment registers for 2024", kinds) == {"payment_register"}


def _rows(data: dict, name: str) -> list[dict]:
    path = data["first"] / "truth" / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_kinds_outside_period_exist_and_are_not_answers(ci_sets) -> None:
    seen = 0
    for data in ci_sets.values():
        docs = {d["id"]: d for d in _rows(data, "documents")}
        for req in _rows(data, "requests"):
            for kind in req["asked_kinds_only_outside_period"]:
                seen += 1
                start, end = req["requested_period"]
                assert kind not in {docs[i]["kind"] for i in req["answer_document_ids"]}
                assert any(d["kind"] == kind and not start <= d["true_date"] <= end
                           for d in docs.values() if d["true_date"])
    assert seen


def test_quality_gates_on_ci_sets(ci_sets) -> None:
    import check_quality

    for profile_name, info in ci_sets.items():
        data = _load_set(info["first"])
        assert set(info["texts1"]) == {r["id"] for r in data["requests"]}
        ok, lines = check_quality.run_checks(info["first"], text_override=info["texts1"])
        assert ok, f"{profile_name} quality gates failed:\n" + "\n".join(lines)


def test_gate_breaks_when_truth_is_damaged(ci_sets) -> None:
    import copy

    import check_quality
    from quality_gates_extra import (
        gate_answer_truth,
        gate_duplicate_flags,
        gate_recomputed_groups,
        gate_sensitive_scan,
    )
    from world import load_profile

    info = ci_sets["small"]
    src_root = info["first"]
    data = _load_set(src_root)
    profile = load_profile("small")

    # G10: drop one member from a group's member list and keep group_id on the request.
    groups = copy.deepcopy(data["groups"])
    groups[0]["member_ids"] = groups[0]["member_ids"][:-1]
    ok, _ = gate_recomputed_groups(data["requests"], groups)
    assert not ok, "G10 must fail when a key cluster loses a member"

    # G11: remove one answer document from a planted request with a text layer.
    docs = data["docs"]
    requests = copy.deepcopy(data["requests"])
    victim = next((r for r in requests
                   if r["answers_status"] == "planted" and len(r["answer_document_ids"]) >= 2), None)
    assert victim is not None
    victim["answer_document_ids"] = victim["answer_document_ids"][1:]
    ok, _ = gate_answer_truth(src_root, docs, requests, profile)
    assert not ok, "G11 must fail when a listed answer is removed"

    # G12: remove one sensitive row that matches the scan patterns.
    sensitive = [row for row in data["sensitive"]
                 if row["sensitive"] and any(
                     token in row["text"] for token in ("SSN:", "Witness contact:", "Home address:", "Patron:"))]
    assert sensitive, "CI set needs a scan-visible sensitive row"
    ok, _ = gate_sensitive_scan(src_root, docs, [r for r in data["sensitive"] if r is not sensitive[0]])
    assert not ok, "G12 must fail when a sensitive row is removed from truth"

    # G13: change a flag on a duplicate without changing its source.
    broken_docs = copy.deepcopy(docs)
    dup = next(d for d in broken_docs if d.get("duplicate_of"))
    dup["prompt_injection"] = not bool(dup["prompt_injection"])
    ok, _ = gate_duplicate_flags(broken_docs)
    assert not ok, "G13 must fail when duplicate flags differ"

    # G16: give one request of a repeated text a different thing.
    from quality_gates_text import (
        gate_asked_kinds,
        gate_same_text,
        gate_text_clues,
        gate_verbatim_copies,
    )
    from request_meta import normalize_request_text
    from world import build_world

    texts = dict(info["texts1"])
    world = build_world(profile)
    by_norm: dict[str, list[dict]] = {}
    for req in data["requests"]:
        raw = texts.get(req["id"], "")
        if raw.strip():
            by_norm.setdefault(normalize_request_text(raw), []).append(req)
    repeated = next((v for v in by_norm.values() if len(v) >= 2), None)
    assert repeated is not None, "CI set needs repeated request text"
    requests_g16 = copy.deepcopy(data["requests"])
    victim16 = next(r for r in requests_g16 if r["id"] == repeated[0]["id"])
    victim16["thing"] = "a different thing"
    ok, _ = gate_same_text(requests_g16, texts)
    assert not ok, "G16 must fail when one copy has different truth"

    # G17: break a thing clue so it is not in the text.
    requests_g17 = copy.deepcopy(data["requests"])
    victim17 = next(r for r in requests_g17 if r.get("clear")
                    and isinstance(r.get("text_clues"), dict)
                    and r["text_clues"].get("thing"))
    victim17["text_clues"] = {"thing": "not in this request text",
                              "period": victim17["text_clues"].get("period")}
    ok, _ = gate_text_clues(requests_g17, world, profile, texts)
    assert not ok, "G17 must fail when a clue is not word for word in the text"

    # G18: point a verbatim link forward.
    requests_g18 = copy.deepcopy(data["requests"])
    reqs_sorted = sorted(requests_g18, key=lambda r: r["id"])
    reqs_sorted[0]["verbatim_copy_of"] = reqs_sorted[-1]["id"]
    ok, _ = gate_verbatim_copies(requests_g18, texts)
    assert not ok, "G18 must fail on a forward verbatim link"

    # G19: remove the answers of a request whose text names a held kind.
    requests_g19 = copy.deepcopy(data["requests"])
    victim19 = None
    for req in requests_g19:
        if not req.get("clear") or req.get("answer_document_ids") == []:
            continue
        trial = copy.deepcopy(requests_g19)
        target = next(r for r in trial if r["id"] == req["id"])
        target["answer_document_ids"] = []
        target["answers_status"] = "not_held"
        ok, _ = gate_asked_kinds(src_root, trial, docs, data["groups"], world, profile, texts)
        if not ok:
            victim19 = target
            break
    assert victim19 is not None, "G19 must fail when asked documents are missing"
    groups_g19 = copy.deepcopy(data["groups"])
    same_req = next((g for g in groups_g19 if g.get("relation") == "same_request"
                     and len(g["member_ids"]) >= 2), None)
    assert same_req is not None
    requests_g19b = copy.deepcopy(data["requests"])
    member = next(r for r in requests_g19b if r["id"] == same_req["member_ids"][0])
    member["answer_document_ids"] = []
    ok, _ = gate_asked_kinds(src_root, requests_g19b, docs, groups_g19, world, profile, texts)
    assert not ok, "G19 must fail when a same_request group has two answer lists"

    # G4/G5 (masked paragraphs) and the remaining gates run through run_checks.
    assert check_quality.run_checks(src_root, text_override=info["texts1"])[0]

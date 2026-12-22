# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Write the truth files, rules and the root SHA-256 manifest."""

from __future__ import annotations

from pathlib import Path

from common import write_json, write_jsonl, write_manifest

CHECK_DATE = "2026-12-22"


def write_truth(
    out: Path,
    profile: dict,
    world: dict,
    doc_rows: list[dict],
    sensitive_rows: list[dict],
    request_rows: list[dict],
    group_rows: list[dict],
) -> str:
    truth = out / "truth"
    write_jsonl(truth / "documents.jsonl", sorted(doc_rows, key=lambda r: r["id"]))
    write_jsonl(
        truth / "sensitive.jsonl",
        sorted(sensitive_rows, key=lambda r: (r["document_id"], r["category"], r["text"])),
    )
    write_jsonl(truth / "requests.jsonl", sorted(request_rows, key=lambda r: r["id"]))
    write_jsonl(truth / "groups.jsonl", sorted(group_rows, key=lambda r: r["group_id"]))
    write_json(truth / "world.json", world)
    rules = {
        "state": profile["state"],
        "checked": CHECK_DATE,
        "rules": [
            {
                "fact": rule["fact"],
                "citation": rule["citation"],
                "checked": CHECK_DATE,
            }
            for rule in profile["rules"]
        ],
    }
    write_json(truth / "rules.json", rules)
    return write_manifest(out)

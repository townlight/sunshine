# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Shared loaders for clerk flood tests."""

from __future__ import annotations

import json
from pathlib import Path

from townlight_core.ingest.parsers import detect_parser, is_image_file


def _load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _load_set(root: Path) -> dict:
    return {
        "docs": _load_jsonl(root / "truth" / "documents.jsonl"),
        "sensitive": _load_jsonl(root / "truth" / "sensitive.jsonl"),
        "requests": _load_jsonl(root / "truth" / "requests.jsonl"),
        "groups": _load_jsonl(root / "truth" / "groups.jsonl"),
        "world": json.loads((root / "truth" / "world.json").read_text(encoding="utf-8")),
        "rules": json.loads((root / "truth" / "rules.json").read_text(encoding="utf-8")),
    }


def _text_of_document(root: Path, doc: dict) -> str:
    path = root / doc["path"]
    if doc["malformed"]:
        return path.read_text(encoding="utf-8", errors="replace")
    parser = detect_parser(path)
    return parser.parse(path).full_text


def _request_source_text(root: Path, request: dict) -> str:
    if request["intake_file"] == "requests/backlog.csv":
        rows = (root / "requests" / "backlog.csv").read_text(encoding="utf-8").splitlines()
        idx = (request.get("backlog_row") or 0) + 1
        return rows[idx] if 0 <= idx < len(rows) else ""
    path = root / request["intake_file"]
    if is_image_file(path):
        return path.name
    return path.read_text(encoding="utf-8", errors="replace")



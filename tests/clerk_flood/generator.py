# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Build made-up clerk flood test data for Townlight Records.

Usage:
    python tests/clerk_flood/generator.py --profile big|small --set full|ci --out <dir>

* full: the full count of documents and requests. Never committed.
* ci:   a small committed set under tests/clerk_flood/fixture_ci/{big,small}.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from documents import build_documents
from requests import build_requests
from truth import write_truth
from world import build_world, load_profile


def _tree_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def build(profile_name: str, set_name: str, out: Path) -> dict:
    if set_name not in {"full", "ci"}:
        raise ValueError(f"unknown set: {set_name}")
    profile = load_profile(profile_name)
    if set_name == "ci":
        if profile["ci"]["documents_total"] > 60 or profile["ci"]["requests_total"] > 80:
            raise ValueError("ci counts exceed the ci limits")
        if sum(profile["ci"]["scenario_counts"].values()) != profile["ci"]["requests_total"]:
            raise ValueError("ci scenario counts do not sum to ci requests_total")
    else:
        if sum(profile["document_kinds"].values()) != profile["documents_total"]:
            raise ValueError("document kind counts do not sum to documents_total")
        if sum(profile["scenario_counts"].values()) != profile["requests_total"]:
            raise ValueError("scenario counts do not sum to requests_total")
    started = time.perf_counter()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    world = build_world(profile)
    doc_rows, sensitive_rows = build_documents(profile, set_name, world, out)
    request_rows, group_rows, _senders = build_requests(profile, set_name, world, doc_rows, out)
    manifest_sha = write_truth(out, profile, world, doc_rows, sensitive_rows, request_rows, group_rows)
    seconds = round(time.perf_counter() - started, 2)
    return {
        "profile": profile_name,
        "set": set_name,
        "documents": len(doc_rows),
        "requests": len(request_rows),
        "bytes": _tree_bytes(out),
        "seconds": seconds,
        "manifest_sha256": manifest_sha,
    }


def _update_full_manifests(path: Path, stats: dict) -> None:
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {}
    data[stats["profile"]] = {
        "documents": stats["documents"],
        "requests": stats["requests"],
        "manifest_sha256": stats["manifest_sha256"],
    }
    ordered = {key: data[key] for key in sorted(data)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ordered, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, choices=["big", "small"])
    parser.add_argument("--set", dest="set_name", required=True, choices=["full", "ci"])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--full-manifests", type=Path, default=None,
                        help="also record this full set's manifest hash in a JSON file")
    args = parser.parse_args(argv)
    stats = build(args.profile, args.set_name, args.out)
    if args.full_manifests and args.set_name == "full":
        _update_full_manifests(args.full_manifests, stats)
    print(
        f"{stats['profile']} {stats['set']} documents={stats['documents']} "
        f"requests={stats['requests']} bytes={stats['bytes']} "
        f"seconds={stats['seconds']} manifest={stats['manifest_sha256']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

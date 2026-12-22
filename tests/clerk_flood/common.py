# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Shared deterministic helpers for the clerk flood fixture generator."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SEED = 20261222
WATERMARK = "TOWNLIGHT SYNTHETIC TEST DATA \u2014 NOT A REAL MUNICIPAL RECORD"
FIXED_DT = datetime(2027, 1, 1, 0, 0, 0)
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
IMAGE_TYPES = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff"})
TEXT_TYPES = frozenset(
    {".txt", ".html", ".htm", ".eml", ".json", ".csv"}
)

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")


def rng_for(*parts: object) -> random.Random:
    """Return a deterministic Random seeded from the given parts."""
    key = "|".join(str(p) for p in parts).encode("utf-8")
    seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
    return random.Random(seed)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def json_text(obj: object, *, indent: int | None = 2) -> str:
    if indent is None:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False)
    return json.dumps(obj, indent=indent, sort_keys=True, ensure_ascii=False) + "\n"


def write_json(path: Path, obj: object, *, indent: int | None = 2) -> None:
    write_text(path, json_text(obj, indent=indent))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False))
            handle.write("\n")


def csv_text(rows: list[list[str]]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def normalize_zip_bytes(data: bytes) -> bytes:
    """Rewrite a zip archive with fixed timestamps and attributes."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data), "r") as zin:
        names = zin.namelist()
        contents = [zin.read(name) for name in names]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
        for name, content in zip(names, contents):
            info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o600 << 16
            info.create_system = 0
            info.create_version = 20
            info.extract_version = 20
            zout.writestr(info, content)
    return out.getvalue()


def normalize_zip_file(path: Path) -> None:
    path.write_bytes(normalize_zip_bytes(path.read_bytes()))


def manifest_text(root: Path) -> tuple[str, str]:
    """Return (manifest text, sha256 of manifest text) for every file under root."""
    entries = []
    files = [p for p in root.rglob("*") if p.is_file()]
    files.sort(key=lambda p: p.relative_to(root).as_posix())
    for path in files:
        rel = path.relative_to(root).as_posix()
        if rel == "MANIFEST.sha256":
            continue
        digest = sha256_file(path)
        entries.append(f"{digest}  {rel}")
    text = "\n".join(entries) + "\n"
    return text, sha256_bytes(text.encode("utf-8"))


def write_manifest(root: Path) -> str:
    text, digest = manifest_text(root)
    write_text(root / "MANIFEST.sha256", text)
    return digest


def wrap_text(text: str, width: int) -> list[str]:
    """Wrap text on spaces, preserving explicit newlines."""
    lines: list[str] = []
    for raw in text.split("\n"):
        words = raw.split(" ")
        current = ""
        for word in words:
            if not current:
                current = word
            elif len(current) + 1 + len(word) <= width:
                current = current + " " + word
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [""]


def slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text.strip().lower())
    return slug.strip("-") or "record"


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def date_str(value: date, style: str = "iso") -> str:
    if style == "iso":
        return value.isoformat()
    if style == "us":
        return value.strftime("%m/%d/%Y")
    if style == "us_dash":
        return f"{value.month}-{value.day}-{value.year}"
    if style == "long":
        months = (
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        )
        return f"{months[value.month - 1]} {value.day}, {value.year}"
    if style == "abbr":
        return value.strftime("%d %b %Y")
    if style == "compact":
        return value.strftime("%Y%m%d")
    raise ValueError(f"unknown date style: {style}")


def local_zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def to_iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def add_days(d: date, days: int) -> date:
    return d + timedelta(days=days)


def iso_dt_in_window(start: date, end: date, rng: random.Random) -> date:
    span = (end - start).days
    return start + timedelta(days=rng.randrange(span + 1))


def fixed_email(name: str, domain: str) -> str:
    return f"{name}@{domain}"


def split_name(full_name: str) -> tuple[str, str]:
    parts = full_name.split()
    if len(parts) == 1:
        return parts[0], parts[0]
    return parts[0], parts[-1]


def sender_email(full_name: str, domain: str = "example.com") -> str:
    first, last = split_name(full_name)
    clean_first = re.sub(r"[^a-z]", "", first.lower()) or "person"
    clean_last = re.sub(r"[^a-z]", "", last.lower()) or "name"
    return f"{clean_first}.{clean_last}@{domain}"

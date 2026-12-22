# SPDX-License-Identifier: Apache-2.0
# Copyright (c) The CivicSuite Authors
"""Text extraction, masking and truth helpers for the quality gates."""

from __future__ import annotations

import csv
import html
import json
import re
import statistics
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

WATERMARK = "TOWNLIGHT SYNTHETIC TEST DATA \u2014 NOT A REAL MUNICIPAL RECORD"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def _load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _unescape_pdf(raw: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            if nxt in "()\\":
                out.append(nxt)
                i += 2
                continue
            if nxt.isdigit():
                j = i + 1
                while j < len(raw) and j < i + 4 and raw[j].isdigit():
                    j += 1
                out.append(chr(int(raw[i + 1:j], 8)))
                i = j
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_simple_pdf(path: Path) -> str | None:
    data = path.read_bytes()
    if not data.startswith(b"%PDF-1.4") or b"/DCTDecode" in data:
        return None
    text = data.decode("latin-1")
    chunks = re.findall(r"stream\r?\n(.*?)endstream", text, re.DOTALL)
    if not chunks:
        return None
    lines_out: list[str] = []
    page_texts: list[list[tuple[float, str]]] = []
    for chunk in chunks:
        if "BT" not in chunk:
            continue
        entries: list[tuple[float, str]] = []
        for match in re.finditer(
            r"/(F\d+)\s+([\d.]+)\s+Tf\s+1 0 0 1\s+([\d.]+)\s+([\d.]+)\s+Tm\s+\((.*?)\)\s*Tj",
            chunk, re.DOTALL,
        ):
            y = float(match.group(4))
            raw = _unescape_pdf(match.group(5))
            entries.append((y, raw))
        if entries:
            page_texts.append(entries)
    if not page_texts:
        return None
    for entries in page_texts:
        prev_y: float | None = None
        for y, raw in entries:
            if prev_y is not None and (prev_y - y) > 15.8:
                lines_out.append("")
            lines_out.append(raw)
            prev_y = y
        lines_out.append("")
    return "\n".join(lines_out)


def _extract_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    para_re = re.compile(r"<w:p\b.*?</w:p>", re.DOTALL)
    text_re = re.compile(r"<w:t\b[^>]*>(.*?)</w:t>", re.DOTALL)
    blocks: list[str] = []
    for para in para_re.findall(xml):
        text = html.unescape("".join(text_re.findall(para)))
        blocks.append(text)
    return "\n\n".join(blocks)


def _extract_xlsx(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            xml = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
            for si in re.findall(r"<si\b.*?</si>", xml, re.DOTALL):
                parts = re.findall(r"<t\b[^>]*>(.*?)</t>", si, re.DOTALL)
                shared.append(html.unescape("".join(parts)))
        lines: list[str] = []
        for name in sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
            xml = zf.read(name).decode("utf-8", errors="replace")
            for row in re.findall(r"<row\b.*?</row>", xml, re.DOTALL):
                cells: list[str] = []
                for attrs, body in re.findall(r"<c\b([^>]*)>(.*?)</c>", row, re.DOTALL):
                    value = re.search(r"<v>(.*?)</v>", body, re.DOTALL)
                    inline = re.search(r"<is\b.*?<t\b[^>]*>(.*?)</t>", body, re.DOTALL)
                    if 't="s"' in attrs and value:
                        idx = int(value.group(1))
                        cells.append(shared[idx] if idx < len(shared) else "")
                    elif inline:
                        cells.append(html.unescape(inline.group(1)))
                    elif value:
                        cells.append(html.unescape(value.group(1)))
                if any(c.strip() for c in cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines)


def _extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        simple = _extract_simple_pdf(path)
        if simple is not None:
            return simple
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n\n".join(page.extract_text() or "" for page in pdf.pages)
    if suffix == ".docx":
        return _extract_docx(path)
    if suffix == ".xlsx":
        return _extract_xlsx(path)
    if suffix in {".txt", ".csv", ".json"}:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix in {".html", ".htm"}:
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
        raw = re.sub(r"</(p|div|h\d|li|tr|table)>", "\n\n", raw, flags=re.IGNORECASE)
        raw = re.sub(r"<[^>]+>", " ", raw)
        return html.unescape(raw)
    if suffix == ".eml":
        return _eml_body(path.read_text(encoding="utf-8", errors="replace"))
    return ""


def _eml_body(raw: str) -> str:
    if "Content-Type: multipart" in raw:
        marker = raw.find("Content-Transfer-Encoding: 8bit")
        if marker != -1:
            rest = raw[marker:]
            end = rest.find("--=_tl_boundary_")
            if end != -1:
                raw = rest[:end]
    if "\n\n" in raw:
        raw = raw.split("\n\n", 1)[1]
    elif "\r\n\r\n" in raw:
        raw = raw.split("\r\n\r\n", 1)[1]
    return raw


def _strip_watermark(text: str) -> str:
    lines = [line for line in text.splitlines() if WATERMARK not in line]
    return "\n".join(lines)


def _doc_text(root: Path, doc: dict, cache: dict) -> str:
    did = doc["id"]
    if did in cache:
        return cache[did]
    path = root / doc["path"]
    if doc.get("image_only") or doc.get("empty") or doc.get("malformed") or path.suffix.lower() in IMAGE_EXTS:
        cache[did] = ""
    else:
        try:
            cache[did] = _extract_text(path)
        except Exception:  # noqa: BLE001
            cache[did] = ""
    return cache[did]


_BACKLOG_CACHE: dict[str, list[list[str]]] = {}


def _backlog_body(root: Path, row_number: int) -> str:
    key = str(root)
    if key not in _BACKLOG_CACHE:
        with (root / "requests" / "backlog.csv").open("r", encoding="utf-8", newline="") as handle:
            _BACKLOG_CACHE[key] = list(csv.reader(handle))
    rows = _BACKLOG_CACHE[key]
    idx = (row_number or 0) + 1
    if 0 <= idx < len(rows) and len(rows[idx]) >= 4:
        return rows[idx][3]
    return ""


def _request_body(root: Path, req: dict) -> str:
    intake = req["intake_file"]
    if intake == "requests/backlog.csv":
        return _strip_signature(_backlog_body(root, req.get("backlog_row") or 0))
    path = root / intake
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTS:
        return ""
    raw = path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".json":
        try:
            return str(json.loads(raw).get("request", ""))
        except json.JSONDecodeError:
            return ""
    if suffix == ".eml":
        body = _eml_body(raw)
    elif suffix == ".txt":
        parts = raw.split("\n\n")
        body = "\n\n".join(parts[1:]) if len(parts) > 1 else raw
    else:
        body = raw
    body = _strip_watermark(body)
    return _strip_signature(body)


def _strip_signature(body: str) -> str:
    lines = body.splitlines()
    # Drop a short trailing signature after common closings.
    for idx in range(max(0, len(lines) - 6), len(lines)):
        low = lines[idx].strip().lower()
        if low in {"thanks,", "thank you,", "sincerely,", "regards,", "best,", "--", "-- "}:
            lines = lines[:idx]
            break
    text = "\n".join(lines).strip()
    text = re.sub(r"\s*--\s*\n.*\Z", "", text, flags=re.DOTALL)
    return text.strip()


def _world_tokens(world: dict) -> list[str]:
    tokens: set[str] = set()
    for item in world.get("addresses", []):
        for key in ("address", "parcel", "owner"):
            if item.get(key):
                tokens.add(str(item[key]))
                if key == "address":
                    tokens.add(str(item[key]).split(" ", 1)[-1])
    for key in ("streets",):
        for value in world.get(key, []):
            tokens.add(str(value))
    for item in world.get("projects", []):
        for key in ("name", "street", "id"):
            if item.get(key):
                tokens.add(str(item[key]))
    for item in world.get("vendors", []):
        for key in ("name", "contact", "id"):
            if item.get(key):
                tokens.add(str(item[key]))
    for item in world.get("staff", []) + world.get("council_members", []):
        if isinstance(item, dict):
            for key in ("name", "email", "phone"):
                if item.get(key):
                    tokens.add(str(item[key]))
        else:
            tokens.add(str(item))
    for item in world.get("departments", {}).values():
        for key in ("name", "email", "phone", "officer"):
            if item.get(key):
                tokens.add(str(item[key]))
    town = world.get("town", {})
    for key in ("name", "short_name", "domain"):
        if town.get(key):
            tokens.add(str(town[key]))
    for pool in world.get("pools", {}).values():
        for value in pool or []:
            tokens.add(str(value))
    tokens.update(str(x) for x in world.get("org_names", []))
    tokens.update(str(x) for x in world.get("first_names", []))
    tokens.update(str(x) for x in world.get("last_names", []))
    deduped = {}
    for token in tokens:
        if len(token) >= 3 and token.lower() not in deduped:
            deduped[token.lower()] = token
    return sorted(deduped.values(), key=lambda s: (-len(s), s))


def _build_masker(world: dict):
    tokens = _world_tokens(world)
    multi = sorted({t for t in tokens if " " in t}, key=lambda s: (-len(s), s))
    single = {t.lower() for t in tokens if " " not in t}
    multi_re = re.compile("|".join(re.escape(t) for t in multi), re.IGNORECASE) if multi else None
    word_re = re.compile(r"[A-Za-z0-9]+(?:[-.'/][A-Za-z0-9]+)*")
    period_re = re.compile(
        r"\b(?:the\s+)?(?:first|second)\s+half\s+of\s+\d{4}\b"
        r"|\b(?:the\s+)?month\s+of\s+[a-z]+\s+\d{4}\b"
        r"|\b[a-z]+\s+(?:through|to|-)\s+[a-z]+\s+\d{4}\b"
        r"|\bcalendar\s+year\s+\d{4}\b"
        r"|\b(?:the\s+)?year\s+\d{4}\b"
        r"|\b(?:19|20)\d{2}\s*(?:through|to|-)\s*(?:19|20)\d{2}\b",
        re.IGNORECASE,
    )
    date_re = re.compile(
        r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)"
        r"(?:\s+\d{1,2})?(?:,?\s+\d{4})?\b"
        r"|\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b"
        r"|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\w*\s+\d{4}\b"
        r"|\b(?:19|20)\d{2}\b",
        re.IGNORECASE,
    )
    num_re = re.compile(r"\b\d[\d,.]*\b")
    email_re = re.compile(r"\b[\w.+-]+@[\w.-]+\b")
    phone_re = re.compile(r"\b\d{3}-\d{3}-\d{4}\b")

    def mask(text: str) -> str:
        text = text.replace(WATERMARK, " ")
        text = email_re.sub("<EMAIL>", text)
        text = phone_re.sub("<NUM>", text)
        text = period_re.sub("<DATE>", text)
        if multi_re is not None:
            text = multi_re.sub("<NAME>", text)
        if single:
            text = word_re.sub(lambda m: "<NAME>" if m.group(0).lower() in single else m.group(0), text)
        text = date_re.sub("<DATE>", text)
        text = num_re.sub("<NUM>", text)
        return re.sub(r"\s+", " ", text).strip().lower()

    return mask


def _slot_normalize(text: str, mask) -> str:
    return mask(text)


def _tokens_for_ngrams(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


def _office_open(profile: dict, aware: datetime) -> bool:
    if aware.date().isoformat() in set(profile.get("holidays", [])):
        return False
    office = profile["office_hours"]
    minutes = aware.hour * 60 + aware.minute
    if "open" in office:
        for window in office["open"]:
            if aware.weekday() == window["weekday"]:
                start_h, start_m = (int(x) for x in window["start"].split(":"))
                end_h, end_m = (int(x) for x in window["end"].split(":"))
                if start_h * 60 + start_m <= minutes < end_h * 60 + end_m:
                    return True
        return False
    if aware.weekday() not in office["days"]:
        return False
    start_h = int(office["start"].split(":")[0])
    end_h = int(office["end"].split(":")[0])
    return start_h <= aware.hour < end_h


MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _period_end_from_text(text: str) -> date | None:
    low = text.lower()
    ends: list[date] = []
    for match in re.finditer(
        r"(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"\s+(\d{4})\s*(?:through|to|until|thru|-|\u2013)\s*"
        r"(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"\s+(\d{4})", low,
    ):
        month = MONTHS[match.group(3)]
        year = int(match.group(4))
        next_month = date(year + (month == 12), (month % 12) + 1, 1)
        ends.append(next_month - timedelta(days=1))
    for match in re.finditer(r"\b(?:in|for|of|from|during)\s+(\d{4})\b", low):
        year = int(match.group(1))
        ends.append(date(year, 12, 31))
    for match in re.finditer(r"\b(\d{4})\s*(?:through|to|until|-|\u2013)\s*(\d{4})\b", low):
        ends.append(date(int(match.group(2)), 12, 31))
    if not ends:
        return None
    return max(ends)


def _entity_starts(world: dict) -> dict[str, date]:
    starts: dict[str, date] = {}

    def put(key: object, value: object) -> None:
        if not key or not value:
            return
        try:
            if isinstance(value, str) and len(value) == 10 and value[4] == "-":
                starts[str(key)] = date.fromisoformat(value)
        except ValueError:
            pass

    for item in world.get("permits", []):
        put(item.get("number"), item.get("opened") or item.get("start") or item.get("date"))
    for item in world.get("cases", []):
        put(item.get("number"), item.get("opened") or item.get("start") or item.get("date"))
    for item in world.get("projects", []):
        start = item.get("start") or item.get("started")
        if not start:
            match = re.search(r"(19|20)\d{2}", str(item.get("id", "")))
            if match:
                start = f"{match.group(0)}-01-01"
        if start:
            put(item.get("name"), start)
            put(item.get("id"), start)
    for item in world.get("purchase_orders", []):
        put(item.get("number"), item.get("issued") or item.get("start"))
    for item in world.get("invoices", []):
        put(item.get("number"), item.get("date") or item.get("issued") or item.get("start"))
    for item in world.get("contracts", []):
        put(item.get("number"), item.get("start") or item.get("signed") or item.get("date"))
    for item in world.get("bids", []):
        put(item.get("number"), item.get("start") or item.get("due"))
    return starts


def _answer_variants(docs_by_id: dict[str, dict]) -> dict[str, list[str]]:
    children: dict[str, list[str]] = defaultdict(list)
    for doc in docs_by_id.values():
        if doc.get("duplicate_of"):
            children[doc["duplicate_of"]].append(doc["id"])
        if doc.get("version_of"):
            children[doc["version_of"]].append(doc["id"])
    result: dict[str, list[str]] = {}
    for did in docs_by_id:
        seen: set[str] = set()
        stack = list(children.get(did, []))
        while stack:
            child = stack.pop()
            if child in seen:
                continue
            seen.add(child)
            stack.extend(children.get(child, []))
        if seen:
            result[did] = sorted(seen)
    return result



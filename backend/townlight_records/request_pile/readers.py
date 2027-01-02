"""Read request files into rows. No database, no network, no AI model."""
import csv
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_ROWS = 5000
MAX_XLSX_UNPACKED = 200 * 1024 * 1024
MAX_XLSX_ENTRIES = 10000
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
READ_AS_SCAN = IMAGE_EXTENSIONS | {".pdf"}
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4,
    "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8,
    "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}
FIELD_ALIASES = {
    "received_at": "received", "received": "received", "date_received": "received",
    "date": "received", "sender_name": "name", "name": "name", "requester": "name",
    "sender_email": "email", "email": "email", "e-mail": "email", "sender_phone": "phone",
    "phone": "phone", "telephone": "phone", "contact": "contact",
    "request_text": "request", "request": "request", "description": "request",
    "notes": "notes", "note": "notes", "message_id": "message_id",
}
COLUMN_SYNONYMS = {
    "received": {"date received", "received", "received date", "received at", "date",
                 "date/time", "date time", "submitted", "date submitted", "submitted date",
                 "date of request", "request date", "received on", "date in"},
    "name": {"name", "requester", "requester name", "from", "sender", "full name",
             "contact name", "requestor", "requestor name", "person"},
    "email": {"email", "e-mail", "email address", "requester email", "e-mail address"},
    "phone": {"phone", "phone number", "telephone", "tel", "requester phone",
              "telephone number"},
    "contact": {"contact", "contact info", "contact information", "contact details"},
    "request": {"request", "description", "records requested", "request text",
                "request details", "details", "summary", "records sought",
                "what are you requesting", "text", "requested", "public records request"},
    "notes": {"notes", "note", "comments", "remarks", "how received", "source"},
    "message_id": {"message id", "message-id", "email id", "messageid"},
}
@dataclass
class ReadRow:
    position: int
    sender_name: str | None = None
    sender_email: str | None = None
    sender_phone: str | None = None
    received_at: datetime | None = None
    received_text: str | None = None
    request_text: str = ""
    message_id: str | None = None
    # The emails that this one answers, and the request numbers in its subject.
    answers_to: list[str] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    attachment_names: list[str] = field(default_factory=list)
    source_hash: str = ""
    problem: str | None = None
    notice: str | None = None
    needs_reading: bool = False
    guessed: bool = False
    no_time: bool = False
    received_source: str | None = None
    original_bytes: bytes | None = field(default=None, repr=False)
@dataclass
class FileReading:
    name: str
    rows: list[ReadRow] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)
    problem: str | None = None
@dataclass
class ParsedDate:
    value: datetime | None = None
    guessed: bool = False
    no_time: bool = False
    needs_year: bool = False
    error: str | None = None
def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")
def _year4(text: str) -> int:
    value = int(text)
    return 2000 + value if value < 100 else value
def _time_parts(text: str) -> tuple[int | None, int, bool]:
    match = re.search(
        r"(?i)(?:\s+(?:at\s+)?)(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*([ap])\.?m\.?)?\s*$", text
    )
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        meridiem = (match.group(3) or "").lower()
        if meridiem and hour == 12:
            hour = 0
        if meridiem == "p":
            hour += 12
        if hour > 23 or minute > 59:
            return None, 0, True
        return hour, minute, False
    match = re.search(r"\s+(?:at\s+)?(\d{1,2})\s*([ap])\.?m\.?\s*$", text, re.IGNORECASE)
    if match:
        hour = int(match.group(1))
        if hour == 12:
            hour = 0
        if match.group(2).lower() == "p":
            hour += 12
        return (None, 0, True) if hour > 23 else (hour, 0, False)
    return 12, 0, True
def _finish(year: int, month: int, day: int, rest: str, tz: ZoneInfo,
            *, guessed: bool) -> ParsedDate:
    hour, minute, no_time = _time_parts(re.sub(r"[Tt](?=\d{1,2}:)", " ", rest))
    if hour is None:
        return ParsedDate(error="The received time is not valid.")
    try:
        value = datetime(year, month, day, hour, minute, tzinfo=tz)
    except ValueError:
        return ParsedDate(error="The received date is not a real calendar day.")
    return ParsedDate(value=value, guessed=guessed, no_time=no_time)
def parse_date_text(raw: str | None, *, timezone: str,
                    fallback_year: int | None = None) -> ParsedDate:
    """Read a date the way people write it. Month first for numbers."""
    text = (raw or "").strip()
    if not text:
        return ParsedDate(error="The received date is empty.")
    tz = _zone(timezone)
    bad_read = "The received date could not be read."
    bad_day = "The received date is not a real calendar day."
    iso = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(.*)$", text)
    if iso and (not iso.group(4) or re.match(r"^[\sTt]", iso.group(4))):
        return _finish(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)), iso.group(4),
                       tz, guessed=False)
    numeric = re.match(r"^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(.*)$", text)
    if numeric:
        a, b, year_text, rest = int(numeric.group(1)), int(numeric.group(2)), \
            numeric.group(3), numeric.group(4)
        if rest.strip() and not re.match(r"^\s+\d", rest):
            return ParsedDate(error=bad_read)
        month, day = (b, a) if a > 12 and b <= 12 else (a, b)
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            return ParsedDate(error=bad_day)
        if year_text:
            return _finish(_year4(year_text), month, day, rest, tz, guessed=False)
        if fallback_year is None:
            return ParsedDate(needs_year=True)
        return _finish(fallback_year, month, day, rest, tz, guessed=True)
    day_month = re.match(
        r"^(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]+)\.?,?[\s-]+(\d{2,4})(.*)$", text
    )
    month_day = re.match(
        r"^([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{2,4})(.*)$", text
    )
    if day_month or month_day:
        if day_month:
            day_text, month_name, year_text, rest = day_month.groups()
        else:
            month_name, day_text, year_text, rest = month_day.groups()
        month = MONTHS.get(month_name.lower())
        if month is None:
            return ParsedDate(error=bad_read)
        return _finish(_year4(year_text), month, int(day_text), rest, tz, guessed=False)
    return ParsedDate(error=bad_read)
def _parse_cell(raw_cell, *, timezone: str) -> tuple[ParsedDate, str]:
    tz = _zone(timezone)
    if isinstance(raw_cell, datetime):
        return ParsedDate(value=raw_cell if raw_cell.tzinfo else raw_cell.replace(tzinfo=tz).astimezone(tz),
                          no_time=False), raw_cell.isoformat(sep=" ")
    if isinstance(raw_cell, date):
        value = datetime(raw_cell.year, raw_cell.month, raw_cell.day, 12, 0, tzinfo=tz)
        return ParsedDate(value=value, no_time=True), raw_cell.isoformat()
    text = "" if raw_cell is None else str(raw_cell)
    return parse_date_text(text, timezone=timezone), text
def _problem_row(position: int, problem: str, data: bytes, *,
                 needs_reading: bool = False) -> ReadRow:
    row = ReadRow(position=position, problem=problem, request_text="",
                  needs_reading=needs_reading, original_bytes=data if needs_reading else None)
    row.source_hash = _row_hash(data, row, include_file=True)
    return row
def _cut_notice(text: str) -> str | None:
    t = (text or "").rstrip()
    return "The request text looks cut off." if len(t) >= 30 and t[-1].isalnum() else None
def _join_notice(a: str | None, b: str | None) -> str | None:
    return f"{a} {b}" if a and b else (a or b)
def _failed(name: str, data: bytes, message: str) -> FileReading:
    return FileReading(name=name, rows=[_problem_row(1, message, data)], problem=message)
def _row_hash(data: bytes, row: ReadRow, *, include_file: bool = False) -> str:
    """Identity of a row: its own content as written, not file, place or notice."""
    parts = [row.sender_name or "", row.sender_email or "", row.sender_phone or "",
             row.received_text or "", row.request_text, row.message_id or ""]
    payload = "\x1f".join(parts).encode("utf-8", "surrogatepass")
    if include_file:
        payload = hashlib.sha256(data).digest() + b"\x1e" + payload
    return hashlib.sha256(payload).hexdigest()
def _clean_text(value: str | None) -> str | None:
    return None if value is None else (value.replace("\x00", "").strip() or None)
def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")
def _part_text(part) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        content = part.get_payload()
        return content if isinstance(content, str) else ""
    for encoding in (part.get_content_charset(), "utf-8", "cp1252", "latin-1"):
        if not encoding:
            continue
        try:
            return payload.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return payload.decode("utf-8", errors="replace")
def html_to_text(html: str) -> str:
    """Turn HTML into plain text. Drops scripts and remote content."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "head", "iframe", "object", "embed",
                     "img", "link", "meta", "svg", "canvas"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for block in soup.find_all(["p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                                "blockquote", "pre", "table", "section", "article"]):
        block.insert_after("\n")
    lines: list[str] = []
    blank = 0
    for line in (raw.rstrip() for raw in soup.get_text().splitlines()):
        if line.strip():
            blank = 0
            lines.append(line)
        else:
            blank += 1
            if blank <= 2:
                lines.append("")
    return "\n".join(lines).strip()
def _collect_parts(part, plain: list[str], html: list[str],
                   attachments: list[tuple[str, bool, str, str]]):
    if part.is_multipart():
        for child in part.get_payload():
            _collect_parts(child, plain, html, attachments)
        return
    filename = part.get_filename()
    if part.get_content_disposition() == "attachment" or filename:
        display = (filename or "unnamed attachment").strip()
        content_type = (part.get_content_type() or "").lower()
        content_id = str(part.get("Content-ID", "") or "").strip().strip("<>")
        is_scan = content_type.startswith("image/") or content_type == "application/pdf"
        if not is_scan and filename:
            is_scan = Path(filename).suffix.lower() in READ_AS_SCAN
        attachments.append((display, is_scan, content_type, content_id))
        return
    content_type = (part.get_content_type() or "").lower()
    if content_type == "text/plain":
        plain.append(_part_text(part))
    elif content_type == "text/html":
        html.append(_part_text(part))


def _body_attachment_names(html: list[str], attachments: list[tuple[str, bool, str, str]]):
    """Drop small body pictures a Content-ID ties to the HTML (a signature image)."""
    referenced: set[str] = set()
    for text in html:
        for match in re.finditer(r"cid:([^\"'<>\s)]+)", text, re.IGNORECASE):
            referenced.add(unquote(match.group(1)).strip("<>").lower())
    real: list[tuple[str, bool]] = []
    for display, is_scan, content_type, content_id in attachments:
        if (content_type.startswith("image/") and content_id
                and content_id.lower() in referenced):
            continue
        real.append((display, is_scan))
    return real
def _parse_email_date(value: str, tz: ZoneInfo) -> tuple[datetime | None, str]:
    text = " ".join((value or "").split())
    if not text:
        return None, ""
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        match = re.search(
            r"(\d{1,2}\s+[A-Za-z]{3}\s+\d{2,4}\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[+-]\d{4})?)",
            text,
        )
        if match:
            try:
                parsed = parsedate_to_datetime(match.group(1))
            except (TypeError, ValueError, IndexError):
                parsed = None
    if parsed is None:
        return None, text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed, text
def _read_eml(name: str, data: bytes, timezone: str) -> FileReading:
    tz = _zone(timezone)
    failed = "This email file could not be read."
    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
    except Exception:  # noqa: BLE001
        row = _problem_row(1, failed, data)
        return FileReading(name=name, rows=[row], problem=row.problem)
    if not message.keys():
        row = _problem_row(1, failed, data)
        return FileReading(name=name, rows=[row], problem=row.problem)
    sender_name, sender_email = parseaddr(str(message.get("From", "") or ""))
    message_id = _clean_text(str(message.get("Message-ID", "") or "") or None)
    received_at, received_text, received_source = None, None, None
    received_headers = message.get_all("Received") or []
    if received_headers:
        top = str(received_headers[0])
        date_part = top.rsplit(";", 1)[1] if ";" in top else top
        received_at, raw = _parse_email_date(date_part, tz)
        if received_at is not None:
            received_text, received_source = raw, "Received header"
    if received_at is None:
        received_at, raw = _parse_email_date(str(message.get("Date", "") or ""), tz)
        if received_at is not None:
            received_text, received_source = raw, "Date header"
    plain: list[str] = []
    html: list[str] = []
    attachments: list[tuple[str, bool, str, str]] = []
    try:
        _collect_parts(message, plain, html, attachments)
    except Exception:  # noqa: BLE001
        row = _problem_row(1, failed, data)
        return FileReading(name=name, rows=[row], problem=row.problem)
    real_attachments = _body_attachment_names(html, attachments)
    attachment_names = [attachment_name for attachment_name, _ in real_attachments]
    body = next((text.strip() for text in plain if text and text.strip()), "")
    if not body:
        for text in html:
            body = html_to_text(text)
            if body:
                break
    row = ReadRow(
        position=1, sender_name=_clean_text(sender_name), sender_email=_clean_text(sender_email),
        received_at=received_at, received_text=received_text or None, request_text=body,
        message_id=message_id, received_source=received_source,
        answers_to=re.findall(r"<[^<>\s]{1,900}>", " ".join(
            str(value) for name in ("In-Reply-To", "References")
            for value in message.get_all(name) or []))[-50:],
        numbers=[number.upper() for number in re.findall(
            r"(?i)\bREQ-\d{4,9}\b", str(message.get("Subject", "") or ""))][:5],
        attachment_names=attachment_names,
    )
    if real_attachments:
        # Text alone cannot show what the files say. Keep the whole message for a person.
        row.needs_reading = True
        row.original_bytes = data
    elif not body:
        row.problem = "This email has no text in the message body."
    if body:
        row.notice = _join_notice(row.notice, _cut_notice(body))
        if received_at is None:
            row.notice = _join_notice(row.notice, "The received date is missing.")
    row.source_hash = _row_hash(data, row)
    return FileReading(name=name, rows=[row])
def _normalize_header(cell) -> str:
    raw = ("" if cell is None else str(cell)).replace("\ufeff", "").strip().lower()
    text = re.sub(r"[_\-/]+", " ", raw)
    return re.sub(r"\s+", " ", text).strip(" :*")
def _match_field(header: str) -> str | None:
    if not header:
        return None
    for field_name, synonyms in COLUMN_SYNONYMS.items():
        if header in synonyms:
            return field_name
    for field_name, synonyms in COLUMN_SYNONYMS.items():
        for synonym in synonyms:
            if len(synonym) >= 4 and (header.startswith(synonym) or synonym in header):
                return field_name
    return None
def _find_header(rows: list[list]) -> tuple[int | None, dict[str, int], dict[str, str]]:
    best = (None, 0, {}, {})
    for index, row in enumerate(rows[:20]):
        found: dict[str, int] = {}
        names: dict[str, str] = {}
        for column, cell in enumerate(row):
            field_name = _match_field(_normalize_header(cell))
            if field_name and field_name not in found:
                found[field_name] = column
                names[field_name] = str(cell).strip()
        if len(found) > best[1]:
            best = (index, len(found), found, names)
            if len(found) >= 4:
                break
    if best[1] < 2 and not (best[1] == 1 and "request" in best[2]):
        return None, {}, {}
    return best[0], best[2], best[3]
def _apply_mapping_override(header: list, mapping: dict, columns: dict[str, int],
                            names: dict[str, str]) -> tuple[dict[str, int], dict[str, str]]:
    columns, names = dict(columns), dict(names)
    for raw_key, target in (mapping or {}).items():
        key = FIELD_ALIASES.get(str(raw_key).strip().lower(), str(raw_key).strip().lower())
        if target is None or target == "":
            columns.pop(key, None)
            names.pop(key, None)
            continue
        index = None
        if isinstance(target, int):
            index = target
        else:
            text = str(target).strip()
            if text.isdigit():
                index = max(int(text) - 1, 0)
            elif len(text) == 1 and text.isalpha():
                index = ord(text.upper()) - ord("A")
            else:
                wanted = _normalize_header(text)
                index = next((column for column, cell in enumerate(header)
                              if _normalize_header(cell) == wanted), None)
        if index is not None and 0 <= index < len(header):
            columns[key] = index
            names[key] = str(header[index]).strip()
    return columns, names
def _cell(row: list, index: int | None) -> str:
    if index is None or index >= len(row) or row[index] is None:
        return ""
    value = row[index]
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
def _split_contact(contact: str) -> tuple[str | None, str | None]:
    email_match = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", contact)
    phone_match = re.search(r"\+?[\d(][\d\s().-]{6,}\d", contact)
    email_value = email_match.group(0) if email_match else None
    phone_value = phone_match.group(0).strip() if phone_match else None
    if email_value and phone_value and email_value in phone_value:
        phone_value = None
    return email_value, phone_value
def _tabular_rows(name: str, source_rows: list[list], data: bytes, *, timezone: str,
                  default_year: int | None, mapping: dict | None) -> FileReading:
    source_rows = [list(row) for row in source_rows]
    header_index, columns, names = _find_header(source_rows)
    if mapping:
        if header_index is None:
            header_index = next((index for index, row in enumerate(source_rows[:20])
                                 if any(str(cell).strip() for cell in row)), 0)
        header = source_rows[header_index] if header_index is not None else []
        columns, names = _apply_mapping_override(header, mapping, columns, names)
    if header_index is None or not columns:
        return _failed(name, data, "The column headings could not be read.")
    if "request" not in columns:
        return _failed(name, data, "The list has no request or description column.")
    data_rows = [row for row in source_rows[header_index + 1:]
                 if any(str(cell).strip() for cell in row if cell is not None)]
    if len(data_rows) > MAX_ROWS:
        row = _problem_row(
            1, "This list has more than 5,000 rows. Split it into smaller files.", data
        )
        return FileReading(name=name, rows=[row], mapping=names, problem=row.problem)
    parsed_dates: list[ParsedDate] = []
    raw_dates: list[str] = []
    for row in data_rows:
        index = columns.get("received")
        cell = row[index] if index is not None and index < len(row) else None
        parsed, raw = _parse_cell(cell, timezone=timezone)
        parsed_dates.append(parsed)
        raw_dates.append(raw)
    rows: list[ReadRow] = []
    for index, row in enumerate(data_rows):
        position, parsed, raw = index + 1, parsed_dates[index], raw_dates[index]
        if "received" not in columns:
            parsed = ParsedDate(error="The list has no received date column.")
        elif parsed.needs_year:
            before = [item.value.year for item in parsed_dates[:index] if item.value]
            after = [item.value.year for item in parsed_dates[index + 1:] if item.value]
            guess = before[-1] if before else (after[0] if after else default_year)
            if guess is not None:
                parsed = parse_date_text(raw, timezone=timezone, fallback_year=guess)
        name_value = _clean_text(_cell(row, columns.get("name")))
        email_value = _clean_text(_cell(row, columns.get("email")))
        phone_value = _clean_text(_cell(row, columns.get("phone")))
        contact_value = _cell(row, columns.get("contact"))
        if contact_value:
            contact_email, contact_phone = _split_contact(contact_value)
            email_value = email_value or _clean_text(contact_email)
            phone_value = phone_value or _clean_text(contact_phone)
        request_value = _cell(row, columns.get("request"))
        read_row = ReadRow(
            position=position, sender_name=name_value, sender_email=email_value,
            sender_phone=phone_value, received_text=raw or None, request_text=request_value,
            message_id=_clean_text(_cell(row, columns.get("message_id"))),
        )
        if parsed.error or parsed.needs_year:
            read_row.notice = parsed.error or f'The received date has no year: "{raw}".'
        else:
            read_row.received_at, read_row.guessed, read_row.no_time = (
                parsed.value, parsed.guessed, parsed.no_time)
        if not request_value.strip():
            read_row.problem = "This row has no request text."
        else:
            read_row.notice = _join_notice(read_row.notice, _cut_notice(request_value))
        read_row.source_hash = _row_hash(data, read_row)
        rows.append(read_row)
    if not rows:
        row = _problem_row(1, "This list has no rows below the headings.", data)
        return FileReading(name=name, rows=[row], mapping=names, problem=row.problem)
    return FileReading(name=name, rows=rows, mapping=names)
def _read_csv(name: str, data: bytes, timezone: str, default_year: int | None,
              mapping: dict | None) -> FileReading:
    try:
        text = _decode(data)
        sample = "\n".join(line for line in text.splitlines()[:20] if line.strip())
        counts = {delimiter: sample.count(delimiter) for delimiter in (",", ";", "\t")}
        delimiter = (max(counts, key=lambda key: (counts[key], key == ","))
                     if any(counts.values()) else ",")
        source_rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except Exception:  # noqa: BLE001
        return _failed(name, data, "This list file could not be read.")
    return _tabular_rows(name, source_rows, data, timezone=timezone,
                         default_year=default_year, mapping=mapping)
def _xlsx_safe(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_XLSX_ENTRIES:
                return False
            total = 0
            for info in infos:
                total += info.file_size
                if total > MAX_XLSX_UNPACKED or info.file_size > 64 * 1024 * 1024:
                    return False
                if (info.compress_size and info.file_size > 1024 * 1024
                        and info.file_size / info.compress_size > 200):
                    return False
        return True
    except zipfile.BadZipFile:
        return False
def _read_xlsx(name: str, data: bytes, timezone: str, default_year: int | None,
               mapping: dict | None) -> FileReading:
    if not _xlsx_safe(data):
        return _failed(name, data, "This spreadsheet file is broken or too large when unpacked.")
    try:
        from openpyxl import load_workbook

        values_book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        formula_book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        source_rows: list[list] = []
        for value_row, formula_row in zip(
            values_book.active.iter_rows(values_only=True),
            formula_book.active.iter_rows(values_only=True),
        ):
            source_rows.append([
                formula_cell if value_cell is None and isinstance(formula_cell, str)
                and formula_cell.startswith("=") else value_cell
                for value_cell, formula_cell in zip(value_row, formula_row)
            ])
        values_book.close()
        formula_book.close()
    except Exception:  # noqa: BLE001
        return _failed(name, data, "This spreadsheet file could not be read.")
    return _tabular_rows(name, source_rows, data, timezone=timezone,
                         default_year=default_year, mapping=mapping)
def _read_txt(name: str, data: bytes, timezone: str, default_year: int | None) -> FileReading:
    lines = _decode(data).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    values: dict[str, str | None] = {}
    body_start = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            body_start = index + 1
            continue
        field_match = re.match(
            r"(?i)^(name|phone|e-?mail|date|date received|received)\s*:\s*(.*)$", stripped
        )
        walk_in = re.match(r"(?i)^walk[- ]?in note\s*[-–—:]\s*(.+)$", stripped)
        if walk_in:
            values["date"] = walk_in.group(1).strip() or None
        elif field_match:
            key = field_match.group(1).lower().replace("-", "")
            key = key if key in ("name", "phone", "email") else "date"
            values[key] = field_match.group(2).strip() or None
        else:
            break
        body_start = index + 1
    body = "\n".join(lines[body_start:]).strip()
    row = ReadRow(position=1, sender_name=values.get("name"), sender_email=values.get("email"),
                  sender_phone=values.get("phone"), request_text=body,
                  received_text=values.get("date"))
    date_raw = values.get("date")
    if date_raw:
        parsed = parse_date_text(date_raw, timezone=timezone, fallback_year=default_year)
        if parsed.error:
            row.notice = parsed.error
        else:
            row.received_at, row.guessed, row.no_time = (
                parsed.value, parsed.guessed, parsed.no_time)
            row.received_source = "Date line"
    elif not values.get("date"):
        row.notice = "The received date is missing."
    if not body:
        row.problem = "This file has no request text."
    else:
        row.notice = _join_notice(row.notice, _cut_notice(body))
    row.source_hash = _row_hash(data, row)
    return FileReading(name=name, rows=[row])
def read_file(name: str, data: bytes, *, timezone: str = "UTC",
              default_year: int | None = None, mapping: dict | None = None) -> FileReading:
    """Read one request file into rows. Pure: no database and no network."""
    display_name = Path(name).name or name
    if len(data) == 0:
        return _failed(name, data, "This file is empty.")
    if len(data) > MAX_FILE_BYTES:
        return _failed(name, data, "This file is larger than 16 MiB.")
    suffix = Path(name).suffix.lower()
    readers = {".eml": lambda: _read_eml(display_name, data, timezone),
               ".csv": lambda: _read_csv(display_name, data, timezone, default_year, mapping),
               ".xlsx": lambda: _read_xlsx(display_name, data, timezone, default_year, mapping),
               ".txt": lambda: _read_txt(display_name, data, timezone, default_year)}
    if suffix in readers:
        return readers[suffix]()
    if suffix in READ_AS_SCAN:
        row = ReadRow(position=1, needs_reading=True, original_bytes=data, request_text="")
        row.source_hash = _row_hash(data, row, include_file=True)
        return FileReading(name=display_name, rows=[row])
    return _failed(display_name, data,
        "This file type cannot be read. Use .eml, .csv, .xlsx, .txt, .pdf, or a picture.")

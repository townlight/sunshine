"""Store request-pile previews and add them as records requests.

Nothing here sends a message: no NotificationLog row is created. The caller
owns the database transaction.
"""

import asyncio
import base64
import hashlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Sequence, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMailSeen,
)
from townlight_records.models.request_workflow import RequestPublicStatus, RequestTimeline
from townlight_records.request_pile.queries import (
    build_context,
    get_settings_row,
    load_rules_safe,
    pile_lock,
    town_iso,
    zone_for_rule_id,
)
from townlight_records.request_pile.readers import (
    FileReading,
    ReadRow,
    _problem_row,
    read_file,
)

MAX_IMPORT_FILES = 200
MAX_IMPORT_BYTES = 24 * 1024 * 1024
class TooLargeError(ValueError):
    """The import is over the size or file-count limit."""


_CHUNK = 500
_RULE_ZONES = {"CO": "America/Denver", "MA": "America/New_York"}
_EMAIL_LIMIT = 320
_PHONE_LIMIT = 50
_LIST_FIELDS = (
    "sender_name", "sender_email", "sender_phone", "received_text",
    "request_text", "message_id", "problem", "notice",
)


@dataclass(frozen=True)
class AddResult:
    import_id: uuid.UUID
    added: list[uuid.UUID] = field(default_factory=list)
    request_id_by_row: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    left_out: list[uuid.UUID] = field(default_factory=list)
    already_here: list[uuid.UUID] = field(default_factory=list)
    problems: list[uuid.UUID] = field(default_factory=list)
    counts: dict = field(default_factory=dict)


def _setting(settings, key: str, default=None):
    if settings is None:
        return default
    if isinstance(settings, dict):
        return settings.get(key, default)
    return getattr(settings, key, default)


def _actor_user(actor):
    return actor.user if hasattr(actor, "user") else actor


def effective_timezone(settings) -> str:
    """Town time zone. Use the rule's state zone when none was set."""
    zone = str(_setting(settings, "timezone", None) or "").strip()
    rule_id = str(_setting(settings, "rule_id", None) or "").strip()
    if zone and not (zone == "UTC" and rule_id):
        return zone
    if rule_id:
        rules, _problem = load_rules_safe()
        rule = rules.get(rule_id)
        if rule is not None and rule.state in _RULE_ZONES:
            return _RULE_ZONES[rule.state]
        inferred = zone_for_rule_id(rule_id)
        if inferred:
            return inferred
    return "UTC"


def _unpack_files(files) -> list[tuple[str, bytes]]:
    """Accept only (name, bytes) pairs. Never open a path."""
    if files is None:
        return []
    if isinstance(files, (str, bytes, bytearray, dict, Path)):
        raise TypeError("Files must be given as (file name, bytes) pairs.")
    try:
        items = list(files)
    except TypeError:
        raise TypeError("Files must be given as (file name, bytes) pairs.") from None
    unpacked: list[tuple[str, bytes]] = []
    for item in items:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise TypeError("Files must be given as (file name, bytes) pairs.")
        name, data = item
        if not isinstance(name, str) or not isinstance(data, (bytes, bytearray)):
            raise TypeError("Files must be given as (file name, bytes) pairs.")
        unpacked.append((name, bytes(data)))
    return unpacked


def _submitted_via(row: RequestImportRow, source_kind: str) -> str:
    if source_kind == "mailbox":
        return "Imported from email"
    suffix = Path(row.source_name or "").suffix.lower()
    if suffix == ".eml":
        return "Imported from email"
    return "Imported from a list"


def _strip_nul(value: str | None) -> tuple[str | None, bool]:
    if value is None or "\x00" not in value:
        return value, False
    return value.replace("\x00", ""), True


def _join_text(existing: str | None, extra: str | None) -> str | None:
    if not extra:
        return existing
    return f"{existing} {extra}" if existing else extra


def _chunks(values: list, size: int = _CHUNK):
    for index in range(0, len(values), size):
        yield values[index:index + size]


async def _known_counts(
    session: AsyncSession, hashes: Iterable[str], message_ids: Iterable[str]
) -> tuple[dict[str, int], dict[str, int]]:
    """How many added rows are already known for each hash and message id."""
    hash_list = sorted({value for value in hashes if value})
    id_list = sorted({value for value in message_ids if value})
    hash_counts: dict[str, int] = {}
    id_counts: dict[str, int] = {}
    # Count each column in its own query so a row found by both keys counts once each.
    for chunk in _chunks(hash_list):
        found = await session.execute(
            select(RequestImportRow.source_hash).where(
                RequestImportRow.state == "added",
                RequestImportRow.source_hash.in_(chunk),
            )
        )
        for (source_hash,) in found.all():
            hash_counts[source_hash] = hash_counts.get(source_hash, 0) + 1
    for chunk in _chunks(id_list):
        found = await session.execute(
            select(RequestImportRow.message_id).where(
                RequestImportRow.state == "added",
                RequestImportRow.message_id.in_(chunk),
            )
        )
        for (message_id,) in found.all():
            id_counts[message_id] = id_counts.get(message_id, 0) + 1
    return hash_counts, id_counts


def _row_counts(rows: list[RequestImportRow]) -> dict:
    counts = {
        "rows": len(rows), "ready": 0, "problem": 0, "needs_reading": 0,
        "already_here": 0, "added": 0, "left_out": 0,
    }
    for row in rows:
        if row.state in counts:
            counts[row.state] += 1
        if row.needs_reading:
            counts["needs_reading"] += 1
    return counts


async def _replace_old_previews(
    session: AsyncSession, actor_user, source_kind: str, checksums: list[str],
    new_import_id: uuid.UUID, native_role: str = "",
) -> None:
    """Discard only a preview of the exact same files. Never touch an added import."""
    statement = (
        select(RequestImport)
        .where(
            RequestImport.state == "preview",
            RequestImport.source_kind == source_kind,
            RequestImport.id != new_import_id,
            RequestImport.source_checksums == checksums,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    actor_id = getattr(actor_user, "id", None)
    if actor_id is None:
        statement = statement.where(RequestImport.created_by.is_(None))
    else:
        statement = statement.where(RequestImport.created_by == actor_id)
    for old in (await session.execute(statement)).scalars().all():
        if old.state != "preview":
            continue
        old.state = "discarded"
        await write_audit_log(
            session=session, action="request-pile-replace-preview",
            resource_type="request_import", resource_id=str(old.id),
            user_id=actor_id,
            details={
                "old": {"state": "preview"}, "new": {"state": "discarded"},
                "new_import_id": str(new_import_id), "checksums": checksums,
                "native_role": native_role,
            },
            commit=False,
        )


@dataclass(frozen=True)
class ParsedImport:
    entries: list[tuple[str, ReadRow]]
    detected_mapping: dict | None
    columns: list[str]
    source_name: str
    source_checksums: list[str]
    timezone: str


def _read_files_in_thread(
    items: list[tuple[str, bytes]], *, timezone: str, default_year: int | None,
    mapping: dict | None,
) -> list[tuple[str, FileReading]]:
    readings: list[tuple[str, FileReading]] = []
    for name, data in items:
        try:
            reading = read_file(
                name, data, timezone=timezone, default_year=default_year, mapping=mapping
            )
        except Exception:  # noqa: BLE001
            row = _problem_row(1, "This file could not be read.", data)
            reading = FileReading(name=name, rows=[row], problem=row.problem)
        readings.append((name, reading))
    return readings


async def parse_import(
    files, *, settings=None, timezone: str | None = None,
    default_year: int | None = None, mapping: dict | None = None,
    source_name: str | None = None, prepared_rows: list[ReadRow] | None = None,
    source_checksums: list[str] | None = None,
) -> ParsedImport:
    """Read files into rows on a worker thread. Holds no lock and uses no database."""
    items = _unpack_files(files)
    if timezone is None:
        timezone = effective_timezone(settings)
    if default_year is None:
        default_year = _setting(settings, "default_year", None)
    if mapping is None:
        mapping = _setting(settings, "mapping", None) or None
    names = [name for name, _ in items]
    if source_name is None:
        source_name = names[0] if len(names) == 1 else f"{len(names)} files"
    if source_checksums is None:
        source_checksums = sorted({
            hashlib.sha256(data).hexdigest() for _, data in items
        })
    else:
        source_checksums = sorted(set(source_checksums))

    readings = await asyncio.to_thread(
        _read_files_in_thread, items, timezone=timezone, default_year=default_year,
        mapping=mapping,
    )
    detected_mapping = None
    columns: list[str] = []
    for _, reading in readings:
        if reading.mapping and detected_mapping is None:
            detected_mapping = dict(reading.mapping)
        for header in (reading.mapping or {}).values():
            if header and header not in columns:
                columns.append(str(header))
    entries: list[tuple[str, ReadRow]] = [
        (name, row) for name, reading in readings for row in reading.rows
    ]
    for row in prepared_rows or []:
        entries.append((str(source_name), row))
    return ParsedImport(
        entries=entries, detected_mapping=detected_mapping, columns=columns,
        source_name=source_name, source_checksums=source_checksums, timezone=timezone,
    )


async def _earlier_requests(session: AsyncSession, rows: list[ReadRow]) -> dict[int, str]:
    """For a row that is an email about an earlier request: a note for the clerk.

    It is only a note. Anybody can write a number in a subject, so a person decides.
    """
    wanted = sorted({value for row in rows for value in row.answers_to})
    numbers = sorted({value for row in rows for value in row.numbers})
    by_mail: dict[str, str] = {}
    for start in range(0, len(wanted), 1000):
        found = await session.execute(
            select(RequestImportRow.message_id, RecordsRequest.public_tracking_number)
            .join(RecordsRequest, RecordsRequest.id == RequestImportRow.request_id)
            .where(RequestImportRow.message_id.in_(wanted[start:start + 1000])))
        by_mail.update({mail: number for mail, number in found.all() if number})
    known: set[str] = set()
    for start in range(0, len(numbers), 1000):
        known.update((await session.scalars(
            select(RecordsRequest.public_tracking_number).where(
                RecordsRequest.public_tracking_number.in_(numbers[start:start + 1000])))).all())
    here = {row.message_id for row in rows if row.message_id}
    notes = {}
    for place, row in enumerate(rows):
        number = next((by_mail[mail] for mail in reversed(row.answers_to) if mail in by_mail), None) \
            or next((value for value in row.numbers if value in known), None)
        if number:
            about = f"request {number}"
        elif any(mail in here and mail != row.message_id for mail in row.answers_to):
            about = "another email in this list"
        else:
            continue
        notes[place] = (f"This email seems to be about {about}. If it is not a new request, "
                        "take the tick away, and add its words to that request.")
    return notes


async def save_preview(
    session: AsyncSession, parsed: ParsedImport, *, actor,
    source_kind: str = "files",
    mailbox_last_uid: int | None = None, mailbox_uidvalidity: int | None = None,
    mailbox_host: str | None = None, mailbox_port: int | None = None,
    mailbox_username: str | None = None, mailbox_folder: str | None = None,
    native_role: str = "",
) -> RequestImport:
    """Save parsed rows as a preview. Every write holds the pile lock."""
    entries = parsed.entries
    all_rows = [row for _, row in entries]
    actor_user = _actor_user(actor)

    # Parsing is done. Every write below is serialized by the pile lock.
    await pile_lock(session)
    known_hash_counts, known_id_counts = await _known_counts(
        session,
        (row.source_hash for row in all_rows),
        (row.message_id for row in all_rows if row.message_id),
    )
    about = await _earlier_requests(session, all_rows)
    import_row = RequestImport(
        source_kind=source_kind if source_kind in ("files", "mailbox") else "files",
        source_name=parsed.source_name, state="preview", counts={},
        mapping=parsed.detected_mapping, columns=parsed.columns,
        source_checksums=parsed.source_checksums,
        mailbox_last_uid=mailbox_last_uid, mailbox_uidvalidity=mailbox_uidvalidity,
        mailbox_host=mailbox_host, mailbox_port=mailbox_port,
        mailbox_username=mailbox_username, mailbox_folder=mailbox_folder,
        created_at=datetime.now(UTC),
        created_by=getattr(actor_user, "id", None),
    )
    session.add(import_row)
    await session.flush()
    await _replace_old_previews(
        session, actor_user, import_row.source_kind, parsed.source_checksums,
        import_row.id, native_role=native_role,
    )

    seen_hashes: dict[str, int] = {}
    seen_ids: dict[str, int] = {}
    for position, (name, row) in enumerate(entries, start=1):
        seen_hashes[row.source_hash] = seen_hashes.get(row.source_hash, 0) + 1
        hash_rank = seen_hashes[row.source_hash]
        id_rank = 0
        if row.message_id:
            seen_ids[row.message_id] = seen_ids.get(row.message_id, 0) + 1
            id_rank = seen_ids[row.message_id]
        if row.problem:
            state = "problem"
        elif (known_hash_counts.get(row.source_hash, 0) >= hash_rank
              or (row.message_id and known_id_counts.get(row.message_id, 0) >= id_rank)):
            state = "already_here"
        else:
            state = "ready"
        original = row.original_bytes if row.needs_reading else None
        cleaned: dict[str, str | None] = {}
        had_nul = False
        for field_name in _LIST_FIELDS:
            cleaned[field_name], stripped = _strip_nul(getattr(row, field_name))
            had_nul = had_nul or stripped
        attachment_names = []
        for attachment_name in row.attachment_names:
            clean_name, stripped = _strip_nul(attachment_name)
            had_nul = had_nul or stripped
            attachment_names.append(clean_name or "")
        notice = cleaned["notice"]
        if had_nul:
            notice = _join_text(notice, "A NUL character was removed from the text.")
        if row.received_at is None and not row.problem and not notice:
            notice = "The received date could not be read. The import time will be used."
        if position - 1 in about:
            notice = _join_text(notice, about[position - 1])
        stored = RequestImportRow(
            import_id=import_row.id,
            position=position,
            source_name=str(name),
            sender_name=cleaned["sender_name"],
            sender_email=cleaned["sender_email"],
            sender_phone=cleaned["sender_phone"],
            received_at=row.received_at,
            date_guessed=row.guessed,
            date_no_time=row.no_time,
            received_text=cleaned["received_text"],
            request_text=cleaned["request_text"] or "",
            message_id=cleaned["message_id"],
            attachment_names=attachment_names,
            source_hash=row.source_hash,
            needs_reading=row.needs_reading,
            problem=cleaned["problem"],
            notice=notice,
            state=state,
            original_bytes=original,
        )
        session.add(stored)
    await session.flush()
    stored_rows = list((await session.execute(
        select(RequestImportRow).where(RequestImportRow.import_id == import_row.id)
    )).scalars().all())
    import_row.counts = _row_counts(stored_rows)
    await session.flush()
    return import_row


async def preview_import(
    session: AsyncSession, files, *, actor, settings, mapping: dict | None = None,
    source_kind: str = "files", source_name: str | None = None,
    prepared_rows: list[ReadRow] | None = None,
    mailbox_last_uid: int | None = None, mailbox_uidvalidity: int | None = None,
    mailbox_host: str | None = None, mailbox_port: int | None = None,
    mailbox_username: str | None = None, mailbox_folder: str | None = None,
    source_checksums: list[str] | None = None, native_role: str = "",
) -> RequestImport:
    """Read files into a saved preview. Makes no records request."""
    parsed = await parse_import(
        files, settings=settings, mapping=mapping, source_name=source_name,
        prepared_rows=prepared_rows, source_checksums=source_checksums,
    )
    return await save_preview(
        session, parsed, actor=actor, source_kind=source_kind,
        mailbox_last_uid=mailbox_last_uid, mailbox_uidvalidity=mailbox_uidvalidity,
        mailbox_host=mailbox_host, mailbox_port=mailbox_port,
        mailbox_username=mailbox_username, mailbox_folder=mailbox_folder,
        native_role=native_role,
    )


async def _tracking_numbers(session: AsyncSession, count: int) -> list[int]:
    if count <= 0:
        return []
    result = await session.execute(
        text("SELECT nextval('records_public_tracking_seq') FROM generate_series(1, :n)"),
        {"n": count},
    )
    return [int(value) for value in result.scalars().all()]


async def _create_request_for_row(
    session: AsyncSession, import_row: RequestImport, row: RequestImportRow, *,
    actor, native_role: str, tracking_number: int | None = None,
) -> RecordsRequest:
    actor_user = _actor_user(actor)
    now = datetime.now(UTC)
    if "\x00" in row.request_text:
        row.request_text = row.request_text.replace("\x00", "")
        row.notice = _join_text(row.notice, "A NUL character was removed from the text.")

    email = row.sender_email
    phone = row.sender_phone
    requester_email = email
    requester_phone = phone
    contact = email or phone or ""
    if email and len(email) > _EMAIL_LIMIT:
        requester_email = None
        contact = email
        row.notice = _join_text(
            row.notice,
            "The email address is longer than 320 characters and was kept in the contact field.",
        )
    if phone and len(phone) > _PHONE_LIMIT:
        requester_phone = None
        contact = f"{email}; {phone}" if email else phone
        row.notice = _join_text(
            row.notice,
            "The phone number is longer than 50 characters and was kept in the contact field.",
        )

    date_was_readable = row.received_at is not None
    request = RecordsRequest(
        requester_name=row.sender_name or "Name not given",
        requester_email=requester_email,
        requester_phone=requester_phone,
        requester_contact=contact,
        description=row.request_text,
        date_received=row.received_at or now,
        statutory_deadline=None,
        created_by=getattr(actor_user, "id", None),
        assigned_to=None,
        department_id=getattr(actor_user, "department_id", None),
        submitted_via=_submitted_via(row, import_row.source_kind),
        display_status="received",
    )
    session.add(request)
    await session.flush()

    if tracking_number is None:
        number = await session.scalar(select(Sequence("records_public_tracking_seq").next_value()))
    else:
        number = tracking_number
    tracking = f"REQ-{number:04d}"
    request.desktop_id = f"records-{request.id}"
    request.public_tracking_number = tracking
    request.deadline_label = ""
    request.deadline_basis = ""

    source_words = "an email" if request.submitted_via == "Imported from email" else "a list"
    note = f"Request {tracking} was imported from {source_words}."
    if not date_was_readable:
        note += " The received date was not readable, so the import time was used."
    session.add(RequestTimeline(
        request_id=request.id, event_type="intake",
        actor_id=getattr(actor_user, "id", None), actor_role=native_role,
        actor_label="records staff", description=note, created_at=now, position=1,
    ))
    session.add(RequestPublicStatus(
        request_id=request.id, label="Request received", status="received",
        summary=f"Request {tracking} was imported and is being tracked locally.",
        created_at=now, position=1,
    ))
    await write_audit_log(
        session=session, action="create-records-request", resource_type="request",
        resource_id=str(request.id), user_id=getattr(actor_user, "id", None),
        details={
            "requester": request.requester_name,
            "description": row.request_text[:100],
            "native_role": native_role,
            "import_id": str(import_row.id),
            "source": "request_pile",
        },
        commit=False,
    )
    row.request_id = request.id
    row.state = "added"
    await session.flush()
    return request


def _build_result(import_row: RequestImport, rows: list[RequestImportRow]) -> AddResult:
    added_ids: list[uuid.UUID] = []
    by_row: dict[uuid.UUID, uuid.UUID] = {}
    left_out: list[uuid.UUID] = []
    already_here: list[uuid.UUID] = []
    problems: list[uuid.UUID] = []
    for row in rows:
        if row.state == "added" and row.request_id:
            added_ids.append(row.request_id)
            by_row[row.id] = row.request_id
        elif row.state == "left_out":
            left_out.append(row.id)
        elif row.state == "already_here":
            already_here.append(row.id)
        elif row.state == "problem":
            problems.append(row.id)
    return AddResult(
        import_id=import_row.id, added=added_ids, request_id_by_row=by_row,
        left_out=left_out, already_here=already_here, problems=problems,
        counts=_row_counts(rows),
    )


async def add_import(
    session: AsyncSession, import_id: uuid.UUID, *, actor, native_role: str,
    leave_out: Iterable[uuid.UUID] | None = None,
) -> AddResult:
    """Add every ready row as one records request. Safe to call twice."""
    await pile_lock(session)
    import_row = await session.scalar(
        select(RequestImport).where(RequestImport.id == import_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if import_row is None:
        raise LookupError("This import was not found.")
    rows = list((await session.execute(
        select(RequestImportRow)
        .where(RequestImportRow.import_id == import_id)
        .order_by(RequestImportRow.position, RequestImportRow.id)
        .execution_options(populate_existing=True)
    )).scalars().all())
    if import_row.state == "added":
        return _build_result(import_row, rows)
    if import_row.state == "discarded":
        raise ValueError("This preview was discarded. Make a new preview to add it.")
    leave_out_ids = set(leave_out or ())

    # Rank each row among equal rows in this import (k-th equal row).
    hash_ranks: dict[str, int] = {}
    id_ranks: dict[str, int] = {}
    ranks: dict[uuid.UUID, tuple[int, int]] = {}
    for row in rows:
        hash_ranks[row.source_hash] = hash_ranks.get(row.source_hash, 0) + 1
        id_rank = 0
        if row.message_id:
            id_ranks[row.message_id] = id_ranks.get(row.message_id, 0) + 1
            id_rank = id_ranks[row.message_id]
        ranks[row.id] = (hash_ranks[row.source_hash], id_rank)

    seen_files = await _seen_mail_files(session, import_row)
    candidates: list[RequestImportRow] = []
    for row in rows:
        if row.state == "ready" and row.source_name in seen_files:
            row.state = "already_here"
        if row.state in ("problem", "already_here", "left_out", "added"):
            continue
        if row.id in leave_out_ids:
            row.state = "left_out"
            continue
        candidates.append(row)

    known_hash_counts, known_id_counts = await _known_counts(
        session,
        (row.source_hash for row in candidates),
        (row.message_id for row in candidates if row.message_id),
    )
    to_create: list[RequestImportRow] = []
    for row in candidates:
        hash_rank, id_rank = ranks[row.id]
        if (known_hash_counts.get(row.source_hash, 0) >= hash_rank
                or (row.message_id
                    and known_id_counts.get(row.message_id, 0) >= id_rank)):
            row.state = "already_here"
            continue
        to_create.append(row)

    numbers = await _tracking_numbers(session, len(to_create))
    for row, number in zip(to_create, numbers):
        await _create_request_for_row(
            session, import_row, row, actor=actor, native_role=native_role,
            tracking_number=number,
        )

    import_row.state = "added"
    import_row.added_at = datetime.now(UTC)
    await _move_mailbox_mark(session, import_row)
    await _remember_mail(session, import_row)
    await session.flush()
    import_row.counts = _row_counts(rows)
    await session.flush()
    return _build_result(import_row, rows)


def _same_mailbox(import_row: RequestImport, settings) -> bool:
    """True when the preview was read from the mailbox settings now describe."""
    if (import_row.mailbox_host is None or import_row.mailbox_port is None
            or import_row.mailbox_username is None or import_row.mailbox_folder is None):
        return False
    return (
        import_row.mailbox_host == (settings.mailbox_host or "")
        and int(import_row.mailbox_port) == int(settings.mailbox_port or 993)
        and import_row.mailbox_username == (settings.mailbox_username or "")
        and import_row.mailbox_folder == (settings.mailbox_folder or "INBOX")
    )


async def _move_mailbox_mark(session: AsyncSession, import_row: RequestImport) -> None:
    """Move the settings read mark only in the add's own transaction."""
    if import_row.source_kind != "mailbox" or import_row.mailbox_last_uid is None:
        return
    settings = await get_settings_row(session)
    if not _same_mailbox(import_row, settings):
        # A preview from another folder, user or server never moves this mark.
        return
    has_mark = (
        settings.mailbox_uidvalidity is not None or settings.mailbox_last_uid is not None
    )
    last_read = settings.mailbox_last_read_at
    import_time = import_row.created_at
    preview_older = (
        last_read is not None and import_time is not None and import_time < last_read
    )
    if not has_mark:
        # No mark yet: only the newest read may set the first mark.
        if preview_older:
            return
        settings.mailbox_uidvalidity = import_row.mailbox_uidvalidity
        settings.mailbox_last_uid = import_row.mailbox_last_uid
        return
    if settings.mailbox_uidvalidity == import_row.mailbox_uidvalidity:
        # Same UIDVALIDITY: UIDs are stable, so only move forward.
        if (settings.mailbox_last_uid is None
                or import_row.mailbox_last_uid > settings.mailbox_last_uid):
            settings.mailbox_last_uid = import_row.mailbox_last_uid
        return
    # A changed UIDVALIDITY: an older preview never replaces a newer mark.
    if last_read is None or import_time is None or import_time < last_read:
        return
    settings.mailbox_uidvalidity = import_row.mailbox_uidvalidity
    settings.mailbox_last_uid = import_row.mailbox_last_uid


def mailbox_key(kind: str, address: str, folder: str) -> str:
    """One mailbox folder with a sign-in, for the list of seen messages."""
    text_key = f"{kind}\n{address.casefold()}\n{folder.casefold()}"
    return hashlib.sha256(text_key.encode()).hexdigest()


def mail_file_mark(message_id: str) -> str:
    """The end of the file name of a message, made from its id at the mail service."""
    return hashlib.sha256(message_id.encode()).hexdigest()[:16]


async def _seen_mail_files(session: AsyncSession, import_row: RequestImport) -> set[str]:
    """Rows of this preview that a person added with another preview in the meantime.

    A mail without a Message-ID can have other bytes at each read, so only its id tells it.
    """
    if not import_row.mailbox_keys:
        return set()
    seen = (await session.execute(select(RequestMailSeen.message_key).where(
        RequestMailSeen.mailbox_key == mailbox_key(
            import_row.mailbox_kind, import_row.mailbox_username, import_row.mailbox_folder),
        RequestMailSeen.message_key.in_(import_row.mailbox_keys)))).scalars().all()
    ends = tuple(f"-{mail_file_mark(key)}.eml" for key in seen)
    if not ends:
        return set()
    names = (await session.execute(select(RequestImportRow.source_name).where(
        RequestImportRow.import_id == import_row.id))).scalars().all()
    return {name for name in names if name and name.endswith(ends)}


async def _remember_mail(session: AsyncSession, import_row: RequestImport) -> None:
    """For a mailbox with a sign-in: its messages are seen only in the add's own transaction."""
    if import_row.mailbox_keys is None:
        return
    key = mailbox_key(
        import_row.mailbox_kind, import_row.mailbox_username, import_row.mailbox_folder)
    if import_row.mailbox_keys:
        await session.execute(
            pg_insert(RequestMailSeen)
            .values([{"mailbox_key": key, "message_key": message}
                     for message in import_row.mailbox_keys])
            .on_conflict_do_nothing())
    settings = await get_settings_row(session)
    first = import_row.mailbox_next_read_from
    same = settings.mailbox_address and key == mailbox_key(
        settings.mailbox_kind, settings.mailbox_address, settings.mailbox_folder or "")
    if (same and first is not None and settings.mailbox_read_from is not None
            and first > settings.mailbox_read_from):
        settings.mailbox_read_from = first


async def import_read(
    session: AsyncSession, import_row: RequestImport, *, offset: int = 0, limit: int = 100,
    timezone: str | None = None,
) -> dict:
    """One page of an import preview with counts, mapping and columns."""
    if timezone is None:
        settings = await get_settings_row(session)
        timezone = build_context(settings).timezone
    rows = list((await session.execute(
        select(RequestImportRow).where(RequestImportRow.import_id == import_row.id)
        .order_by(RequestImportRow.position, RequestImportRow.id)
        .offset(offset).limit(limit)
    )).scalars().all())
    totals = (await session.execute(
        select(
            func.count(),
            func.count().filter(RequestImportRow.state == "ready"),
            func.count().filter(RequestImportRow.state == "problem"),
            func.count().filter(RequestImportRow.state == "already_here"),
            func.count().filter(RequestImportRow.needs_reading.is_(True)),
            func.count().filter(RequestImportRow.state == "left_out"),
        ).where(RequestImportRow.import_id == import_row.id)
    )).one()
    counts = {
        "rows": int(totals[0] or 0), "ready": int(totals[1] or 0),
        "problem": int(totals[2] or 0), "already_here": int(totals[3] or 0),
        "needs_reading": int(totals[4] or 0), "left_out": int(totals[5] or 0),
    }
    return {
        "id": str(import_row.id), "source_kind": import_row.source_kind,
        "source_name": import_row.source_name or "", "state": import_row.state,
        "counts": counts, "mapping": import_row.mapping,
        "columns": list(import_row.columns or []), "total": counts["rows"],
        "mailbox_left": None, "message": "",
        "rows": [{
            "id": str(row.id), "position": row.position, "sender": row.sender_name,
            "contact": row.sender_email or row.sender_phone or "",
            "received_at": town_iso(row.received_at, timezone),
            "received_guessed": bool(row.date_guessed),
            "text_start": (row.request_text or "")[:240], "state": row.state,
            "needs_reading": bool(row.needs_reading), "problem": row.problem,
            "notice": row.notice, "attachment_names": list(row.attachment_names or []),
        } for row in rows],
    }


async def get_import(
    session: AsyncSession, import_id: uuid.UUID, *, offset: int = 0, limit: int = 100
) -> dict:
    import_row = await session.get(RequestImport, import_id)
    if import_row is None:
        raise LookupError("This import was not found.")
    return await import_read(session, import_row, offset=offset, limit=limit)


def decode_import_files(files) -> list[tuple[str, bytes]]:
    """Check size, base64 and sha256 for the files sent by the screen."""
    if len(files) > MAX_IMPORT_FILES:
        raise TooLargeError("Add at most 200 files in one import.")
    unpacked: list[tuple[str, bytes]] = []
    total = 0
    for item in files:
        try:
            data = base64.b64decode(item.content_base64, validate=True)
        except Exception:  # noqa: BLE001
            raise ValueError("One file is not valid base64 data.") from None
        total += len(data)
        if total > MAX_IMPORT_BYTES:
            raise TooLargeError("The files are larger than 24 MiB in one import.")
        if hashlib.sha256(data).hexdigest().lower() != str(item.sha256).strip().lower():
            raise ValueError("A file did not match its checksum. Read the file again.")
        unpacked.append((item.file_name, data))
    return unpacked

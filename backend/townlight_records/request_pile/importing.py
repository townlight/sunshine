"""Store request-pile previews and add them as records requests.

Nothing here sends a message: no NotificationLog row is created. The caller
owns the database transaction.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Sequence, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestImport, RequestImportRow
from townlight_records.models.request_workflow import RequestPublicStatus, RequestTimeline
from townlight_records.request_pile.readers import FileReading, read_file


@dataclass(frozen=True)
class AddResult:
    import_id: uuid.UUID
    added_request_ids: list[uuid.UUID] = field(default_factory=list)
    request_id_by_row: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    left_out_row_ids: list[uuid.UUID] = field(default_factory=list)
    already_here_row_ids: list[uuid.UUID] = field(default_factory=list)
    problem_row_ids: list[uuid.UUID] = field(default_factory=list)
    counts: dict = field(default_factory=dict)

    @property
    def added(self) -> list[uuid.UUID]:
        return self.added_request_ids

    @property
    def requests(self) -> list[uuid.UUID]:
        return self.added_request_ids

    @property
    def added_count(self) -> int:
        return len(self.added_request_ids)

    @property
    def left_out(self) -> list[uuid.UUID]:
        return self.left_out_row_ids

    @property
    def already_here(self) -> list[uuid.UUID]:
        return self.already_here_row_ids

    @property
    def problems(self) -> list[uuid.UUID]:
        return self.problem_row_ids

def _setting(settings, key: str, default=None):
    if settings is None:
        return default
    if isinstance(settings, dict):
        return settings.get(key, default)
    return getattr(settings, key, default)

def _actor_user(actor):
    return actor.user if hasattr(actor, "user") else actor

def _unpack_files(files) -> list[tuple[str, bytes]]:
    if files is None:
        return []
    if isinstance(files, dict):
        items = list(files.items())
    elif (isinstance(files, tuple) and len(files) == 2
          and isinstance(files[1], (bytes, bytearray))) or isinstance(files, (str, Path)):
        items = [files]
    else:
        items = list(files)
    unpacked: list[tuple[str, bytes]] = []
    for item in items:
        if isinstance(item, (str, Path)):
            path = Path(item)
            unpacked.append((path.name, path.read_bytes()))
        elif isinstance(item, dict):
            name = item.get("name") or item.get("filename") or "file"
            data = item.get("data", item.get("content", b""))
            unpacked.append((str(name), bytes(data)))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            unpacked.append((str(item[0]), bytes(item[1])))
        else:
            name = getattr(item, "name", None) or getattr(item, "filename", "file")
            data = getattr(item, "data", None)
            if data is None:
                data = getattr(item, "content", b"")
            unpacked.append((str(name), bytes(data)))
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


def _count_rows(rows: list[RequestImportRow]) -> dict:
    counts = {
        "total": len(rows), "ready": 0, "problem": 0, "already_here": 0,
        "added": 0, "left_out": 0,
    }
    for row in rows:
        if row.state in counts:
            counts[row.state] += 1
    return counts

async def preview_import(session: AsyncSession, files, *, actor, settings) -> RequestImport:
    """Read files into a saved preview. Makes no records request."""
    items = _unpack_files(files)
    timezone = str(_setting(settings, "timezone", None) or "UTC")
    default_year = _setting(settings, "default_year", None)
    mapping = _setting(settings, "mapping", None) or None
    names = [name for name, _ in items]
    source_name = names[0] if len(names) == 1 else f"{len(names)} files"
    actor_user = _actor_user(actor)

    readings: list[tuple[str, FileReading]] = []
    for name, data in items:
        try:
            reading = read_file(
                name, data, timezone=timezone, default_year=default_year, mapping=mapping
            )
        except Exception:  # noqa: BLE001
            from townlight_records.request_pile.readers import _problem_row

            row = _problem_row(1, "This file could not be read.", data)
            reading = FileReading(name=name, rows=[row], problem=row.problem)
        readings.append((name, reading))

    hashes = [row.source_hash for _, reading in readings for row in reading.rows]
    message_ids = [
        row.message_id for _, reading in readings
        for row in reading.rows if row.message_id
    ]
    added_hashes: set[str] = set()
    added_message_ids: set[str] = set()
    if hashes:
        added_hashes = set((await session.execute(
            select(RequestImportRow.source_hash).where(
                RequestImportRow.state == "added", RequestImportRow.source_hash.in_(hashes)
            )
        )).scalars().all())
    if message_ids:
        added_message_ids = set((await session.execute(
            select(RequestImportRow.message_id).where(
                RequestImportRow.state == "added",
                RequestImportRow.message_id.in_(message_ids),
            )
        )).scalars().all())

    import_row = RequestImport(
        source_kind="files", source_name=source_name, state="preview", counts={},
        created_by=getattr(actor_user, "id", None),
    )
    session.add(import_row)
    await session.flush()

    seen_hashes: set[str] = set()
    seen_message_ids: set[str] = set()
    position = 0
    counts = {
        "total": 0, "ready": 0, "problem": 0, "already_here": 0, "added": 0, "left_out": 0,
    }
    for name, reading in readings:
        for row in reading.rows:
            position += 1
            if row.problem:
                state = "problem"
            elif (row.source_hash in added_hashes or row.source_hash in seen_hashes
                  or (row.message_id and (row.message_id in added_message_ids
                                          or row.message_id in seen_message_ids))):
                state = "already_here"
            else:
                state = "ready"
            seen_hashes.add(row.source_hash)
            if row.message_id:
                seen_message_ids.add(row.message_id)
            original = row.original_bytes if row.needs_reading else None
            cleaned: dict[str, str | None] = {}
            had_nul = False
            for field_name in ("sender_name", "sender_email", "sender_phone",
                               "received_text", "request_text", "message_id", "problem"):
                cleaned[field_name], stripped = _strip_nul(getattr(row, field_name))
                had_nul = had_nul or stripped
            attachment_names = []
            for attachment_name in row.attachment_names:
                clean_name, stripped = _strip_nul(attachment_name)
                had_nul = had_nul or stripped
                attachment_names.append(clean_name or "")
            problem = cleaned["problem"]
            if had_nul:
                note = "A NUL character was removed from the text."
                problem = f"{problem} {note}" if problem else note
            stored = RequestImportRow(
                import_id=import_row.id,
                position=position,
                source_name=str(name),
                sender_name=cleaned["sender_name"],
                sender_email=cleaned["sender_email"],
                sender_phone=cleaned["sender_phone"],
                received_at=row.received_at,
                received_text=cleaned["received_text"],
                request_text=cleaned["request_text"] or "",
                message_id=cleaned["message_id"],
                attachment_names=attachment_names,
                source_hash=row.source_hash,
                needs_reading=row.needs_reading,
                problem=problem,
                state=state,
                original_bytes=original,
            )
            session.add(stored)
            counts["total"] += 1
            counts[state] += 1
    import_row.counts = counts
    await session.flush()
    return import_row

async def _already_added(session: AsyncSession, row: RequestImportRow) -> bool:
    statement = select(RequestImportRow.id).where(
        RequestImportRow.state == "added",
        RequestImportRow.source_hash == row.source_hash,
        RequestImportRow.id != row.id,
    ).limit(1)
    if await session.scalar(statement):
        return True
    if row.message_id:
        statement = select(RequestImportRow.id).where(
            RequestImportRow.state == "added",
            RequestImportRow.message_id == row.message_id,
            RequestImportRow.id != row.id,
        ).limit(1)
        if await session.scalar(statement):
            return True
    return False

async def _create_request_for_row(
    session: AsyncSession, import_row: RequestImport, row: RequestImportRow, *,
    actor, native_role: str,
) -> RecordsRequest:
    actor_user = _actor_user(actor)
    now = datetime.now(UTC)
    if "\x00" in row.request_text:
        row.request_text = row.request_text.replace("\x00", "")
        note = "A NUL character was removed from the text."
        row.problem = f"{row.problem} {note}" if row.problem else note

    date_was_readable = row.received_at is not None
    request = RecordsRequest(
        requester_name=row.sender_name or "Name not given",
        requester_email=row.sender_email,
        requester_phone=row.sender_phone,
        requester_contact=row.sender_email or row.sender_phone or "",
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

    number = await session.scalar(select(Sequence("records_public_tracking_seq").next_value()))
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
        import_id=import_row.id, added_request_ids=added_ids, request_id_by_row=by_row,
        left_out_row_ids=left_out, already_here_row_ids=already_here,
        problem_row_ids=problems, counts=_count_rows(rows),
    )

async def add_import(
    session: AsyncSession, import_id: uuid.UUID, *, actor, native_role: str,
    leave_out: Iterable[uuid.UUID] | None = None,
) -> AddResult:
    """Add every ready row as one records request. Safe to call twice."""
    import_row = await session.scalar(
        select(RequestImport).where(RequestImport.id == import_id).with_for_update()
    )
    if import_row is None:
        raise LookupError("This import was not found.")
    rows = list((await session.execute(
        select(RequestImportRow)
        .where(RequestImportRow.import_id == import_id)
        .order_by(RequestImportRow.position, RequestImportRow.id)
    )).scalars().all())
    if import_row.state == "added":
        return _build_result(import_row, rows)
    if import_row.state == "discarded":
        raise ValueError("This preview was discarded. Make a new preview to add it.")
    leave_out_ids = set(leave_out or ())

    for row in rows:
        if row.state in ("problem", "already_here", "left_out", "added"):
            continue
        if row.id in leave_out_ids:
            row.state = "left_out"
            continue
        if await _already_added(session, row):
            row.state = "already_here"
            continue
        await _create_request_for_row(
            session, import_row, row, actor=actor, native_role=native_role
        )

    import_row.state = "added"
    import_row.added_at = datetime.now(UTC)
    counts = _count_rows(rows)
    import_row.counts = counts
    await session.flush()
    return _build_result(import_row, rows)

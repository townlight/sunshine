"""Read-only translation of canonical Records rows into the accepted view."""

import base64
import json
import uuid
from collections import defaultdict
from datetime import datetime

from sqlalchemy import Text, and_, cast, func, literal, or_, select, union_all

from townlight_records.desktop_bridge.schemas import RecordsStateRead, RecordsView
from townlight_records.models.audit import AuditLog
from townlight_records.models.document import Document
from townlight_records.models.fees import FeeLineItem
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestEvidenceNote, RequestExemptionDecision
from townlight_records.models.records_files import RequestFileEvidence, RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestDocument
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestPublicStatus,
    RequestTimeline,
)
from townlight_records.models.search import SearchQuery, SearchResult


def epoch(value):
    return int(value.timestamp()) if value is not None else None


PAGE_DEFAULT = 50
PAGE_MAX = 100
SUMMARY_CHARS = 1000
PREVIEW_CHARS = 1000
FIELD_CHARS = 500
TITLE_CHARS = 500
SNIPPET_CHARS = 500
CITATION_CHARS = 300
STATUS_CHARS = 200


def _cut(value, limit: int) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[:limit]


def _make_cursor(*parts) -> str:
    raw = json.dumps(list(parts), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _bad_cursor():
    return ValueError("The page link is not valid. Start again from the first page.")


def _read_cursor(cursor: str, count: int) -> list:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        parts = json.loads(raw.decode("utf-8"))
    except (ValueError, TypeError):
        raise _bad_cursor() from None
    if not isinstance(parts, list) or len(parts) != count:
        raise _bad_cursor()
    return parts


def _read_time(value) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _bad_cursor() from None
    if not isinstance(parsed, datetime) or parsed.tzinfo is None:
        raise _bad_cursor()
    return parsed


def _read_uuid(value) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (TypeError, ValueError, AttributeError):
        raise _bad_cursor() from None


def _read_int(value) -> int:
    try:
        if isinstance(value, bool):
            raise TypeError
        return int(value)
    except (TypeError, ValueError):
        raise _bad_cursor() from None


def _like(column, term: str):
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


def _any_like(columns, term: str):
    return or_(*(_like(column, term) for column in columns))


def _request_search(term: str):
    """Server-side search for a request, matching the fields the app searches today.

    Each related table is opened once through IN (subquery), never once per request,
    so a search over thousands of requests stays one pass per table.
    """
    def any_request_matching(model, columns):
        return RecordsRequest.id.in_(select(model.request_id).where(_any_like(columns, term)))

    return or_(
        _any_like([
            RecordsRequest.public_tracking_number, RecordsRequest.requester_name,
            RecordsRequest.submitted_via, RecordsRequest.description,
            RecordsRequest.display_status, cast(RecordsRequest.status, Text),
            RecordsRequest.deadline_label, RecordsRequest.deadline_basis,
            RecordsRequest.requester_contact, RecordsRequest.assigned_label,
            RecordsRequest.fee_estimate_text, RecordsRequest.fee_waiver_reason,
            RecordsRequest.response_draft,
        ], term),
        any_request_matching(RequestFileEvidence, [
            RequestFileEvidence.title, RequestFileEvidence.original_path,
            RequestFileEvidence.citation, RequestFileEvidence.added_by,
        ]),
        any_request_matching(RequestReleaseCopy, [
            RequestReleaseCopy.file_name, RequestReleaseCopy.status, RequestReleaseCopy.note,
            RequestReleaseCopy.added_by, RequestReleaseCopy.sha256, RequestReleaseCopy.original_path,
        ]),
        any_request_matching(RequestMessage, [
            RequestMessage.sender_label, RequestMessage.sender_type, RequestMessage.message_text,
        ]),
        any_request_matching(SearchQuery, [
            SearchQuery.query_text, SearchQuery.locations, SearchQuery.reviewer_label,
        ]),
        RecordsRequest.id.in_(select(SearchQuery.request_id).join(
            SearchResult, SearchResult.query_id == SearchQuery.id
        ).where(_any_like([
            SearchResult.title, SearchResult.citation, SearchResult.summary, SearchResult.review_status,
        ], term))),
        any_request_matching(RequestExemptionDecision, [
            RequestExemptionDecision.source, RequestExemptionDecision.kind,
            RequestExemptionDecision.finding, RequestExemptionDecision.decision,
            RequestExemptionDecision.basis, RequestExemptionDecision.reviewer_label,
        ]),
        any_request_matching(RequestArtifact, [RequestArtifact.export_path, RequestArtifact.sha256]),
        any_request_matching(FeeLineItem, [FeeLineItem.description, FeeLineItem.schedule_basis]),
        any_request_matching(RequestPublicStatus, [
            RequestPublicStatus.label, RequestPublicStatus.summary, RequestPublicStatus.status,
        ]),
        any_request_matching(RequestEvidenceNote, [RequestEvidenceNote.content]),
        any_request_matching(RequestTimeline, [
            RequestTimeline.event_type, RequestTimeline.actor_label, RequestTimeline.actor_role,
            RequestTimeline.description, RequestTimeline.internal_note,
        ]),
    )


def _notification_item(row, ids):
    return {"id": legacy_id(row, "notification"), "notification_id": str(row.id),
            "module_id": row.module_id, "record_id": ids.get(row.request_id, ""),
            "audience": row.audience or "", "channel": row.channel, "subject": row.subject or "",
            "body": row.body or "", "status": row.status, "created_at_unix_seconds": epoch(row.created_at),
            "sent_at_unix_seconds": epoch(row.sent_at)}


def _publication_item(row, ids):
    return {"id": legacy_id(row, "publication"), "source_module": "townlight_records",
            "source_record_id": ids.get(row.request_id, ""), "record_type": "records-response",
            "public_payload": row.payload, "payload_hash": row.payload_hash,
            "published_at_unix_seconds": epoch(row.created_at)}


def _audit_item(row):
    return {"id": f"sql-audit-{row.id}", "module_id": "townlight_records" if row.resource_type == "request" else "townlight_core",
            "action": row.action, "summary": str((row.details or {}).get("note", row.action)),
            "created_at_unix_seconds": epoch(row.timestamp), "previous_hash": row.prev_hash,
            "entry_hash": row.entry_hash}


async def _desktop_ids(session, request_ids):
    wanted = {request_id for request_id in request_ids if request_id is not None}
    if not wanted:
        return {}
    rows = (await session.execute(
        select(RecordsRequest.id, RecordsRequest.desktop_id).where(RecordsRequest.id.in_(wanted))
    )).all()
    return {request_id: desktop_id or f"records-{request_id}" for request_id, desktop_id in rows}


async def records_state(session):
    requests = (await session.execute(select(RecordsRequest).order_by(
        RecordsRequest.created_at.desc(), RecordsRequest.id
    ))).scalars().all()
    ids = {req.id: req.desktop_id or f"records-{req.id}" for req in requests}
    notifications = (await session.execute(select(NotificationLog).where(
        NotificationLog.module_id == "townlight_records"
    ).order_by(NotificationLog.created_at.desc(), NotificationLog.id))).scalars().all()
    publications = (await session.execute(select(RequestPublication).order_by(RequestPublication.created_at.desc()))).scalars().all()
    audit = (await session.execute(select(AuditLog).where(AuditLog.resource_type == "request")
                                  .order_by(AuditLog.id.desc()))).scalars().all()
    return RecordsStateRead(
        records_requests=[await request_view(session, req) for req in requests],
        notification_events=[_notification_item(row, ids) for row in notifications],
        publication_events=[_publication_item(row, ids) for row in publications],
        audit_entries=[_audit_item(row) for row in audit],
    )


def legacy_id(row, prefix):
    return row.legacy_id if row.legacy_id is not None else f"{prefix}-{row.id}"


async def ordered_rows(session, model, request_id):
    return (await session.execute(select(model).where(model.request_id == request_id).order_by(
        model.position.asc().nulls_last(), model.created_at.asc(), model.id.asc()
    ))).scalars().all()


async def request_view(session, req):
    notes = defaultdict(list)
    for row in await ordered_rows(session, RequestEvidenceNote, req.id):
        notes[row.kind].append(row.content)
    receipts = []
    for row in await ordered_rows(session, SearchQuery, req.id):
        results = (await session.execute(select(SearchResult).where(
            SearchResult.query_id == row.id
        ).order_by(SearchResult.rank, SearchResult.id))).scalars().all()
        receipts.append({
            "id": legacy_id(row, "records-search-session"), "query": row.query_text,
            "locations": row.locations or "", "reviewer": row.reviewer_label or "",
            "created_at_unix_seconds": epoch(row.created_at),
            "results": [{"id": legacy_id(result, "records-search-result"),
                         "title": result.title or "", "citation": result.citation or "",
                         "summary": result.summary or "", "status": result.review_status or ""}
                        for result in results],
        })
    documents = []
    for evidence in await ordered_rows(session, RequestFileEvidence, req.id):
        link = await session.get(RequestDocument, evidence.id)
        document = await session.get(Document, link.document_id)
        from townlight_records.requests.planning_sources import validate_document
        await validate_document(session, document)
        copy = await session.scalar(select(RequestReleaseCopy).where(
            RequestReleaseCopy.attachment_id == evidence.id
        ).order_by(RequestReleaseCopy.position.desc()).limit(1))
        item = {"id": legacy_id(evidence, "records-document"), "attachment_id": str(evidence.id),
                    "title": evidence.title, "original_path": evidence.original_path, "stored_path": document.source_path,
                    "citation": evidence.citation, "sha256": document.file_hash, "size_bytes": document.file_size,
                    "status": f"{copy.status} attached" if copy else "attached for response review",
                    "added_by": evidence.added_by, "created_at_unix_seconds": epoch(evidence.created_at)}
        if copy:
            item.update(release_original_path=copy.original_path, release_stored_path=copy.stored_path,
                        release_file_name=copy.file_name, release_sha256=copy.sha256,
                        release_size_bytes=copy.size_bytes, release_status=copy.status, release_note=copy.note,
                        release_added_by=copy.added_by, release_added_at_unix_seconds=epoch(copy.created_at))
        documents.append(item)
    artifacts = (await session.execute(select(RequestArtifact).where(
        RequestArtifact.request_id == req.id, RequestArtifact.completed_at.is_not(None)
    ).order_by(RequestArtifact.position.asc().nulls_last(), RequestArtifact.completed_at, RequestArtifact.id))).scalars().all()
    return RecordsView(
        release_packages=[dict(id=legacy_id(row, "records-release-package"), export_path=row.export_path,
                               package_hash=row.sha256, created_at_unix_seconds=epoch(row.completed_at),
                               **{key: getattr(row, key) for key in ("document_count", "release_artifact_count",
                                  "search_session_count", "release_count", "redacted_count", "exempt_count")})
                          for row in artifacts if row.kind == "release-package"],
        documents=documents,
        request_id=str(req.id),
        id=req.desktop_id or f"records-{req.id}", public_tracking_number=req.public_tracking_number or "",
        requester=req.requester_name, requester_contact=req.requester_contact, submitted_via=req.submitted_via,
        summary=req.description, deadline=req.deadline_label, deadline_basis=req.deadline_basis,
        status=req.display_status or req.status.value, assigned_to=req.assigned_label,
        clarification_notes=notes["clarification"], search_notes=notes["search"], search_sessions=receipts,
        exemption_reviews=notes["exemption"], citations=notes["citation"],
        approval_notes=notes["approval"], exports=notes["export"] + [row.export_path for row in artifacts if row.kind == "response"], response_draft=req.response_draft or "",
        fee_estimate=req.fee_estimate_text, fee_waiver_reason=req.fee_waiver_reason,
        fee_line_items=[{"id": legacy_id(row, "records-fee-line"), "description": row.description,
                         "schedule_basis": row.schedule_basis, "amount_cents": int(row.total * 100),
                         "created_at_unix_seconds": epoch(row.created_at)}
                        for row in await ordered_rows(session, FeeLineItem, req.id)],
        exemption_decisions=[{"id": legacy_id(row, "records-exemption-decision"), "source": row.source,
                              "kind": row.kind, "finding": row.finding, "decision": row.decision,
                              "basis": row.basis, "reviewer": row.reviewer_label,
                              "created_at_unix_seconds": epoch(row.created_at)}
                             for row in await ordered_rows(session, RequestExemptionDecision, req.id)],
        timeline=[{"id": legacy_id(row, "records-timeline"), "action": row.event_type,
                   "actor": row.actor_label if row.actor_label is not None else (row.actor_role or ""),
                   "note": row.description, "created_at_unix_seconds": epoch(row.created_at)}
                  for row in await ordered_rows(session, RequestTimeline, req.id)],
        public_status_events=[{"id": legacy_id(row, "records-public-status"), "label": row.label,
                               "summary": row.summary, "status": row.status,
                               "created_at_unix_seconds": epoch(row.created_at)}
                              for row in await ordered_rows(session, RequestPublicStatus, req.id)],
        messages=[{"id": legacy_id(row, "records-message"), "author": row.sender_label or row.sender_type,
                   "author_role": row.sender_type, "body": row.message_text,
                   "visibility": "internal" if row.is_internal else "requester thread",
                   "created_at_unix_seconds": epoch(row.created_at)}
                  for row in await ordered_rows(session, RequestMessage, req.id)],
        deadline_reviewed_at_unix_seconds=epoch(req.deadline_reviewed_at),
        approved_at_unix_seconds=epoch(req.approved_at), fulfilled_at_unix_seconds=epoch(req.fulfilled_at),
        closed_at_unix_seconds=epoch(req.closed_at), created_at_unix_seconds=epoch(req.created_at),
    )


async def _request_counts(session, request_ids):
    if not request_ids:
        return {}
    counts = {request_id: {} for request_id in request_ids}

    async def grouped(model, name, *conditions):
        rows = (await session.execute(
            select(model.request_id, func.count()).where(
                model.request_id.in_(request_ids), *conditions
            ).group_by(model.request_id)
        )).all()
        for request_id, number in rows:
            if request_id in counts:
                counts[request_id][name] = int(number)

    await grouped(RequestFileEvidence, "document_count")
    await grouped(RequestMessage, "message_count")
    await grouped(RequestTimeline, "timeline_count")
    await grouped(SearchQuery, "search_session_count")
    await grouped(RequestExemptionDecision, "exemption_decision_count")
    await grouped(FeeLineItem, "fee_line_item_count")
    await grouped(RequestArtifact, "release_package_count",
                  RequestArtifact.kind == "release-package", RequestArtifact.completed_at.is_not(None))
    await grouped(RequestPublicStatus, "public_status_event_count")
    await grouped(RequestEvidenceNote, "clarification_note_count", RequestEvidenceNote.kind == "clarification")
    await grouped(RequestEvidenceNote, "search_note_count", RequestEvidenceNote.kind == "search")
    for values in counts.values():
        for name in ("document_count", "message_count", "timeline_count", "search_session_count",
                     "exemption_decision_count", "fee_line_item_count", "release_package_count",
                     "public_status_event_count", "clarification_note_count", "search_note_count"):
            values.setdefault(name, 0)
    return counts


def _request_summary(req, counts):
    return {
        "id": _cut(req.desktop_id or f"records-{req.id}", FIELD_CHARS),
        "request_id": str(req.id),
        "public_tracking_number": _cut(req.public_tracking_number or "", FIELD_CHARS),
        "requester": _cut(req.requester_name, FIELD_CHARS),
        "requester_contact": _cut(req.requester_contact, FIELD_CHARS),
        "submitted_via": _cut(req.submitted_via, FIELD_CHARS),
        "summary": _cut(req.description, SUMMARY_CHARS),
        "status": _cut(req.display_status or req.status.value, FIELD_CHARS),
        "assigned_to": _cut(req.assigned_label, FIELD_CHARS),
        "deadline": _cut(req.deadline_label, FIELD_CHARS),
        "deadline_basis": _cut(req.deadline_basis, FIELD_CHARS),
        "fee_estimate": _cut(req.fee_estimate_text, PREVIEW_CHARS),
        "created_at_unix_seconds": epoch(req.created_at),
        "deadline_reviewed_at_unix_seconds": epoch(req.deadline_reviewed_at),
        "approved_at_unix_seconds": epoch(req.approved_at),
        "fulfilled_at_unix_seconds": epoch(req.fulfilled_at),
        "closed_at_unix_seconds": epoch(req.closed_at),
        "document_count": int(counts["document_count"] or 0),
        "message_count": int(counts["message_count"] or 0),
        "timeline_count": int(counts["timeline_count"] or 0),
        "search_session_count": int(counts["search_session_count"] or 0),
        "exemption_decision_count": int(counts["exemption_decision_count"] or 0),
        "fee_line_item_count": int(counts["fee_line_item_count"] or 0),
        "release_package_count": int(counts["release_package_count"] or 0),
        "public_status_event_count": int(counts["public_status_event_count"] or 0),
        "clarification_note_count": int(counts["clarification_note_count"] or 0),
        "search_note_count": int(counts["search_note_count"] or 0),
    }


def _page_limits(limit: int):
    if not 1 <= limit <= PAGE_MAX:
        raise ValueError(f"limit must be between 1 and {PAGE_MAX}.")


async def records_request_page(session, *, limit: int = PAGE_DEFAULT, cursor: str | None = None,
                               q: str | None = None) -> dict:
    """One bounded page of request summaries, newest first. Detail is a separate call."""
    _page_limits(limit)
    term = (q or "").strip()
    conditions = [_request_search(term)] if term else []
    total = int(await session.scalar(
        select(func.count()).select_from(RecordsRequest).where(*conditions)
    ) or 0)
    statement = select(RecordsRequest).where(*conditions)
    if cursor:
        created_text, request_id_text = _read_cursor(cursor, 2)
        cursor_time, cursor_id = _read_time(created_text), _read_uuid(request_id_text)
        statement = statement.where(or_(
            RecordsRequest.created_at < cursor_time,
            and_(RecordsRequest.created_at == cursor_time, RecordsRequest.id < cursor_id),
        ))
    rows = (await session.execute(
        statement.order_by(RecordsRequest.created_at.desc(), RecordsRequest.id.desc()).limit(limit + 1)
    )).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    counts = await _request_counts(session, [row.id for row in rows])
    next_cursor = _make_cursor(rows[-1].created_at.isoformat(), str(rows[-1].id)) if more and rows else None
    return {"items": [_request_summary(row, counts[row.id]) for row in rows],
            "next_cursor": next_cursor, "total": total}


async def records_notification_page(session, *, limit: int = PAGE_DEFAULT, cursor: str | None = None,
                                    q: str | None = None) -> dict:
    _page_limits(limit)
    term = (q or "").strip()
    conditions = [NotificationLog.module_id == "townlight_records"]
    if term:
        conditions.append(_any_like([
            NotificationLog.subject, NotificationLog.body, NotificationLog.audience,
            NotificationLog.channel, NotificationLog.status, NotificationLog.module_id,
        ], term))
    total = int(await session.scalar(select(func.count()).select_from(NotificationLog).where(*conditions)) or 0)
    statement = select(NotificationLog).where(*conditions)
    if cursor:
        created_text, id_text = _read_cursor(cursor, 2)
        cursor_time, cursor_id = _read_time(created_text), _read_uuid(id_text)
        statement = statement.where(or_(
            NotificationLog.created_at < cursor_time,
            and_(NotificationLog.created_at == cursor_time, NotificationLog.id < cursor_id),
        ))
    rows = (await session.execute(
        statement.order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc()).limit(limit + 1)
    )).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    ids = await _desktop_ids(session, [row.request_id for row in rows])
    next_cursor = _make_cursor(rows[-1].created_at.isoformat(), str(rows[-1].id)) if more and rows else None
    items = []
    for row in rows:
        item = _notification_item(row, ids)
        item["id"] = _cut(item["id"], FIELD_CHARS)
        item["record_id"] = _cut(item["record_id"], FIELD_CHARS)
        item["audience"] = _cut(item["audience"], FIELD_CHARS)
        item["channel"] = _cut(item["channel"], FIELD_CHARS)
        item["status"] = _cut(item["status"], FIELD_CHARS)
        item["subject"] = _cut(item["subject"], TITLE_CHARS)
        item["body"] = _cut(item["body"], PREVIEW_CHARS)
        items.append(item)
    return {"items": items, "next_cursor": next_cursor, "total": total}


async def records_publication_page(session, *, limit: int = PAGE_DEFAULT, cursor: str | None = None,
                                   q: str | None = None) -> dict:
    _page_limits(limit)
    term = (q or "").strip()
    conditions = []
    if term:
        conditions.append(_any_like([
            RequestPublication.payload, RequestPublication.payload_hash, RequestPublication.legacy_id,
        ], term))
    total = int(await session.scalar(
        select(func.count()).select_from(RequestPublication).where(*conditions)
    ) or 0)
    statement = select(RequestPublication).where(*conditions)
    if cursor:
        created_text, id_text = _read_cursor(cursor, 2)
        cursor_time, cursor_id = _read_time(created_text), _read_uuid(id_text)
        statement = statement.where(or_(
            RequestPublication.created_at < cursor_time,
            and_(RequestPublication.created_at == cursor_time, RequestPublication.id < cursor_id),
        ))
    rows = (await session.execute(
        statement.order_by(RequestPublication.created_at.desc(), RequestPublication.id.desc()).limit(limit + 1)
    )).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    ids = await _desktop_ids(session, [row.request_id for row in rows])
    next_cursor = _make_cursor(rows[-1].created_at.isoformat(), str(rows[-1].id)) if more and rows else None
    items = []
    for row in rows:
        item = _publication_item(row, ids)
        item["id"] = _cut(item["id"], FIELD_CHARS)
        item["source_record_id"] = _cut(item["source_record_id"], FIELD_CHARS)
        item["payload_hash"] = _cut(item["payload_hash"], FIELD_CHARS)
        item["public_payload"] = _cut(item["public_payload"], PREVIEW_CHARS)
        items.append(item)
    return {"items": items, "next_cursor": next_cursor, "total": total}


async def records_audit_page(session, *, limit: int = PAGE_DEFAULT, cursor: str | None = None,
                             q: str | None = None) -> dict:
    _page_limits(limit)
    term = (q or "").strip()
    conditions = [AuditLog.resource_type == "request"]
    if term:
        note = func.coalesce(AuditLog.details.op("->>")("note"), AuditLog.action)
        conditions.append(_any_like([AuditLog.action, AuditLog.resource_id, note], term))
    total = int(await session.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0)
    statement = select(AuditLog).where(*conditions)
    if cursor:
        cursor_id = _read_int(_read_cursor(cursor, 1)[0])
        statement = statement.where(AuditLog.id < cursor_id)
    rows = (await session.execute(
        statement.order_by(AuditLog.id.desc()).limit(limit + 1)
    )).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = _make_cursor(str(rows[-1].id)) if more and rows else None
    items = []
    for row in rows:
        item = _audit_item(row)
        item["action"] = _cut(item["action"], FIELD_CHARS)
        item["summary"] = _cut(item["summary"], SNIPPET_CHARS)
        items.append(item)
    return {"items": items, "next_cursor": next_cursor, "total": total}


async def records_search_page(session, *, limit: int = PAGE_DEFAULT, cursor: str | None = None,
                              q: str | None = None) -> dict:
    """One bounded page of search results across requests, notifications, publications and audit."""
    _page_limits(limit)
    term = (q or "").strip()
    if not term:
        raise ValueError("Enter words to search for.")
    audit_note = func.coalesce(AuditLog.details.op("->>")("note"), AuditLog.action)
    notification_condition = and_(
        NotificationLog.module_id == "townlight_records",
        _any_like([NotificationLog.subject, NotificationLog.body, NotificationLog.audience,
                   NotificationLog.channel, NotificationLog.status], term),
    )
    publication_condition = _any_like([
        RequestPublication.payload, RequestPublication.payload_hash, RequestPublication.legacy_id,
    ], term)
    audit_condition = and_(
        AuditLog.resource_type == "request",
        _any_like([AuditLog.action, AuditLog.resource_id, audit_note], term),
    )
    selects = [
        select(
            literal(0).label("kind_rank"),
            RecordsRequest.created_at.label("sort_dt"),
            cast(RecordsRequest.id, Text).label("sort_id"),
            cast(literal("request"), Text).label("kind"),
            func.coalesce(cast(RecordsRequest.desktop_id, Text),
                          func.concat(literal("records-"), cast(RecordsRequest.id, Text))).label("id"),
            cast(RecordsRequest.id, Text).label("request_id"),
            func.concat(literal("Records request: "),
                        func.coalesce(RecordsRequest.requester_name, literal(""))).label("title"),
            cast(RecordsRequest.description, Text).label("snippet"),
            func.coalesce(RecordsRequest.public_tracking_number,
                          literal("Local records request")).label("citation"),
            func.coalesce(RecordsRequest.display_status,
                          cast(RecordsRequest.status, Text)).label("status"),
        ).where(_request_search(term)),
        select(
            literal(1).label("kind_rank"),
            NotificationLog.created_at.label("sort_dt"),
            cast(NotificationLog.id, Text).label("sort_id"),
            cast(literal("notification"), Text).label("kind"),
            func.coalesce(NotificationLog.legacy_id,
                          func.concat(literal("notification-"), cast(NotificationLog.id, Text))).label("id"),
            cast(NotificationLog.request_id, Text).label("request_id"),
            func.concat(literal("Notification: "),
                        func.coalesce(NotificationLog.subject, literal(""))).label("title"),
            cast(NotificationLog.body, Text).label("snippet"),
            func.coalesce(NotificationLog.channel, literal("")).label("citation"),
            cast(NotificationLog.status, Text).label("status"),
        ).where(notification_condition),
        select(
            literal(2).label("kind_rank"),
            RequestPublication.created_at.label("sort_dt"),
            cast(RequestPublication.id, Text).label("sort_id"),
            cast(literal("publication"), Text).label("kind"),
            func.coalesce(RequestPublication.legacy_id,
                          func.concat(literal("publication-"), cast(RequestPublication.id, Text))).label("id"),
            cast(RequestPublication.request_id, Text).label("request_id"),
            func.concat(literal("Publication: "), func.substr(RequestPublication.payload, 1, 80)).label("title"),
            cast(RequestPublication.payload, Text).label("snippet"),
            cast(literal("townlight_records"), Text).label("citation"),
            cast(literal("published"), Text).label("status"),
        ).where(publication_condition),
        select(
            literal(3).label("kind_rank"),
            AuditLog.timestamp.label("sort_dt"),
            cast(AuditLog.id, Text).label("sort_id"),
            cast(literal("audit"), Text).label("kind"),
            func.concat(literal("sql-audit-"), cast(AuditLog.id, Text)).label("id"),
            cast(AuditLog.resource_id, Text).label("request_id"),
            func.concat(literal("Audit: "), AuditLog.action).label("title"),
            cast(audit_note, Text).label("snippet"),
            func.coalesce(cast(AuditLog.resource_type, Text), literal("")).label("citation"),
            cast(literal(""), Text).label("status"),
        ).where(audit_condition),
    ]
    union = union_all(*selects).subquery("records_search")
    total = int(await session.scalar(select(func.count()).select_from(union)) or 0)
    statement = select(union)
    if cursor:
        rank_text, time_text, sort_id = _read_cursor(cursor, 3)
        rank = _read_int(rank_text)
        if rank not in (0, 1, 2, 3) or not isinstance(sort_id, str):
            raise _bad_cursor()
        cursor_time = _read_time(time_text)
        statement = statement.where(or_(
            union.c.kind_rank > rank,
            and_(union.c.kind_rank == rank, union.c.sort_dt < cursor_time),
            and_(union.c.kind_rank == rank, union.c.sort_dt == cursor_time, union.c.sort_id < sort_id),
        ))
    rows = (await session.execute(
        statement.order_by(union.c.kind_rank.asc(), union.c.sort_dt.desc(), union.c.sort_id.desc()).limit(limit + 1)
    )).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [{
        "module_id": "townlight_records", "kind": row.kind, "id": _cut(row.id, TITLE_CHARS),
        "request_id": row.request_id, "title": _cut(row.title, TITLE_CHARS),
        "snippet": _cut(row.snippet, SNIPPET_CHARS), "citation": _cut(row.citation, CITATION_CHARS),
        "status": _cut(row.status, STATUS_CHARS),
    } for row in rows]
    next_cursor = (_make_cursor(str(rows[-1].kind_rank), rows[-1].sort_dt.isoformat(), rows[-1].sort_id)
                   if more and rows else None)
    return {"items": items, "next_cursor": next_cursor, "total": total}

"""Read-only translation of canonical Records rows into the accepted view."""

from collections import defaultdict
from typing import NamedTuple

from sqlalchemy import any_, select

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

_PACKAGE_COUNTS = ("document_count", "release_artifact_count", "search_session_count",
                   "release_count", "redacted_count", "exempt_count")


class _Rows(NamedTuple):
    """The rows of several requests, each group in the order of the view."""

    notes: dict
    searches: dict
    results: dict
    evidence: dict
    documents: dict
    copies: dict
    artifacts: dict
    fees: dict
    decisions: dict
    timeline: dict
    statuses: dict
    messages: dict


def epoch(value):
    return int(value.timestamp()) if value is not None else None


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
        records_requests=await request_views(session, requests),
        notification_events=[{"id": legacy_id(row, "notification"), "notification_id": str(row.id),
                                  "module_id": row.module_id, "record_id": ids.get(row.request_id, ""),
                                  "audience": row.audience or "", "channel": row.channel, "subject": row.subject or "",
                                  "body": row.body or "", "status": row.status, "created_at_unix_seconds": epoch(row.created_at),
                                  "sent_at_unix_seconds": epoch(row.sent_at)} for row in notifications],
        publication_events=[{"id": legacy_id(row, "publication"), "source_module": "townlight_records",
                                 "source_record_id": ids.get(row.request_id, ""), "record_type": "records-response",
                                 "public_payload": row.payload, "payload_hash": row.payload_hash,
                                 "published_at_unix_seconds": epoch(row.created_at)} for row in publications],
        audit_entries=[{"id": f"sql-audit-{row.id}", "module_id": "townlight_records" if row.resource_type == "request" else "townlight_core",
                            "action": row.action, "summary": str((row.details or {}).get("note", row.action)),
                            "created_at_unix_seconds": epoch(row.timestamp), "previous_hash": row.prev_hash,
                            "entry_hash": row.entry_hash} for row in audit],
    )


def legacy_id(row, prefix):
    return row.legacy_id if row.legacy_id is not None else f"{prefix}-{row.id}"


def _grouped(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[getattr(row, key)].append(row)
    return groups


async def request_view(session, req):
    view, = await request_views(session, [req])
    return view


async def request_views(session, requests):
    """The views of these requests, in the same order. The number of queries is always the same,
    for one request and for thousands. A document of another module is still checked one by one."""
    if not requests:
        return []
    ids = [req.id for req in requests]  # One parameter, so there is no limit on their number.

    async def ordered(model):
        return _grouped(await session.scalars(
            select(model).where(model.request_id == any_(ids)).order_by(
                model.position.asc().nulls_last(), model.created_at.asc(), model.id.asc())),
            "request_id")

    notes = await ordered(RequestEvidenceNote)
    searches = await ordered(SearchQuery)
    results = _grouped(await session.scalars(
        select(SearchResult).join(SearchQuery, SearchQuery.id == SearchResult.query_id)
        .where(SearchQuery.request_id == any_(ids)).order_by(SearchResult.rank, SearchResult.id)),
        "query_id")
    evidence = await ordered(RequestFileEvidence)
    # Not the whole rows: an artifact holds its text, and these can be many.
    documents = {row.attachment_id: row for row in await session.execute(
        select(RequestFileEvidence.id.label("attachment_id"), Document.source_path,
               Document.file_hash, Document.file_size, Document.metadata_)
        .join(RequestDocument, RequestDocument.id == RequestFileEvidence.id)
        .join(Document, Document.id == RequestDocument.document_id)
        .where(RequestFileEvidence.request_id == any_(ids)))}
    copies = {row.attachment_id: row for row in await session.scalars(
        select(RequestReleaseCopy)
        .join(RequestFileEvidence, RequestFileEvidence.id == RequestReleaseCopy.attachment_id)
        .where(RequestFileEvidence.request_id == any_(ids))
        .order_by(RequestReleaseCopy.position))}  # The last one stays.
    artifacts = _grouped(await session.execute(
        select(*(getattr(RequestArtifact, name) for name in (
            "id", "request_id", "legacy_id", "kind", "sha256", "export_path", "completed_at",
            *_PACKAGE_COUNTS)))
        .where(RequestArtifact.request_id == any_(ids), RequestArtifact.completed_at.is_not(None))
        .order_by(RequestArtifact.position.asc().nulls_last(), RequestArtifact.completed_at,
                  RequestArtifact.id)), "request_id")
    rows = _Rows(notes, searches, results, evidence, documents, copies, artifacts,
                 await ordered(FeeLineItem), await ordered(RequestExemptionDecision),
                 await ordered(RequestTimeline), await ordered(RequestPublicStatus),
                 await ordered(RequestMessage))
    return [await _view(session, req, rows) for req in requests]


async def _view(session, req, rows):
    notes = defaultdict(list)
    for row in rows.notes[req.id]:
        notes[row.kind].append(row.content)
    receipts = []
    for row in rows.searches[req.id]:
        results = rows.results[row.id]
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
    for evidence in rows.evidence[req.id]:
        document = rows.documents[evidence.id]
        from townlight_records.requests.planning_sources import validate_document
        await validate_document(session, document)
        copy = rows.copies.get(evidence.id)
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
    artifacts = rows.artifacts[req.id]
    return RecordsView(
        release_packages=[dict(id=legacy_id(row, "records-release-package"), export_path=row.export_path,
                               package_hash=row.sha256, created_at_unix_seconds=epoch(row.completed_at),
                               **{key: getattr(row, key) for key in _PACKAGE_COUNTS})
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
                        for row in rows.fees[req.id]],
        exemption_decisions=[{"id": legacy_id(row, "records-exemption-decision"), "source": row.source,
                              "kind": row.kind, "finding": row.finding, "decision": row.decision,
                              "basis": row.basis, "reviewer": row.reviewer_label,
                              "created_at_unix_seconds": epoch(row.created_at)}
                             for row in rows.decisions[req.id]],
        timeline=[{"id": legacy_id(row, "records-timeline"), "action": row.event_type,
                   "actor": row.actor_label if row.actor_label is not None else (row.actor_role or ""),
                   "note": row.description, "created_at_unix_seconds": epoch(row.created_at)}
                  for row in rows.timeline[req.id]],
        public_status_events=[{"id": legacy_id(row, "records-public-status"), "label": row.label,
                               "summary": row.summary, "status": row.status,
                               "created_at_unix_seconds": epoch(row.created_at)}
                              for row in rows.statuses[req.id]],
        messages=[{"id": legacy_id(row, "records-message"), "author": row.sender_label or row.sender_type,
                   "author_role": row.sender_type, "body": row.message_text,
                   "visibility": "internal" if row.is_internal else "requester thread",
                   "created_at_unix_seconds": epoch(row.created_at)}
                  for row in rows.messages[req.id]],
        deadline_reviewed_at_unix_seconds=epoch(req.deadline_reviewed_at),
        approved_at_unix_seconds=epoch(req.approved_at), fulfilled_at_unix_seconds=epoch(req.fulfilled_at),
        closed_at_unix_seconds=epoch(req.closed_at), created_at_unix_seconds=epoch(req.created_at),
    )

"""Phase 3: paged Records state (fault 5.3). Every response stays bounded."""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import insert, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import INTAKE
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414 - explicit re-export for type checkers
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414 - explicit re-export for type checkers
from townlight_records.models.audit import AuditLog
from townlight_records.models.document import DataSource, Document, IngestionStatus, SourceType
from townlight_records.models.fees import FeeLineItem
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestEvidenceNote, RequestExemptionDecision
from townlight_records.models.records_files import RequestFileEvidence, RequestReleaseCopy
from townlight_records.models.request import (
    InclusionStatus,
    RecordsRequest,
    RequestDocument,
    RequestStatus,
)
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestPublicStatus,
    RequestTimeline,
)

HEADERS = lambda proof: {"X-Townlight-Session": proof}  # noqa: E731

NEW_ROUTES = [
    "/desktop/v1/records-requests",
    f"/desktop/v1/records-requests/{uuid.uuid4()}/view",
    "/desktop/v1/records-notifications",
    "/desktop/v1/records-publications",
    "/desktop/v1/records-audit",
    "/desktop/v1/records-search?q=alpha",
]


async def _intake(api, proof):
    response = await api.post("/desktop/v1/requests", json=INTAKE, headers=HEADERS(proof))
    assert response.status_code == 201, response.text
    return response.json()


async def _insert_many(session, model, rows, chunk=500):
    for start in range(0, len(rows), chunk):
        await session.execute(insert(model), rows[start:start + chunk])


@pytest.mark.asyncio
async def test_paged_routes_require_session_and_domain(native_api):
    api, proof, _, app = native_api
    for url in NEW_ROUTES:
        assert (await api.get(url)).status_code == 401, url
    app.state.desktop_domain_enabled = False
    for url in NEW_ROUTES:
        assert (await api.get(url, headers=HEADERS(proof))).status_code == 503, url


@pytest.mark.asyncio
async def test_summary_page_matches_full_view_and_pages_newest_first(native_api):
    api, proof, actor_id, _ = native_api
    first = await _intake(api, proof)
    second = await _intake(api, proof)
    third = await _intake(api, proof)
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    async with session_factory() as session:
        for offset, created in enumerate([first, second, third]):
            req = await session.get(RecordsRequest, uuid.UUID(created["id"]))
            req.created_at = base + timedelta(hours=offset)
            req.description = "Trail maintenance records " + "x" * 2000 if offset == 2 else req.description
            if offset == 0:
                req.requester_contact = "c" * 3000
                req.submitted_via = "v" * 3000
                req.assigned_label = "a" * 3000
                req.deadline_basis = "b" * 3000
        req_id = uuid.UUID(first["id"])
        session.add(RequestEvidenceNote(id=uuid.uuid4(), request_id=req_id, kind="clarification",
                                        position=0, content="Clarification alpha note",
                                        actor_id=actor_id, created_at=base))
        session.add(RequestEvidenceNote(id=uuid.uuid4(), request_id=req_id, kind="search",
                                        position=0, content="Search omega note",
                                        actor_id=actor_id, created_at=base))
        session.add(RequestMessage(id=uuid.uuid4(), request_id=req_id, sender_type="staff",
                                   sender_label="Synthetic Clerk", message_text="Requester message beta",
                                   is_internal=False, position=0, created_at=base))
        session.add(RequestExemptionDecision(id=uuid.uuid4(), request_id=req_id, position=0,
                                             source="Synthetic law", kind="statutory",
                                             finding="Finding gamma", decision="release",
                                             basis="Synthetic basis", reviewer_label="Synthetic Reviewer",
                                             actor_id=actor_id, created_at=base))
        session.add(RequestTimeline(id=uuid.uuid4(), request_id=req_id, event_type="synthetic-event",
                                    actor_label="Synthetic Clerk", description="Timeline delta",
                                    position=0, created_at=base))
        session.add(RequestPublicStatus(id=uuid.uuid4(), request_id=req_id, label="Public label",
                                        summary="Public epsilon", status="review", position=0,
                                        created_at=base))
        session.add(FeeLineItem(id=uuid.uuid4(), request_id=req_id, description="Copy fee zeta",
                                quantity=1, unit_price=Decimal("1.00"), total=Decimal("1.00"),
                                status="estimated", schedule_basis="Synthetic fee schedule",
                                position=0, created_at=base))
        session.add(RequestExemptionDecision(id=uuid.uuid4(), request_id=req_id, position=1,
                                             source="Other", kind="other", finding="Other",
                                             decision="release", basis="Other", reviewer_label="Other",
                                             actor_id=actor_id, created_at=base))
        await session.commit()
    headers = HEADERS(proof)
    one = await api.get("/desktop/v1/records-requests?limit=2", headers=headers)
    assert one.status_code == 200, one.text
    page = one.json()
    assert page["total"] == 3 and len(page["items"]) == 2 and page["next_cursor"]
    # Newest first: third, then second.
    assert [item["request_id"] for item in page["items"]] == [third["id"], second["id"]]
    # The summary is bounded even when the stored description is long.
    newest = page["items"][0]
    assert len(newest["summary"]) == 1000 and len(page["items"][1]["summary"]) < 1000
    two = await api.get(f"/desktop/v1/records-requests?limit=2&cursor={page['next_cursor']}", headers=headers)
    assert two.status_code == 200, two.text
    rest = two.json()
    assert [item["request_id"] for item in rest["items"]] == [first["id"]] and rest["next_cursor"] is None
    # Every summary field matches the full view; counts match its arrays.
    for item in page["items"] + rest["items"]:
        view = (await api.get(f"/desktop/v1/records-requests/{item['request_id']}/view", headers=headers)).json()
        assert view == (await api.get(f"/desktop/v1/requests/{item['request_id']}/view", headers=headers)).json()
        assert item["id"] == view["id"] and item["requester"] == view["requester"]
        assert item["status"] == view["status"]
        assert item["created_at_unix_seconds"] == view["created_at_unix_seconds"]
        assert item["document_count"] == len(view["documents"])
        assert item["message_count"] == len(view["messages"])
        assert item["timeline_count"] == len(view["timeline"])
        assert item["search_session_count"] == len(view["search_sessions"])
        assert item["exemption_decision_count"] == len(view["exemption_decisions"])
        assert item["fee_line_item_count"] == len(view["fee_line_items"])
        assert item["release_package_count"] == len(view["release_packages"])
        assert item["public_status_event_count"] == len(view["public_status_events"])
        assert item["clarification_note_count"] == len(view["clarification_notes"])
        assert item["search_note_count"] == len(view["search_notes"])
    # Every scalar text field of the summary is cut to its bound.
    oldest = rest["items"][0]
    for field in ("requester_contact", "submitted_via", "assigned_to", "deadline_basis"):
        assert len(oldest[field]) == 500, field
    # Server-side search reaches request fields and related rows.
    for term, expected in [("Synthetic Resident", 3), ("Trail maintenance", 3), ("Clarification alpha", 1),
                           ("Search omega", 1), ("Requester message beta", 1), ("Finding gamma", 1),
                           ("Timeline delta", 1), ("Public epsilon", 1), ("Copy fee zeta", 1),
                           ("Synthetic fee schedule", 1)]:
        found = await api.get("/desktop/v1/records-requests", params={"q": term}, headers=headers)
        assert found.status_code == 200, found.text
        body = found.json()
        assert body["total"] == expected, term
        if expected == 1:
            assert [item["request_id"] for item in body["items"]] == [first["id"]], term
    # LIKE wildcards are matched literally, and blank search text means no filter.
    for term in ("%", "_", "%Synthetic%"):
        escaped = await api.get("/desktop/v1/records-requests", params={"q": term}, headers=headers)
        assert escaped.status_code == 200 and escaped.json()["total"] == 0, term
    blank = await api.get("/desktop/v1/records-requests", params={"q": "   "}, headers=headers)
    assert blank.status_code == 200 and blank.json()["total"] == 3
    # Limits, bad cursors and unknown ids are refused.
    for url in ["/desktop/v1/records-requests?limit=101", "/desktop/v1/records-requests?limit=0",
                "/desktop/v1/records-requests?cursor=not-a-cursor"]:
        assert (await api.get(url, headers=headers)).status_code == 422, url
    missing = await api.get(f"/desktop/v1/records-requests/{uuid.uuid4()}/view", headers=headers)
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_event_pages_notifications_publications_audit(native_api):
    api, proof, actor_id, _ = native_api
    first = await _intake(api, proof)
    second = await _intake(api, proof)
    headers = HEADERS(proof)
    base = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
    async with session_factory() as session:
        notifications = (await session.execute(select(NotificationLog).order_by(NotificationLog.created_at,
                                                                                  NotificationLog.id))).scalars().all()
        assert len(notifications) == 2
        for index, (row, created) in enumerate(zip(notifications, [base, base + timedelta(minutes=1)])):
            row.created_at = created
            row.subject = f"Synthetic notification subject {index}"
            row.body = f"Synthetic notification body {index}" if index == 0 else "b" * 3000
        session.add(RequestPublication(id=uuid.uuid4(), request_id=uuid.UUID(first["id"]),
                                       legacy_id=None, payload='{"synthetic": "publication one"}',
                                       payload_hash="a" * 64, actor_id=actor_id, created_at=base))
        session.add(RequestPublication(id=uuid.uuid4(), request_id=uuid.UUID(second["id"]),
                                       legacy_id=None, payload="Synthetic long publication " + "p" * 2500,
                                       payload_hash="h" * 3000, actor_id=actor_id,
                                       created_at=base + timedelta(minutes=1)))
        await session.commit()
    # Notifications: newest first, bounded page, search and cursor.
    notes = await api.get("/desktop/v1/records-notifications?limit=1", headers=headers)
    assert notes.status_code == 200, notes.text
    body = notes.json()
    assert body["total"] == 2 and len(body["items"]) == 1 and body["next_cursor"]
    assert body["items"][0]["subject"] == "Synthetic notification subject 1"
    assert len(body["items"][0]["body"]) == 1000
    assert body["items"][0]["record_id"] == second["desktop_id"]
    assert (await api.get("/desktop/v1/records-notifications?cursor=bad", headers=headers)).status_code == 422
    rest = (await api.get(f"/desktop/v1/records-notifications?limit=1&cursor={body['next_cursor']}",
                          headers=headers)).json()
    assert [item["subject"] for item in rest["items"]] == ["Synthetic notification subject 0"]
    assert rest["next_cursor"] is None
    found = (await api.get("/desktop/v1/records-notifications?q=body+0", headers=headers)).json()
    assert found["total"] == 1 and found["items"][0]["subject"].endswith("0")
    # Publications: same shape as records-state, paged and searchable.
    pubs = await api.get("/desktop/v1/records-publications?limit=1", headers=headers)
    assert pubs.status_code == 200, pubs.text
    pub_body = pubs.json()
    assert pub_body["total"] == 2 and pub_body["items"][0]["source_record_id"] == second["desktop_id"]
    assert len(pub_body["items"][0]["public_payload"]) == 1000 and len(pub_body["items"][0]["payload_hash"]) == 500
    assert (await api.get("/desktop/v1/records-publications?cursor=bad", headers=headers)).status_code == 422
    assert pub_body["next_cursor"]
    rest_pub = (await api.get(f"/desktop/v1/records-publications?cursor={pub_body['next_cursor']}",
                              headers=headers)).json()
    assert [item["source_record_id"] for item in rest_pub["items"]] == [first["desktop_id"]]
    assert (await api.get("/desktop/v1/records-publications?q=publication+one", headers=headers)).json()["total"] == 1
    # Audit: newest first by id, paged and searchable.
    audit = await api.get("/desktop/v1/records-audit?limit=1", headers=headers)
    assert audit.status_code == 200, audit.text
    audit_body = audit.json()
    assert audit_body["total"] >= 2 and len(audit_body["items"]) == 1 and audit_body["next_cursor"]
    assert audit_body["items"][0]["id"].startswith("sql-audit-")
    assert (await api.get("/desktop/v1/records-audit?cursor=bad", headers=headers)).status_code == 422
    page_two = (await api.get(f"/desktop/v1/records-audit?limit=1&cursor={audit_body['next_cursor']}",
                              headers=headers)).json()
    assert page_two["items"][0]["id"] != audit_body["items"][0]["id"]
    filtered = (await api.get("/desktop/v1/records-audit?q=create-records-request", headers=headers)).json()
    assert filtered["total"] == 2 and all(item["action"] == "create-records-request" for item in filtered["items"])
    # The old route still answers with the same full shape.
    old = (await api.get("/desktop/v1/records-state", headers=headers)).json()
    assert len(old["records_requests"]) == 2 and len(old["notification_events"]) == 2
    assert len(old["publication_events"]) == 2 and len(old["audit_entries"]) == audit_body["total"]
    # The old route still returns the uncut publication payload and hash.
    assert len(old["publication_events"][0]["public_payload"]) == len("Synthetic long publication " + "p" * 2500)
    assert len(old["publication_events"][0]["payload_hash"]) == 3000


@pytest.mark.asyncio
async def test_search_returns_bounded_pages_across_sections(native_api):
    api, proof, actor_id, _ = native_api
    created = await _intake(api, proof)
    headers = HEADERS(proof)
    async with session_factory() as session:
        request_row = await session.get(RecordsRequest, uuid.UUID(created["id"]))
        request_row.description = "Synthetic quasar request"
        row = (await session.execute(select(NotificationLog))).scalar_one()
        row.subject = "Synthetic quasar notice"
        session.add(RequestPublication(id=uuid.uuid4(), request_id=uuid.UUID(created["id"]),
                                       payload="Synthetic quasar publication", payload_hash="c" * 64,
                                       actor_id=actor_id))
        await session.commit()
    assert (await api.get("/desktop/v1/records-search", headers=headers)).status_code == 422
    assert (await api.get("/desktop/v1/records-search", params={"q": "   "}, headers=headers)).status_code == 422
    assert (await api.get("/desktop/v1/records-search?q=quasar&limit=101", headers=headers)).status_code == 422
    full = await api.get("/desktop/v1/records-search?q=quasar&limit=100", headers=headers)
    assert full.status_code == 200, full.text
    body = full.json()
    kinds = [item["kind"] for item in body["items"]]
    assert body["total"] == len(kinds) == 3
    assert kinds == ["request", "notification", "publication"]
    assert all(item["module_id"] == "townlight_records" for item in body["items"])
    assert all(item["id"] and item["title"] and item["request_id"] for item in body["items"])
    # Page one item at a time and check the cursor covers everything once.
    seen, cursor = [], None
    for _ in range(5):
        url = "/desktop/v1/records-search?q=quasar&limit=1" + (f"&cursor={cursor}" if cursor else "")
        page = (await api.get(url, headers=headers)).json()
        seen.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert [(item["kind"], item["id"]) for item in seen] == [(item["kind"], item["id"]) for item in body["items"]]
    assert (await api.get("/desktop/v1/records-search?q=quasar&cursor=bad", headers=headers)).status_code == 422
    nothing = (await api.get("/desktop/v1/records-search?q=not-found-anywhere", headers=headers)).json()
    assert nothing == {"items": [], "next_cursor": None, "total": 0}


@pytest.mark.asyncio
async def test_five_thousand_busy_requests_keep_every_page_bounded(native_api):
    """The 5,000 busy-request case that produced a 21.8 MiB answer before paging."""
    api, proof, actor_id, _ = native_api
    headers = HEADERS(proof)
    count = 5000
    base = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    request_ids = [uuid.uuid4() for _ in range(count)]
    document_ids = [uuid.uuid4() for _ in range(count)]
    link_ids = [uuid.uuid4() for _ in range(count)]
    async with session_factory() as session:
        source = DataSource(name="Synthetic busy source", source_type=SourceType.MANUAL_DROP,
                            connection_config={}, created_by=actor_id)
        session.add(source)
        await session.flush()
        requests, documents, links, evidence, copies, publications = [], [], [], [], [], []
        for index in range(count):
            request_id, document_id, link_id = request_ids[index], document_ids[index], link_ids[index]
            created = base + timedelta(seconds=index)
            digest = hashlib.sha256(f"synthetic-busy-{index}".encode()).hexdigest()
            requests.append({
                "id": request_id, "desktop_id": f"records-{request_id}",
                "public_tracking_number": f"REQ-{index:05d}",
                "requester_name": f"Synthetic Requester {index}",
                "requester_contact": f"requester{index}@example.invalid",
                "submitted_via": "Synthetic busy fixture",
                "description": f"Synthetic busy request {index:05d} " + ("details " * 140),
                "status": RequestStatus.IN_REVIEW, "display_status": "Busy review",
                "assigned_label": f"Synthetic Staff {index % 7}",
                "deadline_label": "2026-12-31", "deadline_basis": "Synthetic basis",
                "fee_estimate_text": "Synthetic fee estimate", "fee_waiver_reason": "",
                "created_by": actor_id, "created_at": created, "date_received": created,
                "deadline_reviewed_at": created, "approved_at": created, "fulfilled_at": None,
                "closed_at": None, "version": 1,
                "requester_type": "resident", "scope_assessment": "full", "priority": "normal",
                "fee_waiver_requested": False,
            })
            documents.append({
                "id": document_id, "source_id": source.id,
                "source_path": f"/synthetic/records/{index:05d}.txt",
                "filename": f"synthetic-{index:05d}.txt", "file_type": "txt",
                "file_hash": digest, "file_size": 2048, "display_name": f"Synthetic Paper {index:05d}",
                "original_locked": True, "ingestion_status": IngestionStatus.PENDING, "chunk_count": 0,
            })
            links.append({
                "id": link_id, "request_id": request_id, "document_id": document_id,
                "attached_by": actor_id, "inclusion_status": InclusionStatus.INCLUDED,
                "relevance_note": f"Citation SYN-{index:05d}",
            })
            evidence.append({
                "id": link_id, "request_id": request_id, "position": 0,
                "title": f"Synthetic Paper {index:05d}",
                "original_path": f"/synthetic/records/{index:05d}.txt",
                "citation": f"SYN-{index:05d}", "added_by": "Synthetic Clerk",
            })
            copies.append({
                "id": uuid.uuid4(), "request_id": request_id, "attachment_id": link_id,
                "original_path": f"/synthetic/records/{index:05d}.txt",
                "stored_path": f"/synthetic/copies/{index:05d}.txt",
                "file_name": f"synthetic-{index:05d}.txt", "sha256": digest, "size_bytes": 2048,
                "status": "release-ready copy", "note": "Synthetic release note",
                "added_by": "Synthetic Clerk", "actor_id": actor_id, "position": 0,
                "reused_from_id": None,
            })
            publications.append({
                "id": uuid.uuid4(), "request_id": request_id, "legacy_id": None,
                "payload": f'{{"synthetic": "busy publication {index:05d}"}}',
                "payload_hash": hashlib.sha256(f"publication-{index}".encode()).hexdigest(),
                "actor_id": actor_id, "created_at": created,
            })
        await _insert_many(session, RecordsRequest, requests)
        await _insert_many(session, Document, documents)
        await _insert_many(session, RequestDocument, links)
        await _insert_many(session, RequestFileEvidence, evidence)
        await _insert_many(session, RequestReleaseCopy, copies)
        await _insert_many(session, RequestPublication, publications)
        timelines, messages, notes, decisions, fees, statuses, artifacts, notifications, audits = [], [], [], [], [], [], [], [], []
        for index, request_id in enumerate(request_ids):
            created = base + timedelta(seconds=index)
            for line in range(4):
                timelines.append({
                    "id": uuid.uuid4(), "request_id": request_id, "event_type": "synthetic-event",
                    "actor_label": f"Synthetic Staff {index % 7}",
                    "description": f"Synthetic timeline note {index:05d}/{line}",
                    "position": line, "created_at": created,
                })
            for line in range(3):
                messages.append({
                    "id": uuid.uuid4(), "request_id": request_id,
                    "sender_type": "staff" if line % 2 else "requester",
                    "sender_label": "Synthetic Requester" if line % 2 == 0 else "Synthetic Clerk",
                    "message_text": f"Synthetic message {index:05d}/{line}",
                    "is_internal": False, "position": line, "created_at": created,
                })
            for kind in ("clarification", "search"):
                notes.append({
                    "id": uuid.uuid4(), "request_id": request_id, "kind": kind,
                    "position": 0, "content": f"Synthetic {kind} note {index:05d}",
                    "actor_id": actor_id, "created_at": created,
                })
            decisions.append({
                "id": uuid.uuid4(), "request_id": request_id, "position": 0,
                "source": "Synthetic law", "kind": "statutory",
                "finding": f"Synthetic finding {index:05d}", "decision": "release",
                "basis": "Synthetic basis", "reviewer_label": "Synthetic Reviewer",
                "actor_id": actor_id, "created_at": created,
            })
            fees.append({
                "id": uuid.uuid4(), "request_id": request_id,
                "description": f"Synthetic fee {index:05d}", "quantity": 1,
                "unit_price": Decimal("1.00"), "total": Decimal("1.00"),
                "status": "estimated", "schedule_basis": "Synthetic schedule",
                "position": 0, "created_at": created,
            })
            statuses.append({
                "id": uuid.uuid4(), "request_id": request_id,
                "label": f"Synthetic status {index:05d}",
                "summary": f"Synthetic public summary {index:05d}",
                "status": "review", "position": 0, "created_at": created,
            })
            artifacts.append({
                "id": uuid.uuid4(), "request_id": request_id, "position": 0,
                "kind": "release-package", "content": f"Synthetic package {index:05d}",
                "sha256": hashlib.sha256(f"package-{index}".encode()).hexdigest(),
                "response_sha256": hashlib.sha256(f"response-{index}".encode()).hexdigest(),
                "export_path": f"/synthetic/packages/{index:05d}.zip",
                "actor_id": actor_id, "document_count": 1, "release_artifact_count": 1,
                "search_session_count": 0, "release_count": 1, "redacted_count": 0,
                "exempt_count": 0, "created_at": created, "completed_at": created,
            })
            notifications.append({
                "id": uuid.uuid4(), "request_id": request_id,
                "recipient_email": f"requester{index}@example.invalid",
                "channel": "local notification outbox",
                "subject": f"Synthetic busy notification {index:05d}",
                "body": f"Synthetic busy notification body {index:05d} " + ("notice " * 120),
                "status": "ready to send", "module_id": "townlight_records",
                "audience": "requester", "created_at": created,
            })
            for step in range(2):
                audits.append({
                    "prev_hash": "0" * 64,
                    "entry_hash": hashlib.sha256(f"audit-{index}-{step}".encode()).hexdigest(),
                    "timestamp": created + timedelta(microseconds=step),
                    "user_id": actor_id, "action": "synthetic-busy-action",
                    "resource_type": "request", "resource_id": str(request_id),
                    "details": {"note": f"Synthetic audit note {index:05d}/{step}"},
                    "ai_generated": False,
                })
        await _insert_many(session, RequestTimeline, timelines)
        await _insert_many(session, RequestMessage, messages)
        await _insert_many(session, RequestEvidenceNote, notes)
        await _insert_many(session, RequestExemptionDecision, decisions)
        await _insert_many(session, FeeLineItem, fees)
        await _insert_many(session, RequestPublicStatus, statuses)
        await _insert_many(session, RequestArtifact, artifacts)
        await _insert_many(session, NotificationLog, notifications)
        await _insert_many(session, AuditLog, audits)
        await session.commit()
    # Walk every page of summaries; every answer stays small and the cursor covers all 5,000 once.
    seen, cursor, pages, largest = set(), None, 0, 0
    while True:
        url = "/desktop/v1/records-requests?limit=100" + (f"&cursor={cursor}" if cursor else "")
        response = await api.get(url, headers=headers)
        assert response.status_code == 200, response.text
        largest = max(largest, len(response.content))
        body = response.json()
        assert body["total"] == count
        assert len(body["items"]) <= 100
        for item in body["items"]:
            assert len(json.dumps(item).encode()) < 4096
            seen.add(item["request_id"])
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
        assert pages <= count // 100 + 1
    assert pages == count // 100 and len(seen) == count
    assert largest < 1024 * 1024  # one 100-row page stays under 1 MiB
    # Notifications, publications and audit pages stay bounded too.
    for url in ["/desktop/v1/records-notifications?limit=100",
                "/desktop/v1/records-publications?limit=100",
                "/desktop/v1/records-audit?limit=100"]:
        response = await api.get(url, headers=headers)
        assert response.status_code == 200, (url, response.text)
        body = response.json()
        assert len(body["items"]) == 100 and body["next_cursor"]
        assert len(response.content) < 1024 * 1024, url
    # Server-side search over the 5,000 busy requests returns a bounded first page.
    search = await api.get("/desktop/v1/records-search?q=busy&limit=100", headers=headers)
    assert search.status_code == 200, search.text
    body = search.json()
    assert body["total"] == count * 5  # requests + notifications + publications + 2 audit rows each
    assert len(body["items"]) == 100 and body["next_cursor"]
    assert len(search.content) < 1024 * 1024
    assert all(item["kind"] == "request" for item in body["items"])
    # The search cursor advances into the next page of matching rows without repeating a row.
    later = await api.get(f"/desktop/v1/records-search?q=busy&limit=100&cursor={body['next_cursor']}", headers=headers)
    later_body = later.json()
    first_ids = {item["id"] for item in body["items"]}
    assert later_body["items"] and not ({item["id"] for item in later_body["items"]} & first_ids)

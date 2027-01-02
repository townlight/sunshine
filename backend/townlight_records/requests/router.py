import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.auth.department_authority import enforce_request_department_authority
from townlight_records.auth.dependencies import (
    require_department_filter,
    require_department_or_404,
    require_role,
)
from townlight_records.config import settings
from townlight_records.database import get_async_session
from townlight_records.models.city_profile import CityProfile
from townlight_records.models.document import Document
from townlight_records.models.request import (
    DocumentCache,
    InclusionStatus,
    RecordsRequest,
    RequestDocument,
    RequestStatus,
)
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestTimeline,
    ResponseLetter,
)
from townlight_records.models.user import User, UserRole
from townlight_records.notifications.service import queue_notification
from townlight_records.request_pile.queries import build_context, read_settings_row
from townlight_records.request_pile.town_time import due_day
from townlight_records.requests import reuse
from townlight_records.requests.service import RequestIntake, create_records_request
from townlight_records.requests.workflow import replace_response_text, stamp_response_approval
from townlight_records.schemas.request import (
    FeeLineItemCreate,
    FeeLineItemRead,
    MessageCreate,
    MessageRead,
    RequestCreate,
    RequestDocumentAdd,
    RequestDocumentRead,
    RequestRead,
    RequestStats,
    RequestUpdate,
    ResponseLetterCreate,
    ResponseLetterRead,
    ResponseLetterUpdate,
    TimelineEventCreate,
    TimelineEventRead,
)

router = APIRouter(prefix="/requests", tags=["requests"])

logger = logging.getLogger(__name__)


async def _get_city_name(session: AsyncSession) -> str:
    """Fetch the configured city name for notification templates."""
    result = await session.execute(select(CityProfile).limit(1))
    profile = result.scalar_one_or_none()
    return profile.city_name if profile else "Records Office"

# Valid status transitions
VALID_TRANSITIONS = {
    RequestStatus.RECEIVED: {RequestStatus.CLARIFICATION_NEEDED, RequestStatus.ASSIGNED, RequestStatus.SEARCHING},
    RequestStatus.CLARIFICATION_NEEDED: {RequestStatus.RECEIVED, RequestStatus.ASSIGNED, RequestStatus.SEARCHING},
    RequestStatus.ASSIGNED: {RequestStatus.SEARCHING, RequestStatus.CLARIFICATION_NEEDED},
    RequestStatus.SEARCHING: {RequestStatus.IN_REVIEW, RequestStatus.DRAFTED, RequestStatus.CLARIFICATION_NEEDED},
    RequestStatus.IN_REVIEW: {RequestStatus.DRAFTED, RequestStatus.READY_FOR_RELEASE, RequestStatus.SEARCHING},
    RequestStatus.READY_FOR_RELEASE: {RequestStatus.DRAFTED, RequestStatus.IN_REVIEW, RequestStatus.APPROVED},
    RequestStatus.DRAFTED: {RequestStatus.IN_REVIEW, RequestStatus.APPROVED},
    RequestStatus.APPROVED: {RequestStatus.FULFILLED},
    RequestStatus.FULFILLED: {RequestStatus.CLOSED},  # can only close
    RequestStatus.CLOSED: set(),  # terminal state — no transitions out
}


async def _refuse_stopped_copy(session: AsyncSession, req: RecordsRequest) -> None:
    try:
        await reuse.refuse_stopped_copy(session, req)
    except ValueError as error:
        raise reuse.http_error(400, error) from None


async def log_timeline(
    session: AsyncSession,
    request_id: uuid.UUID,
    event_type: str,
    description: str,
    actor_id: uuid.UUID,
    actor_role: str,
    internal_note: str | None = None,
):
    entry = RequestTimeline(
        request_id=request_id,
        event_type=event_type,
        actor_id=actor_id,
        actor_role=actor_role,
        description=description,
        internal_note=internal_note,
    )
    session.add(entry)


@router.post("/", response_model=RequestRead, status_code=201)
async def create_request(
    data: RequestCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    # Department: use explicit value if admin, otherwise use user's department
    dept_id = data.department_id
    if user.role != UserRole.ADMIN:
        dept_id = user.department_id  # Staff always uses their own department

    req = await create_records_request(
        session, RequestIntake(**data.model_dump()), actor=user,
        assigned_to=user.id, department_id=dept_id,
    )
    await session.commit()
    return req


@router.get("/", response_model=list[RequestRead])
async def list_requests(
    status: RequestStatus | None = None,
    assigned_to: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.LIAISON)),
):
    stmt = select(RecordsRequest).order_by(RecordsRequest.created_at.desc())

    # Department scoping via require_department_filter: fails closed with
    # 403 for non-admin users with no department (prior code had
    # `if ... and user.department_id is not None:` which silently skipped
    # the filter for null-dept non-admins).
    dept_filter = require_department_filter(user)
    if dept_filter is not None:
        stmt = stmt.where(RecordsRequest.department_id == dept_filter)

    if status:
        stmt = stmt.where(RecordsRequest.status == status)
    if assigned_to:
        stmt = stmt.where(RecordsRequest.assigned_to == assigned_to)
    stmt = stmt.offset(offset).limit(limit)
    result = await session.execute(stmt)
    rows = result.scalars().all()
    from townlight_records.requests.planning_sources import validate_requests
    await validate_requests(session, [row.id for row in rows])
    return rows


@router.get("/stats", response_model=RequestStats)
async def request_stats(
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.LIAISON)),
):
    # Department scoping via require_department_filter: fails closed with
    # 403 for non-admin users with no department (prior code had
    # `if ... and user.department_id is not None:` which silently skipped
    # the dept_filter for null-dept non-admins).
    dept_id = require_department_filter(user)
    dept_filter = [RecordsRequest.department_id == dept_id] if dept_id is not None else []

    total = (await session.execute(
        select(func.count(RecordsRequest.id)).where(*dept_filter)
    )).scalar() or 0

    by_status = {}
    for s in RequestStatus:
        count = (await session.execute(
            select(func.count(RecordsRequest.id)).where(
                RecordsRequest.status == s, *dept_filter
            )
        )).scalar() or 0
        by_status[s.value] = count

    now = datetime.now(UTC)
    three_days = now + timedelta(days=3)

    approaching = (await session.execute(
        select(func.count(RecordsRequest.id)).where(
            RecordsRequest.statutory_deadline.isnot(None),
            RecordsRequest.statutory_deadline <= three_days,
            RecordsRequest.statutory_deadline > now,
            RecordsRequest.status.notin_([RequestStatus.FULFILLED, RequestStatus.CLOSED]),
            *dept_filter,
        )
    )).scalar() or 0

    overdue = (await session.execute(
        select(func.count(RecordsRequest.id)).where(
            RecordsRequest.statutory_deadline.isnot(None),
            RecordsRequest.statutory_deadline < now,
            RecordsRequest.status.notin_([RequestStatus.FULFILLED, RequestStatus.CLOSED]),
            *dept_filter,
        )
    )).scalar() or 0

    return RequestStats(
        total_requests=total, by_status=by_status,
        approaching_deadline=approaching, overdue=overdue,
    )


@router.get("/{request_id}", response_model=RequestRead)
async def get_request(
    request_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.LIAISON)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    # Core department authority: the caller must additionally hold a persisted,
    # server-side grant for the record's owning department in this deployment
    # scope. Deny by default; the department never comes from the request.
    await enforce_request_department_authority(
        session, request, user, req.department_id, not_found_detail="Request not found"
    )
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)
    return req


EDIT_CONFLICT_MESSAGE = "This request was changed by someone else. Reload it and try again."


def _expected_version_from_if_match(value: str) -> int | None:
    """Read the version number out of an If-Match header (``"3"``, ``3`` or ``W/"3"``).

    ``*`` means "the request must exist", which carries no version, so it is
    treated as no version sent.
    """
    raw = value.strip()
    if raw == "*":
        return None
    if raw[:2].upper() == "W/":
        raw = raw[2:].strip()
    raw = raw.strip('"').strip()
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid If-Match header")


@router.patch("/{request_id}", response_model=RequestRead)
async def update_request(
    request_id: uuid.UUID,
    data: RequestUpdate,
    request: Request,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id, with_for_update=True)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    # One edit rule: the save names the version it read. The increment and the
    # comparison happen in one UPDATE, so a save based on an older read matches
    # no row and is refused; nothing else is written for it.
    expected_version = data.expected_version
    if expected_version is None:
        if_match = request.headers.get("if-match")
        if if_match is not None:
            expected_version = _expected_version_from_if_match(if_match)
    if expected_version is None:
        logger.warning(
            "PATCH /requests/%s sent without expected_version; saving without a conflict check",
            request_id,
        )
        version_bump = update(RecordsRequest).where(RecordsRequest.id == request_id)
    else:
        version_bump = update(RecordsRequest).where(
            RecordsRequest.id == request_id,
            RecordsRequest.version == expected_version,
        )
    bumped = await session.execute(
        version_bump.values(version=RecordsRequest.version + 1).execution_options(
            synchronize_session=False
        )
    )
    if bumped.rowcount == 0:
        await session.rollback()
        current_version = await session.scalar(
            select(RecordsRequest.version).where(RecordsRequest.id == request_id)
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "edit_conflict",
                "message": EDIT_CONFLICT_MESSAGE,
                "current_version": current_version,
            },
        )

    if data.status is not None and data.status != req.status:
        valid = VALID_TRANSITIONS.get(req.status, set())
        if data.status not in valid:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot transition from {req.status.value} to {data.status.value}",
            )
        # The web app closes a request without the checks of the desktop. This one counts here too.
        if data.status in (RequestStatus.APPROVED, RequestStatus.FULFILLED):
            await _refuse_stopped_copy(session, req)
        req.status = data.status
        if data.status in (RequestStatus.FULFILLED, RequestStatus.CLOSED):
            req.closed_at = datetime.now(UTC)
        await log_timeline(session, request_id, "status_change",
                          f"Status changed to {data.status.value}", user.id, user.role)
        # Dispatch notification if template exists for this event
        if req.requester_email:
            city_name = await _get_city_name(session)
            await queue_notification(
                session=session,
                event_type=f"request_{data.status.value}",
                recipient_email=req.requester_email,
                request_id=request_id,
                context_data={
                    "requester_name": req.requester_name,
                    "request_id": str(request_id),
                    "status": data.status.value,
                    "city_name": city_name,
                },
            )

    if data.description is not None:
        req.description = data.description
    if data.assigned_to is not None:
        req.assigned_to = data.assigned_to
    if data.response_draft is not None:
        replace_response_text(req, data.response_draft)
    if data.statutory_deadline is not None:
        req.statutory_deadline = data.statutory_deadline
        settings_row = await read_settings_row(session)
        zone = build_context(settings_row).timezone if settings_row is not None else "UTC"
        label = due_day(data.statutory_deadline, zone).isoformat()
        req.deadline_label = label
        req.deadline_basis = f"Due date set by staff to {label}."
        req.deadline_reviewed_at = datetime.now(UTC)
    if data.scope_assessment is not None:
        req.scope_assessment = data.scope_assessment

    await session.commit()
    await session.refresh(req)

    await write_audit_log(
        session=session, action="update_request", resource_type="request",
        resource_id=str(req.id), user_id=user.id,
        details=data.model_dump(exclude_none=True, mode="json"),
    )
    return req


@router.post("/{request_id}/documents", response_model=RequestDocumentRead, status_code=201)
async def attach_document(
    request_id: uuid.UUID,
    data: RequestDocumentAdd,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    doc = await session.get(Document, data.document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Check not already attached
    existing = await session.execute(
        select(RequestDocument).where(
            RequestDocument.request_id == request_id,
            RequestDocument.document_id == data.document_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Document already attached")

    req_doc = RequestDocument(
        request_id=request_id,
        document_id=data.document_id,
        relevance_note=data.relevance_note,
        attached_by=user.id,
    )
    session.add(req_doc)

    # Cache document for legal defensibility
    from townlight_records.requests.planning_sources import validate_document
    await validate_document(session, doc)
    if doc.source_path:
        import asyncio
        import shutil
        from pathlib import Path

        cache_dir = Path("/data/cache") / str(request_id)
        cache_dir.mkdir(parents=True, exist_ok=True)
        source = Path(doc.source_path)
        if source.exists():
            dest = cache_dir / f"{doc.id}_{source.name}"
            await asyncio.to_thread(shutil.copy2, str(source), str(dest))
            cache_entry = DocumentCache(
                document_id=doc.id,
                request_id=request_id,
                cached_file_path=str(dest),
                file_size=dest.stat().st_size,
            )
            session.add(cache_entry)

    await session.commit()
    await session.refresh(req_doc)

    await write_audit_log(
        session=session, action="attach_document", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"document_id": str(data.document_id), "filename": doc.filename},
    )
    return req_doc


@router.get("/{request_id}/documents", response_model=list[RequestDocumentRead])
async def list_attached_documents(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    # NOTE: Documents require STAFF — liaison can see request metadata but not attachments
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    result = await session.execute(
        select(RequestDocument).where(RequestDocument.request_id == request_id)
        .order_by(RequestDocument.attached_at)
    )
    return result.scalars().all()


@router.delete("/{request_id}/documents/{doc_id}", status_code=204)
async def remove_document(
    request_id: uuid.UUID,
    doc_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    result = await session.execute(
        select(RequestDocument).where(
            RequestDocument.request_id == request_id,
            RequestDocument.document_id == doc_id,
        )
    )
    req_doc = result.scalar_one_or_none()
    if not req_doc:
        raise HTTPException(status_code=404, detail="Attachment not found")

    await session.delete(req_doc)
    await session.commit()

    await write_audit_log(
        session=session, action="remove_document", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"document_id": str(doc_id)},
    )


@router.post("/{request_id}/submit-review", response_model=RequestRead)
async def submit_for_review(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    if req.status not in (RequestStatus.SEARCHING, RequestStatus.DRAFTED):
        raise HTTPException(status_code=400, detail=f"Cannot submit for review from status {req.status.value}")

    req.status = RequestStatus.IN_REVIEW
    await log_timeline(session, request_id, "status_change",
                      "Submitted for review", user.id, user.role)
    # Dispatch notification if template exists for this event
    if req.requester_email:
        city_name = await _get_city_name(session)
        await queue_notification(
            session=session,
            event_type="request_in_review",
            recipient_email=req.requester_email,
            request_id=request_id,
            context_data={
                "requester_name": req.requester_name,
                "request_id": str(request_id),
                "status": "in_review",
                "city_name": city_name,
            },
        )
    await session.commit()
    await session.refresh(req)

    await write_audit_log(
        session=session, action="submit_for_review", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
    )
    return req


@router.post("/{request_id}/ready-for-release", response_model=RequestRead)
async def mark_ready_for_release(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.REVIEWER)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    if req.status != RequestStatus.IN_REVIEW:
        raise HTTPException(status_code=400, detail=f"Can only mark ready for release from 'in_review' status, current: {req.status.value}")

    req.status = RequestStatus.READY_FOR_RELEASE
    await log_timeline(session, request_id, "status_change",
                      "Marked ready for release", user.id, user.role)
    # Dispatch notification if template exists for this event
    if req.requester_email:
        city_name = await _get_city_name(session)
        await queue_notification(
            session=session,
            event_type="request_ready_for_release",
            recipient_email=req.requester_email,
            request_id=request_id,
            context_data={
                "requester_name": req.requester_name,
                "request_id": str(request_id),
                "status": "ready_for_release",
                "city_name": city_name,
            },
        )
    await session.commit()
    await session.refresh(req)

    await write_audit_log(
        session=session, action="ready_for_release", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
    )
    return req


@router.post("/{request_id}/approve", response_model=RequestRead)
async def approve_request(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.REVIEWER)),
):
    req = await session.get(RecordsRequest, request_id, with_for_update=True)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    if req.status not in (RequestStatus.DRAFTED, RequestStatus.READY_FOR_RELEASE):
        raise HTTPException(status_code=400, detail=f"Can only approve from 'drafted' or 'ready_for_release' status, current: {req.status.value}")

    await _refuse_stopped_copy(session, req)
    stamp_response_approval(req, datetime.now(UTC))
    await log_timeline(session, request_id, "response_approved",
                      "Request approved", user.id, user.role)
    # Dispatch notification if template exists for this event
    if req.requester_email:
        city_name = await _get_city_name(session)
        await queue_notification(
            session=session,
            event_type="request_approved",
            recipient_email=req.requester_email,
            request_id=request_id,
            context_data={
                "requester_name": req.requester_name,
                "request_id": str(request_id),
                "status": "approved",
                "city_name": city_name,
            },
        )
    await session.commit()
    await session.refresh(req)

    await write_audit_log(
        session=session, action="approve_request", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
    )
    return req


@router.post("/{request_id}/reject", response_model=RequestRead)
async def reject_request(
    request_id: uuid.UUID,
    reason: str = "",
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.REVIEWER)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    if req.status != RequestStatus.IN_REVIEW:
        raise HTTPException(status_code=400, detail="Can only reject from 'in_review' status")

    req.status = RequestStatus.DRAFTED
    req.review_notes = reason if reason else None
    await log_timeline(session, request_id, "status_change",
                      "Request rejected — returned for revision", user.id, user.role,
                      internal_note=reason if reason else None)
    # Dispatch notification if template exists for this event
    if req.requester_email:
        city_name = await _get_city_name(session)
        await queue_notification(
            session=session,
            event_type="request_drafted",
            recipient_email=req.requester_email,
            request_id=request_id,
            context_data={
                "requester_name": req.requester_name,
                "request_id": str(request_id),
                "status": "drafted",
                "city_name": city_name,
            },
        )
    await session.commit()
    await session.refresh(req)

    await write_audit_log(
        session=session, action="reject_request", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"reason": reason},
    )
    return req


@router.get("/{request_id}/timeline", response_model=list[TimelineEventRead])
async def get_timeline(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    result = await session.execute(
        select(RequestTimeline)
        .where(RequestTimeline.request_id == request_id)
        .order_by(RequestTimeline.created_at.desc())
    )
    return result.scalars().all()


@router.post("/{request_id}/timeline", response_model=TimelineEventRead, status_code=201)
async def add_timeline_event(
    request_id: uuid.UUID,
    event: TimelineEventCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    entry = RequestTimeline(
        request_id=request_id,
        event_type=event.event_type,
        actor_id=user.id,
        actor_role=user.role,
        description=event.description,
        internal_note=event.internal_note,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)

    await write_audit_log(
        session=session, action="timeline_event_added", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"event_type": event.event_type},
    )
    return entry


@router.get("/{request_id}/messages", response_model=list[MessageRead])
async def get_messages(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    result = await session.execute(
        select(RequestMessage)
        .where(RequestMessage.request_id == request_id)
        .order_by(RequestMessage.created_at.asc())
    )
    return result.scalars().all()


@router.post("/{request_id}/messages", response_model=MessageRead, status_code=201)
async def add_message(
    request_id: uuid.UUID,
    msg: MessageCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    message = RequestMessage(
        request_id=request_id,
        sender_type="staff",
        sender_id=user.id,
        message_text=msg.message_text,
        is_internal=msg.is_internal,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)

    await write_audit_log(
        session=session, action="message_added", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"is_internal": msg.is_internal},
    )
    return message


@router.get("/{request_id}/fees", response_model=list[FeeLineItemRead])
async def get_fees(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    from townlight_records.models.fees import FeeLineItem
    result = await session.execute(
        select(FeeLineItem)
        .where(FeeLineItem.request_id == request_id)
        .order_by(FeeLineItem.created_at.asc())
    )
    return result.scalars().all()


@router.post("/{request_id}/fees", response_model=FeeLineItemRead, status_code=201)
async def add_fee(
    request_id: uuid.UUID,
    fee: FeeLineItemCreate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    from townlight_records.models.fees import FeeLineItem
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    item = FeeLineItem(
        request_id=request_id,
        fee_schedule_id=fee.fee_schedule_id,
        description=fee.description,
        quantity=fee.quantity,
        unit_price=fee.unit_price,
        total=round(fee.quantity * fee.unit_price, 2),
    )
    session.add(item)

    # Update estimated total on request
    req.estimated_fee = (req.estimated_fee or 0) + item.total
    req.fee_status = "estimated"

    await session.commit()
    await session.refresh(item)

    await write_audit_log(
        session=session, action="fee_added", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"description": fee.description, "total": float(item.total)},
    )
    return item


# ---------------------------------------------------------------------------
# Fee estimation & waivers
# ---------------------------------------------------------------------------


class FeeEstimateRequest(BaseModel):
    page_count: int
    fee_schedule_id: uuid.UUID


class FeeEstimateResponse(BaseModel):
    page_count: int
    unit_price: float
    total: float
    fee_type: str
    description: str


@router.post("/{request_id}/estimate-fees", response_model=FeeEstimateResponse)
async def estimate_fees(
    request_id: uuid.UUID,
    body: FeeEstimateRequest,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Estimate fees based on staff-entered page count and fee schedule.

    Page count is a manual staff estimate — not inferred from ingested docs.
    """
    from townlight_records.models.fees import FeeSchedule

    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    schedule = await session.get(FeeSchedule, body.fee_schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Fee schedule not found")

    total = round(body.page_count * float(schedule.amount), 2)

    return FeeEstimateResponse(
        page_count=body.page_count,
        unit_price=float(schedule.amount),
        total=total,
        fee_type=schedule.fee_type,
        description=schedule.description or f"{schedule.fee_type} @ ${schedule.amount}/unit",
    )


class FeeWaiverCreateRequest(BaseModel):
    waiver_type: str  # indigency/public_interest/media/government/other
    reason: str


class FeeWaiverReadResponse(BaseModel):
    id: uuid.UUID
    request_id: uuid.UUID
    waiver_type: str
    reason: str
    status: str
    review_notes: str | None = None
    created_at: str

    model_config = {"from_attributes": True}


class FeeWaiverReviewRequest(BaseModel):
    status: str  # approved/denied
    review_notes: str | None = None


@router.post("/{request_id}/fee-waiver", response_model=FeeWaiverReadResponse, status_code=201)
async def create_fee_waiver(
    request_id: uuid.UUID,
    body: FeeWaiverCreateRequest,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Request a fee waiver for this records request."""
    from townlight_records.models.fees import FeeWaiver

    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    if body.waiver_type not in ("indigency", "public_interest", "media", "government", "other"):
        raise HTTPException(status_code=422, detail=f"Invalid waiver_type: {body.waiver_type}")

    waiver = FeeWaiver(
        request_id=request_id,
        waiver_type=body.waiver_type,
        reason=body.reason,
        requested_by=user.id,
    )
    session.add(waiver)
    await session.commit()
    await session.refresh(waiver)

    await write_audit_log(
        session=session, action="fee_waiver_requested", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"waiver_type": body.waiver_type},
    )

    return FeeWaiverReadResponse(
        id=waiver.id,
        request_id=waiver.request_id,
        waiver_type=waiver.waiver_type,
        reason=waiver.reason,
        status=waiver.status,
        review_notes=waiver.review_notes,
        created_at=waiver.created_at.isoformat(),
    )


@router.patch("/{request_id}/fee-waiver/{waiver_id}", response_model=FeeWaiverReadResponse)
async def review_fee_waiver(
    request_id: uuid.UUID,
    waiver_id: uuid.UUID,
    body: FeeWaiverReviewRequest,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.REVIEWER)),
):
    """Approve or deny a fee waiver. Reviewer/Admin only."""
    from datetime import datetime

    from townlight_records.models.fees import FeeWaiver

    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")

    waiver = await session.get(FeeWaiver, waiver_id)
    if not waiver or waiver.request_id != request_id:
        raise HTTPException(status_code=404, detail="Fee waiver not found")

    if body.status not in ("approved", "denied"):
        raise HTTPException(status_code=422, detail="Status must be 'approved' or 'denied'")

    waiver.status = body.status
    waiver.review_notes = body.review_notes
    waiver.reviewed_by = user.id
    waiver.reviewed_at = datetime.now(UTC)

    # If approved, update the request's fee_status
    if body.status == "approved":
        req.fee_status = "waived"

    await session.commit()
    await session.refresh(waiver)

    await write_audit_log(
        session=session, action=f"fee_waiver_{body.status}", resource_type="request",
        resource_id=str(request_id), user_id=user.id,
        details={"waiver_id": str(waiver_id), "status": body.status},
    )

    return FeeWaiverReadResponse(
        id=waiver.id,
        request_id=waiver.request_id,
        waiver_type=waiver.waiver_type,
        reason=waiver.reason,
        status=waiver.status,
        review_notes=waiver.review_notes,
        created_at=waiver.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Response Letter generation
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)

_LETTER_DISCLAIMER = (
    "\n\n---\n"
    "AI-GENERATED DRAFT — REQUIRES HUMAN REVIEW\n"
    "This letter was generated by Townlight Records and must be reviewed "
    "and approved by authorized staff before being sent to the requester."
)
_LOCAL_GENERATION_NUM_PREDICT = 220
_LOCAL_GENERATION_NUM_CTX = 3072
_LOCAL_GENERATION_TIMEOUT_SECONDS = 120.0
_GEMMA_STOP_TOKENS = ["<end_of_turn>", "<start_of_turn>"]


def _generate_template_letter(
    req: "RecordsRequest",
    docs: list[tuple["RequestDocument", "Document"]],
) -> str:
    """Generate a template-based response letter without calling the LLM.

    Always available as a fallback when Ollama is unreachable or no model
    is loaded.
    """
    today = datetime.now(UTC).strftime("%B %d, %Y")

    lines = [
        f"Date: {today}",
        f"Re: Public Records Request — {req.requester_name}",
        f"Request ID: {req.id}",
        "",
        f"Dear {req.requester_name},",
        "",
        ("Thank you for your public records request submitted to our office. "
        "Below is a summary of our response."),
        "",
        "REQUEST DESCRIPTION:",
        req.description,
        "",
    ]

    # Document listing
    included = [(rd, d) for rd, d in docs if rd.inclusion_status == InclusionStatus.INCLUDED]
    excluded = [(rd, d) for rd, d in docs if rd.inclusion_status == InclusionStatus.EXCLUDED]
    pending = [(rd, d) for rd, d in docs if rd.inclusion_status == InclusionStatus.PENDING]

    if included:
        lines.append("RESPONSIVE DOCUMENTS — INCLUDED:")
        for rd, d in included:
            name = d.display_name or d.filename
            lines.append(f"  - {name}")
        lines.append("")

    if excluded:
        lines.append("RESPONSIVE DOCUMENTS — WITHHELD / REDACTED:")
        for rd, d in excluded:
            name = d.display_name or d.filename
            exemptions = ""
            if rd.exemption_flags:
                flags = rd.exemption_flags
                exemptions = " (Exemptions: " + ", ".join(
                    f"{k}: {v}" for k, v in flags.items() if v
                ) + ")"
            lines.append(f"  - {name}{exemptions}")
        lines.append("")

    if pending:
        lines.append("DOCUMENTS UNDER REVIEW:")
        for rd, d in pending:
            name = d.display_name or d.filename
            lines.append(f"  - {name}")
        lines.append("")

    if not docs:
        lines.append("No responsive documents were identified for this request.")
        lines.append("")

    lines.extend([
        "If you have questions regarding this response, please contact our office.",
        "",
        "Sincerely,",
        "[Records Officer Name]",
        "[Municipality Name]",
    ])

    return "\n".join(lines) + _LETTER_DISCLAIMER


def _records_runtime_model() -> str:
    return os.environ.get("LLM_MODEL") or settings.chat_model


def _records_gemma_prompt(prompt: str) -> str:
    bounded_prompt = (
        f"{prompt}\n\n"
        "Return a concise staff-review records response draft in under 220 words. "
        "Use plain text only. Do not include hidden reasoning or analysis."
    )
    return f"<start_of_turn>user\n{bounded_prompt}<end_of_turn>\n<start_of_turn>model\n"


def _records_generation_payload(prompt: str) -> dict:
    return {
        "model": _records_runtime_model(),
        "prompt": _records_gemma_prompt(prompt),
        "raw": True,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": _LOCAL_GENERATION_NUM_PREDICT,
            "num_ctx": _LOCAL_GENERATION_NUM_CTX,
            "stop": _GEMMA_STOP_TOKENS,
        },
    }


def _parse_ollama_generate_text(body: str) -> str:
    """Parse Ollama generate variants seen from product-managed local runtimes."""
    fragments: list[str] = []
    for line in body.splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        # Defensive tolerance for callers that surface chunk-size lines before
        # JSON decoding; httpx normally removes these before we parse.
        try:
            int(candidate, 16)
            continue
        except ValueError:
            pass
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        response = data.get("response")
        if isinstance(response, str):
            fragments.append(response)
        message = data.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            fragments.append(message["content"])

    if fragments:
        return "".join(fragments).strip()

    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return ""
    response = data.get("response")
    if isinstance(response, str):
        return response.strip()
    message = data.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"].strip()
    return ""


async def _try_llm_generation(
    req: "RecordsRequest",
    docs: list[tuple["RequestDocument", "Document"]],
) -> str | None:
    """Attempt to generate a letter via Ollama. Returns None on failure, or when AI is off."""
    if not settings.local_ai_enabled:
        return None
    try:
        from townlight_records.llm.context_manager import (
            assemble_context,
            blocks_to_prompt,
            get_active_model_context_window,
        )

        # Build request context
        request_context = (
            f"Requester: {req.requester_name}\n"
            f"Request ID: {req.id}\n"
            f"Date received: {req.date_received.strftime('%Y-%m-%d')}\n"
            f"Description: {req.description}"
        )

        # Build doc summaries as chunks
        chunks = []
        for rd, d in docs:
            name = d.display_name or d.filename
            status = rd.inclusion_status.value
            exemptions = ""
            if rd.exemption_flags:
                exemptions = " | Exemptions: " + ", ".join(
                    f"{k}: {v}" for k, v in rd.exemption_flags.items() if v
                )
            chunks.append(f"Document: {name} | Status: {status}{exemptions}")

        # Exemption rules from flags
        exemption_rules = []
        for rd, d in docs:
            if rd.exemption_flags:
                for key, val in rd.exemption_flags.items():
                    if val:
                        exemption_rules.append(f"Exemption {key} applies to {d.display_name or d.filename}: {val}")

        system_prompt = (
            "You are a municipal records officer drafting a formal response letter "
            "to a public records request. Be professional, cite specific exemptions "
            "when withholding documents, and include all responsive documents. "
            "End with standard government closing language."
        )

        max_ctx = await get_active_model_context_window()

        blocks = assemble_context(
            system_prompt=system_prompt,
            request_context=request_context,
            chunks=chunks if chunks else None,
            exemption_rules=exemption_rules if exemption_rules else None,
            max_context_tokens=max_ctx,
        )
        prompt = blocks_to_prompt(blocks)

        async with httpx.AsyncClient(timeout=_LOCAL_GENERATION_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json=_records_generation_payload(prompt),
            )
            resp.raise_for_status()
            generated = _parse_ollama_generate_text(resp.text)
            if generated:
                return generated + _LETTER_DISCLAIMER
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM generation failed, falling back to template: %s", exc)

    return None


@router.post(
    "/{request_id}/response-letter",
    response_model=ResponseLetterRead,
    status_code=201,
)
async def generate_response_letter(
    request_id: uuid.UUID,
    data: ResponseLetterCreate | None = None,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Generate a draft response letter for a records request.

    Attempts LLM generation via Ollama first; falls back to a structured
    template if the LLM is unavailable.
    """
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    # Fetch attached documents with their exemption flags
    result = await session.execute(
        select(RequestDocument, Document)
        .join(Document, RequestDocument.document_id == Document.id)
        .where(RequestDocument.request_id == request_id)
        .order_by(RequestDocument.attached_at)
    )
    doc_pairs = [(rd, d) for rd, d in result.all()]

    # Try LLM first, fall back to template
    content = await _try_llm_generation(req, doc_pairs)
    if content is None:
        content = _generate_template_letter(req, doc_pairs)

    letter = ResponseLetter(
        request_id=request_id,
        template_id=data.template_id if data else None,
        generated_content=content,
        status="draft",
        generated_by=user.id,
    )
    session.add(letter)

    await log_timeline(
        session, request_id, "response_drafted",
        "Response letter draft generated", user.id, user.role,
    )

    await session.commit()
    await session.refresh(letter)

    await write_audit_log(
        session=session,
        action="generate_response_letter",
        resource_type="response_letter",
        resource_id=str(letter.id),
        user_id=user.id,
        ai_generated=True,
        details={"request_id": str(request_id), "template_id": str(data.template_id) if data and data.template_id else None},
    )
    return letter


@router.get(
    "/{request_id}/response-letter",
    response_model=ResponseLetterRead,
)
async def get_response_letter(
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Get the latest response letter for a request."""
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    result = await session.execute(
        select(ResponseLetter)
        .where(ResponseLetter.request_id == request_id)
        .order_by(ResponseLetter.created_at.desc())
        .limit(1)
    )
    letter = result.scalar_one_or_none()
    if not letter:
        raise HTTPException(status_code=404, detail="No response letter found for this request")
    return letter


@router.patch(
    "/{request_id}/response-letter/{letter_id}",
    response_model=ResponseLetterRead,
)
async def update_response_letter(
    request_id: uuid.UUID,
    letter_id: uuid.UUID,
    data: ResponseLetterUpdate,
    session: AsyncSession = Depends(get_async_session),
    user: User = Depends(require_role(UserRole.STAFF)),
):
    """Update a response letter's edited content or status.

    Status changes to 'approved' require REVIEWER role.
    """
    # Load parent request + dept-check BEFORE the letter lookup so a
    # cross-department caller cannot distinguish "letter exists in another
    # dept" (was 403) from "letter does not exist" (was 404) — both now
    # return 403 via the dept gate before any child-existence check runs.
    req = await session.get(RecordsRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    require_department_or_404(user, req.department_id, "Request not found")
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)

    letter = await session.get(ResponseLetter, letter_id)
    if not letter or letter.request_id != request_id:
        raise HTTPException(status_code=404, detail="Response letter not found")

    # Validate status BEFORE any mutations
    if data.status is not None and data.status not in ("draft", "approved", "sent"):
        raise HTTPException(status_code=400, detail="Invalid status. Must be draft, approved, or sent")

    changed = (data.edited_content is not None and data.edited_content
               != (letter.generated_content if letter.edited_content is None else letter.edited_content))
    if changed and letter.sent_at is not None:
        raise HTTPException(status_code=409, detail="This letter was sent. Write a new letter.")
    if data.status == "sent" and (changed or letter.status not in ("approved", "sent")):
        raise HTTPException(
            status_code=409, detail="A reviewer must approve these exact words before the letter is sent.")
    if changed and data.status is None and letter.status == "approved":
        # The approval was for other words.
        letter.status = "draft"
        letter.approved_by = None
        await log_timeline(
            session, request_id, "response_drafted",
            "Response letter changed after the approval. It needs a new approval.", user.id, user.role,
        )
    if data.status == "draft":
        letter.approved_by = None

    # Approval requires reviewer role
    if data.status == "approved":
        if user.role not in (UserRole.REVIEWER, UserRole.ADMIN):
            raise HTTPException(
                status_code=403,
                detail="Only reviewers or admins can approve response letters",
            )
        letter.approved_by = user.id
        await log_timeline(
            session, request_id, "response_approved",
            "Response letter approved", user.id, user.role,
        )

    if data.status == "sent":
        letter.sent_at = datetime.now(UTC)

    if data.edited_content is not None:
        letter.edited_content = data.edited_content
    if data.status is not None:
        letter.status = data.status

    await session.commit()
    await session.refresh(letter)

    await write_audit_log(
        session=session,
        action="update_response_letter",
        resource_type="response_letter",
        resource_id=str(letter.id),
        user_id=user.id,
        details=data.model_dump(exclude_none=True),
    )
    return letter

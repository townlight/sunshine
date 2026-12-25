"""Released copies of answered requests: who may have them, and the offer to attach one again.

A person decides everything here. Townlight only offers, for one request and one copy at a time.
The rules for what may be offered are in `requests/reuse.py`.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.document import Document
from townlight_records.models.records_artifacts import RequestPublication
from townlight_records.models.records_evidence import RequestExemptionDecision
from townlight_records.models.records_files import ReleaseCopyReuse, RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestDocument
from townlight_records.models.request_pile import RequestMark, RequestPile, RequestPileMember
from townlight_records.models.user import User
from townlight_records.request_pile.answers import (
    NO_REQUEST,
    UNREAD_FILE,
    _ten_second_locks,
    clean,
)
from townlight_records.request_pile.grouping import same_requests
from townlight_records.request_pile.queries import (
    build_context,
    pile_lock,
    read_settings_row,
    request_texts,
)
from townlight_records.request_pile.service import REQUEST_DONE, ConflictError, NotFoundError
from townlight_records.request_pile.town_time import town_zone
from townlight_records.requests import artifacts, reuse, workflow

NO_COPY = "This copy was not found."
CHOICE_CHANGED = "Someone else changed this choice. Reload and try again."
SAY_WHY = "Write why this copy must not be offered any more."
CHECK_FIRST = "Check first that this copy is not about a private person."
REASON_LONG = "The reason is longer than 2,000 characters. Make it shorter."
REASON_SIGNS = "The reason has a character that Townlight cannot save."
ABOUT_SELF = (
    "This request may be about the person who asked. "
    "Townlight offers no copies of earlier answers for it."
)
NO_TEXT = "This request has no text that Townlight can read."
TOO_VAGUE = (
    "This request has the mark: too vague. "
    "Townlight offers no copies of earlier answers for it."
)
OTHER_DECISIONS = (
    "Townlight cannot tell which decision belongs to this copy. "
    "Open the earlier request to read them."
)
MAX_REASON = 2_000
# The newest answered requests that one search reads, and the most copies on one screen.
# 2,000 requests took more than five seconds.
MOST_LOOKED_AT = 1_000
MOST_OFFERS = 50


async def _request(session, request_id: uuid.UUID, *, lock: bool = False) -> RecordsRequest:
    statement = select(RecordsRequest).where(RecordsRequest.id == request_id)
    req = await session.scalar((statement.with_for_update() if lock else statement)
                               .execution_options(populate_existing=True))
    if req is None:
        raise NotFoundError(NO_REQUEST)
    return req


async def _person(session, user_id) -> str:
    user = await session.get(User, user_id) if user_id is not None else None
    return clean(user.full_name or user.email) if user is not None else "A clerk"


async def _town_day(session, value: datetime | None) -> str | None:
    if value is None:
        return None
    zone = town_zone(build_context(await read_settings_row(session)).timezone)
    return value.astimezone(zone).date().isoformat()


def checked_reason(text: str) -> str:
    reason = text.strip()
    if len(reason) > MAX_REASON:
        raise ValueError(REASON_LONG)
    if "\x00" in reason or any("\ud800" <= char <= "\udfff" for char in reason):
        raise ValueError(REASON_SIGNS)
    return reason


async def _audit(session, action, request_id, actor, native_role, note, **details) -> None:
    # The screen shows the note of an entry, so the note names no copy.
    await write_audit_log(
        session=session, action=action, resource_type="request", resource_id=str(request_id),
        user_id=actor.id, details={"native_role": native_role, "note": note, **details},
        commit=False,
    )


# --- who may have a copy ------------------------------------------------------------------------


async def _answer(session, copy_id: uuid.UUID, *, lock: bool = False) -> ReleaseCopyReuse | None:
    statement = select(ReleaseCopyReuse).where(ReleaseCopyReuse.copy_id == copy_id)
    return await session.scalar((statement.with_for_update() if lock else statement)
                                .execution_options(populate_existing=True))


async def _own_copy(session, req, title: str, copy: RequestReleaseCopy) -> dict:
    """One released copy on the screen of its own request, with the answer of a person."""
    answer = await _answer(session, copy.id)
    problem = await reuse.release_problem(session, req, copy)
    first = copy.reused_from_id is None
    warned = first and reuse.may_be_about_requester(req, title, copy.file_name)
    return {
        "copy_id": str(copy.id), "title": title, "file_name": copy.file_name,
        "size_bytes": copy.size_bytes, "sha256": copy.sha256, "status": copy.status,
        "audience": answer.audience if answer is not None else None,
        "reason": answer.reason if answer is not None else "",
        "decided_by": await _person(session, answer.decided_by) if answer is not None else "",
        "decided_on": await _town_day(session, answer.decided_at if answer is not None else None),
        "version": answer.version if answer is not None else 0,
        "warning": reuse.WARNING if warned else "",
        "needs_check": warned or (answer is not None and answer.audience == "withdrawn"),
        "can_offer": not problem, "why_not": problem or None,
        "reused": not first,
        "given_to_answers": await session.scalar(
            select(func.count()).select_from(RequestReleaseCopy)
            .join(RecordsRequest, RecordsRequest.id == RequestReleaseCopy.request_id)
            .where(RequestReleaseCopy.reused_from_id == copy.id,
                   RecordsRequest.fulfilled_at.is_not(None))),
    }


async def own_copies(session: AsyncSession, request_id: uuid.UUID) -> dict:
    """The latest copy of each document of one request. Writes nothing."""
    req = await _request(session, request_id)
    return {"items": [await _own_copy(session, req, title, copy) for _id, title, copy in
                      await artifacts.document_copies(session, req.id) if copy is not None]}


async def set_reuse(
    session: AsyncSession, request_id: uuid.UUID, copy_id: uuid.UUID, data, *, actor,
    native_role: str,
) -> dict:
    """One named person says who may have one released copy. Changes no request.

    Lock order as everywhere: pile lock, request row, reuse row, audit.
    """
    reason = checked_reason(data.reason)
    async with _ten_second_locks(session):
        await pile_lock(session)
        req = await _request(session, request_id, lock=True)
        copy = await session.get(RequestReleaseCopy, copy_id)
        if copy is None or copy.request_id != req.id:
            raise NotFoundError(NO_COPY)
        problem = await reuse.release_problem(session, req, copy)
        if problem in (reuse.MADE_ELSEWHERE, reuse.NOT_ANSWERED):
            raise ValueError(problem)
        title = next((title for _id, title, latest in
                      await artifacts.document_copies(session, req.id)
                      if latest is not None and latest.attachment_id == copy.attachment_id), "")
        answer = await _answer(session, copy.id, lock=True)
        if data.version != (answer.version if answer is not None else 0):
            raise ConflictError(CHOICE_CHANGED)
        old = answer.audience if answer is not None else None
        warned = reuse.may_be_about_requester(req, title, copy.file_name)
        if data.audience == "withdrawn" and not reason:
            raise ValueError(SAY_WHY)
        if data.audience == "anyone":
            if problem:
                raise ValueError(problem)
            if (warned or old == "withdrawn") and not data.checked:
                raise ValueError(CHECK_FIRST)
        if answer is None:
            answer = ReleaseCopyReuse(copy_id=copy.id, version=0)
            session.add(answer)
        answer.audience = data.audience
        answer.reason = reason
        answer.decided_by = actor.id
        answer.decided_at = datetime.now(UTC)
        answer.version += 1
        await session.flush()
        await _audit(
            session, "release-copy-reuse-set", req.id, actor, native_role,
            f"Answered who may have a released copy: {data.audience.replace('_', ' ')}.",
            copy_id=str(copy.id), sha256=copy.sha256, old=old, new=data.audience, reason=reason,
            warning_shown=warned, checked=data.checked, version=answer.version,
        )
        return await _own_copy(session, req, title, copy)


# --- released before ----------------------------------------------------------------------------


async def _no_offer_reason(session, req) -> str:
    """Why Townlight looks for nothing. It is about the new request only, never about a copy."""
    try:
        workflow.ensure_active(req)
    except ValueError:
        return REQUEST_DONE
    if not (req.description or "").strip():
        return NO_TEXT
    if reuse.own_words(req.description):
        return ABOUT_SELF
    kinds = set(await session.scalars(select(RequestMark.kind).where(
        RequestMark.request_id == req.id, RequestMark.state != "dismissed")))
    if "needs_reading" in kinds:
        return UNREAD_FILE
    return TOO_VAGUE if "too_vague" in kinds else ""


def _anyone(*conditions):
    """First copies with the answer "anyone". `verified_release` does the full check later."""
    return (select(RequestReleaseCopy.id)
            .join(ReleaseCopyReuse, ReleaseCopyReuse.copy_id == RequestReleaseCopy.id)
            .join(RequestDocument, RequestDocument.id == RequestReleaseCopy.attachment_id)
            .join(Document, Document.id == RequestDocument.document_id)
            .where(ReleaseCopyReuse.audience == "anyone",
                   RequestReleaseCopy.reused_from_id.is_(None),
                   Document.department_id.is_(None), *conditions))


async def _found_by_words(session, req) -> tuple[dict[uuid.UUID, str], int, bool]:
    """First copies of answered requests that ask for the same, with the reason."""
    earlier = select(
        RecordsRequest.id, RecordsRequest.description, RecordsRequest.date_received,
    ).where(
        RecordsRequest.id != req.id, RecordsRequest.fulfilled_at.is_not(None),
        _anyone(RequestReleaseCopy.request_id == RecordsRequest.id).exists(),
    ).order_by(RecordsRequest.fulfilled_at.desc(), RecordsRequest.id).limit(MOST_LOOKED_AT + 1)
    if req.department_id is not None:
        earlier = earlier.where(or_(RecordsRequest.department_id.is_(None),
                                    RecordsRequest.department_id == req.department_id))
    rows = (await session.execute(earlier)).all()
    limited, rows = len(rows) > MOST_LOOKED_AT, rows[:MOST_LOOKED_AT]
    if not rows:
        return {}, 0, False
    ctx = build_context(await read_settings_row(session))
    same = await asyncio.to_thread(
        same_requests, request_texts([req], ctx)[0], request_texts(rows, ctx))
    copies = (await session.execute(
        _anyone(RequestReleaseCopy.request_id.in_([uuid.UUID(key) for key in same]))
        .add_columns(RequestReleaseCopy.request_id))).all() if same else []
    return {copy_id: same[str(request_id)] for copy_id, request_id in copies}, len(rows), limited


async def _found_in_pile(session, req) -> dict[uuid.UUID, str]:
    """First copies that an answered member holds, in a pile that a person confirmed."""
    mine = (select(RequestPileMember.pile_id)
            .join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
            .where(RequestPileMember.request_id == req.id,
                   RequestPileMember.state == "confirmed",
                   RequestPile.state == "confirmed", RequestPile.relation == "same_request"))
    rows = (await session.execute(
        select(func.coalesce(RequestReleaseCopy.reused_from_id, RequestReleaseCopy.id),
               RecordsRequest.public_tracking_number)
        .join(RecordsRequest, RecordsRequest.id == RequestReleaseCopy.request_id)
        .join(RequestPileMember, RequestPileMember.request_id == RecordsRequest.id)
        .where(RequestPileMember.pile_id.in_(mine), RequestPileMember.state == "confirmed",
               RecordsRequest.id != req.id, RecordsRequest.fulfilled_at.is_not(None))
        .distinct(RequestReleaseCopy.attachment_id)
        .order_by(RequestReleaseCopy.attachment_id, RequestReleaseCopy.position.desc(),
                  RequestReleaseCopy.id.desc())
    )).all()
    found: dict[uuid.UUID, str] = {}
    for copy_id, number in sorted(rows, key=lambda row: row[1] or ""):
        found.setdefault(copy_id, "A person confirmed that this request and "
                         f"{clean(number) or 'an earlier request'} ask for the same.")
    return found


async def find_offers(
    session, req, *, only: uuid.UUID | None = None
) -> tuple[list[tuple[reuse.Release, str]], int, bool]:
    """Every copy that may be offered for this open request now, the newest answer first.

    Both ways only find. `verified_release` decides, and a copy that fails it leaves no trace.
    """
    found, looked_at, limited = await _found_by_words(session, req)
    for copy_id, why in (await _found_in_pile(session, req)).items():
        found[copy_id] = f"{why} {found[copy_id]}" if copy_id in found else why
    if only is not None:
        found = {copy_id: why for copy_id, why in found.items() if copy_id == only}
    order = [copy_id for copy_id, in await session.execute(
        select(RequestReleaseCopy.id)
        .join(RecordsRequest, RecordsRequest.id == RequestReleaseCopy.request_id)
        .where(RequestReleaseCopy.id.in_(found))
        .order_by(RecordsRequest.fulfilled_at.desc().nulls_last(), RecordsRequest.id,
                  RequestReleaseCopy.position, RequestReleaseCopy.id))] if found else []
    offers = []
    for copy_id in order:
        release = await reuse.verified_release(session, copy_id, for_request=req)
        if release is not None:
            offers.append((release, found[copy_id]))
        if len(offers) == MOST_OFFERS:
            break
    return offers, looked_at, limited


async def _earlier_decisions(session, release: reuse.Release) -> list[dict] | None:
    """What was decided for this copy then, or None when that cannot be told.

    A decision has no link to a document. So it is shown only when every document of that request
    may be offered too. Else it could give away something about another copy.
    """
    for _id, _title, copy in await artifacts.document_copies(session, release.request.id):
        if copy is None or await reuse.verified_release(session, copy.id) is None:
            return None
    kind = "redact" if release.copy.status == "redacted copy" else "release"
    return [{
        "decision": row.decision, "basis": row.basis,
        "person": clean(row.reviewer_label) or await _person(session, row.actor_id),
        "on": await _town_day(session, row.created_at),
    } for row in await session.scalars(
        select(RequestExemptionDecision).where(
            RequestExemptionDecision.request_id == release.request.id,
            RequestExemptionDecision.decision == kind)
        .order_by(RequestExemptionDecision.position, RequestExemptionDecision.id))]


def same_copy_text(release: reuse.Release) -> str:
    number = clean(release.request.public_tracking_number)
    return f"Same copy as released in {number}" if number else (
        "Same copy as released for an earlier request")


async def _offer_view(session, req, release: reuse.Release, why: str) -> dict:
    copy, first = release.copy, release.request
    decisions = await _earlier_decisions(session, release)
    publisher = await session.scalar(
        select(RequestPublication.actor_id).where(RequestPublication.request_id == first.id)
        .order_by(RequestPublication.created_at.desc(), RequestPublication.id).limit(1))
    return {
        "copy_id": str(copy.id), "title": release.title, "file_name": copy.file_name,
        "size_bytes": copy.size_bytes, "sha256": copy.sha256, "status": copy.status,
        "number": first.public_tracking_number or "",
        "released_on": await _town_day(session, first.fulfilled_at),
        "released_by": await _person(session, publisher), "why": why,
        "decisions": decisions or [],
        "decisions_note": OTHER_DECISIONS if decisions is None else "",
        # The new decision for a copy that is released as is. A redacted copy needs own words.
        "new_basis": "" if copy.status == "redacted copy" else same_copy_text(release),
        "version": release.answer.version,
        "attached": await _is_attached(session, req, copy.id),
    }


async def _is_attached(session, req, copy_id: uuid.UUID) -> bool:
    return await session.scalar(select(RequestReleaseCopy.id).where(
        RequestReleaseCopy.request_id == req.id,
        RequestReleaseCopy.reused_from_id == copy_id).limit(1)) is not None


async def released_before(session: AsyncSession, request_id: uuid.UUID) -> dict:
    """The released copies that may be offered for one open request. Writes nothing, uses no AI."""
    req = await _request(session, request_id)
    why_none = await _no_offer_reason(session, req)
    offers, looked_at, limited = ([], 0, False) if why_none else await find_offers(session, req)
    return {
        "looked_at": looked_at, "limit_reached": limited, "why_none": why_none or None,
        "items": [await _offer_view(session, req, release, why) for release, why in offers],
    }

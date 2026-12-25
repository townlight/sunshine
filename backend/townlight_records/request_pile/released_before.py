"""Released copies of answered requests: who may have them, and the offer to attach one again.

A person decides everything here. Townlight only offers, for one request and one copy at a time.
The rules for what may be offered are in `requests/reuse.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.records_files import ReleaseCopyReuse, RequestReleaseCopy
from townlight_records.models.request import RecordsRequest
from townlight_records.models.user import User
from townlight_records.request_pile.answers import NO_REQUEST, _ten_second_locks, clean
from townlight_records.request_pile.queries import build_context, pile_lock, read_settings_row
from townlight_records.request_pile.service import ConflictError, NotFoundError
from townlight_records.request_pile.town_time import town_zone
from townlight_records.requests import artifacts, reuse

NO_COPY = "This copy was not found."
CHOICE_CHANGED = "Someone else changed this choice. Reload and try again."
SAY_WHY = "Write why this copy must not be offered any more."
CHECK_FIRST = "Check first that this copy is not about a private person."
REASON_LONG = "The reason is longer than 2,000 characters. Make it shorter."
REASON_SIGNS = "The reason has a character that Townlight cannot save."
MAX_REASON = 2_000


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

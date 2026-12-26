"""Released copies of answered requests: who may have them, and the offer to attach one again.

A person decides everything here. Townlight only offers, for one request and one copy at a time.
The rules for what may be offered are in `requests/reuse.py`.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.document import Document
from townlight_records.models.records_artifacts import RequestPublication
from townlight_records.models.records_evidence import RequestExemptionDecision
from townlight_records.models.records_files import (
    ReleaseCopyReuse,
    RequestFileEvidence,
    RequestReleaseCopy,
)
from townlight_records.models.request import RecordsRequest, RequestDocument, RequestStatus
from townlight_records.models.request_pile import RequestMark, RequestPile, RequestPileMember
from townlight_records.models.request_website import RequestWebRelease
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
from townlight_records.requests import artifacts, files, reuse, workflow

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
NOT_OFFERED = "This copy is no longer offered to others. Reload the page."
FILE_CHANGED = (
    "This released file is missing or was changed. Townlight did not attach it."
)
FILE_DAMAGED = "This released file is missing or was changed. Townlight did not save it."
ATTACHED = "This copy is already attached to this request."
OWN_REASON = "Write your own reason for the blacked-out parts."
# These two stand in the request, in its files and on the public status view. The requester can read
# them, so they never name the earlier request. Its number is in the audit log only.
SAME_COPY = "Same copy as released before"
ORIGIN = "Released copy of an earlier answer"
REQUEST_CHANGED = "This request changed. Reload and read it again."
TITLE_NOTE = (
    "The title of this copy may name the earlier request or the person who asked. "
    "Write a new title for it."
)
OTHER_TITLE = (
    "This title may also name the earlier request or the person who asked. Write another title."
)
TITLE_LONG = "The title is longer than 300 characters. Make it shorter."
TITLE_SIGNS = "The title has a character that Townlight cannot save."
MAX_TITLE = 300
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
    # The person can say yes here. The offer waits for the other answer with the same file.
    waiting = problem if problem == reuse.SAID_NO else ""
    problem = "" if waiting else problem
    first = copy.reused_from_id is None
    newer = aliased(RequestReleaseCopy)
    by_hand = first and req.fulfilled_at is None and bool(
        await reuse.withdrawn_files(session, req, [copy]))
    warned = first and reuse.may_be_about_requester(req, title, copy.file_name)
    release = None if first else await reuse.verified_release(
        session, copy.id, for_request=req, held=True)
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
        "can_offer": not problem, "why_not": problem or None, "waiting": waiting,
        "reused": not first,
        # A copy that this request may not give out any more. It needs a newer copy.
        "stopped": by_hand or not first and release is None,
        # Only for staff, and only while the copy may be offered.
        "first_number": (release.request.public_tracking_number or "") if release else "",
        "given_to_answers": await session.scalar(
            select(func.count()).select_from(RequestReleaseCopy)
            .join(RecordsRequest, RecordsRequest.id == RequestReleaseCopy.request_id)
            .where(RequestReleaseCopy.reused_from_id == copy.id,
                   # The web app closes a request without the time.
                   or_(RecordsRequest.fulfilled_at.is_not(None), RecordsRequest.status.in_(
                       (RequestStatus.FULFILLED, RequestStatus.CLOSED))),
                   ~select(newer.id).where(
                       newer.attachment_id == RequestReleaseCopy.attachment_id,
                       newer.position > RequestReleaseCopy.position).exists())),
    }


async def own_copies(session: AsyncSession, request_id: uuid.UUID) -> dict:
    """The latest copy of each document of one request. Writes nothing."""
    req = await _request(session, request_id)
    return {"items": [await _own_copy(session, req, title, copy) for _id, title, copy in
                      await artifacts.document_copies(session, req.id) if copy is not None]}


async def _on_pages(session, sha256: str) -> list[RequestWebRelease]:
    """Every private page that has this file now. Locked, before the answer of the copy is."""
    return list(await session.scalars(
        select(RequestWebRelease).where(
            RequestWebRelease.sha256 == sha256, RequestWebRelease.kind == "file",
            RequestWebRelease.withdrawn_at.is_(None),
            RequestWebRelease.available_until > datetime.now(UTC))
        .order_by(RequestWebRelease.id).with_for_update()
        .execution_options(populate_existing=True)))


async def _take_off_pages(session, rows, reason: str, *, actor, native_role: str) -> None:
    """A file that nobody may have goes off each page for good. A later "yes" does not bring it
    back: a person must put it there again."""
    for row in rows:
        row.withdrawn_at, row.withdrawn_by, row.withdraw_reason = datetime.now(UTC), actor.id, reason
    await session.flush()
    for row in rows:
        await _audit(session, "withdraw-from-private-page", row.request_id, actor, native_role,
                     "Took a withdrawn file back from the requester's private page.",
                     release_id=str(row.id), kind=row.kind, copy_id=str(row.release_copy_id),
                     sha256=row.sha256, reason=reason)


async def set_reuse(
    session: AsyncSession, request_id: uuid.UUID, copy_id: uuid.UUID, data, *, actor,
    native_role: str,
) -> dict:
    """One named person says who may have one released copy. Changes no request.

    Lock order as everywhere: pile lock, request row, release rows, reuse row, audit.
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
        pages = await _on_pages(session, copy.sha256) if data.audience == "withdrawn" else []
        answer = await _answer(session, copy.id, lock=True)
        if data.version != (answer.version if answer is not None else 0):
            raise ConflictError(CHOICE_CHANGED)
        old = answer.audience if answer is not None else None
        warned = reuse.may_be_about_requester(req, title, copy.file_name)
        if data.audience == "withdrawn" and not reason:
            raise ValueError(SAY_WHY)
        if data.audience == "anyone":
            if problem and problem != reuse.SAID_NO:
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
        await _take_off_pages(session, pages, reason, actor=actor, native_role=native_role)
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


async def find_offers(session, req) -> tuple[list[tuple[reuse.Release, str]], int, bool]:
    """Every copy that may be offered for this open request now, the newest answer first.

    Both ways only find. `verified_release` decides, and a copy that fails it leaves no trace.
    """
    found, looked_at, limited = await _found_by_words(session, req)
    for copy_id, why in (await _found_in_pile(session, req)).items():
        found[copy_id] = f"{why} {found[copy_id]}" if copy_id in found else why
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


async def _offer_view(session, req, release: reuse.Release, why: str, shown: dict) -> dict:
    copy, first = release.copy, release.request
    kind = (first.id, copy.status)
    if kind not in shown:
        shown[kind] = await _earlier_decisions(session, release)
    decisions = shown[kind]
    needs_title = reuse.names_first_request(first, release.title)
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
        "new_basis": "" if copy.status == "redacted copy" else SAME_COPY,
        "version": release.answer.version,
        "needs_title": needs_title, "title_note": TITLE_NOTE if needs_title else "",
        # The file name that the new request, and so the requester, will get.
        "new_file_name": _file_name_for(release),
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
    # The decisions of an earlier request are read once for all its copies of one kind.
    shown: dict = {}
    return {
        "looked_at": looked_at, "limit_reached": limited, "why_none": why_none or None,
        "items": [await _offer_view(session, req, release, why, shown) for release, why in offers],
    }


# --- attach -------------------------------------------------------------------------------------


def _read_released_file(profile_root: Path, copy: RequestReleaseCopy) -> tuple:
    """Read the whole released file and compare size and hash. Gives its mark on the disk."""
    seen = _file_mark(copy)
    files.verify_managed_file(profile_root, copy)
    return seen


def _file_mark(copy: RequestReleaseCopy) -> tuple:
    try:
        found = Path(copy.stored_path).stat()
    except OSError:
        raise ValueError(FILE_CHANGED) from None
    return found.st_ino, found.st_size, found.st_mtime_ns


async def _offered(session, req, copy_id, data, *, by_words: bool, lock=False) -> reuse.Release:
    """The copy, if it may be attached to this request at this moment, as the person saw it."""
    problem = await _no_offer_reason(session, req)
    if problem == REQUEST_DONE:
        raise ConflictError(problem)
    if problem:
        raise ValueError(problem)
    if await _is_attached(session, req, copy_id):
        raise ConflictError(ATTACHED)
    release = None
    if by_words or copy_id in await _found_in_pile(session, req):
        release = await reuse.verified_release(session, copy_id, for_request=req, lock=lock)
    # One sentence for every case, also for a number that no copy has.
    if (release is None or release.copy.sha256 != data.sha256
            or release.answer.version != data.version):
        raise ConflictError(NOT_OFFERED)
    return release


async def attach_released(
    session: AsyncSession, request_id: uuid.UUID, copy_id: uuid.UUID, data, *, actor,
    native_role: str, profile_root: Path,
) -> dict:
    """One person attaches one released copy to one open request. Releases and closes nothing.

    The search and the reading of the file can take long, so they run before the locks. Under the
    locks every rule is checked again. Lock order: pile lock, request row, reuse row, audit.
    """
    reason = checked_reason(data.reason)
    req = await _request(session, request_id)
    words = req.description
    by_words = (not await _no_offer_reason(session, req)
                and copy_id in (await _found_by_words(session, req))[0])
    release = await _offered(session, req, copy_id, data, by_words=by_words)
    redacted = release.copy.status == "redacted copy"
    if redacted and not reason:
        raise ValueError(OWN_REASON)
    title = _title_for(release, data.title)
    try:
        seen = await asyncio.to_thread(_read_released_file, profile_root, release.copy)
    except ValueError:
        raise ConflictError(FILE_CHANGED) from None
    async with _ten_second_locks(session):
        await pile_lock(session)
        req = await _request(session, request_id, lock=True)
        if req.description != words:
            raise ConflictError(REQUEST_CHANGED)
        release = await _offered(session, req, copy_id, data, by_words=by_words, lock=True)
        try:
            if _file_mark(release.copy) != seen:
                raise ConflictError(FILE_CHANGED)
        except ValueError:
            raise ConflictError(FILE_CHANGED) from None
        await _add_released(session, req, release, title, reason if redacted else "",
                            workflow.RecordsActor(actor, native_role))
        return {"attached": True, "copy_id": str(copy_id), "sha256": release.copy.sha256}


def _title_for(release: reuse.Release, given: str) -> str:
    """The title for the new request. The requester can read it, so it must not name the first one."""
    if any(char == "\x7f" or "\ud800" <= char <= "\udfff" or char < " " and not char.isspace()
           for char in given):
        raise ValueError(TITLE_SIGNS)
    title = " ".join(given.split())
    if len(title) > MAX_TITLE:
        raise ValueError(TITLE_LONG)
    if reuse.names_first_request(release.request, title or release.title):
        raise ValueError(OTHER_TITLE if title else TITLE_NOTE)
    return title or release.title


def _file_name_for(release: reuse.Release) -> str:
    """The name of the released file, or a neutral one when it may name the first request."""
    name = release.copy.file_name
    if not reuse.names_first_request(release.request, name):
        return name
    for source in (name, release.copy.stored_path):
        ending = Path(source).suffix.lower()
        if ending[1:].isalnum() and ending.isascii() and len(ending) <= 9 and not (
                reuse.names_first_request(release.request, ending)):
            return f"released-copy{ending}"
    return "released-copy"


async def _add_released(
    session, req, release: reuse.Release, title: str, reason: str, person,
) -> None:
    """The new document is the released file. Nothing of the first original is copied."""
    first, basis, origin = release.copy, SAME_COPY, ORIGIN
    file_name = _file_name_for(release)
    # An approval from before was given without this copy.
    req.approved_at = req.approved_response_sha256 = None
    number = clean(release.request.public_tracking_number)
    source = await files.managed_source(session, person)
    document = Document(
        source_id=source.id, source_path=first.stored_path, filename=file_name,
        file_type=Path(first.stored_path).suffix.lstrip(".")[:50], file_hash=first.sha256,
        file_size=first.size_bytes, display_name=title[:500], original_locked=True)
    session.add(document)
    await session.flush()
    link = RequestDocument(request_id=req.id, document_id=document.id,
                           attached_by=person.user.id, relevance_note=basis)
    session.add(link)
    await session.flush()
    session.add(RequestFileEvidence(
        id=link.id, request_id=req.id, title=title, original_path=origin, citation=basis,
        added_by="records staff",
        position=await workflow.next_position(session, RequestFileEvidence, req.id)))
    await session.flush()
    copy = RequestReleaseCopy(
        request_id=req.id, attachment_id=link.id, original_path=origin,
        stored_path=first.stored_path, file_name=file_name, sha256=first.sha256,
        size_bytes=first.size_bytes, status=first.status, note=basis, added_by="records staff",
        actor_id=person.user.id, reused_from_id=first.id,
        position=await workflow.next_position(session, RequestReleaseCopy, req.id))
    session.add(copy)
    await session.flush()
    await workflow.record_progress(
        session, req, person, action="add-records-release-copy", status="release copy attached",
        canonical_status=RequestStatus.IN_REVIEW, timeline_action="release copy attached",
        timeline_note=f"{first.status} attached for {title}. {basis}; sha256 {first.sha256}.",
        public_label="Release copy prepared",
        public_summary="A release-ready or redacted copy was prepared for this request.",
        audit_note=f"Attached {first.status} for {title}. {basis}; sha256 {first.sha256}.")
    await workflow.record_exemption_decision(
        session, req, person, source=title, kind="Released before",
        finding="The same file as in an earlier answer", decision="redact" if reason else "release",
        basis=reason or basis, reviewer=clean(person.user.full_name or person.user.email))
    await _audit(
        session, "released-copy-attach", req.id, person.user, person.role,
        f"Attached a copy that was released before, in {number or 'an earlier request'}.",
        copy_id=str(copy.id), first_request_number=number,
        first_copy_id=str(first.id), first_request_id=str(release.request.id),
        sha256=first.sha256, new_title=title != release.title,
        new_file_name=file_name != first.file_name)


# --- the file of a released copy ----------------------------------------------------------------


def _open_released_file(profile_root: Path, copy: RequestReleaseCopy):
    """Check the bytes and give them from the same open file. No other file can take its place."""
    stream = None
    try:
        path = Path(copy.stored_path).resolve(strict=True)
        if not path.is_relative_to(files.managed_records_root(profile_root)) or not path.is_file():
            raise ValueError
        stream = path.open("rb")
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != copy.sha256 or stream.seek(0, 2) != copy.size_bytes:
            raise ValueError
        stream.seek(0)
    except (OSError, ValueError):
        if stream is not None:
            stream.close()
        raise ConflictError(FILE_DAMAGED) from None
    return stream


async def open_copy(
    session: AsyncSession, copy_id: uuid.UUID, *, actor, native_role: str, profile_root: Path,
):
    """The open file of a copy that may be offered at this moment. Never the original."""
    asked = await session.get(RequestReleaseCopy, copy_id)
    holder = (await session.get(RecordsRequest, asked.request_id)
              if asked is not None and asked.reused_from_id is not None else None)
    held = holder is not None
    release = await reuse.verified_release(session, copy_id, for_request=holder, held=held)
    if release is None:
        # The same words for a copy that nobody may have and for a number that no copy has.
        raise NotFoundError(NO_COPY)
    stream = await asyncio.to_thread(_open_released_file, profile_root, release.copy)
    try:
        # The reading can take long, so it runs without a lock. Then every rule is checked again.
        if await reuse.verified_release(
                session, copy_id, for_request=holder, lock=True, held=held) is None:
            raise NotFoundError(NO_COPY)
        await _audit(session, "release-copy-saved", release.request.id, actor, native_role,
                     "Saved a released copy.", copy_id=str(release.copy.id),
                     sha256=release.copy.sha256)
        await session.commit()
    except BaseException:
        stream.close()
        raise
    return stream, release.copy

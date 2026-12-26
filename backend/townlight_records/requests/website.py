"""Requests from the town website, for the program that fetches them from the public server.

The public server never calls this computer. Another program asks it for commands and calls the
functions here, one for each command. Each function takes the payload of the command and gives
exactly the result, or raises `WebsiteError` with one code. Each one owns the transaction of the
session that it gets: it commits when it is done and rolls back on every error. A database fault
goes out as it is, so the caller does not answer the command and it comes again.

What may go out: a number, one of six status words, dates, the messages between the town and the
requester, and what a named person put on this page. Never a note, a name of staff, a draft, a path
or an internal status. A token is never saved, logged or put into an error; only its hash is.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Sequence, delete, func, select, text, update

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.records_artifacts import RequestPublication
from townlight_records.models.records_evidence import RequestEvidenceNote
from townlight_records.models.records_files import RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_website import (
    RequestWebAccess,
    RequestWebClosedLink,
    RequestWebReceipt,
    RequestWebRelease,
)
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestPublicStatus,
    RequestTimeline,
)
from townlight_records.request_pile import piling
from townlight_records.request_pile import service as pile
from townlight_records.request_pile.queries import (
    build_context,
    get_settings_row,
    pile_lock,
    read_settings_row,
)
from townlight_records.request_pile.town_time import due_day, town_iso
from townlight_records.requests import artifacts, files, native_public, reuse, service

MAX_TEXT, MAX_NAME, MAX_CONTACT, MAX_REPLY = 20_000, 200, 500, 8_000
PART_BYTES = 4 * 1024 * 1024
MAX_PARTS = 25
MAX_FILE_BYTES = PART_BYTES * MAX_PARTS
# A page with more messages of one person would get too big for one result.
MAX_REPLIES = 200
MAX_FUTURE = timedelta(minutes=5)
KEEP_RECEIPTS = timedelta(days=90)
CLOSED_LINK_DAYS = timedelta(days=30)
MAX_CLOSED_LINKS = 1_000
SORT_EVERY = timedelta(seconds=60)
# One call of the sorting, and one step of it under the lock.
SORT_SECONDS = 4.0
SORT_LEASE = 60.0
SORT_AT_ONCE = 100
SORT_LETTERS = 100_000
ORIGIN = "resident/website"
NO_NAME = "Name not given"

# Only staff read these.
NOT_ANSWERED = "Answer this request first. After that you can put the answer on the private page."
CHANGED = (
    "The answer, a copy or the words of the request changed after the approval. "
    "Townlight puts nothing on the private page. Answer the requester another way."
)
TOO_BIG = "This file is over 100 MB. Give it to the requester another way."

_TOKEN_SIGNS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
_STATUS = {
    RequestStatus.RECEIVED: "received", RequestStatus.ASSIGNED: "received",
    RequestStatus.CLARIFICATION_NEEDED: "question", RequestStatus.SEARCHING: "searching",
    RequestStatus.IN_REVIEW: "checking", RequestStatus.READY_FOR_RELEASE: "checking",
    RequestStatus.DRAFTED: "checking", RequestStatus.APPROVED: "checking",
}


class WebsiteError(Exception):
    """A command that is refused. It has a code and nothing about the request or the token."""

    CODES = ("not-found", "closed", "gone", "invalid")

    def __init__(self, code: str):
        assert code in self.CODES
        super().__init__(code)
        self.code = code


def _whole_transaction(function):
    @functools.wraps(function)
    async def run(session, *args, **kwargs):
        if "planning_source_provider" not in session.info:
            # Or each file from another module would look taken back, and nobody would know why.
            raise RuntimeError("Call townlight_records.database.bind_sources for this session first.")
        try:
            result = await function(session, *args, **kwargs)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        return result
    return run


# --- what comes in ------------------------------------------------------------------------------


def _checked(payload, fields: dict[str, type]) -> None:
    if (type(payload) is not dict or set(payload) != set(fields)
            or any(type(payload[name]) is not kind for name, kind in fields.items())):
        raise WebsiteError("invalid")


def _words(value: str, most: int, *, least: int = 0, one_line: bool = False) -> str:
    """The text as the database can save it. A sign that it cannot save would stop the command for
    ever, and the person already read "We have your request". So the sign goes, not the request."""
    if len(value) > most:
        raise WebsiteError("invalid")
    value = value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    value = "".join("\ufffd" if "\ud800" <= sign <= "\udfff" else sign for sign in value)
    if one_line:
        value = " ".join(value.split())
    if least and not value.strip():
        raise WebsiteError("invalid")
    return value


def token_hash(token: str) -> str | None:
    """The saved form of a token, or None for a text that cannot be one."""
    if len(token) != 43 or not _TOKEN_SIGNS.issuperset(token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("ascii")).hexdigest()


def _command(value) -> uuid.UUID:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise WebsiteError("invalid") from None


def _time(value: str) -> datetime:
    try:
        found = datetime.fromisoformat(value) if len(value) <= 64 else None
        if found is None or found.tzinfo is None or not 2000 <= found.year <= 9000:
            raise ValueError
        return found.astimezone(UTC)
    except ValueError:
        raise WebsiteError("invalid") from None


async def _patient(session) -> None:
    """Wait at most 10 seconds for a lock. Then it is a database fault, and the command comes again."""
    await session.execute(text("SET LOCAL lock_timeout = '10s'"))


async def _find(session, token: str) -> uuid.UUID:
    """The request that this token opens now."""
    digest = token_hash(token)
    found = digest and await session.scalar(
        select(RequestWebAccess.request_id).where(RequestWebAccess.token_sha256 == digest))
    if not found:
        raise WebsiteError("not-found")
    return found


async def _receipt(session, command_id: uuid.UUID, fingerprint: str) -> RequestWebReceipt | None:
    """The receipt of a command that is done. The caller holds the pile lock."""
    found = await session.get(RequestWebReceipt, command_id, populate_existing=True)
    if found is not None and found.fingerprint != fingerprint:
        raise WebsiteError("invalid")
    return found


# --- the page -----------------------------------------------------------------------------------


def _iso(value: datetime | None, zone: str) -> str | None:
    return town_iso(value.replace(microsecond=0) if value is not None else None, zone)


def _done(req) -> bool:
    return (req.fulfilled_at is not None or req.closed_at is not None
            or req.status in (RequestStatus.FULFILLED, RequestStatus.CLOSED))


def _summary(req, status: str, zone: str) -> dict:
    due = due_day(req.statutory_deadline, zone)
    return {
        "number": req.public_tracking_number, "status": status,
        "received_at": _iso(req.date_received, zone),
        "due": due.isoformat() if due is not None else None,
        "due_checked": req.deadline_reviewed_at is not None,
    }


async def answer_problem(session, req) -> str:
    """Why nothing of this request may be on its private page, or "". The approval must be the one
    of this text, for the words, the dates and the copies of today, as for the closing."""
    if req.fulfilled_at is None:
        return NOT_ANSWERED
    try:
        artifacts.require_current_approval(req)
    except ValueError:
        return CHANGED
    if not await session.scalar(select(RequestPublication.id).where(
            RequestPublication.request_id == req.id).limit(1)):
        return CHANGED
    if (await artifacts.copies_changed(session, req) or await artifacts.received_changed(session, req)
            or await artifacts.words_changed(session, req)
            or not any(row.kind == "response"
                       for row in await artifacts.finished_artifacts(session, req))):
        return CHANGED
    return ""


async def file_problem(session, req, row, *, lock: bool = False) -> str:
    """Why this file may not go out now, or "". The caller checked `answer_problem`."""
    copy = await session.get(RequestReleaseCopy, row.release_copy_id)
    if copy.sha256 != row.sha256 or copy.size_bytes != row.size_bytes:
        return CHANGED
    return await reuse.page_problem(session, req, copy, lock=lock)


def on_page(row, now: datetime) -> bool:
    return row.withdrawn_at is None and row.available_until > now


async def releases(session, request_id: uuid.UUID) -> list[RequestWebRelease]:
    return list(await session.scalars(
        select(RequestWebRelease).where(RequestWebRelease.request_id == request_id)
        .order_by(RequestWebRelease.released_at, RequestWebRelease.kind,
                  RequestWebRelease.file_name, RequestWebRelease.id)))


async def _messages(session, req) -> list[tuple]:
    """Questions of the town and messages that are not internal. Nothing else goes out."""
    notes = (await session.execute(
        select(RequestEvidenceNote.created_at, RequestEvidenceNote.position,
               RequestEvidenceNote.content)
        .where(RequestEvidenceNote.request_id == req.id,
               RequestEvidenceNote.kind == "clarification"))).all()
    said = (await session.execute(
        select(RequestMessage.created_at, RequestMessage.position, RequestMessage.message_text,
               RequestMessage.sender_type)
        .where(RequestMessage.request_id == req.id, RequestMessage.is_internal.is_(False),
               RequestMessage.sender_type.in_(("staff", "requester"))))).all()
    found = [(at, place or 0, "town", body) for at, place, body in notes]
    found += [(at, place or 0, "you" if sender == "requester" else "town", body)
              for at, place, body, sender in said]
    return sorted(found, key=lambda item: item[:2])


async def _page(session, request_id: uuid.UUID) -> dict:
    req = await session.get(RecordsRequest, request_id, populate_existing=True)
    zone = build_context(await read_settings_row(session)).timezone
    now, rows = datetime.now(UTC), await releases(session, req.id)
    current = [row for row in rows if on_page(row, now)]
    if current and await answer_problem(session, req):
        current = []
    answer, shown = None, []
    for row in current:
        if row.kind == "answer":
            if row.sha256 == artifacts.text_hash(req.response_draft):
                answer = {"text": req.response_draft, "at": _iso(row.released_at, zone),
                          "until": _iso(row.available_until, zone)}
        elif not await file_problem(session, req, row):
            shown.append({"id": str(row.id), "name": row.file_name, "size": row.size_bytes,
                          "sha256": row.sha256, "until": _iso(row.available_until, zone)})
    messages = await _messages(session, req)
    status = _STATUS.get(req.status, "finished")
    if _done(req):
        status = "ready" if answer or shown else "finished"
    return {
        **_summary(req, status, zone), "closed_at": _iso(req.closed_at, zone),
        "messages": [{"from": who, "at": _iso(at, zone), "text": body}
                     for at, _place, who, body in messages],
        "can_reply": not _done(req) and _may_say_more(messages),
        "answer": answer, "files": shown,
        "taken_back": [{"kind": row.kind, "at": _iso(row.withdrawn_at, zone)}
                       for row in sorted((row for row in rows if row.withdrawn_at is not None),
                                         key=lambda row: row.withdrawn_at)],
    }


def _may_say_more(messages: list[tuple]) -> bool:
    return sum(who == "you" for _at, _place, who, _body in messages) < MAX_REPLIES


# --- the four commands --------------------------------------------------------------------------


@_whole_transaction
async def create(session, command_id, payload: dict) -> dict:
    """`records_create`: one new request in the normal request pile. Queues no email or notice."""
    command_id = _command(command_id)
    _checked(payload, dict.fromkeys(("text", "name", "contact", "received_at", "token"), str))
    words = _words(payload["text"], MAX_TEXT, least=1)
    name = _words(payload["name"], MAX_NAME, one_line=True)
    contact = _words(payload["contact"], MAX_CONTACT, one_line=True)
    given = _time(payload["received_at"])
    digest = token_hash(payload["token"])
    if digest is None:
        raise WebsiteError("invalid")
    fingerprint = _fingerprint(payload)
    # Order of locks as everywhere: pile, request, audit. All new requests wait for the first one,
    # so the checks below cannot be overtaken.
    await _patient(session)
    await pile_lock(session)
    done = await _receipt(session, command_id, fingerprint)
    if done is not None:
        return done.result
    access = await session.scalar(
        select(RequestWebAccess).where(RequestWebAccess.command_id == command_id))
    zone_of = build_context(await get_settings_row(session))
    if access is not None:
        # The receipt is gone, but the request is here.
        old = await session.get(RequestWebClosedLink, digest)
        if access.token_sha256 != digest and (
                old is None or old.request_id != access.request_id):
            raise WebsiteError("invalid")
        req = await session.get(RecordsRequest, access.request_id)
        return _summary(req, _STATUS.get(req.status, "finished"), zone_of.timezone)
    if (await session.get(RequestWebClosedLink, digest) is not None
            or await session.scalar(select(RequestWebAccess.request_id).where(
                RequestWebAccess.token_sha256 == digest))):
        raise WebsiteError("invalid")

    now = datetime.now(UTC)
    received = given if given <= now + MAX_FUTURE else now
    req = await service.create_records_request(
        session, service.RequestIntake(requester_name=name or NO_NAME, description=words),
        actor=None, assigned_to=None, department_id=None,
        audit_action="submit-website-records-request", native_role=ORIGIN)
    number = await session.scalar(select(Sequence("records_public_tracking_seq").next_value()))
    req.public_tracking_number = f"REQ-{number:04d}"
    req.desktop_id = f"records-{req.id}"
    # Only here. A filled `requester_email` would queue an email.
    req.requester_contact = contact
    req.submitted_via = "Town website"
    req.date_received = received
    req.display_status = "received"
    req.deadline_label = req.deadline_basis = ""
    note = f"Request {req.public_tracking_number} came from the town website."
    if received != given:
        note += (" The website gave a received time in the future "
                 f"({given.isoformat()}), so the time of this computer was used.")
    session.add(RequestTimeline(
        request_id=req.id, event_type="intake", actor_id=None, actor_role=ORIGIN,
        actor_label=ORIGIN, description=note, created_at=now, position=1))
    session.add(RequestPublicStatus(
        request_id=req.id, label="Request received", status="received",
        summary=f"Request {req.public_tracking_number} came from the town website.",
        created_at=now, position=1))
    session.add(RequestWebAccess(
        request_id=req.id, command_id=command_id, token_sha256=digest, received_at=received,
        created_at=now))
    await session.flush()
    await pile._recount_due_dates(session, zone_of, request_ids=[req.id])
    result = _summary(req, "received", zone_of.timezone)
    session.add(RequestWebReceipt(command_id=command_id, fingerprint=fingerprint, result=result))
    await session.flush()
    return result


@_whole_transaction
async def read(session, payload: dict) -> dict:
    """`records_read`: what the requester may see now. Writes nothing."""
    _checked(payload, {"token": str})
    return await _page(session, await _find(session, payload["token"]))


@_whole_transaction
async def reply(session, command_id, payload: dict) -> dict:
    """`records_reply`: one message of the requester. It changes no status and no approval."""
    command_id = _command(command_id)
    _checked(payload, {"token": str, "text": str})
    words = _words(payload["text"], MAX_REPLY, least=1)
    # A made-up token waits for no lock.
    await _find(session, payload["token"])
    await _patient(session)
    await pile_lock(session)
    request_id = await _find(session, payload["token"])
    fingerprint = _fingerprint(payload)
    if await _receipt(session, command_id, fingerprint) is None:
        req = await session.scalar(
            select(RecordsRequest).where(RecordsRequest.id == request_id).with_for_update()
            .execution_options(populate_existing=True))
        if _done(req) or not _may_say_more(await _messages(session, req)):
            raise WebsiteError("closed")
        await native_public.add_message(
            session, req, words, origin=ORIGIN, audit_action="add-website-records-message")
        # The page is not saved here: it holds private words, and something on it can be taken back
        # before the command comes again.
        session.add(RequestWebReceipt(command_id=command_id, fingerprint=fingerprint, result={}))
        await session.flush()
    return await _page(session, request_id)


def part_count(size: int) -> int:
    return max(1, -(-size // PART_BYTES))


async def _file_now(session, request_id, release_id, *, lock: bool) -> RequestWebRelease:
    """The file, if it may go out at this moment. The only place that says yes for a part."""
    statement = select(RecordsRequest).where(RecordsRequest.id == request_id)
    req = await session.scalar((statement.with_for_update(read=True) if lock else statement)
                               .execution_options(populate_existing=True))
    statement = select(RequestWebRelease).where(
        RequestWebRelease.id == release_id, RequestWebRelease.request_id == request_id,
        RequestWebRelease.kind == "file")
    row = await session.scalar((statement.with_for_update() if lock else statement)
                               .execution_options(populate_existing=True))
    if (row is None or not on_page(row, datetime.now(UTC)) or row.size_bytes > MAX_FILE_BYTES
            or await answer_problem(session, req)
            or await file_problem(session, req, row, lock=lock)):
        raise WebsiteError("gone")
    return row


@_whole_transaction
async def file_part(session, payload: dict, *, profile_root: Path) -> dict:
    """`records_file_part`: one part of a file that a named person put on this page.

    Every rule is checked for every part, before the reading and again under the locks after it.
    """
    _checked(payload, {"token": str, "release_id": str, "part": int})
    release_id, part = _command(payload["release_id"]), payload["part"]
    if not 1 <= part <= MAX_PARTS:
        raise WebsiteError("invalid")
    request_id = await _find(session, payload["token"])
    row = await _file_now(session, request_id, release_id, lock=False)
    parts = part_count(row.size_bytes)
    if part > parts:
        raise WebsiteError("invalid")
    copy = await session.get(RequestReleaseCopy, row.release_copy_id)
    # The reading can take long, so it holds no transaction. Then nothing from before counts.
    await session.commit()
    session.expunge_all()
    first = row.first_sent_at is None
    try:
        content = await asyncio.to_thread(
            files.read_checked_part, profile_root, copy, (part - 1) * PART_BYTES, PART_BYTES)
    except ValueError:
        raise WebsiteError("gone") from None
    await _patient(session)
    if first:
        # The first sending writes an audit entry. An import holds the audit lock and can wait for
        # this request, so the pile lock comes first, as everywhere.
        await pile_lock(session)
    row = await _file_now(session, request_id, release_id, lock=True)
    # A new link waits for the lock of the request, so this token stays good until the end.
    if (await _find(session, payload["token"]) != request_id
            or (row.sha256, row.size_bytes) != (copy.sha256, copy.size_bytes)):
        raise WebsiteError("gone")
    now = datetime.now(UTC)
    row.last_sent_at = now
    if row.first_sent_at is None:
        row.first_sent_at = now
        await session.flush()
        await write_audit_log(
            session=session, action="private-page-file-sent", resource_type="request",
            resource_id=str(request_id), user_id=None, commit=False,
            details={"native_role": ORIGIN, "note": "Sent a file to the private page.",
                     "release_id": str(row.id), "sha256": row.sha256})
    return {
        "release_id": str(row.id), "part": part, "parts": parts,
        "part_sha256": hashlib.sha256(content).hexdigest(), "sha256": row.sha256,
        "size": row.size_bytes, "name": row.file_name,
        "content": base64.b64encode(content).decode("ascii"),
    }


# --- around the commands ------------------------------------------------------------------------


@_whole_transaction
async def intake_state(session) -> dict:
    """The body of `records-state`, without its hash: may people send requests, who helps them, and
    the hashes of the links that a person replaced."""
    settings = await read_settings_row(session)
    links = await session.scalars(
        select(RequestWebClosedLink.token_sha256)
        .where(RequestWebClosedLink.closed_at > datetime.now(UTC) - CLOSED_LINK_DAYS)
        .order_by(RequestWebClosedLink.closed_at.desc(), RequestWebClosedLink.token_sha256)
        .limit(MAX_CLOSED_LINKS))
    return {"open": bool(settings and settings.website_on),
            "contact": settings.website_contact if settings else "", "closed_links": list(links)}


async def _forget_old(session) -> None:
    now = datetime.now(UTC)
    for table, column in ((RequestWebReceipt, RequestWebReceipt.created_at),
                          (RequestWebClosedLink, RequestWebClosedLink.closed_at)):
        await session.execute(delete(table).where(column < now - KEEP_RECEIPTS))
    await session.commit()


def _waiting():
    return (select(RequestWebAccess.request_id, func.length(RecordsRequest.description))
            .join(RecordsRequest, RecordsRequest.id == RequestWebAccess.request_id)
            .where(RequestWebAccess.sorted_at.is_(None))
            .order_by(RequestWebAccess.created_at, RequestWebAccess.request_id))


async def _sort_some(session) -> bool:
    """Due dates and marks for the next few requests. They are saved, whatever happens later."""
    await _patient(session)
    await pile_lock(session)
    ids, letters = [], 0
    rows = (await session.execute(_waiting().limit(SORT_AT_ONCE))).all()
    for request_id, length in rows:
        letters += length or 0
        if ids and letters > SORT_LETTERS:
            break
        ids.append(request_id)
    if not ids:
        await session.commit()
        return False
    ctx = build_context(await get_settings_row(session))
    if not ctx.problem and ctx.rule is not None:
        # At the end also the ones that came in while the town had no law rule.
        await pile._recount_due_dates(
            session, ctx, request_ids=ids, include_no_basis=len(ids) == len(rows) < SORT_AT_ONCE)
    await pile._refresh_marks(session, ctx, ids)
    await session.execute(update(RequestWebAccess).where(RequestWebAccess.request_id.in_(ids))
                          .values(sorted_at=datetime.now(UTC)))
    await piling.piles_are_wanted(session)
    await session.commit()
    return True


# The calculation of the piles goes on between two rounds, and it rests when nobody asks for it.
_job: piling.PileJob | None = None


def _drop_job() -> None:
    global _job
    if _job is not None:
        _job.stop()
    _job = None


async def _sort_piles(session, seconds: float) -> bool:
    """The piles, at most once a minute. True: they know every sorted request."""
    global _job
    settings = await read_settings_row(session)
    if _job is not None and (settings is None or _job.town != settings.id):
        _drop_job()
    if settings is None or settings.piles_wanted <= settings.piles_done:
        _drop_job()
        return True
    saved, now = settings.piles_saved_at, datetime.now(UTC)
    # A time in the future comes from a wrong clock. It does not count, and the next saving
    # puts the right time in its place.
    if _job is None and saved is not None and now - SORT_EVERY < saved <= now:
        return False
    if _job is None:
        _job = await piling.PileJob.start(session, lease=SORT_LEASE)
    await session.commit()
    try:
        if not await _job.ready(session, seconds):
            return False
        await session.commit()
        await _patient(session)
        await pile_lock(session)
        await _job.save(session)
        await session.commit()
    except Exception:
        # With a fault in the calculation the same work would only fail again, so start anew.
        _drop_job()
        raise
    _drop_job()
    settings = await read_settings_row(session)
    return settings.piles_wanted <= settings.piles_done


@_whole_transaction
async def sort_new_requests(session) -> int:
    """Due dates, marks and piles for new requests from the website. 0: nothing waits.

    Call it after each round, also after an empty one and after a start. Each call works only a few
    seconds and saves what is done, and the database knows what is left. So a stop, a cancel or a
    flood loses nothing. Any other number than 0: call it again after the next round.
    """
    await _forget_old(session)
    end = time.monotonic() + SORT_SECONDS
    while await _sort_some(session) and time.monotonic() < end:
        pass
    piles_done = await _sort_piles(session, max(SORT_SECONDS / 4, end - time.monotonic()))
    left = await session.scalar(select(func.count()).select_from(RequestWebAccess).where(
        RequestWebAccess.sorted_at.is_(None)))
    return left or int(not piles_done)

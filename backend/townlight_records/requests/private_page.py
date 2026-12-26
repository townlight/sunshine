"""What a named person does with the private page of a request from the town website.

Nothing gets on a page by itself. A person ticks the answer and each file, for one request, after
the request is answered. The rules for what may go out stand in `website.py` and `reuse.py`; the
page checks them again each time, so a row here is a wish of a person and never enough alone.
"""

from __future__ import annotations

import asyncio
import secrets
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.records_files import RequestReleaseCopy
from townlight_records.models.request_website import (
    RequestWebAccess,
    RequestWebClosedLink,
    RequestWebRelease,
)
from townlight_records.request_pile.answers import _ten_second_locks
from townlight_records.request_pile.queries import (
    build_context,
    get_settings_row,
    pile_lock,
    read_settings_row,
    settings_read,
)
from townlight_records.request_pile.released_before import (
    _audit,
    _person,
    _request,
    checked_reason,
)
from townlight_records.request_pile.service import ConflictError, NotFoundError
from townlight_records.request_pile.service import _audit as _pile_audit
from townlight_records.request_pile.town_time import town_iso
from townlight_records.requests import artifacts, files, reuse, website

DEFAULT_DAYS, MAX_DAYS, MAX_FILES = 30, 90, 50
MAX_NAME = 120

NOT_FROM_WEBSITE = "This request did not come from the town website. It has no private page."
SOMEONE_ELSE = "Someone else changed this request. Look at it again."
NOTHING_TICKED = "Tick the answer or at least one file."
NO_COPY = "One of these copies was not found in this request."
ON_PAGE = "This is already on the private page. Take it back first."
TOO_MANY = "A private page can hold 50 files. Give the other files to the requester another way."
FILE_DAMAGED = "The file of a copy is missing or was changed. Townlight did not put it on the page."
NO_RELEASE = "This was not found on the private page of this request."
SAY_WHY = "Write why you take this back."
NEEDS_CONTACT = "Write first who helps people: the name of the office, a phone number or an email."
CONTACT_LONG = "The contact is longer than 500 characters. Make it shorter."
CONTACT_SIGNS = "The contact has a character that Townlight cannot save."
SETTINGS_CHANGED = "The settings were changed by someone else. Reload and try again."


def page_name(name: str) -> str:
    """The file name for the requester: no folder, no sign that a computer reads as an order."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(" " if sign in '<>:"|?*' or unicodedata.category(sign)[0] in "CZ" else sign
                   for sign in name)
    name = " ".join(name.split()).strip(". ") or "file"
    stem, dot, ending = name.rpartition(".")
    if len(name) > MAX_NAME and dot and len(ending) <= 10:
        return stem[:MAX_NAME - len(ending) - 1] + dot + ending
    return name[:MAX_NAME]


# --- settings -----------------------------------------------------------------------------------


async def save_website(session: AsyncSession, data, *, actor, native_role: str) -> dict:
    contact = data.contact.strip()
    if len(contact) > website.MAX_CONTACT:
        raise ValueError(CONTACT_LONG)
    if any(sign != "\n" and unicodedata.category(sign) in ("Cc", "Cs") for sign in contact):
        raise ValueError(CONTACT_SIGNS)
    if data.on and not contact:
        raise ValueError(NEEDS_CONTACT)
    await pile_lock(session)
    settings = await get_settings_row(session)
    if data.version != settings.website_version:
        raise ConflictError(SETTINGS_CHANGED)
    old = {"on": settings.website_on, "contact": settings.website_contact}
    settings.website_on, settings.website_contact = data.on, contact
    settings.website_version += 1
    await session.flush()
    await _pile_audit(
        session, "records-website-on" if data.on else "records-website-off",
        resource_type="request_pile_settings", resource_id=settings.id, actor=actor,
        native_role=native_role, old=old, new={"on": data.on, "contact": contact})
    return settings_read(settings)


# --- the box on the screen of one request -------------------------------------------------------


async def _why_not(session, req, copy) -> str:
    if copy.size_bytes > website.MAX_FILE_BYTES:
        return website.TOO_BIG
    return await reuse.page_problem(session, req, copy)


async def page_box(session: AsyncSession, req) -> dict | None:
    """Everything that staff see about the private page, or None for another request. Writes
    nothing. It never holds the link."""
    access = await session.get(RequestWebAccess, req.id, populate_existing=True)
    if access is None:
        return None
    zone = build_context(await read_settings_row(session)).timezone
    now, problem = datetime.now(UTC), await website.answer_problem(session, req)
    rows, shown = await website.releases(session, req.id), []
    for row in rows:
        why = ""
        if row.withdrawn_at is not None:
            state = "taken_back"
        elif not website.on_page(row, now):
            state = "over"
        else:
            why = problem or (await website.file_problem(session, req, row) if row.kind == "file"
                              else "" if row.sha256 == artifacts.text_hash(req.response_draft)
                              else website.CHANGED)
            state = "stopped" if why else "on_page"
        shown.append({
            "id": str(row.id), "kind": row.kind,
            "copy_id": str(row.release_copy_id) if row.release_copy_id else None,
            "file_name": row.file_name, "size_bytes": row.size_bytes, "sha256": row.sha256,
            "state": state, "why_stopped": why,
            "put_by": await _person(session, row.released_by),
            "put_at": town_iso(row.released_at, zone), "until": town_iso(row.available_until, zone),
            "first_sent_at": town_iso(row.first_sent_at, zone),
            "last_sent_at": town_iso(row.last_sent_at, zone),
            "taken_back_by": await _person(session, row.withdrawn_by) if row.withdrawn_by else "",
            "taken_back_at": town_iso(row.withdrawn_at, zone), "reason": row.withdraw_reason,
        })
    copies = []
    if not problem:
        for _id, title, copy in await artifacts.document_copies(session, req.id):
            if copy is not None:
                why = await _why_not(session, req, copy)
                copies.append({
                    "copy_id": str(copy.id), "title": title, "file_name": page_name(copy.file_name),
                    "size_bytes": copy.size_bytes, "kind": copy.status, "can_put": not why,
                    "why_not": why or None,
                    # It stops nothing. A person looks once more if this paper may go out whole.
                    "note": (reuse.PAGE_SAME_AS_ORIGINAL
                             if not why and await reuse.same_as_original(session, copy) else "")})
    return {
        "sent_at": town_iso(access.received_at, zone),
        "can_put": not problem, "why_not": problem or None,
        "answer_text": "" if problem else req.response_draft, "copies": copies,
        "days": DEFAULT_DAYS, "releases": shown,
        "link_changed_at": town_iso(access.token_changed_at, zone),
        "link_changed_by": (await _person(session, access.token_changed_by)
                            if access.token_changed_by else ""),
    }


async def _own(session, request_id: uuid.UUID, *, lock: bool = False):
    req = await _request(session, request_id, lock=lock)
    access = await session.get(RequestWebAccess, request_id, populate_existing=True)
    if access is None:
        raise ValueError(NOT_FROM_WEBSITE)
    return req, access


# --- put, take back, new link -------------------------------------------------------------------


def _all_there(profile_root: Path, copies: list[RequestReleaseCopy]) -> None:
    try:
        for copy in copies:
            files.verify_managed_file(profile_root, copy)
    except ValueError:
        raise ValueError(FILE_DAMAGED) from None


async def put_on_page(session: AsyncSession, request_id: uuid.UUID, data, *, actor,
                      native_role: str, profile_root: Path) -> None:
    """One named person puts the approved answer and the ticked copies on the private page."""
    wanted = list(dict.fromkeys(data.copy_ids))
    if not data.answer and not wanted:
        raise ValueError(NOTHING_TICKED)
    if len(wanted) > MAX_FILES:
        raise ValueError(TOO_MANY)
    await _own(session, request_id)
    copies = []
    for copy_id in wanted:
        copy = await session.get(RequestReleaseCopy, copy_id)
        if copy is None or copy.request_id != request_id:
            raise NotFoundError(NO_COPY)
        if copy.size_bytes > website.MAX_FILE_BYTES:
            raise ValueError(website.TOO_BIG)
        copies.append(copy)
    # The reading can take long, so it runs without a lock. Every rule is checked after it.
    await asyncio.to_thread(_all_there, profile_root, copies)
    async with _ten_second_locks(session):
        await pile_lock(session)
        req, _access = await _own(session, request_id, lock=True)
        if req.version != data.version:
            raise ConflictError(SOMEONE_ELSE)
        problem = await website.answer_problem(session, req)
        if problem:
            raise ValueError(problem)
        now = datetime.now(UTC)
        until = now + timedelta(days=data.days)
        there = [row for row in await website.releases(session, req.id)
                 if website.on_page(row, now)]
        if (data.answer and any(row.kind == "answer" for row in there)
                or set(wanted) & {row.release_copy_id for row in there}):
            raise ValueError(ON_PAGE)
        if sum(row.kind == "file" for row in there) + len(wanted) > MAX_FILES:
            raise ValueError(TOO_MANY)
        for copy in copies:
            problem = await reuse.page_problem(session, req, copy, lock=True)
            if problem:
                raise ValueError(problem)
        parts = [("answer", None, "", artifacts.text_hash(req.response_draft),
                  len(req.response_draft.encode("utf-8")))] if data.answer else []
        parts += [("file", copy.id, page_name(copy.file_name), copy.sha256, copy.size_bytes)
                  for copy in copies]
        for kind, copy_id, name, sha256, size in parts:
            session.add(RequestWebRelease(
                request_id=req.id, kind=kind, release_copy_id=copy_id, file_name=name,
                sha256=sha256, size_bytes=size, released_by=actor.id, released_at=now,
                available_until=until))
        req.version += 1
        await session.flush()
        await _audit(
            session, "release-to-private-page", req.id, actor, native_role,
            "Put the answer or files on the requester's private page.", answer=data.answer,
            copy_ids=[str(copy.id) for copy in copies], sha256=[part[3] for part in parts],
            until=until.isoformat())


async def take_back(session: AsyncSession, request_id: uuid.UUID, release_id: uuid.UUID, data, *,
                    actor, native_role: str) -> None:
    """Take one thing off the page. It works at any time and stops the next part of a download."""
    reason = checked_reason(data.reason)
    if not reason:
        raise ValueError(SAY_WHY)
    async with _ten_second_locks(session):
        await pile_lock(session)
        req, _access = await _own(session, request_id, lock=True)
        row = await session.scalar(
            select(RequestWebRelease).where(
                RequestWebRelease.id == release_id, RequestWebRelease.request_id == req.id)
            .with_for_update().execution_options(populate_existing=True))
        if row is None:
            raise NotFoundError(NO_RELEASE)
        if row.withdrawn_at is None:
            row.withdrawn_at, row.withdrawn_by = datetime.now(UTC), actor.id
            row.withdraw_reason = reason
            req.version += 1
            await session.flush()
            await _audit(
                session, "withdraw-from-private-page", req.id, actor, native_role,
                "Took something back from the requester's private page.",
                release_id=str(row.id), kind=row.kind,
                copy_id=str(row.release_copy_id) if row.release_copy_id else None,
                sha256=row.sha256, reason=reason)


async def new_link(session: AsyncSession, request_id: uuid.UUID, data, *, actor,
                   native_role: str) -> dict:
    """A new private link. The old one opens nothing any more. The token is in this answer only."""
    async with _ten_second_locks(session):
        await pile_lock(session)
        req, access = await _own(session, request_id, lock=True)
        if req.version != data.version:
            raise ConflictError(SOMEONE_ELSE)
        token, now = secrets.token_urlsafe(32), datetime.now(UTC)
        session.add(RequestWebClosedLink(
            token_sha256=access.token_sha256, request_id=req.id, closed_at=now))
        access.token_sha256 = website.token_hash(token)
        access.token_changed_at, access.token_changed_by = now, actor.id
        req.version += 1
        await session.flush()
        await _audit(session, "new-private-link", req.id, actor, native_role,
                     "Made a new private link. The old link stopped working.")
        return {"token": token, "path": f"/records-requests/private/{token}/",
                "website": await page_box(session, req)}

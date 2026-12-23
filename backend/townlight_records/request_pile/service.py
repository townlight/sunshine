"""Writes and reads for the request pile. Nothing here sends a message."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMark,
    RequestPile,
    RequestPileMember,
)
from townlight_records.request_pile import mailbox as mailbox_module
from townlight_records.request_pile.deadlines import load_rules
from townlight_records.request_pile.grouping import Pile, suggest_piles
from townlight_records.request_pile.importing import (
    AddResult,
    add_import,
    decode_import_files,
    import_read,
    preview_import,
)
from townlight_records.request_pile.marks import suggest_marks
from townlight_records.request_pile.queries import (
    PileContext,
    build_context,
    count_for_request,
    get_settings_row,
    item_for_request,
    list_requests,
    open_requests,
    pile_detail,
    request_texts,
    settings_read,
    settings_snapshot,
)
from townlight_records.request_pile.schemas import normalize_not_kept, parse_hhmm


class NotFoundError(LookupError):
    pass


class ConflictError(Exception):
    pass


def _actor_id(actor):
    return getattr(actor, "id", None)


async def _audit(
    session, action: str, *, resource_type: str, resource_id, actor, native_role: str,
    old, new, extra: dict | None = None,
) -> None:
    details = {"old": old, "new": new, "native_role": native_role}
    if extra:
        details.update(extra)
    await write_audit_log(
        session=session, action=action, resource_type=resource_type,
        resource_id=str(resource_id), user_id=_actor_id(actor), details=details, commit=False,
    )


async def update_settings(session: AsyncSession, data, *, actor, native_role: str) -> dict:
    settings = await get_settings_row(session)
    if int(data.version) != settings.version:
        raise ConflictError("The settings were changed by someone else. Reload and try again.")
    rules = load_rules()
    provided = data.model_fields_set
    old = settings_snapshot(settings)
    old_stored_zone = (settings.timezone or "").strip()
    old_effective_zone = build_context(settings).timezone
    old_rule = new_rule = settings.rule_id or ""
    if "rule_id" in provided:
        rule_id = (data.rule_id or "").strip()
        if rule_id and rule_id not in rules:
            raise ValueError("Choose one of the listed law rules.")
        settings.rule_id = rule_id
        new_rule = rule_id
    if "timezone" in provided:
        zone = (data.timezone or "").strip()
        if zone:
            try:
                ZoneInfo(zone)
            except (ZoneInfoNotFoundError, ValueError, TypeError):
                raise ValueError(
                    "Enter a valid time zone name, for example America/Denver."
                ) from None
        if (new_rule != old_rule and old_stored_zone in ("", "UTC")
                and zone == old_effective_zone):
            zone = ""
        settings.timezone = zone
    if "after_hours_cutoff" in provided:
        cutoff = (data.after_hours_cutoff or "").strip()
        settings.after_hours_cutoff = parse_hhmm(cutoff) if cutoff else None
    if "count_only_open_weekdays" in provided and data.count_only_open_weekdays is not None:
        settings.count_only_open_weekdays = bool(data.count_only_open_weekdays)
    if "open_weekdays" in provided and data.open_weekdays is not None:
        values = sorted({int(v) for v in data.open_weekdays})
        if any(v < 0 or v > 6 for v in values):
            raise ValueError("Open weekdays must be numbers from 0 (Monday) to 6 (Sunday).")
        settings.open_weekdays = values
    if "closed_dates" in provided and data.closed_dates is not None:
        dates = set()
        for raw in data.closed_dates:
            try:
                parsed = date.fromisoformat(str(raw))
            except ValueError:
                raise ValueError("Enter closed dates as YYYY-MM-DD.") from None
            if parsed.isoformat() != str(raw):
                raise ValueError("Enter closed dates as YYYY-MM-DD.")
            dates.add(parsed.isoformat())
        settings.closed_dates = sorted(dates)
    if "not_kept" in provided and data.not_kept is not None:
        settings.not_kept = normalize_not_kept(data.not_kept)
    if settings.count_only_open_weekdays and not (settings.open_weekdays or []):
        raise ValueError("Add at least one open weekday, or turn off counting only open weekdays.")
    settings.version = settings.version + 1
    settings.updated_by = _actor_id(actor)
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    ctx = build_context(settings)
    await _recount_due_dates(session, ctx)
    await _refresh_marks(session, ctx)
    await _audit(
        session, "request-pile-update-settings", resource_type="request_pile_settings",
        resource_id=settings.id, actor=actor, native_role=native_role, old=old,
        new=settings_snapshot(settings),
    )
    return settings_read(settings)


def _due_fields(request: RecordsRequest, ctx: PileContext) -> tuple:
    if ctx.rule is None:
        return None, "", ""
    due = count_for_request(request, ctx)
    if due is None:
        return None, "", ""
    deadline = datetime.combine(due.due_on, time(23, 59, 59), tzinfo=ZoneInfo(ctx.timezone))
    basis = f"{due.explanation} Law: {ctx.rule.citation}. {ctx.rule.law_url}"
    return deadline, due.due_on.isoformat(), basis


async def _recount_due_dates(
    session: AsyncSession, ctx: PileContext, request_ids: list | None = None
) -> None:
    statement = select(RecordsRequest)
    if request_ids is not None:
        if not request_ids:
            return
        statement = statement.where(RecordsRequest.id.in_(request_ids))
    else:
        statement = statement.join(
            RequestImportRow,
            and_(RequestImportRow.request_id == RecordsRequest.id, RequestImportRow.state == "added"),
        )
    statement = statement.where(RecordsRequest.deadline_reviewed_at.is_(None)).distinct()
    requests = (await session.execute(statement)).scalars().all()
    for request in requests:
        deadline, label, basis = _due_fields(request, ctx)
        request.statutory_deadline = deadline
        request.deadline_label = label
        request.deadline_basis = basis
    await session.flush()


async def _refresh_marks(
    session: AsyncSession, ctx: PileContext, request_ids: list | None = None
) -> list[RequestMark]:
    requests = await open_requests(session)
    if request_ids is not None:
        wanted = set(request_ids)
        requests = [req for req in requests if req.id in wanted]
    if not requests:
        return []
    ids = [req.id for req in requests]
    existing = list((await session.execute(
        select(RequestMark).where(RequestMark.request_id.in_(ids))
    )).scalars().all())
    locked: dict[uuid.UUID, set[str]] = {}
    for mark in existing:
        if mark.state in ("confirmed", "dismissed"):
            locked.setdefault(mark.request_id, set()).add(mark.kind)
    await session.execute(
        delete(RequestMark).where(
            RequestMark.request_id.in_(ids), RequestMark.state == "suggested"
        )
    )
    reading_ids = dict((await session.execute(
        select(RequestImportRow.request_id, RequestImportRow.attachment_names).where(
            RequestImportRow.request_id.in_(ids), RequestImportRow.state == "added",
            RequestImportRow.needs_reading.is_(True),
        )
    )).all())
    texts = {item.key: item for item in request_texts(requests, ctx)}
    created: list[RequestMark] = []
    for request in requests:
        blocked = locked.get(request.id, set())
        if request.id in reading_ids and "needs_reading" not in blocked:
            mark = RequestMark(
                request_id=request.id, kind="needs_reading",
                reason="A person must read this: the request has a scan or a file with no readable text.",
                evidence={"attachment_names": list(reading_ids[request.id] or [])},
                state="suggested",
            )
            session.add(mark)
            created.append(mark)
        for mark in suggest_marks(texts[str(request.id)], ctx.not_kept):
            if mark.kind in blocked:
                continue
            row = RequestMark(
                request_id=request.id, kind=mark.kind, reason=mark.reason,
                evidence={"words": mark.words}, state="suggested",
            )
            session.add(row)
            created.append(row)
    await session.flush()
    return created


async def _suggest_piles(session: AsyncSession, ctx: PileContext) -> list[RequestPile]:
    requests = await open_requests(session)
    items = request_texts(requests, ctx)
    suggestions: list[Pile] = suggest_piles(items) if len(items) >= 2 else []
    existing_piles = list((await session.execute(select(RequestPile))).scalars().all())
    suggested_piles = [pile for pile in existing_piles if pile.state == "suggested"]
    if suggested_piles:
        suggested_ids = [pile.id for pile in suggested_piles]
        await session.execute(
            delete(RequestPileMember).where(RequestPileMember.pile_id.in_(suggested_ids))
        )
        await session.execute(delete(RequestPile).where(RequestPile.id.in_(suggested_ids)))
        existing_piles = [pile for pile in existing_piles if pile.state != "suggested"]
    decided_members = list((await session.execute(
        select(RequestPileMember, RequestPile)
        .join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .where(RequestPile.state.in_(("confirmed", "dismissed")),
               RequestPileMember.state != "removed")
    )).all())
    pile_by_id = {pile.id: pile for pile in existing_piles}
    decided: dict[tuple, RequestPile] = {}
    for member, pile in decided_members:
        decided[(member.request_id, pile.relation)] = pile
    touched: list[RequestPile] = []
    for suggestion in suggestions:
        relation = suggestion.relation
        keys = list(suggestion.member_keys)
        pairs = []
        for key in keys:
            try:
                pairs.append((uuid.UUID(key), key))
            except ValueError:
                continue
        if len(pairs) < 2:
            continue
        in_decided = [pile for rid, _ in pairs
                      if (rid, relation) in decided for pile in [decided[(rid, relation)]]]
        confirmed_counts: dict = {}
        for pile in in_decided:
            if pile.state == "confirmed":
                confirmed_counts[pile.id] = confirmed_counts.get(pile.id, 0) + 1
        if confirmed_counts:
            target_id = max(confirmed_counts, key=lambda pid: (confirmed_counts[pid], str(pid)))
            target = pile_by_id[target_id]
            current_members = set((await session.execute(
                select(RequestPileMember.request_id).where(
                    RequestPileMember.pile_id == target.id,
                    RequestPileMember.state != "removed",
                )
            )).scalars().all())
            added_any = False
            for rid, key in pairs:
                if (rid, relation) in decided or rid in current_members:
                    continue
                session.add(RequestPileMember(
                    pile_id=target.id, relation=relation, request_id=rid,
                    reason=suggestion.reasons.get(key, ""), state="suggested",
                ))
                added_any = True
            if added_any:
                target.version = target.version + 1
                touched.append(target)
            continue
        eligible = [(rid, key) for rid, key in pairs if (rid, relation) not in decided]
        if len(eligible) < 2:
            continue
        pile = RequestPile(relation=relation, label=suggestion.label, state="suggested", version=1)
        session.add(pile)
        await session.flush()
        for rid, key in eligible:
            session.add(RequestPileMember(
                pile_id=pile.id, relation=relation, request_id=rid,
                reason=suggestion.reasons.get(key, ""), state="suggested",
            ))
        touched.append(pile)
    await session.flush()
    return touched


async def add_import_with_suggestions(
    session: AsyncSession, import_id: uuid.UUID, *, actor, native_role: str, leave_out=None
) -> dict:
    result: AddResult = await add_import(
        session, import_id, actor=actor, native_role=native_role, leave_out=leave_out
    )
    settings = await get_settings_row(session)
    ctx = build_context(settings)
    piles: list[dict] = []
    marks: list[dict] = []
    message = ""
    if result.added:
        await _recount_due_dates(session, ctx, request_ids=result.added)
        await _refresh_marks(session, ctx)
        await _suggest_piles(session, ctx)
        added_ids = list(result.added)
        pile_rows = (await session.execute(
            select(RequestPile, RequestPileMember.request_id)
            .join(RequestPileMember, RequestPileMember.pile_id == RequestPile.id)
            .where(RequestPileMember.request_id.in_(added_ids),
                   RequestPileMember.state != "removed", RequestPile.state != "dismissed")
            .order_by(RequestPile.relation, RequestPile.label, RequestPile.id)
        )).all()
        size_rows = await session.execute(
            select(RequestPileMember.pile_id, func.count())
            .where(RequestPileMember.state != "removed").group_by(RequestPileMember.pile_id)
        )
        sizes = {pid: int(count) for pid, count in size_rows.all()}
        seen_piles = set()
        for pile, _rid in pile_rows:
            if pile.id in seen_piles:
                continue
            seen_piles.add(pile.id)
            piles.append({
                "id": str(pile.id), "relation": pile.relation, "label": pile.label,
                "size": sizes.get(pile.id, 0), "state": pile.state,
            })
        mark_rows = (await session.execute(
            select(RequestMark).where(
                RequestMark.request_id.in_(added_ids), RequestMark.state != "dismissed"
            ).order_by(RequestMark.kind, RequestMark.id)
        )).scalars().all()
        for mark in mark_rows:
            marks.append({
                "id": str(mark.id), "request_id": str(mark.request_id), "kind": mark.kind,
                "reason": mark.reason, "evidence": mark.evidence, "state": mark.state,
            })
        if ctx.rule is None:
            message = "No law rule is chosen yet, so no due date was counted. Choose a law in settings."
        else:
            message = "Due dates were counted and suggestions were refreshed."
    else:
        message = "No new requests were added."
    await _audit(
        session, "request-pile-add-import", resource_type="request_import",
        resource_id=import_id, actor=actor, native_role=native_role,
        old={"state": "preview"},
        new={"state": "added", "counts": result.counts, "added": len(result.added)},
    )
    return {
        "added": [str(value) for value in result.added],
        "left_out": [str(value) for value in result.left_out],
        "already_here": [str(value) for value in result.already_here],
        "problems": [str(value) for value in result.problems],
        "piles": piles, "marks": marks, "message": message, "counts": result.counts,
    }


async def discard_import(
    session: AsyncSession, import_id: uuid.UUID, *, actor, native_role: str
) -> dict:
    import_row = await session.scalar(
        select(RequestImport).where(RequestImport.id == import_id).with_for_update()
    )
    if import_row is None:
        raise NotFoundError("This import was not found.")
    if import_row.state == "added":
        raise ConflictError("This import was already added and cannot be discarded.")
    old = {"state": import_row.state}
    import_row.state = "discarded"
    await session.flush()
    await _audit(
        session, "request-pile-discard-import", resource_type="request_import",
        resource_id=import_id, actor=actor, native_role=native_role,
        old=old, new={"state": "discarded"},
    )
    return await import_read(session, import_row)


async def save_mailbox(session: AsyncSession, data, *, actor, native_role: str) -> dict:
    settings = await get_settings_row(session)
    return await mailbox_module.save_mailbox(
        session, settings, host=data.host, port=data.port, username=data.username,
        folder=data.folder, password=data.password, actor=actor, native_role=native_role,
    )


async def forget_mailbox(session: AsyncSession, *, actor, native_role: str) -> dict:
    settings = await get_settings_row(session)
    return await mailbox_module.forget_mailbox(
        session, settings, actor=actor, native_role=native_role
    )


async def read_mailbox(session: AsyncSession, *, actor, native_role: str) -> dict:
    settings = await get_settings_row(session)
    import_row, remaining, message = await mailbox_module.read_mailbox(
        session, settings, actor=actor, native_role=native_role
    )
    body = await import_read(session, import_row)
    body["mailbox_left"] = remaining
    body["message"] = message
    return body


async def list_request_items(
    session: AsyncSession, *, view: str, search: str | None, offset: int, limit: int
) -> dict:
    settings = await get_settings_row(session)
    return await list_requests(
        session, view=view, search=search, offset=offset, limit=limit,
        ctx=build_context(settings),
    )


async def set_due_date(
    session: AsyncSession, request_id: uuid.UUID, due_on: str | None, version: int, *,
    actor, native_role: str,
) -> dict:
    request = await session.scalar(
        select(RecordsRequest).where(RecordsRequest.id == request_id).with_for_update()
    )
    if request is None:
        raise NotFoundError("This request was not found.")
    if int(version) != request.version:
        raise ConflictError("The request was changed by someone else. Reload and try again.")
    settings = await get_settings_row(session)
    ctx = build_context(settings)
    old = {
        "statutory_deadline": request.statutory_deadline.isoformat()
        if request.statutory_deadline else None,
        "deadline_label": request.deadline_label,
        "deadline_reviewed_at": request.deadline_reviewed_at.isoformat()
        if request.deadline_reviewed_at else None,
        "version": request.version,
    }
    now = datetime.now(UTC)
    if due_on is None:
        if ctx.rule is None:
            raise ValueError("No law rule is chosen yet, so there is no counted due date to accept.")
        due = count_for_request(request, ctx)
        if due is None:
            raise ValueError("The due date could not be counted for this request.")
        deadline, label, basis = _due_fields(request, ctx)
        request.statutory_deadline = deadline
        request.deadline_label = label
        request.deadline_basis = basis
    else:
        text = str(due_on).strip()
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            parsed = None
        if parsed is None or parsed.isoformat() != text:
            raise ValueError("Enter the due date as YYYY-MM-DD, or leave it empty.")
        request.statutory_deadline = datetime.combine(
            parsed, time(23, 59, 59), tzinfo=ZoneInfo(ctx.timezone)
        )
        request.deadline_label = parsed.isoformat()
        request.deadline_basis = f"Due date set by staff to {parsed.isoformat()}."
    request.deadline_reviewed_at = now
    request.version = request.version + 1
    await session.flush()
    new = {
        "statutory_deadline": request.statutory_deadline.isoformat()
        if request.statutory_deadline else None,
        "deadline_label": request.deadline_label,
        "deadline_reviewed_at": request.deadline_reviewed_at.isoformat(),
        "version": request.version,
    }
    await _audit(
        session, "request-pile-set-due-date", resource_type="request",
        resource_id=request.id, actor=actor, native_role=native_role, old=old, new=new,
    )
    return await item_for_request(session, request, ctx)


async def get_pile(session: AsyncSession, pile_id: uuid.UUID) -> dict:
    pile = await session.get(RequestPile, pile_id)
    if pile is None:
        raise NotFoundError("This pile was not found.")
    settings = await get_settings_row(session)
    return await pile_detail(session, pile, build_context(settings))


async def decide_pile(
    session: AsyncSession, pile_id: uuid.UUID, decision: str, remove: list, version: int, *,
    actor, native_role: str,
) -> dict:
    pile = await session.scalar(
        select(RequestPile).where(RequestPile.id == pile_id).with_for_update()
    )
    if pile is None:
        raise NotFoundError("This pile was not found.")
    if int(version) != pile.version:
        raise ConflictError("This pile was changed by someone else. Reload and try again.")
    if pile.state != "suggested":
        raise ConflictError("This pile was already decided.")
    members = list((await session.execute(
        select(RequestPileMember).where(
            RequestPileMember.pile_id == pile.id, RequestPileMember.state != "removed"
        )
    )).scalars().all())
    member_ids = {member.request_id for member in members}
    remove_ids = set(remove or [])
    if not remove_ids <= member_ids:
        raise ValueError("One of the removed requests is not in this pile.")
    old = {
        "state": pile.state, "version": pile.version,
        "members": {str(m.request_id): m.state for m in members},
    }
    for member in members:
        if member.request_id in remove_ids:
            member.state = "removed"
    if decision == "confirm":
        for member in members:
            if member.state != "removed":
                member.state = "confirmed"
        pile.state = "confirmed"
    else:
        pile.state = "dismissed"
    pile.decided_by = _actor_id(actor)
    pile.decided_at = datetime.now(UTC)
    pile.version = pile.version + 1
    await session.flush()
    new = {
        "state": pile.state, "version": pile.version,
        "members": {str(m.request_id): m.state for m in members},
    }
    await _audit(
        session, "request-pile-decide-pile", resource_type="request_pile",
        resource_id=pile.id, actor=actor, native_role=native_role, old=old, new=new,
        extra={"decision": decision},
    )
    settings = await get_settings_row(session)
    return await pile_detail(session, pile, build_context(settings))


async def decide_mark(
    session: AsyncSession, mark_id: uuid.UUID, decision: str, *, actor, native_role: str
) -> dict:
    mark = await session.scalar(
        select(RequestMark).where(RequestMark.id == mark_id).with_for_update()
    )
    if mark is None:
        raise NotFoundError("This mark was not found.")
    if mark.state != "suggested":
        raise ConflictError("This mark was already decided.")
    old = {"state": mark.state}
    mark.state = "confirmed" if decision == "confirm" else "dismissed"
    mark.decided_by = _actor_id(actor)
    mark.decided_at = datetime.now(UTC)
    await session.flush()
    new = {"state": mark.state}
    await _audit(
        session, "request-pile-decide-mark", resource_type="request_mark",
        resource_id=mark.id, actor=actor, native_role=native_role, old=old, new=new,
        extra={"decision": decision},
    )
    return {
        "id": str(mark.id), "request_id": str(mark.request_id), "kind": mark.kind,
        "reason": mark.reason, "evidence": mark.evidence, "state": mark.state,
    }


async def create_import(
    session: AsyncSession, *, files, mapping, actor, native_role: str
) -> dict:
    items = decode_import_files(files)
    if not items:
        raise ValueError("Add at least one file.")
    settings = await get_settings_row(session)
    import_row = await preview_import(
        session, items, actor=actor, settings=settings, mapping=mapping, source_kind="files"
    )
    await _audit(
        session, "request-pile-create-preview", resource_type="request_import",
        resource_id=import_row.id, actor=actor, native_role=native_role,
        old=None, new={"state": import_row.state, "counts": import_row.counts},
    )
    return await import_read(session, import_row)

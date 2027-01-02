"""Writes and reads for the request pile. Nothing here sends a message."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMark,
    RequestPile,
    RequestPileMember,
)
from townlight_records.models.request_website import RequestWebAccess
from townlight_records.request_pile import mailbox as mailbox_module
from townlight_records.request_pile.ai import store as ai_store
from townlight_records.request_pile.ai.client import MODELS
from townlight_records.request_pile.ai.finder import with_rule_groups
from townlight_records.request_pile.grouping import (
    AI_REASON,
    Pile,
    build_piles,
    read_requests,
    suggest_piles,
)
from townlight_records.request_pile.importing import (
    AddResult,
    add_import,
    decode_import_files,
    effective_timezone,
    import_read,
    parse_import,
    save_preview,
)
from townlight_records.request_pile.marks import suggest_marks
from townlight_records.request_pile.queries import (
    RULES_PROBLEM,
    PileContext,
    build_context,
    count_for_request,
    get_settings_row,
    item_for_request,
    list_requests,
    load_rules_safe,
    open_requests,
    pile_detail,
    pile_lock,
    read_settings_row,
    request_texts,
    settings_read,
    settings_snapshot,
    today_in,
)
from townlight_records.request_pile.record_links import record_links
from townlight_records.request_pile.schemas import normalize_not_kept, parse_hhmm

logger = logging.getLogger(__name__)

REQUEST_DONE = "This request is already answered or closed."
RECEIVED_FORMAT = "Enter the received date as YYYY-MM-DD, or leave it empty to confirm the date."
RECEIVED_FUTURE = "The received date cannot be in the future."
DUE_KEPT = (
    "A person set or checked the due date, so it did not change. "
    "Check that it still fits the received date."
)
DUE_NOT_COUNTED = "Townlight could not count the due date again. Check it yourself."


class NotFoundError(LookupError):
    pass


class ConflictError(Exception):
    pass


class NotAllowedError(Exception):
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
    await pile_lock(session)
    settings = await get_settings_row(session)
    if int(data.version) != settings.version:
        raise ConflictError("The settings were changed by someone else. Reload and try again.")
    rules, rules_problem = load_rules_safe()
    provided = data.model_fields_set
    old = settings_snapshot(settings)
    old_stored_zone = (settings.timezone or "").strip()
    old_effective_zone = build_context(settings).timezone
    old_rule = new_rule = settings.rule_id or ""
    if "rule_id" in provided:
        rule_id = (data.rule_id or "").strip()
        if rules_problem:
            if rule_id != (settings.rule_id or "").strip():
                raise ValueError(RULES_PROBLEM)
        elif rule_id and rule_id not in rules:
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
    session: AsyncSession, ctx: PileContext, request_ids: list | None = None,
    *, include_no_basis: bool = False,
) -> None:
    if ctx.problem:
        # A broken rule file: never count or change due dates.
        return
    # Townlight counts for these only. A due date of another request was typed by a person.
    pile_ids = select(RequestImportRow.request_id).where(
        RequestImportRow.state == "added",
        RequestImportRow.request_id.is_not(None),
    ).union_all(select(RequestWebAccess.request_id))
    statement = select(RecordsRequest).execution_options(populate_existing=True)
    if request_ids is None:
        statement = statement.where(RecordsRequest.id.in_(pile_ids))
    else:
        conditions = []
        if request_ids:
            conditions.append(RecordsRequest.id.in_(list(request_ids)))
        if include_no_basis:
            conditions.append(
                and_(
                    RecordsRequest.id.in_(pile_ids),
                    func.trim(func.coalesce(RecordsRequest.deadline_basis, "")) == "",
                )
            )
        if not conditions:
            return
        statement = statement.where(or_(*conditions))
    statement = (
        statement.where(RecordsRequest.deadline_reviewed_at.is_(None))
        .order_by(RecordsRequest.id)
        .with_for_update()
    )
    requests = (await session.execute(statement)).scalars().all()
    for request in requests:
        # An older Records screen may have set the date while we waited for the lock.
        if request.deadline_reviewed_at is not None:
            continue
        deadline, label, basis = _due_fields(request, ctx)
        if (
            request.statutory_deadline == deadline
            and request.deadline_label == label
            and request.deadline_basis == basis
        ):
            continue
        request.statutory_deadline = deadline
        request.deadline_label = label
        request.deadline_basis = basis
        request.version = request.version + 1
    await session.flush()


def _marks_for_thread(jobs, not_kept) -> list[tuple]:
    """Pure mark suggestions on plain data. Runs in a worker thread."""
    found: list[tuple] = []
    for request_id, text_item, blocked, reading_names in jobs:
        if reading_names is not None and "needs_reading" not in blocked:
            found.append((
                request_id, "needs_reading",
                "A person must read this: the request has a scan or a file with no readable text.",
                {"attachment_names": list(reading_names)},
            ))
        if not (text_item.text or "").strip():
            # No readable text: only "a person must read this", never "too vague".
            continue
        try:
            marks = suggest_marks(text_item, not_kept)
        except Exception as error:  # noqa: BLE001
            # One bad text must not stop the others. A person reads it.
            logger.warning("A request text could not be read for marks (%s)", type(error).__name__)
            if reading_names is None and "needs_reading" not in blocked:
                found.append((request_id, "needs_reading",
                              "A person must read this: Townlight could not read its words.",
                              {"attachment_names": []}))
            continue
        for mark in marks:
            if mark.kind in blocked:
                continue
            found.append((request_id, mark.kind, mark.reason, {"words": mark.words}))
    return found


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
        .execution_options(populate_existing=True)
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
    jobs = []
    for request in requests:
        reading_names = None
        if request.id in reading_ids:
            reading_names = tuple(reading_ids[request.id] or [])
        jobs.append((
            request.id, texts[str(request.id)],
            frozenset(locked.get(request.id, ())), reading_names,
        ))
    computed = await asyncio.to_thread(_marks_for_thread, jobs, ctx.not_kept)
    created: list[RequestMark] = []
    for request_id, kind, reason, evidence in computed:
        row = RequestMark(
            request_id=request_id, kind=kind, reason=reason,
            evidence=evidence, state="suggested",
        )
        session.add(row)
        created.append(row)
    await session.flush()
    return created


def _find_piles(items, links, ai_groups: list | None) -> list[Pile]:
    """Piles by the rules, or by the last answers of the local AI when it is on."""
    if ai_groups is None:
        return suggest_piles(items, links)
    reading = read_requests(items, links)
    return build_piles(reading, with_rule_groups(
        ai_groups, reading.rule_groups(), {thing.key: thing for thing in reading.things}))


async def _drop_old_ai_members(session: AsyncSession, piles: dict, found: list[Pile],
                               open_now: set[str]) -> None:
    """Take back what the local AI suggested for a kept pile, when nothing supports it now.

    What a person decided stays. While the AI is on, a pile with only answered requests keeps
    its new members, because nobody compares answered requests again.
    """
    state = await ai_store.read_state(session)
    ai_on = state is not None and state.enabled
    rows = list(await session.scalars(
        select(RequestPileMember).join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .where(RequestPile.state == "confirmed", RequestPileMember.state != "removed")
        .execution_options(populate_existing=True)))
    kept: dict[uuid.UUID, set[str]] = {}
    for member in rows:
        if member.state == "confirmed":
            kept.setdefault(member.pile_id, set()).add(str(member.request_id))
    together: dict[tuple[str, str], set[str]] = {}
    for pile in found:
        for key in pile.member_keys:
            together.setdefault((pile.relation, key), set()).update(pile.member_keys)
    for member in rows:
        if member.state != "suggested" or not (member.reason or "").startswith(AI_REASON):
            continue
        if ai_on and not kept.get(member.pile_id, set()) & open_now:
            continue
        near = together.get((member.relation, str(member.request_id)), set())
        if not near & kept.get(member.pile_id, set()):
            await session.delete(member)
            piles[member.pile_id].version += 1
    await session.flush()


async def rebuild_piles(session: AsyncSession) -> None:
    """Suggest the undecided piles again. The caller holds the pile lock."""
    ctx = build_context(await get_settings_row(session))
    await _suggest_piles(session, ctx)


async def ai_status(session: AsyncSession, *, native_role: str) -> dict:
    return ai_store.state_view(
        await ai_store.read_state(session), may_change=native_role == "local-admin")


async def set_ai(session: AsyncSession, enabled: bool, *, actor, native_role: str) -> dict:
    """Turn the local AI on or off for the repeat finder. Only an administrator can."""
    if native_role != "local-admin":
        raise NotAllowedError("Only a Townlight administrator can turn the local AI on or off.")
    await pile_lock(session)
    state = await ai_store.state_row(session)
    if state.enabled != enabled:
        old = {"enabled": state.enabled}
        state.enabled = enabled
        state.phase = "waiting" if enabled else "off"
        state.step = state.done = state.total = 0
        state.seconds_left = None
        state.problem = ""
        state.groups = []
        state.signature = ""
        state.finished_at = None
        state.changed_by = _actor_id(actor)
        state.changed_at = datetime.now(UTC)
        await session.flush()
        if not enabled:
            await rebuild_piles(session)
        await _audit(
            session, "request-pile-local-ai", resource_type="request_pile_ai",
            resource_id=state.id, actor=actor, native_role=native_role, old=old,
            new={"enabled": enabled, "models": [model.name for model in MODELS]},
        )
    # No pile queue on this branch, so the piles never wait; the field keeps the
    # app's wire contract.
    return {**ai_store.state_view(state, may_change=True), "piles_wait": False}


async def _suggest_piles(session: AsyncSession, ctx: PileContext) -> list[RequestPile]:
    requests = await open_requests(session)
    items = request_texts(requests, ctx)
    suggestions: list[Pile] = []
    if len(items) >= 2:
        state = await ai_store.read_state(session)
        suggestions = await asyncio.to_thread(
            _find_piles, items, await record_links(session, items),
            state.groups if state is not None and state.enabled and state.finished_at else None,
        )
    existing_piles = list((await session.execute(
        select(RequestPile).execution_options(populate_existing=True)
    )).scalars().all())
    suggested_piles = [pile for pile in existing_piles if pile.state == "suggested"]
    if suggested_piles:
        suggested_ids = [pile.id for pile in suggested_piles]
        await session.execute(
            delete(RequestPileMember).where(RequestPileMember.pile_id.in_(suggested_ids))
        )
        await session.execute(delete(RequestPile).where(RequestPile.id.in_(suggested_ids)))
        existing_piles = [pile for pile in existing_piles if pile.state != "suggested"]
    pile_by_id = {pile.id: pile for pile in existing_piles}
    await _drop_old_ai_members(
        session, pile_by_id, suggestions, {item.key for item in items})
    decided_members = list((await session.execute(
        select(RequestPileMember, RequestPile)
        .join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .where(RequestPile.state.in_(("confirmed", "dismissed")))
        .execution_options(populate_existing=True)
    )).all())
    confirmed_live: dict[tuple, RequestPile] = {}
    occupied: set[tuple] = set()
    removed_by_pile: dict[uuid.UUID, set] = {}
    dismissed_groups: dict[str, list[list]] = {}
    for member, pile in decided_members:
        key = (member.request_id, pile.relation)
        if member.state == "removed":
            if pile.state == "confirmed":
                removed_by_pile.setdefault(pile.id, set()).add(member.request_id)
            continue
        if pile.state == "confirmed":
            occupied.add(key)
            if member.state != "removed":
                if member.state == "confirmed":
                    confirmed_live[key] = pile
            else:
                removed_by_pile.setdefault(pile.id, set()).add(member.request_id)
        else:
            dismissed_groups.setdefault(pile.relation, []).append(
                [pile.id, member.request_id]
            )
    dismissed_pairs: dict[str, set[frozenset]] = {}
    for relation, entries in dismissed_groups.items():
        by_pile: dict[uuid.UUID, list] = {}
        for pile_id, request_id in entries:
            by_pile.setdefault(pile_id, []).append(request_id)
        for members in by_pile.values():
            for index, first in enumerate(members):
                for second in members[index + 1:]:
                    dismissed_pairs.setdefault(relation, set()).add(
                        frozenset((first, second))
                    )
    assigned: set[tuple] = set()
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
        confirmed_counts: dict = {}
        for rid, _key in pairs:
            pile = confirmed_live.get((rid, relation))
            if pile is not None:
                confirmed_counts[pile.id] = confirmed_counts.get(pile.id, 0) + 1
        if confirmed_counts:
            target_id = max(confirmed_counts, key=lambda pid: (confirmed_counts[pid], str(pid)))
            target = pile_by_id[target_id]
            current_members = set((await session.execute(
                select(RequestPileMember.request_id).where(
                    RequestPileMember.pile_id == target.id,
                    RequestPileMember.state != "removed",
                ).execution_options(populate_existing=True)
            )).scalars().all())
            removed = removed_by_pile.get(target.id, set())
            added_any = False
            for rid, key in pairs:
                if (rid, relation) in occupied or (rid, relation) in assigned:
                    continue
                if rid in current_members or rid in removed:
                    continue
                if any(
                    frozenset((rid, other)) in dismissed_pairs.get(relation, set())
                    for other in current_members
                ):
                    continue
                session.add(RequestPileMember(
                    pile_id=target.id, relation=relation, request_id=rid,
                    reason=suggestion.reasons.get(key, ""), state="suggested",
                ))
                current_members.add(rid)
                assigned.add((rid, relation))
                added_any = True
            if added_any:
                target.version = target.version + 1
                touched.append(target)
            continue
        eligible = [
            (rid, key) for rid, key in pairs
            if (rid, relation) not in occupied and (rid, relation) not in assigned
        ]
        if len(eligible) < 2:
            continue
        clean: list[tuple] = []
        for rid, key in eligible:
            if any(
                frozenset((rid, other)) in dismissed_pairs.get(relation, set())
                for other, _ in clean
            ):
                continue
            clean.append((rid, key))
        if len(clean) < 2:
            continue
        pile = RequestPile(relation=relation, label=suggestion.label, state="suggested", version=1)
        session.add(pile)
        await session.flush()
        for rid, key in clean:
            session.add(RequestPileMember(
                pile_id=pile.id, relation=relation, request_id=rid,
                reason=suggestion.reasons.get(key, ""), state="suggested",
            ))
            assigned.add((rid, relation))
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
    if not ctx.problem and ctx.rule is not None:
        await _recount_due_dates(
            session, ctx, request_ids=result.added, include_no_basis=True
        )
    if result.added:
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
        if ctx.problem:
            message = ctx.problem
        elif ctx.rule is None:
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
        "added": len(result.added),
        "left_out": len(result.left_out),
        "already_here": len(result.already_here),
        "problems": len(result.problems),
        "piles": len(piles),
        "marks": len(marks),
        "message": message,
        # No pile queue on this branch, so the piles never wait; the field keeps
        # the app's wire contract.
        "piles_wait": False,
    }


async def discard_import(
    session: AsyncSession, import_id: uuid.UUID, *, actor, native_role: str
) -> dict:
    await pile_lock(session)
    import_row = await session.scalar(
        select(RequestImport).where(RequestImport.id == import_id).with_for_update()
        .execution_options(populate_existing=True)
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
    await pile_lock(session)
    settings = await get_settings_row(session)
    return await mailbox_module.save_mailbox(
        session, settings, host=data.host, port=data.port, username=data.username,
        folder=data.folder, password=data.password, actor=actor, native_role=native_role,
    )


async def forget_mailbox(session: AsyncSession, *, actor, native_role: str) -> dict:
    # One rule for every kind: a sign-in also tells Google to end the permission.
    from townlight_records.request_pile import mail_sign_in

    return await mail_sign_in.forget(
        session, mail_sign_in.desk.web, actor=actor, native_role=native_role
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
    await pile_lock(session)
    request = await session.scalar(
        select(RecordsRequest).where(RecordsRequest.id == request_id).with_for_update()
        .execution_options(populate_existing=True)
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
        if ctx.problem:
            raise ValueError(ctx.problem)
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


def _received_day(received_on: str | None, today: date) -> date | None:
    if received_on is None:
        return None
    try:
        day = date.fromisoformat(received_on)
    except ValueError:
        day = None
    if day is None or day.isoformat() != received_on or day.year < 1900:
        raise ValueError(RECEIVED_FORMAT)
    if day > today:
        raise ValueError(RECEIVED_FUTURE)
    return day


async def set_received_date(
    session: AsyncSession, request_id: uuid.UUID, received_on: str | None, version: int, *,
    actor, native_role: str,
) -> dict:
    """A person confirms (None) or corrects the received date of one open request.

    The import row keeps the value of the import. The due date is counted again only when
    Townlight counted it (imported, or from the website) and no person set or checked it.
    """
    await pile_lock(session)
    request = await session.scalar(
        select(RecordsRequest).where(RecordsRequest.id == request_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if request is None:
        raise NotFoundError("This request was not found.")
    if int(version) != request.version:
        raise ConflictError("The request was changed by someone else. Reload and try again.")
    if (request.closed_at is not None or request.fulfilled_at is not None
            or request.status in (RequestStatus.CLOSED, RequestStatus.FULFILLED)):
        raise ConflictError(REQUEST_DONE)
    ctx = build_context(await get_settings_row(session))
    zone = ZoneInfo(ctx.timezone)
    row = await session.scalar(
        select(RequestImportRow).where(RequestImportRow.request_id == request.id).limit(1))

    def snapshot() -> dict:
        return {
            "date_received": request.date_received.isoformat(),
            "guessed": request.received_checked_at is None and row is not None
            and (row.date_guessed or row.received_at is None),
            "received_checked_at": request.received_checked_at.isoformat()
            if request.received_checked_at else None,
            "statutory_deadline": request.statutory_deadline.isoformat()
            if request.statutory_deadline else None,
            "version": request.version,
        }

    old = snapshot()
    today = today_in(ctx)
    old_day = request.date_received.astimezone(zone).date()
    day = _received_day(received_on, today) or old_day
    if day > today:
        raise ValueError(RECEIVED_FUTURE)
    changed = day != old_day
    if changed:
        # Noon, as an import does for a date without a time.
        request.date_received = datetime.combine(day, time(12), tzinfo=zone).astimezone(UTC)
    request.received_checked_at = datetime.now(UTC)
    request.received_checked_by = _actor_id(actor)
    notice = ""
    # Townlight counts only for imported requests and those from the town website. Another due date
    # was typed by a person, also when the web app saved it at intake without "reviewed".
    counted = (row is not None and row.state == "added"
               or await session.get(RequestWebAccess, request.id) is not None)
    if request.deadline_reviewed_at is not None or (
            not counted and request.statutory_deadline is not None):
        notice = DUE_KEPT if changed else ""
    elif not counted:
        pass
    elif ctx.rule is not None and not ctx.problem:
        (request.statutory_deadline, request.deadline_label,
         request.deadline_basis) = _due_fields(request, ctx)
    elif changed and request.statutory_deadline is not None:
        notice = DUE_NOT_COUNTED
    request.version = request.version + 1
    await session.flush()
    await _audit(
        session, "request-pile-set-received-date", resource_type="request",
        resource_id=request.id, actor=actor, native_role=native_role, old=old, new=snapshot(),
    )
    return {**await item_for_request(session, request, ctx), "notice": notice}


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
    await pile_lock(session)
    pile = await session.scalar(
        select(RequestPile).where(RequestPile.id == pile_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if pile is None:
        raise NotFoundError("This pile was not found.")
    if int(version) != pile.version:
        raise ConflictError("This pile was changed by someone else. Reload and try again.")
    if pile.state == "dismissed":
        raise ConflictError("This pile was already decided.")
    members = list((await session.execute(
        select(RequestPileMember).where(
            RequestPileMember.pile_id == pile.id, RequestPileMember.state != "removed"
        ).execution_options(populate_existing=True)
    )).scalars().all())
    member_ids = {member.request_id for member in members}
    remove_ids = set(remove or [])
    if not remove_ids <= member_ids:
        raise ValueError("One of the removed requests is not in this pile.")
    old = {
        "state": pile.state, "version": pile.version,
        "members": {str(m.request_id): m.state for m in members},
    }
    if pile.state == "confirmed":
        new_members = [member for member in members if member.state == "suggested"]
        if not new_members:
            raise ConflictError("This pile was already decided.")
        new_ids = {member.request_id for member in new_members}
        if not remove_ids <= new_ids:
            raise ValueError("One of the removed requests is not a new request in this pile.")
        if decision == "confirm":
            for member in new_members:
                member.state = "removed" if member.request_id in remove_ids else "confirmed"
        else:
            for member in new_members:
                member.state = "removed"
    else:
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
    await pile_lock(session)
    mark = await session.scalar(
        select(RequestMark).where(RequestMark.id == mark_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if mark is None:
        raise NotFoundError("This mark was not found.")
    # "Yes, a person must read this" is not the end: later a person says "I read the file".
    read_later = (mark.kind == "needs_reading" and mark.state == "confirmed"
                  and decision == "dismiss")
    if mark.state != "suggested" and not read_later:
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
    # Read settings without an insert, then parse with no lock held.
    settings = await read_settings_row(session)
    parsed = await parse_import(items, settings=settings, mapping=mapping)
    await pile_lock(session)
    settings = await get_settings_row(session)
    if effective_timezone(settings) != parsed.timezone:
        raise ConflictError("The settings were changed by someone else. Try again.")
    import_row = await save_preview(
        session, parsed, actor=actor, source_kind="files", native_role=native_role,
    )
    await _audit(
        session, "request-pile-create-preview", resource_type="request_import",
        resource_id=import_row.id, actor=actor, native_role=native_role,
        old=None, new={"state": import_row.state, "counts": import_row.counts},
    )
    return await import_read(session, import_row)

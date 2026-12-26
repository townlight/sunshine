"""Read-side queries for the request pile list, items and counts."""

from __future__ import annotations

import base64
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Time, and_, case, cast, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from townlight_records.models.records_evidence import RequestEvidenceNote
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMark,
    RequestPile,
    RequestPileMember,
    RequestPileSettings,
)
from townlight_records.models.request_website import RequestWebAccess
from townlight_records.models.request_workflow import RequestMessage
from townlight_records.models.user import User
from townlight_records.request_pile.deadlines import (
    DeadlineRule,
    DueDate,
    RuleError,
    TownCalendar,
    _make_skip_reason,
    count_due_date,
    load_rules,
)
from townlight_records.request_pile.reading import NotKept, RequestText
from townlight_records.request_pile.town_time import due_day, town_iso

_CLOSED_STATUSES = (RequestStatus.CLOSED, RequestStatus.FULFILLED)
_RULE_ZONES = {"CO": "America/Denver", "MA": "America/New_York"}
_DEFAULT_OPEN_WEEKDAYS = frozenset({0, 1, 2, 3, 4})
_VIEWS = ("due", "due_this_week", "overdue", "needs_look", "too_vague", "not_kept", "repeats",
          "answered", "answered_you")
_PILE_LOCK_KEY = 1346985029
RULES_PROBLEM = (
    "The law rules could not be read. Due dates are not counted. "
    "Ask a Townlight administrator."
)
UNKNOWN_RULE_PROBLEM = (
    "The saved law rule is not in the rule list. Due dates are not counted. "
    "Choose a law rule in settings."
)
_log = logging.getLogger(__name__)


def load_rules_safe() -> tuple[dict, str | None]:
    """Load the rule files. A broken rule file is logged and shown as a problem."""
    try:
        return load_rules(), None
    except RuleError as error:
        _log.error("The law rules could not be read: %s", error)
        return {}, RULES_PROBLEM


def zone_for_rule_id(rule_id: str) -> str | None:
    """State zone from a rule id such as co_cora or ma_public_records."""
    prefix = str(rule_id or "").split("_", 1)[0].strip().upper()
    return _RULE_ZONES.get(prefix)


async def pile_lock(session: AsyncSession) -> None:
    """One transaction lock for every write of the request pile. Read rows after it."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PILE_LOCK_KEY}
    )


def _due_day_sql(zone_name: str):
    """The one due-day rule, in SQL: midnight UTC keeps its UTC date, else town date."""
    column = RecordsRequest.statutory_deadline
    utc_local = func.timezone("UTC", column)
    town_local = func.timezone(zone_name, column)
    return case(
        (cast(utc_local, Time) == time(0, 0), cast(utc_local, Date)),
        else_=cast(town_local, Date),
    )


@dataclass(frozen=True)
class PileContext:
    settings: object
    rules: dict
    rule: DeadlineRule | None
    timezone: str
    calendar: TownCalendar
    not_kept: tuple[NotKept, ...]
    problem: str | None = None


def _attr(settings, key, default=None):
    if settings is None:
        return default
    if isinstance(settings, dict):
        return settings.get(key, default)
    return getattr(settings, key, default)


def build_context(settings) -> PileContext:
    """Turn one settings row into the rules, calendar and word lists."""
    rules, problem = load_rules_safe()
    rule_id = str(_attr(settings, "rule_id", "") or "").strip()
    rule = rules.get(rule_id)
    if problem is None and rule_id and rule is None:
        problem = UNKNOWN_RULE_PROBLEM
    zone = str(_attr(settings, "timezone", "") or "").strip()
    if not zone or (zone == "UTC" and rule_id):
        if rule is not None:
            zone = _RULE_ZONES.get(rule.state, "America/Denver")
        elif rule_id:
            zone = zone_for_rule_id(rule_id) or "UTC"
        else:
            zone = "UTC"
    cutoff = _attr(settings, "after_hours_cutoff", None)
    count_only = bool(_attr(settings, "count_only_open_weekdays", False))
    raw_weekdays = _attr(settings, "open_weekdays", None) or []
    open_weekdays = frozenset(
        value for value in raw_weekdays if isinstance(value, int) and 0 <= value <= 6
    )
    if not count_only and not open_weekdays:
        open_weekdays = _DEFAULT_OPEN_WEEKDAYS
    closed_dates = set()
    for value in _attr(settings, "closed_dates", None) or []:
        try:
            closed_dates.add(date.fromisoformat(str(value)))
        except ValueError:
            continue
    calendar = TownCalendar(
        timezone=zone, after_hours_cutoff=cutoff,
        count_only_open_weekdays=count_only, open_weekdays=open_weekdays,
        closed_dates=frozenset(closed_dates),
    )
    not_kept: list[NotKept] = []
    for line in _attr(settings, "not_kept", None) or []:
        if not isinstance(line, dict):
            continue
        label = str(line.get("label") or "").strip()
        phrases = tuple(str(p).strip() for p in (line.get("phrases") or []) if str(p).strip())
        kept_by = str(line.get("kept_by") or "").strip()
        if label and phrases:
            not_kept.append(NotKept(label, phrases, kept_by))
    return PileContext(
        settings=settings, rules=rules, rule=rule, timezone=zone, calendar=calendar,
        not_kept=tuple(not_kept), problem=problem,
    )


def count_for_request(request: RecordsRequest, ctx: PileContext) -> DueDate | None:
    if ctx.rule is None:
        return None
    received = request.date_received
    if received.tzinfo is None:
        received = received.replace(tzinfo=ZoneInfo(ctx.timezone))
    return count_due_date(received, ctx.rule, ctx.calendar)


def today_in(ctx: PileContext) -> date:
    return datetime.now(ZoneInfo(ctx.timezone)).date()


def _soon_until(ctx: PileContext, today: date) -> date:
    if ctx.rule is not None:
        skip = _make_skip_reason(ctx.rule, ctx.calendar)
    else:
        def skip(day: date) -> str | None:
            return "weekend" if day.weekday() >= 5 else None
    day = today
    found = 0
    for _ in range(60):
        day = day + timedelta(days=1)
        if skip(day) is None:
            found += 1
            if found == 2:
                return day
    return day


def _mark_exists(kind: str):
    return select(RequestMark.id).where(
        RequestMark.request_id == RecordsRequest.id,
        RequestMark.kind == kind,
        RequestMark.state != "dismissed",
    ).exists()


def _member_exists():
    return select(RequestPileMember.id).join(
        RequestPile, RequestPile.id == RequestPileMember.pile_id
    ).where(
        RequestPileMember.request_id == RecordsRequest.id,
        RequestPileMember.state != "removed",
        RequestPile.state != "dismissed",
    ).exists()


def _answered_you():
    """A request from the website where the requester wrote after the last question of the town.

    It stays until a person does the next step, because each step gives another status.
    """
    asked = select(func.max(RequestEvidenceNote.created_at)).where(
        RequestEvidenceNote.request_id == RecordsRequest.id,
        RequestEvidenceNote.kind == "clarification").scalar_subquery()
    return and_(
        RecordsRequest.status == RequestStatus.CLARIFICATION_NEEDED,
        select(RequestWebAccess.request_id).where(
            RequestWebAccess.request_id == RecordsRequest.id).exists(),
        select(RequestMessage.id).where(
            RequestMessage.request_id == RecordsRequest.id,
            RequestMessage.sender_type == "requester",
            RequestMessage.created_at > asked).exists(),
    )


async def _from_website(session: AsyncSession, today: date, ctx: PileContext) -> dict:
    """The line above the list. "New" counts from the pickup, so a weekend without this computer
    does not hide a request."""
    yesterday = datetime.combine(
        today - timedelta(days=1), time(), tzinfo=ZoneInfo(ctx.timezone))
    settings = await read_settings_row(session)
    return {
        "on": bool(settings and settings.website_on),
        "new_since_yesterday": await session.scalar(
            select(func.count()).select_from(RequestWebAccess)
            .where(RequestWebAccess.created_at >= yesterday)),
        "answered_you": await session.scalar(
            select(func.count()).select_from(RecordsRequest)
            .where(open_condition(), _answered_you())),
    }


def open_condition():
    return RecordsRequest.status.notin_(_CLOSED_STATUSES)


def _search_condition(search: str | None):
    text = (search or "").strip()
    if not text:
        return None
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    return or_(
        RecordsRequest.requester_name.ilike(pattern, escape="\\"),
        RecordsRequest.requester_contact.ilike(pattern, escape="\\"),
        RecordsRequest.public_tracking_number.ilike(pattern, escape="\\"),
        RecordsRequest.description.ilike(pattern, escape="\\"),
    )


def _needs_look_condition(row):
    return or_(
        and_(
            RecordsRequest.received_checked_at.is_(None),
            or_(row.date_guessed.is_(True),
                and_(row.id.is_not(None), row.received_at.is_(None))),
        ),
        _mark_exists("needs_reading"),
        func.trim(func.coalesce(RecordsRequest.requester_name, "")) == "",
        RecordsRequest.requester_name == "Name not given",
    )


def _view_condition(view: str, row, today: date, week_end: date, due_sql):
    if view == "due_this_week":
        return and_(
            RecordsRequest.statutory_deadline.is_not(None),
            due_sql >= today,
            due_sql <= week_end,
        )
    if view == "overdue":
        return and_(
            RecordsRequest.statutory_deadline.is_not(None), due_sql < today
        )
    if view == "needs_look":
        return _needs_look_condition(row)
    if view == "too_vague":
        return _mark_exists("too_vague")
    if view == "not_kept":
        return _mark_exists("not_kept")
    if view == "repeats":
        return _member_exists()
    if view == "answered_you":
        return _answered_you()
    return None


def _row_join():
    row = aliased(RequestImportRow)
    condition = and_(row.request_id == RecordsRequest.id, row.state == "added")
    return row, condition


def _due_on(request: RecordsRequest, ctx: PileContext) -> date | None:
    return due_day(request.statutory_deadline, ctx.timezone)


def _build_item(request: RecordsRequest, row_info, piles, marks, ctx, today, soon_until,
                checked_by: str):
    due_on = _due_on(request, ctx)
    status = request.status.value if hasattr(request.status, "value") else str(request.status)
    if status in ("closed", "fulfilled"):
        due_state = "closed"
    elif due_on is None:
        due_state = "none"
    elif due_on < today:
        due_state = "overdue"
    elif due_on <= soon_until:
        due_state = "soon"
    else:
        due_state = "later"
    checked = request.received_checked_at is not None
    received_guessed = bool(row_info[0]) and not checked if row_info else False
    received_unreadable = bool(row_info) and row_info[1] is None and not checked
    return {
        "id": str(request.id),
        "tracking_number": request.public_tracking_number or "",
        "requester": request.requester_name or "",
        "contact": request.requester_contact or "",
        "received_at": town_iso(request.date_received, ctx.timezone),
        "received_guessed": received_guessed,
        "received_unreadable": received_unreadable,
        "received_checked": checked,
        "received_checked_by": checked_by,
        "received_checked_at": town_iso(request.received_checked_at, ctx.timezone),
        "due_on": due_on.isoformat() if due_on else None,
        "days_left": (due_on - today).days if due_on else None,
        "due_state": due_state,
        "due_reviewed": request.deadline_reviewed_at is not None,
        "text_start": (request.description or "")[:240],
        "status": status,
        "version": request.version,
        "piles": piles,
        "marks": marks,
    }


async def _parts_for(session: AsyncSession, ids: list):
    """Load import-row flags, piles and marks for a fixed set of request ids."""
    row_info: dict = {}
    piles: dict = {rid: [] for rid in ids}
    marks: dict = {rid: [] for rid in ids}
    if not ids:
        return row_info, piles, marks
    row_rows = await session.execute(
        select(
            RequestImportRow.request_id, RequestImportRow.date_guessed,
            RequestImportRow.received_at, RequestImportRow.needs_reading,
        ).where(
            RequestImportRow.request_id.in_(ids), RequestImportRow.state == "added"
        )
    )
    for request_id, guessed, received_at, needs_reading in row_rows.all():
        row_info[request_id] = (guessed, received_at, needs_reading)
    sizes = select(
        RequestPileMember.pile_id.label("pile_id"), func.count().label("size")
    ).where(RequestPileMember.state != "removed").group_by(RequestPileMember.pile_id).subquery()
    pile_rows = await session.execute(
        select(
            RequestPileMember.request_id, RequestPile.id, RequestPile.relation,
            RequestPile.label, RequestPile.state, sizes.c.size,
        ).join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .join(sizes, sizes.c.pile_id == RequestPile.id)
        .where(
            RequestPileMember.request_id.in_(ids),
            RequestPileMember.state != "removed",
            RequestPile.state != "dismissed",
        ).order_by(RequestPile.relation, RequestPile.label, RequestPile.id)
    )
    for request_id, pile_id, relation, label, state, size in pile_rows.all():
        piles[request_id].append({
            "id": str(pile_id), "relation": relation, "label": label,
            "size": int(size), "state": state,
        })
    mark_rows = await session.execute(
        select(RequestMark).where(
            RequestMark.request_id.in_(ids), RequestMark.state != "dismissed"
        ).order_by(RequestMark.kind, RequestMark.id)
    )
    for mark in mark_rows.scalars().all():
        marks[mark.request_id].append({
            "id": str(mark.id), "kind": mark.kind, "reason": mark.reason,
            "evidence": mark.evidence, "state": mark.state,
        })
    return row_info, piles, marks


async def items_for_requests(
    session: AsyncSession, requests: list[RecordsRequest], ctx: PileContext,
    today: date | None = None,
) -> list[dict]:
    if not requests:
        return []
    today = today or today_in(ctx)
    soon_until = _soon_until(ctx, today)
    ids = [req.id for req in requests]
    row_info, piles, marks = await _parts_for(session, ids)
    checkers = {req.received_checked_by for req in requests} - {None}
    names = dict((await session.execute(
        select(User.id, func.coalesce(func.nullif(User.full_name, ""), User.email))
        .where(User.id.in_(checkers)))).tuples().all()) if checkers else {}
    return [
        _build_item(req, row_info.get(req.id), piles[req.id], marks[req.id],
                    ctx, today, soon_until, names.get(req.received_checked_by, ""))
        for req in requests
    ]


async def item_for_request(
    session: AsyncSession, request: RecordsRequest, ctx: PileContext
) -> dict:
    today = today_in(ctx)
    rows = await items_for_requests(session, [request], ctx, today)
    return rows[0]


async def list_requests(
    session: AsyncSession, *, view: str, search: str | None, offset: int, limit: int,
    ctx: PileContext,
) -> dict:
    if view not in _VIEWS:
        raise ValueError(
            "Unknown view. Use due, due_this_week, overdue, needs_look, too_vague, "
            "not_kept, repeats, answered or answered_you."
        )
    today = today_in(ctx)
    week_end = today + timedelta(days=(6 - today.weekday()))
    due_sql = _due_day_sql(ctx.timezone)
    row, row_join = _row_join()
    open_cond = open_condition()
    view_cond = _view_condition(view, row, today, week_end, due_sql)
    search_cond = _search_condition(search)

    due_in_range = and_(
        RecordsRequest.statutory_deadline.is_not(None),
        due_sql >= today,
        due_sql <= week_end,
    )
    overdue = and_(
        RecordsRequest.statutory_deadline.is_not(None),
        due_sql < today,
    )
    counts_row = (await session.execute(
        select(
            func.count().label("open"),
            func.count().filter(overdue).label("overdue"),
            func.count().filter(due_in_range).label("due_this_week"),
            func.count().filter(_needs_look_condition(row)).label("needs_look"),
            func.count().filter(_mark_exists("too_vague")).label("too_vague"),
            func.count().filter(_mark_exists("not_kept")).label("not_kept"),
            func.count().filter(_member_exists()).label("repeats"),
        ).select_from(RecordsRequest).outerjoin(row, row_join).where(open_cond)
    )).one()
    counts = {
        "open": int(counts_row.open or 0),
        "overdue": int(counts_row.overdue or 0),
        "due_this_week": int(counts_row.due_this_week or 0),
        "needs_look": int(counts_row.needs_look or 0),
        "too_vague": int(counts_row.too_vague or 0),
        "not_kept": int(counts_row.not_kept or 0),
        "repeats": int(counts_row.repeats or 0),
    }

    # Every view shows open requests, only this one shows answered ones, the newest first.
    answered = view == "answered"
    conditions = [RecordsRequest.fulfilled_at.is_not(None) if answered else open_cond]
    if view_cond is not None:
        conditions.append(view_cond)
    if search_cond is not None:
        conditions.append(search_cond)
    total = await session.scalar(
        select(func.count()).select_from(RecordsRequest)
        .outerjoin(row, row_join).where(*conditions)
    )
    requests = (await session.execute(
        select(RecordsRequest).select_from(RecordsRequest)
        .outerjoin(row, row_join).where(*conditions)
        .order_by(
            *([RecordsRequest.fulfilled_at.desc()] if answered else []),
            case((RecordsRequest.statutory_deadline.is_(None), 1), else_=0),
            due_sql.asc(),
            RecordsRequest.date_received.asc(),
            RecordsRequest.id.asc(),
        )
        .offset(offset).limit(limit)
    )).scalars().all()
    items = await items_for_requests(session, list(requests), ctx, today)
    return {
        "total": int(total or 0),
        "counts": counts,
        "today": today.isoformat(),
        "website": await _from_website(session, today, ctx),
        "items": items,
    }


async def pile_detail(session: AsyncSession, pile: RequestPile, ctx: PileContext) -> dict:
    member_rows = (await session.execute(
        select(RequestPileMember, RecordsRequest)
        .join(RecordsRequest, RecordsRequest.id == RequestPileMember.request_id)
        .where(
            RequestPileMember.pile_id == pile.id, RequestPileMember.state != "removed"
        ).order_by(RequestPileMember.request_id)
    )).all()
    requests = [req for _, req in member_rows]
    items = await items_for_requests(session, requests, ctx)
    by_id = {item["id"]: item for item in items}
    members = []
    for member, req in member_rows:
        members.append({
            "request": by_id[str(req.id)], "reason": member.reason, "state": member.state,
        })
    return {
        "id": str(pile.id), "relation": pile.relation, "label": pile.label,
        "state": pile.state, "version": pile.version,
        "new_members": sum(1 for member, _ in member_rows if member.state == "suggested"),
        "members": members,
    }


_MEDIA_TYPES = {
    ".eml": "message/rfc822", ".pdf": "application/pdf", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".tif": "image/tiff",
    ".tiff": "image/tiff", ".txt": "text/plain", ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


async def read_settings_row(session: AsyncSession) -> RequestPileSettings | None:
    """Read the settings row if one exists. Never inserts a row."""
    return await session.scalar(
        select(RequestPileSettings).order_by(RequestPileSettings.id).limit(1)
        .execution_options(populate_existing=True)
    )


async def get_settings_row(session: AsyncSession) -> RequestPileSettings:
    row = await read_settings_row(session)
    if row is None:
        # Two first calls can arrive together. One row wins; the other reads it.
        await session.execute(
            pg_insert(RequestPileSettings)
            .values(
                id=uuid.uuid4(), singleton=1, rule_id="", timezone="",
                count_only_open_weekdays=False, open_weekdays=[0, 1, 2, 3, 4],
                closed_dates=[], not_kept=[], version=1,
            )
            .on_conflict_do_nothing()
        )
        row = await read_settings_row(session)
    return row


def cutoff_text(value: time | None) -> str | None:
    return f"{value.hour:02d}:{value.minute:02d}" if value is not None else None


def settings_snapshot(settings: RequestPileSettings) -> dict:
    return {
        "rule_id": settings.rule_id or None, "timezone": settings.timezone or "",
        "after_hours_cutoff": cutoff_text(settings.after_hours_cutoff),
        "count_only_open_weekdays": bool(settings.count_only_open_weekdays),
        "open_weekdays": sorted(int(v) for v in (settings.open_weekdays or [])),
        "closed_dates": sorted(str(v) for v in (settings.closed_dates or [])),
        "not_kept": list(settings.not_kept or []),
    }


def settings_read(settings: RequestPileSettings) -> dict:
    from townlight_records.request_pile.mailbox import mailbox_view

    ctx = build_context(settings)
    rules = []
    for rule in sorted(ctx.rules.values(), key=lambda item: item.rule_id):
        rules.append({
            "id": rule.rule_id, "state": rule.state, "title": rule.title,
            "days": rule.days, "law": rule.citation, "law_url": rule.law_url,
            "checked_on": rule.checked_on.isoformat(), "notes": [rule.notes],
        })
    return {
        "version": settings.version,
        "first_visit": int(settings.version or 1) <= 1,
        "rule_id": settings.rule_id or None,
        "timezone": ctx.timezone,
        "after_hours_cutoff": cutoff_text(settings.after_hours_cutoff),
        "count_only_open_weekdays": bool(settings.count_only_open_weekdays),
        "open_weekdays": sorted(int(v) for v in (settings.open_weekdays or [])),
        "closed_dates": sorted(str(v) for v in (settings.closed_dates or [])),
        "not_kept": list(settings.not_kept or []),
        "rules": rules,
        "problem": ctx.problem,
        "mailbox": mailbox_view(settings),
        "website": {"on": settings.website_on, "contact": settings.website_contact,
                    "version": settings.website_version},
    }


async def open_requests(session: AsyncSession) -> list[RecordsRequest]:
    return list((await session.execute(
        select(RecordsRequest).where(open_condition())
        .order_by(RecordsRequest.id)
        .execution_options(populate_existing=True)
    )).scalars().all())


def request_texts(requests: list[RecordsRequest], ctx: PileContext) -> list[RequestText]:
    zone = ZoneInfo(ctx.timezone)
    items = []
    for request in requests:
        received = request.date_received
        received_on = None
        if received is not None:
            if received.tzinfo is None:
                received = received.replace(tzinfo=ZoneInfo("UTC"))
            received_on = received.astimezone(zone).date()
        items.append(RequestText(key=str(request.id), text=request.description or "",
                                 received_on=received_on))
    return items


async def request_detail(session: AsyncSession, request_id) -> dict:
    # Here, because these modules read this one.
    from townlight_records.requests.artifacts import words_hash
    from townlight_records.requests.private_page import page_box

    request = await session.get(RecordsRequest, request_id)
    if request is None:
        raise LookupError("This request was not found.")
    settings = await get_settings_row(session)
    ctx = build_context(settings)
    item = await item_for_request(session, request, ctx)
    skipped_days = []
    outside_limit_on = None
    if ctx.rule is not None:
        try:
            due = count_for_request(request, ctx)
        except ValueError:
            due = None
        if due is not None:
            skipped_days = [{"date": day.isoformat(), "why": why} for day, why in due.skipped]
            outside_limit_on = due.outside_limit_on.isoformat() if due.outside_limit_on else None
    page = await page_box(session, request)
    source_row = await session.scalar(
        select(RequestImportRow).where(RequestImportRow.request_id == request.id).limit(1)
    )
    if source_row is not None:
        import_row = await session.get(RequestImport, source_row.import_id)
        source = {
            "kind": import_row.source_kind if import_row else "files",
            "name": source_row.source_name or "",
            "message_id": source_row.message_id,
            "attachment_names": list(source_row.attachment_names or []),
        }
        has_original = source_row.original_bytes is not None
    else:
        source = {"kind": "website" if page is not None else "records", "name": "",
                  "message_id": None, "attachment_names": []}
        has_original = False
    return {
        **item, "full_text": request.description or "",
        # An approval sends this back, so it counts only for the words that the person saw.
        "words_sha256": words_hash(request),
        "skipped_days": skipped_days,
        "due_explanation": request.deadline_basis or (
            ctx.problem or (
                "No law rule is chosen yet, so no due date was counted."
                if ctx.rule is None else ""
            )
        ),
        "outside_limit_on": outside_limit_on, "source": source,
        "has_original": has_original,
        # What staff see about the private page. None: the request did not come from the website.
        "website": page,
    }


async def request_original(session: AsyncSession, request_id) -> dict:
    request = await session.get(RecordsRequest, request_id)
    if request is None:
        raise LookupError("This request was not found.")
    source_row = await session.scalar(
        select(RequestImportRow).where(RequestImportRow.request_id == request.id).limit(1)
    )
    if source_row is None or source_row.original_bytes is None:
        raise LookupError("This request has no saved original file.")
    file_name = source_row.source_name or f"request-{request.id}.eml"
    media_type = _MEDIA_TYPES.get(Path(file_name).suffix.lower(), "application/octet-stream")
    return {
        "file_name": file_name, "media_type": media_type,
        "content_base64": base64.b64encode(bytes(source_row.original_bytes)).decode("ascii"),
    }

"""Draft answers: choose a letter, fill it, and save what one person approved for one request.

Nothing here sends a letter, closes a request or calls an AI model. The words of a request are
read only by the mark rules. They never go into a letter, a field or a choice of their own.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.desktop_bridge.projection import request_view
from townlight_records.models.audit import AuditLog
from townlight_records.models.records_files import RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestDocument, RequestStatus
from townlight_records.models.request_answers import (
    RequestAnswerText,
    RequestLetter,
    RequestPileAnswer,
)
from townlight_records.models.request_pile import (
    RequestImportRow,
    RequestMark,
    RequestPile,
    RequestPileMember,
)
from townlight_records.models.user import User
from townlight_records.request_pile.marks import (
    Mark,
    join_words,
    kept_claim,
    line_finds,
    suggest_marks,
    warns_of_more,
)
from townlight_records.request_pile.queries import (
    build_context,
    pile_lock,
    read_settings_row,
    request_texts,
    today_in,
)
from townlight_records.request_pile.reading import NotKept, RequestText
from townlight_records.request_pile.service import REQUEST_DONE, ConflictError, NotFoundError
from townlight_records.request_pile.town_time import due_day, town_zone
from townlight_records.requests import artifacts, reuse, workflow
from townlight_records.requests.planning_sources import validate_request

# The order is the order of choice: the first kind that fits is offered.
KINDS = ("copies", "not_kept", "question", "acknowledgement")
RESPONSE_KINDS = ("copies", "not_kept")
FIELDS = ("name", "number", "received", "due", "records", "keepers", "missing", "copies")
MAX_TEXT = 20_000
MAX_MEMBERS = 50

# One blank line between the paragraphs, as in a letter.
BUILT_IN_TEXTS = {
    "copies": (
        "Dear {name},\n\n"
        "This is the answer to your records request {number}, received {received}.\n\n"
        "We release these copies:\n\n"
        "{copies}\n\n"
        "Records office"
    ),
    "not_kept": (
        "Dear {name},\n\n"
        "This is about your records request {number}, received {received}.\n\n"
        "The town does not keep {records}.\n\n"
        "{keepers}\n\n"
        "If you think this is wrong, or you want other records, please answer this letter.\n\n"
        "Records office"
    ),
    "question": (
        "Dear {name},\n\n"
        "This is about your records request {number}, received {received}.\n\n"
        "We need to know more before we can search. Please tell us {missing}.\n\n"
        "Records office"
    ),
    "acknowledgement": (
        "Dear {name},\n\n"
        "We received your records request on {received}. Its number is {number}.\n\n"
        "We plan to answer by {due}.\n\n"
        "Records office"
    ),
}
_NEEDS_FIELD = {
    "not_kept": ("records", "The text needs the field for the records."),
    "copies": ("copies", "The text needs the field for the copies."),
    "question": ("missing", "The text needs the field for what is missing."),
}

NO_REQUEST = "This request was not found."
NO_PILE = "This pile was not found."
ANSWER_CHANGED = "Someone else changed the answer of this request. Reload and read it again."
FACTS_CHANGED = artifacts.FACTS_CHANGED
REQUEST_CHANGED = "The words of the request changed. Reload the request and read it again."
TEXT_CHANGED = "Someone else changed this text. Reload and try again."
PILE_CHANGED = "This pile was changed by someone else. Reload and try again."
DONE = REQUEST_DONE
BUSY = "Townlight is adding requests at this moment. Try again in a minute."
ONLY_PART = (
    "Only part of this request is about records you do not keep. Answer the other part too."
)
MAY_ASK_MORE = (
    "The request may ask for more than the records on your list. "
    "Read the whole request, then choose the letter."
)
NEEDS_TICK = "Read the whole request. Then tick: It asks for nothing else."
COPIES_MISSING = (
    "Not every document has a release copy yet. Attach the missing copies first."
)
ALL_KEPT = (
    "Every copy in this request stays back, so this letter has nothing to send. "
    "Write the answer yourself, or save the decision release for a document."
)
PILE_NOT_CONFIRMED = "This pile is not confirmed as the same request."
UNKNOWN_FIELD = (
    "The text has a field that Townlight does not know. Use only the fields in the list."
)
NO_RECORD = "Townlight did not find a record from your list in this request."
LIST_GONE = (
    "Your list no longer has this record. Add it in Settings, then open the request again."
)
LIST_CHANGED = (
    "Your list of records you do not keep changed after this mark was made. "
    "Check the record and the keeper."
)
NO_DOCUMENT = "No document is attached to this request."
NOT_VAGUE = "Nobody confirmed that this request is too vague."
NOTHING_MISSING = "Townlight no longer finds what is missing in this request."
IN_WORK = "Work on this request already started, so it needs no acknowledgement."
ACKNOWLEDGED = "An acknowledgement was saved before."
HAS_DRAFT = "This request already has a draft."
NO_ANSWER = "Townlight has no standard answer for this request. Write your own answer."
UNREAD_FILE = (
    "A file of this request has no text that Townlight can read. "
    "Open the file, read it, and press: I read the file."
)
RECEIVED_GUESSED = (
    "The received date is a guess, and nobody has checked it. "
    "Confirm or correct the received date first."
)
DUE_GUESSED = (
    "The due date was counted from a guessed received date. "
    "Check the received date, or set the due date yourself."
)
DUE_PASSED = "The due date has passed, so the letter does not name it."
QUESTION_SAVED = "A question was saved before."
NOT_IN_PILE = "Not confirmed in this pile."

_FIELD = re.compile(r"\{(" + "|".join(FIELDS) + r")\}")
# Control characters, line breaks and marks that turn the reading direction.
_BREAKS = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff]+")
_NO_NAME = "Name not given"


# --- texts -------------------------------------------------------------------------------


def clean(value) -> str:
    """One value for a letter, on one line."""
    return _BREAKS.sub(" ", str(value or "")).strip()


def fill(body: str, values: dict[str, str]) -> str:
    """Fill a standard text once. A line with an empty field is left out.

    Its blank line goes too: a letter never has two blank lines in a row, and none at the start
    or the end. A value is never read again, so a name such as {due} stays plain text.
    """
    lines: list[str] = []
    for line in body.split("\n"):
        if not line.strip():
            if lines and lines[-1]:
                lines.append("")
        elif all(values.get(name) for name in _FIELD.findall(line)):
            lines.append(_FIELD.sub(lambda match: values[match.group(1)], line))
    return "\n".join(lines).strip()


def _storable(body: str, empty: str) -> str:
    if not body.strip():
        raise ValueError(empty)
    if len(body) > MAX_TEXT:
        raise ValueError("The text is longer than 20,000 characters. Make it shorter.")
    if "\x00" in body or any("\ud800" <= char <= "\udfff" for char in body):
        raise ValueError("The text has a character that Townlight cannot save.")
    return body


def checked_text(kind: str, body: str) -> str:
    """A standard text or a pile wording that Townlight can fill."""
    body = _storable(body, "The text is empty. Write a text first.").replace("\r\n", "\n")
    found = _FIELD.findall(body)
    rest = _FIELD.sub("", body)
    if "{" in rest or "}" in rest:
        raise ValueError(UNKNOWN_FIELD)
    needed = _NEEDS_FIELD.get(kind)
    if needed is not None and needed[0] not in found:
        raise ValueError(needed[1])
    return body


def _is_built_in(row: RequestAnswerText | None) -> bool:
    return row is None or row.body is None


async def answer_texts(session: AsyncSession) -> dict:
    rows = {row.kind: row for row in await session.scalars(
        select(RequestAnswerText).execution_options(populate_existing=True))}
    return {
        "texts": [{
            "kind": kind,
            "body": BUILT_IN_TEXTS[kind] if _is_built_in(rows.get(kind)) else rows[kind].body,
            "built_in": _is_built_in(rows.get(kind)),
            "version": rows[kind].version if kind in rows else 0,
        } for kind in KINDS],
        "fields": list(FIELDS),
    }


async def _audit(session, action, resource_type, resource_id, actor, native_role, details):
    # The projection of the audit log shows `note`. No letter text and no contact data here.
    await write_audit_log(
        session=session, action=action, resource_type=resource_type,
        resource_id=str(resource_id), user_id=actor.id,
        details={"native_role": native_role, **details}, commit=False,
    )


async def save_answer_text(session: AsyncSession, kind: str, data, *, actor, native_role) -> dict:
    """Save the town's text for one kind, or go back to the built-in one.

    Going back keeps the row without a text. So the version only goes up, and an old screen can
    never win over a newer text.
    """
    now = datetime.now(UTC)
    body = checked_text(kind, data.body) if data.body is not None else None
    version = data.version + 1
    # One statement each, so two people who save at the same moment cannot both win.
    if data.version == 0:
        changed = (await session.execute(pg_insert(RequestAnswerText).values(
            kind=kind, body=body, version=1, updated_by=actor.id, updated_at=now,
        ).on_conflict_do_nothing())).rowcount
    else:
        changed = (await session.execute(update(RequestAnswerText).where(
            RequestAnswerText.kind == kind, RequestAnswerText.version == data.version,
        ).values(body=body, version=version, updated_by=actor.id, updated_at=now))).rowcount
    if not changed:
        raise ConflictError(TEXT_CHANGED)
    await _audit(
        session, "request-answer-text-save", "request_answer_text", kind, actor, native_role,
        {"kind": kind, "version": version, "built_in": body is None,
         "text_sha256": artifacts.text_hash(body) if body is not None else None},
    )
    return await answer_texts(session)


# --- facts -------------------------------------------------------------------------------


@dataclass(frozen=True)
class NotKeptFacts:
    """What the town's list of today says about the saved marks of one request."""

    records: tuple[Mark, ...] = ()
    problem: str = ""
    list_changed: bool = False
    more_words: tuple[str, ...] = ()


def _mark_words(mark) -> str:
    evidence = mark.evidence
    return str(evidence.get("words") or "") if isinstance(evidence, dict) else ""


def _overlap(one: str, other: str) -> bool:
    one, other = one.lower(), other.lower()
    return one in other or other in one


def _part_only(saved: list) -> bool:
    """A person said that the town does keep one of the records."""
    live = [mark for mark in saved if mark.state != "dismissed"]
    return any(
        not any(_overlap(_mark_words(mark), _mark_words(other)) for other in live)
        for mark in saved if mark.state == "dismissed"
    )


def read_not_kept(item: RequestText, saved: list, lines: tuple[NotKept, ...]) -> NotKeptFacts:
    """Match the saved "we do not keep this" marks with the list of today.

    The record and the keeper come from the list. The guess that the request asks for more is
    passed on as words. It stops nothing: a person decides.
    """
    live = [mark for mark in saved if mark.state != "dismissed"]
    if not live:
        return NotKeptFacts(problem=NO_RECORD)
    if _part_only(saved):
        return NotKeptFacts(problem=ONLY_PART)
    today = [mark for mark in suggest_marks(item, lines) if mark.kind == "not_kept"]
    refused = {kept_claim(mark.reason) for mark in saved if mark.state == "dismissed"}
    found: list[Mark] = []
    changed = False
    for mark in live:
        same = [hit for hit in today
                if hit.words == _mark_words(mark) and kept_claim(hit.reason) not in refused]
        if not same:
            return NotKeptFacts(problem=LIST_GONE)
        hit = next((hit for hit in same 
                    if kept_claim(hit.reason) == kept_claim(mark.reason)), None)
        if hit is None:
            changed = True
            hit = next((hit for hit in same if hit not in found), same[0])
        if hit not in found:
            found.append(hit)
    # A record on the list that no mark names.
    if any(not any(_overlap(hit.words, _mark_words(mark)) for mark in saved) for hit in today):
        return NotKeptFacts(problem=ONLY_PART)
    # In the order of the list. The marks have no order of their own.
    records = tuple(dict.fromkeys(hit for hit in today if hit in found))
    return NotKeptFacts(records=records, list_changed=changed, more_words=today[0].more_words)


def _keeper_lines(records: tuple[Mark, ...]) -> str:
    """Who keeps each record. A record with a blank keeper gives no line."""
    lines = []
    for record in records:
        who = clean(record.kept_by).rstrip(".").strip()
        if not who:
            continue
        label = clean(record.label)
        what = label if len(records) > 1 else "them" if label.lower().endswith("s") else "it"
        lines.append(f"{who} keeps {what}.")
    return "\n".join(dict.fromkeys(lines))


def _record_names(records: tuple[Mark, ...]) -> str:
    return join_words(list(dict.fromkeys(clean(record.label) for record in records)))


def _copy_line(title: str, copy) -> str:
    line = ", ".join(filter(None, (clean(title), clean(copy.file_name))))
    return f"{line} (parts are blacked out)" if copy.status == "redacted copy" else line


def _day(value: date | None) -> str:
    return f"{value:%B} {value.day}, {value.year}" if value is not None else ""


@dataclass
class Facts:
    """Everything the four letters can say about one request, and which of them can be used."""

    common: dict[str, str]
    own: dict[str, dict[str, str]] = field(default_factory=dict)
    why: dict[str, str] = field(default_factory=dict)
    why_not: dict[str, str] = field(default_factory=dict)
    texts: dict[str, tuple[str, str]] = field(default_factory=dict)
    to_confirm: list = field(default_factory=list)
    documents: list = field(default_factory=list)
    kept: dict = field(default_factory=dict)
    more_words: tuple[str, ...] = ()
    request_sha256: str = ""
    has_record_mark: bool = False
    has_vague_mark: bool = False
    newest: RequestLetter | None = None

    def values(self, kind: str) -> dict[str, str]:
        return {**dict.fromkeys(FIELDS, ""), **self.common, **self.own.get(kind, {})}


async def _who_confirmed(session, marks) -> str:
    names = []
    for user_id in dict.fromkeys(mark.decided_by for mark in marks):
        user = await session.get(User, user_id) if user_id is not None else None
        names.append(clean(user.full_name or user.email) if user is not None else "A clerk")
    return join_words(names)


async def _texts(session, wording: RequestPileAnswer | None) -> dict[str, tuple[str, str]]:
    """The text of each kind that counts for this letter, and where it comes from."""
    own = dict((await session.execute(
        select(RequestAnswerText.kind, RequestAnswerText.body)
        .where(RequestAnswerText.body.is_not(None)))).tuples().all())
    texts = {kind: (own.get(kind, BUILT_IN_TEXTS[kind]), "standard") for kind in KINDS}
    if wording is not None:
        texts[wording.kind] = (wording.body, "pile")
    return texts


def _date_problem(body: str, guessed: bool, due_checked: bool) -> str:
    """A guessed date never goes into a letter as a fact."""
    used = set(_FIELD.findall(body)) if guessed else set()
    if "received" in used:
        return RECEIVED_GUESSED
    return DUE_GUESSED if "due" in used and not due_checked else ""


def _confirmed_why(who: str, marks: list, changed: bool, records: str) -> str:
    """What the person confirmed. After a change of the list: the words of that time."""
    if not changed:
        return f"{who} confirmed that the town does not keep {records}."
    return f"{who} confirmed: {' '.join(mark.reason for mark in marks)}"


async def _facts(
    session: AsyncSession, req: RecordsRequest, wording: RequestPileAnswer | None
) -> Facts:
    ctx = build_context(await read_settings_row(session))
    received = req.date_received
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    name = clean(req.requester_name)
    facts = Facts(common={
        "name": "" if name == _NO_NAME else name,
        "number": clean(req.public_tracking_number),
        "received": _day(received.astimezone(town_zone(ctx.timezone)).date()),
        "due": _day(due_day(req.statutory_deadline, ctx.timezone)),
    })
    facts.newest = await artifacts.newest_letter(session, req.id)
    source = (await session.execute(select(
        RequestImportRow.date_guessed, RequestImportRow.received_at
    ).where(RequestImportRow.request_id == req.id).limit(1))).first()
    guessed = (req.received_checked_at is None and source is not None
               and (source.date_guessed or source.received_at is None))
    facts.texts = await _texts(session, wording)

    facts.documents = await artifacts.document_copies(session, req.id)
    facts.kept = await reuse.kept_back(session, req.id)
    attached = [(title, copy) for _id, title, copy in facts.documents if copy is not None]
    copies = [(title, copy) for title, copy in attached if copy.id not in facts.kept]
    if not facts.documents:
        facts.why_not["copies"] = NO_DOCUMENT
    elif len(attached) < len(facts.documents):
        facts.why_not["copies"] = COPIES_MISSING
    elif stopped := await reuse.stopped_copy(session, req):
        facts.why_not["copies"] = stopped
    elif not copies:
        facts.why_not["copies"] = ALL_KEPT
    facts.own["copies"] = {"copies": "\n".join(_copy_line(*pair) for pair in copies)}
    facts.why["copies"] = ("1 released copy is attached." if len(copies) == 1
                           else f"{len(copies)} released copies are attached.")

    marks = list(await session.scalars(
        select(RequestMark).where(RequestMark.request_id == req.id)
        .order_by(RequestMark.id).execution_options(populate_existing=True)))
    item = request_texts([req], ctx)[0]
    facts.request_sha256 = artifacts.text_hash(item.text)
    saved = [mark for mark in marks if mark.kind == "not_kept"]
    live = [mark for mark in saved if mark.state != "dismissed"]
    facts.has_record_mark = bool(live)
    read = await asyncio.to_thread(read_not_kept, item, saved, ctx.not_kept)
    problem = read.problem
    if live and not problem:
        problem = _unread_reason(marks)
    if problem:
        facts.why_not["not_kept"] = problem
    else:
        facts.more_words = read.more_words
        facts.to_confirm = [mark for mark in live if mark.state == "suggested"]
        records = _record_names(read.records)
        facts.own["not_kept"] = {"records": records, "keepers": _keeper_lines(read.records)}
        confirmed = [mark for mark in live if mark.state == "confirmed"]
        if facts.to_confirm:
            why = f"Your list says that the town does not keep {records}. Nobody has confirmed this yet."
        else:
            why = _confirmed_why(await _who_confirmed(session, confirmed), confirmed,
                                 read.list_changed, records)
        facts.why["not_kept"] = f"{why} {LIST_CHANGED}" if read.list_changed else why

    vague = [mark for mark in marks if mark.kind == "too_vague" and mark.state != "dismissed"]
    confirmed = [mark for mark in vague if mark.state == "confirmed"]
    facts.has_vague_mark = bool(vague)
    if not confirmed:
        facts.why_not["question"] = NOT_VAGUE
    else:
        missing = next((mark.missing for mark in await asyncio.to_thread(suggest_marks, item, ())
                        if mark.kind == "too_vague"), ())
        if not missing:
            facts.why_not["question"] = NOTHING_MISSING
        facts.own["question"] = {"missing": join_words(missing)}
        facts.why["question"] = (
            f"{await _who_confirmed(session, confirmed)} confirmed that this request is too vague."
        )
        if facts.newest is not None and facts.newest.kind == "question":
            facts.why["question"] += f" {QUESTION_SAVED}"

    if await artifacts.newest_letter(session, req.id, ("acknowledgement",)) is not None:
        facts.why_not["acknowledgement"] = ACKNOWLEDGED
    elif req.status != RequestStatus.RECEIVED:
        facts.why_not["acknowledgement"] = IN_WORK
    facts.why["acknowledgement"] = "This request is new and has no acknowledgement yet."
    due = due_day(req.statutory_deadline, ctx.timezone)
    if (due is not None and due < today_in(ctx)
            and "due" in _FIELD.findall(facts.texts["acknowledgement"][0])):
        # An empty field takes its line out of the letter.
        facts.own["acknowledgement"] = {"due": ""}
        facts.why["acknowledgement"] += f" {DUE_PASSED}"
    if live and problem:
        # The person must see why there is no "we do not keep this" letter.
        facts.why["acknowledgement"] += f" {problem}"
    elif facts.more_words:
        facts.why["acknowledgement"] += f" {MAY_ASK_MORE}"
    for kind in KINDS:
        date_problem = _date_problem(
            facts.texts[kind][0], guessed, req.deadline_reviewed_at is not None)
        if date_problem:
            facts.why_not.setdefault(kind, date_problem)
    return facts


# --- one request -------------------------------------------------------------------------


def _is_done(req: RecordsRequest) -> bool:
    return (req.closed_at is not None or req.fulfilled_at is not None
            or req.status in (RequestStatus.CLOSED, RequestStatus.FULFILLED))


def _is_approved(req: RecordsRequest) -> bool:
    return (bool((req.response_draft or "").strip()) and req.approved_at is not None
            and req.approved_response_sha256 == artifacts.text_hash(req.response_draft))


async def _next_step(session, req) -> str:
    if req.closed_at is not None or req.status == RequestStatus.CLOSED:
        return "done"
    if req.fulfilled_at is not None:
        return "close"
    if req.status == RequestStatus.FULFILLED:
        return "done"
    if (not _is_approved(req) or await reuse.stopped_copy(session, req)
            or await artifacts.copies_changed(session, req)
            or await artifacts.received_changed(session, req)
            or await artifacts.words_changed(session, req)):
        return "approve"
    finished = {row.kind for row in await artifacts.finished_artifacts(session, req)}
    if "response" not in finished:
        return "export"
    if "release-package" not in finished and not await artifacts.closes_without_package(
            session, req):
        return "package"
    return "fulfil"


async def _confirmed_pile(session, pile_id: uuid.UUID, *, lock: bool = False) -> RequestPile:
    statement = select(RequestPile).where(RequestPile.id == pile_id)
    pile = await session.scalar((statement.with_for_update() if lock else statement)
                                .execution_options(populate_existing=True))
    if pile is None:
        raise NotFoundError(NO_PILE)
    if pile.state != "confirmed" or pile.relation != "same_request":
        raise ValueError(PILE_NOT_CONFIRMED)
    return pile


async def _pile_answer(session, pile_id, request_id) -> RequestPileAnswer | None:
    """The wording of a pile, for a request that a person confirmed as a member."""
    if pile_id is None:
        return None
    await _confirmed_pile(session, pile_id)
    if not await session.scalar(select(RequestPileMember.id).where(
        RequestPileMember.pile_id == pile_id, RequestPileMember.request_id == request_id,
        RequestPileMember.state == "confirmed",
    ).limit(1)):
        raise ValueError(PILE_NOT_CONFIRMED)
    return await session.get(RequestPileAnswer, pile_id, populate_existing=True)


@dataclass(frozen=True)
class Offer:
    """The filled letter of one kind, and the hash of everything behind it."""

    letter: str
    source: str
    basis_sha256: str


def _offer(kind: str, facts: Facts) -> Offer:
    body, source = facts.texts[kind]
    values = facts.values(kind)
    # The newest letter counts too: a second press on the same screen then gives a 409.
    basis = artifacts.text_hash(json.dumps({
        "kind": kind, "text": body, "values": values,
        "copies": artifacts.copies_hash(facts.documents, facts.kept),
        "newest_letter": str(facts.newest.id) if facts.newest is not None else None,
        # "It asks for nothing else" is about these words of the request.
        "request": facts.request_sha256 if kind == "not_kept" else None,
    }, sort_keys=True))
    return Offer(fill(body, values), source, basis)


async def _load(session, request_id: uuid.UUID, *, lock: bool = False) -> RecordsRequest:
    statement = select(RecordsRequest).where(RecordsRequest.id == request_id)
    req = await session.scalar((statement.with_for_update() if lock else statement)
                               .execution_options(populate_existing=True))
    if req is None:
        raise NotFoundError(NO_REQUEST)
    await validate_request(session, req.id)
    return req


def _main_reason(why_not: dict[str, str], *, record: bool, documents: bool, vague: bool) -> str:
    """Why no letter fits: the reason of the kind that this request is nearest to."""
    for near, kind in ((record, "not_kept"), (documents, "copies"), (vague, "question")):
        if near and why_not.get(kind):
            return why_not[kind]
    return ""


def _no_kind_reason(facts: Facts) -> str:
    more = {"not_kept": MAY_ASK_MORE} if facts.more_words else {}
    reason = _main_reason({**facts.why_not, **more}, record=facts.has_record_mark,
                          documents=bool(facts.documents), vague=facts.has_vague_mark)
    if reason:
        return reason
    if facts.why_not.get("acknowledgement") in (RECEIVED_GUESSED, DUE_GUESSED):
        return facts.why_not["acknowledgement"]
    return NO_ANSWER


async def _before_close(session, req, kind, current, step: str, profile_root) -> list[str]:
    """What a person must still do before the request can close with this kind of answer.

    It asks the same functions as the package and the close, so they never disagree.
    """
    if step in ("done", "close") or kind in ("question", "acknowledgement"):
        return []
    if kind is None and not (req.response_draft or "").strip():
        stopped = await reuse.stopped_copy(session, req)
        return [stopped] if stopped else []
    nothing_found = await artifacts.nothing_found(session, req)
    if step != "approve" and (current is None or kind in (None, current.kind)):
        # The approval of today counts, with the files that it already has.
        finished = {row.kind for row in await artifacts.finished_artifacts(session, req)}
        if "release-package" in finished or await artifacts.closes_without_package(session, req):
            return []
    elif kind == "not_kept" and nothing_found:
        return []
    if (current is not None and current.kind == "not_kept" and nothing_found
            and await artifacts.has_unread_file(session, req.id)):
        return [UNREAD_FILE]
    return await artifacts.package_problems(
        session, req, await request_view(session, req), profile_root)


async def read_answer(
    session: AsyncSession, request_id: uuid.UUID, *, profile_root, kind: str | None = None,
    pile_id: uuid.UUID | None = None, standard: bool = False,
) -> dict:
    """The letter for one request, as the person will see it. Writes nothing."""
    req = await _load(session, request_id)
    wording = await _pile_answer(session, pile_id, req.id)
    facts = await _facts(session, req, wording)
    draft = req.response_draft or ""
    has_draft = bool(draft.strip())
    done = _is_done(req)

    # The saved letter that is the draft of today, when the draft came from this screen.
    current = await artifacts.newest_letter(session, req.id, RESPONSE_KINDS)
    if current is not None and current.text_sha256 != artifacts.text_hash(draft):
        current = None
    moved = (current is not None and current.kind == "copies"
             and current.copies_sha256 != artifacts.copies_hash(facts.documents, facts.kept))
    redated = await artifacts.letter_redated(session, req, current)
    reworded = artifacts.letter_reworded(req, current)

    def may_pick(name: str) -> bool:
        # With other words in the request, a person must choose "we do not keep this".
        return name not in facts.why_not and not (name == "not_kept" and facts.more_words)

    reason = ""
    if done:
        kind = current.kind if current is not None else None
        facts.why_not = dict.fromkeys(KINDS, DONE)
        reason = DONE
    elif kind is not None:
        if kind in facts.why_not:
            raise ValueError(facts.why_not[kind])
    elif current is not None and _is_approved(req):
        kind = current.kind if current.kind not in facts.why_not else None
        reason = facts.why_not.get(current.kind, "")
    elif has_draft:
        # A draft that a person or the local AI wrote is a response, never a question.
        choices = RESPONSE_KINDS if wording is None else (wording.kind,)
        kind = next((name for name in choices
                     if name in RESPONSE_KINDS and may_pick(name)), None)
        reason = HAS_DRAFT
    elif wording is not None:
        kind = wording.kind if may_pick(wording.kind) else None
        reason = facts.why_not.get(wording.kind, MAY_ASK_MORE)
    else:
        kind = next((name for name in KINDS if may_pick(name)), None)
        reason = _no_kind_reason(facts)

    offer = None
    if kind is not None and not done:
        offer = _offer(kind, facts)
        reason = facts.why[kind]
    # Words that a person wrote stay on the screen. An unchanged letter of this screen gives way
    # when it lists old copies, shows an old received date or is of another kind.
    show_saved = has_draft and (offer is None or (
        not standard and kind in RESPONSE_KINDS
        and not (current is not None and not current.edited
                 and (moved or redated or reworded or current.kind != kind))
    ))
    if moved and not done:
        reason = f"{reason} {artifacts.COPIES_CHANGED}"
    if redated and not done:
        reason = f"{reason} {artifacts.RECEIVED_CHANGED}"
    if reworded and not done:
        reason = f"{reason} {artifacts.WORDS_CHANGED}"
    # For each approved letter, also one of the older screen. A saved letter counts on its own too,
    # when something took its approval back.
    approved = (req.approved_at if _is_approved(req)
                else current.created_at if current is not None else None)
    if (approved is not None and not done
            and await artifacts.message_after(session, req, approved)):
        reason = f"{reason} {artifacts.NEW_MESSAGE}"
    if not done:
        reason = " ".join([reason, *facts.kept.values()])
    step = await _next_step(session, req)
    return {
        "request_id": str(req.id),
        "number": req.public_tracking_number or "",
        "kind": kind,
        "kinds": [{"kind": name, "can_use": name not in facts.why_not,
                   "why_not": facts.why_not.get(name)} for name in KINDS],
        "why": reason.strip(),
        "text": draft if show_saved else offer.letter if offer is not None else "",
        "source": "saved" if show_saved else offer.source if offer is not None else "standard",
        "copies": [{"id": str(copy.id), "title": title, "file_name": copy.file_name,
                    "sha256": copy.sha256, "status": copy.status}
                   for _id, title, copy in facts.documents
                   if copy is not None and copy.id not in facts.kept],
        # Attached, but left out of the answer. A person must see it.
        "kept_back": [{"id": str(copy.id), "title": title, "file_name": copy.file_name,
                       "why": facts.kept[copy.id]}
                      for _id, title, copy in facts.documents
                      if copy is not None and copy.id in facts.kept],
        "contact": req.requester_contact or req.requester_email or "",
        "saved_response_sha256": artifacts.text_hash(draft),
        "approved_response_sha256": req.approved_response_sha256 if _is_approved(req) else None,
        "basis_sha256": offer.basis_sha256 if offer is not None else None,
        "confirms_mark": kind == "not_kept" and not done and bool(facts.to_confirm),
        "next_step": step,
        "before_close": await _before_close(session, req, kind, current, step, profile_root),
        "more_words": list(facts.more_words) if kind == "not_kept" and not done else [],
    }


@asynccontextmanager
async def _ten_second_locks(session: AsyncSession):
    """Wait at most 10 seconds for a lock. An import can hold its locks for a long time."""
    try:
        await session.execute(text("SET LOCAL lock_timeout = '10s'"))
        yield
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) in ("55P03", "40P01"):
            raise ConflictError(BUSY) from None
        raise


async def _check_old_received_date(session, req, letter: str, today: str, zone) -> None:
    """Refuse a letter that still says a day which a person corrected."""
    if today in letter:
        return
    for details in await session.scalars(select(AuditLog.details).where(
            AuditLog.action == "request-pile-set-received-date",
            AuditLog.resource_type == "request", AuditLog.resource_id == str(req.id))):
        old = _day(datetime.fromisoformat(details["old"]["date_received"]).astimezone(zone).date())
        if old != today and re.search(rf"{re.escape(old)}(?!\d)", letter):
            raise ValueError(
                f"The letter still has the old received date, {old}. "
                f"The received date is now {today}. Correct the letter.")


async def _confirm_marks(session, marks, *, actor, native_role) -> None:
    """The person who approves also confirms the mark, for this one request only."""
    now = datetime.now(UTC)
    for mark in marks:
        mark.state = "confirmed"
        mark.decided_by = actor.id
        mark.decided_at = now
    await session.flush()
    for mark in marks:
        await _audit(
            session, "request-pile-decide-mark", "request_mark", mark.id, actor, native_role,
            {"old": {"state": "suggested"}, "new": {"state": "confirmed"}, "decision": "confirm"},
        )


async def save_answer(
    session: AsyncSession, request_id: uuid.UUID, data, *, actor, native_role: str,
    profile_root,
) -> dict:
    """One press by one person for one request. Approves a response, or saves a message.

    Lock order: pile lock, request row, marks, audit. The pile lock comes first for every kind,
    because an import holds the audit lock and can then ask for request rows.
    """
    # Windows line ends would make the approved text differ from the text that is copied.
    letter = _storable(data.text, "The letter is empty. Write the letter first.").replace(
        "\r\n", "\n").replace("\r", "\n")
    async with _ten_second_locks(session):
        await pile_lock(session)
        req = await _load(session, request_id, lock=True)
        if _is_done(req):
            raise ConflictError(DONE)
        if artifacts.words_hash(req) != data.words_sha256:
            raise ConflictError(REQUEST_CHANGED)
        if artifacts.text_hash(req.response_draft or "") != data.expected_response_sha256:
            raise ConflictError(ANSWER_CHANGED)
        wording = await _pile_answer(session, data.pile_id, req.id)
        facts = await _facts(session, req, wording)
        if data.kind in facts.why_not:
            if facts.why_not[data.kind] == NO_RECORD:
                # The letter on the screen had a record, so its mark went away since then.
                raise ConflictError(FACTS_CHANGED)
            raise ValueError(facts.why_not[data.kind])
        offer = _offer(data.kind, facts)
        if offer.basis_sha256 != data.basis_sha256:
            raise ConflictError(FACTS_CHANGED)
        person = workflow.RecordsActor(actor, native_role)
        edited = letter != offer.letter
        if data.kind == "not_kept" and not data.asks_nothing_else:
            raise ValueError(NEEDS_TICK)
        received = facts.common["received"]
        uses_received = "received" in _FIELD.findall(facts.texts[data.kind][0])
        if edited and (uses_received or await artifacts.letter_redated(
                session, req, await artifacts.newest_letter(session, req.id, RESPONSE_KINDS))):
            zone = town_zone(build_context(await read_settings_row(session)).timezone)
            await _check_old_received_date(session, req, letter, received, zone)
        if data.kind == "not_kept":
            await _confirm_marks(session, facts.to_confirm, actor=actor, native_role=native_role)
            citation = ("Town list of records we do not keep: "
                        f"{facts.own['not_kept']['records']}")
        elif data.kind == "copies":
            citation = "Released copies: " + "; ".join(
                clean(title) or clean(copy.file_name) for _id, title, copy in facts.documents
                if copy.id not in facts.kept)
        if data.kind in RESPONSE_KINDS:
            await workflow.add_note(session, req, person, "citation", citation, unique=True)
            await workflow.save_response_draft(session, req, person, text=letter, citation="")
            await workflow.approve_response(session, req, person, note="")
        elif data.kind == "question":
            await workflow.request_clarification(session, req, person, note=letter)
        else:
            await workflow.add_staff_message(session, req, person, body=letter)
        session.add(RequestLetter(
            request_id=req.id, kind=data.kind, text_sha256=artifacts.text_hash(letter),
            basis_sha256=offer.basis_sha256,
            copies_sha256=(artifacts.copies_hash(facts.documents, facts.kept)
                           if data.kind == "copies" else None),
            asks_nothing_else=data.kind == "not_kept",
            request_sha256=facts.request_sha256 if data.kind == "not_kept" else None,
            received_at=req.date_received if uses_received or received in letter else None,
            pile_id=data.pile_id, edited=edited, actor_id=actor.id,
            # Not the database default: that is the start of the transaction, before the locks.
            created_at=datetime.now(UTC),
        ))
        if data.kind in RESPONSE_KINDS:
            await _audit(
                session, "request-answer-approve", "request", req.id, actor, native_role,
                {"kind": data.kind, "pile_id": str(data.pile_id) if data.pile_id else None,
                 "basis_sha256": offer.basis_sha256, "edited": edited,
                 "note": "Approved one letter for this request."
                 + (" The person said: the request asks for nothing else."
                    if data.kind == "not_kept" else ""),
                 **({"asks_nothing_else": True} if data.kind == "not_kept" else {})},
            )
        await session.flush()
        return await read_answer(session, req.id, pile_id=data.pile_id, profile_root=profile_root)


# --- piles -------------------------------------------------------------------------------


def _wording_view(wording: RequestPileAnswer | None) -> dict | None:
    if wording is None:
        return None
    return {"kind": wording.kind, "body": wording.body, "version": wording.version}


async def save_pile_answer(
    session: AsyncSession, pile_id: uuid.UUID, data, *, actor, native_role: str
) -> dict:
    """Save the wording for one confirmed pile. No request changes."""
    body = checked_text(data.kind, data.body)
    async with _ten_second_locks(session):
        await pile_lock(session)
        pile = await _confirmed_pile(session, pile_id, lock=True)
        if data.pile_version != pile.version:
            raise ConflictError(PILE_CHANGED)
        wording = await session.get(RequestPileAnswer, pile_id, populate_existing=True)
        if data.version != (wording.version if wording is not None else 0):
            raise ConflictError(TEXT_CHANGED)
        if wording is None:
            wording = RequestPileAnswer(pile_id=pile_id, version=0)
            session.add(wording)
        wording.kind = data.kind
        wording.body = body
        wording.version += 1
        wording.written_by = actor.id
        wording.written_at = datetime.now(UTC)
        await session.flush()
        await _audit(
            session, "request-pile-answer-save", "request_pile", pile_id, actor, native_role,
            {"kind": data.kind, "version": wording.version, "pile_version": pile.version,
             "text_sha256": artifacts.text_hash(body)},
        )
        return _wording_view(wording)


def _list_reason(saved: list, lines: tuple[NotKept, ...]) -> str:
    """The quick form of read_not_kept, for a list of members. The panel does the full check."""
    live = [mark for mark in saved if mark.state != "dismissed"]
    if not live:
        return NO_RECORD
    if _part_only(saved):
        return ONLY_PART
    if any(not any(line_finds(line, _mark_words(mark)) for line in lines) for mark in live):
        return LIST_GONE
    return MAY_ASK_MORE if any(warns_of_more(mark.reason) for mark in live) else ""


def _unread_reason(marks: list) -> str:
    """Only "I read the file" (dismissed) ends this. "Yes, a person must read it" does not."""
    return UNREAD_FILE if any(
        mark.kind == "needs_reading" and mark.state != "dismissed" for mark in marks) else ""


def _member_state(row, letter_kind, marks, documents, wording, lines, texts) -> tuple[str, str]:
    if row.state != "confirmed":
        return "needs_look", NOT_IN_PILE
    if row.done:
        return "answered", ""
    if row.approved:
        return "approved", ""
    if letter_kind == "question":
        return "question_saved", ""
    if row.has_draft:
        return "needs_look", HAS_DRAFT
    total, with_copy = documents
    warned = _list_reason([mark for mark in marks if mark.kind == "not_kept"], lines)
    reasons = {
        "copies": NO_DOCUMENT if not total else COPIES_MISSING if with_copy < total else "",
        "not_kept": (_unread_reason(marks) if warned in ("", MAY_ASK_MORE) else "") or warned,
        "question": "" if any(mark.kind == "too_vague" and mark.state == "confirmed"
                              for mark in marks) else NOT_VAGUE,
    }
    dates = {kind: _date_problem(texts[kind][0], row.guessed, row.due_checked)
             for kind in reasons}
    if wording is not None:
        reason = reasons[wording.kind] or dates[wording.kind]
    else:
        fits = [kind for kind, reason in reasons.items() if not reason]
        reason = "" if any(not dates[kind] for kind in fits) else (
            dates[fits[0]] if fits else _main_reason(
                reasons, record=warned != NO_RECORD, documents=bool(total),
                vague=any(mark.kind == "too_vague" and mark.state != "dismissed"
                          for mark in marks)) or NO_ANSWER)
    return ("needs_look", reason) if reason else ("to_approve", "")


async def pile_answers(
    session: AsyncSession, pile_id: uuid.UUID, *, offset: int = 0, limit: int = MAX_MEMBERS
) -> dict:
    """How far the answers of one confirmed pile are. Builds no letters and writes nothing."""
    await _confirmed_pile(session, pile_id)
    wording = await session.get(RequestPileAnswer, pile_id, populate_existing=True)
    lines = build_context(await read_settings_row(session)).not_kept
    texts = await _texts(session, wording)
    draft = func.coalesce(RecordsRequest.response_draft, "")
    rows = (await session.execute(
        select(
            RecordsRequest.id, RecordsRequest.public_tracking_number,
            RecordsRequest.requester_name, RequestPileMember.state,
            case((RecordsRequest.closed_at.is_not(None), True),
                 (RecordsRequest.fulfilled_at.is_not(None), True),
                 else_=RecordsRequest.status.in_(
                     (RequestStatus.CLOSED, RequestStatus.FULFILLED))).label("done"),
            func.coalesce(and_(
                RecordsRequest.approved_at.is_not(None),
                RecordsRequest.approved_response_sha256 == func.encode(
                    func.sha256(func.convert_to(draft, "UTF8")), "hex"),
            ), False).label("approved"),
            draft.op("~")(r"\S").label("has_draft"),
            RecordsRequest.deadline_reviewed_at.is_not(None).label("due_checked"),
            select(RequestImportRow.id).where(
                RequestImportRow.request_id == RecordsRequest.id,
                RecordsRequest.received_checked_at.is_(None),
                or_(RequestImportRow.date_guessed, RequestImportRow.received_at.is_(None)),
            ).exists().label("guessed"),
        ).join(RequestPileMember, RequestPileMember.request_id == RecordsRequest.id)
        .where(RequestPileMember.pile_id == pile_id, RequestPileMember.state != "removed")
        .order_by(RecordsRequest.statutory_deadline.asc().nulls_last(),
                  RecordsRequest.date_received, RecordsRequest.id)
    )).all()
    members = select(RequestPileMember.request_id).where(
        RequestPileMember.pile_id == pile_id, RequestPileMember.state != "removed")
    letters = dict((await session.execute(
        select(RequestLetter.request_id, RequestLetter.kind)
        .distinct(RequestLetter.request_id).where(RequestLetter.request_id.in_(members))
        .order_by(RequestLetter.request_id, RequestLetter.created_at.desc(),
                  RequestLetter.id.desc())
    )).tuples().all())
    marks: dict[uuid.UUID, list] = {}
    for mark in await session.scalars(
            select(RequestMark).where(RequestMark.request_id.in_(members))
            .execution_options(populate_existing=True)):
        marks.setdefault(mark.request_id, []).append(mark)
    has_copy = select(RequestReleaseCopy.id).where(
        RequestReleaseCopy.attachment_id == RequestDocument.id).exists()
    documents = {request_id: (total, with_copy) for request_id, total, with_copy in (
        await session.execute(
            select(RequestDocument.request_id, func.count(), func.count().filter(has_copy))
            .where(RequestDocument.request_id.in_(members)).group_by(RequestDocument.request_id)
        )).all()}

    listed = []
    for row in rows:
        state, why = _member_state(
            row, letters.get(row.id), marks.get(row.id, []), documents.get(row.id, (0, 0)),
            wording, lines, texts)
        listed.append({
            "request_id": str(row.id), "number": row.public_tracking_number or "",
            "name": row.requester_name or "", "state": state, "why": why,
        })
    states = [member["state"] for member in listed]
    confirmed = sum(1 for row in rows if row.state == "confirmed")
    return {
        "answer": _wording_view(wording),
        "counts": {
            "total": confirmed, "new_members": len(rows) - confirmed,
            **{name: states.count(name) for name in
               ("answered", "approved", "question_saved", "to_approve", "needs_look")},
        },
        "members": listed[offset:offset + limit],
        "next_request_id": next(
            (member["request_id"] for wanted in ("to_approve", "approved")
             for member in listed if member["state"] == wanted), None),
    }

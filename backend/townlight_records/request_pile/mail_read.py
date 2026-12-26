"""Read a mailbox with a Microsoft or Google sign-in into a preview.

The work with the network holds no lock and no open transaction. After it the settings are checked
again. A message counts as seen only when a person adds the preview.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request_pile import RequestMailSeen
from townlight_records.request_pile import mail_gmail, mail_graph, mail_sign_in, mailbox
from townlight_records.request_pile.importing import (
    effective_timezone,
    mail_file_mark,
    mailbox_key,
    parse_import,
    save_preview,
)
from townlight_records.request_pile.mail_web import CUT_ANSWER, Line, MailCallError
from townlight_records.request_pile.queries import get_settings_row, pile_lock
from townlight_records.request_pile.readers import ReadRow

# The app waits 15 minutes for a read.
READ_SECONDS = 13 * 60
MAX_IDS = 20_000
# Mail that somebody moves into the folder up to so many days later is still found.
LOOK_BACK_DAYS = 7
_FAILURES_IN_A_ROW = 3
_CHUNK = 5_000
_SOURCES = {"microsoft": mail_graph, "google": mail_gmail}
_REASONS = {"ended": "sign-in-ended", "blocked": "no-access", "no-connection": "no-connection",
            "no-access": "no-access", "folder": "no-access", "limit": "limit", "time": "time",
            "too-wide": "too-wide", "no-read": "too-wide"}


class _Access:
    """GET with the access token. The token lives only here, and it is renewed once at most."""

    def __init__(self, session: AsyncSession, line: Line, box, grant) -> None:
        self._session = session
        self._line = line
        self._box = box
        self._grant = grant
        self._token = ""
        self._renewed = 0

    async def renew(self) -> None:
        self._token, newer = await mail_sign_in.renew(self._line, self._box, self._grant)
        await mail_sign_in.keep_newer(self._session, self._grant, newer)
        self._grant = newer

    async def get(self, address: str, **options):
        answer = await self._line.get(address, token=self._token, **options)
        if answer.status_code == 401 and self._renewed == 0:
            self._renewed = 1
            await self.renew()
            answer = await self._line.get(address, token=self._token, **options)
        if answer.status_code == 401:
            raise MailCallError("ended")
        return answer


async def _seen(session: AsyncSession, key: str, ids: list[str]) -> set[str]:
    found: set[str] = set()
    for start in range(0, len(ids), _CHUNK):
        found.update((await session.execute(
            select(RequestMailSeen.message_key).where(
                RequestMailSeen.mailbox_key == key,
                RequestMailSeen.message_key.in_(ids[start:start + _CHUNK]))
        )).scalars().all())
    await session.commit()
    return found


async def _unseen(session: AsyncSession, access: _Access, box) -> list[str]:
    ids: dict[str, None] = {}
    async for message_id in _SOURCES[box.kind].list_ids(access, box):
        ids[message_id] = None
        if len(ids) > MAX_IDS:
            raise MailCallError("limit")
    listed = list(ids)
    seen = await _seen(session, mailbox_key(box.kind, box.address, box.folder), listed)
    unseen = [message_id for message_id in listed if message_id not in seen]
    if box.kind == "google":
        unseen.reverse()  # Mostly the newest come first in the list.
    return unseen


def _large_row(start: bytes, message_id: str, timezone: str) -> ReadRow:
    head = start.replace(b"\r\n", b"\n").partition(b"\n\n")[0][:CUT_ANSWER] + b"\n\n"
    return mailbox.problem_row(head, mailbox._TOO_LARGE_TEXT, timezone) or (
        mailbox._bare_problem_row(message_id, mailbox._TOO_LARGE_TEXT))


async def _load(access: _Access, box, unseen: list[str], timezone: str) -> dict:
    """At most 500 messages and 24 MiB. A message that does not come stays for the next read."""
    messages: list[tuple[str, bytes]] = []
    problems: list[ReadRow] = []
    checksums: list[str] = []
    keys: list[str] = []
    total = left = failures = 0
    stopped = ""
    for index, message_id in enumerate(unseen):
        room = mailbox.MAX_BYTES_PER_CALL - total
        if len(keys) >= mailbox.MAX_MESSAGES_PER_CALL or room <= 0:
            left += len(unseen) - index
            break
        result = "failed"
        try:
            result, raw = await _SOURCES[box.kind].load(access, box, message_id, room)
        except MailCallError as error:
            stopped = error.reason if error.reason != "no-connection" else ""
        if result == "large" and messages:
            left += len(unseen) - index
            break
        if result == "failed":
            failures += 1
            if stopped or failures >= _FAILURES_IN_A_ROW:
                stopped = stopped or "no-connection"
                left += len(unseen) - index
                break
            left += 1
            continue
        failures = 0
        if result == "gone":  # Somebody moved it to another mailbox or deleted it.
            continue
        keys.append(message_id)
        if result == "large":
            row = _large_row(raw, message_id, timezone)
            problems.append(row)
            checksums.append(row.source_hash)
            continue
        total += len(raw)
        messages.append((mailbox._message_filename(mail_file_mark(message_id), raw), raw))
        checksums.append(hashlib.sha256(raw).hexdigest())
    if stopped and not keys:
        raise MailCallError(stopped)
    if left and not keys and unseen:
        raise MailCallError("no-connection")
    return {"messages": messages, "problems": problems, "checksums": checksums, "keys": keys,
            "left": left, "stopped": stopped}


async def _read(session: AsyncSession, box, grant, timezone: str) -> dict:
    async with mail_sign_in.desk.web.line(READ_SECONDS) as line:
        access = _Access(session, line, box, grant)
        await access.renew()
        unseen = await _unseen(session, access, box)
        result = await _load(access, box, unseen, timezone)
        result["complete"] = False
        if not result["left"]:
            # While the pages came, somebody could move mail out of the folder. Then a message can
            # slip through between two pages. So the first day only moves after a second look.
            try:
                again = await _unseen(session, access, box)
                result["complete"] = set(again) <= set(result["keys"])
            except MailCallError:
                pass
        return result


def _same(settings, box, signed_in_at) -> bool:
    return (
        settings.mailbox_kind == box.kind and settings.mailbox_address == box.address
        and settings.mailbox_folder == box.folder and settings.mailbox_signed_in_at == signed_in_at
        and bool(settings.mailbox_token))


async def read_signed_in(
    session: AsyncSession, settings, *, actor, native_role: str
) -> tuple[object, int, str]:
    """Read new messages into a preview. Returns (import, remaining, message)."""
    if not settings.mailbox_token:
        raise ValueError("No mailbox login is saved. Add the mailbox login first.")
    box = mail_sign_in.Box.of(settings)
    signed_in_at = settings.mailbox_signed_in_at
    timezone = effective_timezone(settings)
    today = mail_sign_in.town_today(settings)
    grant = mail_sign_in.saved_grant(settings)
    await session.commit()  # The network can take minutes. No transaction stays open for it.
    result, reason = None, "ended"  # Without the key of this PC only a new sign-in helps.
    if grant is not None:
        try:
            result = await _read(session, box, grant, timezone)
        except MailCallError as error:
            reason = error.reason
    if result is None:
        await _note_failure(session, box, signed_in_at, reason, actor, native_role)
        raise mailbox.MailboxError(mail_sign_in.text_for(reason, box))
    parsed = await parse_import(
        result["messages"], settings=settings, timezone=timezone, mapping=None,
        source_name=f"Mailbox {box.folder}", prepared_rows=result["problems"],
        source_checksums=result["checksums"],
    )
    await pile_lock(session)
    settings = await get_settings_row(session)
    if not _same(settings, box, signed_in_at):
        raise mailbox.MailboxError(mailbox._CHANGED_MESSAGE)
    if effective_timezone(settings) != parsed.timezone:
        raise mailbox.MailboxError(mailbox._SETTINGS_CHANGED_MESSAGE)
    now = datetime.now(UTC)
    # A sign-in that ended in the middle still gives what came before.
    problem = (mail_sign_in.text_for(result["stopped"], box)
               if result["stopped"] in ("ended", "blocked", "no-access", "too-wide")
               else None)
    settings.mailbox_last_read_at = now
    settings.mailbox_last_problem = problem
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = now
    await session.flush()
    import_row = await save_preview(
        session, parsed, actor=actor, source_kind="mailbox", mailbox_username=box.address,
        mailbox_folder=box.folder, native_role=native_role)
    import_row.mailbox_kind = box.kind
    import_row.mailbox_keys = result["keys"]
    if result["complete"]:
        import_row.mailbox_next_read_from = today - timedelta(days=LOOK_BACK_DAYS)
    await session.flush()
    counts = {"messages": len(result["messages"]), "problems": len(result["problems"]),
              "remaining": result["left"], "skipped": len(result["problems"])}
    message = mailbox.read_message(counts["messages"], counts["remaining"], counts["skipped"])
    if problem:
        message = f"{message} {problem}"
    await write_audit_log(
        session=session, action="request-pile-read-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={"ok": True, "kind": box.kind, "import_id": str(import_row.id), **counts,
                 "native_role": native_role}, commit=False)
    return import_row, result["left"], message


async def _note_failure(session, box, signed_in_at, reason, actor, native_role) -> None:
    await pile_lock(session)
    settings = await get_settings_row(session)
    if _same(settings, box, signed_in_at):
        settings.mailbox_last_problem = mail_sign_in.text_for(reason, box)
        settings.updated_at = datetime.now(UTC)
        await session.flush()
    await write_audit_log(
        session=session, action="request-pile-read-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={"ok": False, "kind": box.kind, "reason": _REASONS.get(reason, "other"),
                 "native_role": native_role}, commit=False)

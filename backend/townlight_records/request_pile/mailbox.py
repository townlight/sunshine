"""Read-only mailbox reading for the request pile.

Only EXAMINE and BODY.PEEK[] are used. Nothing is stored, copied, moved,
expunged, deleted or appended on the mail server. No message is sent.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import imaplib
import re
import ssl
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.request_pile.importing import (
    effective_timezone,
    parse_import,
    save_preview,
)
from townlight_records.request_pile.queries import pile_lock, town_iso
from townlight_records.request_pile.readers import ReadRow, _parse_email_date
from townlight_records.request_pile.town_time import town_zone
from townlight_records.security.at_rest import (
    AtRestDecryptionError,
    decrypt_json,
    encrypt_json,
)

MAX_MESSAGES_PER_CALL = 500
MAX_BYTES_PER_CALL = 24 * 1024 * 1024
SOCKET_TIMEOUT_SECONDS = 30
_FAILED_MESSAGE = (
    "The mailbox could not be read. Check the server name, user name and password, "
    "then try again."
)
_TLS_MESSAGE = (
    "The mail server's security certificate could not be checked, so the mailbox was "
    "not read. The password was not sent."
)
_LOGIN_FAILED_MESSAGE = (
    "The mail server did not accept this login. Microsoft 365 does not allow a password "
    "login for this. Google needs an app password. You can also save the emails as .eml "
    "files and add them here."
)
_TOO_LARGE_TEXT = "This message is too large to read. Open it in your mail program."
_NO_MESSAGE_TEXT = (
    "The mail server did not send this message. Open it in your mail program."
)
_SETTINGS_CHANGED_MESSAGE = (
    "The settings were changed while the mailbox was being read. Read the mailbox again."
)
_CHANGED_MESSAGE = (
    "The mailbox login was changed while the mailbox was being read. Read the mailbox "
    "again."
)


class MailboxError(Exception):
    """The mailbox could not be read. The text is safe to show a clerk."""


class MailboxTlsError(Exception):
    """The server certificate could not be checked."""


class MailboxLoginError(Exception):
    """The mail server refused the login."""


def mailbox_view(settings) -> dict:
    """Mailbox summary. Never includes the password or a token."""
    timezone = effective_timezone(settings)
    signed_in = {
        "kind": settings.mailbox_kind,
        "address": settings.mailbox_address or "",
        "shared": bool(settings.mailbox_shared),
        "client_id": settings.mailbox_client_id or "",
        "tenant_id": settings.mailbox_tenant_id or "",
        "signed_in_as": settings.mailbox_signed_in_as or "",
        "signed_in_at": town_iso(settings.mailbox_signed_in_at, timezone),
        "read_from": settings.mailbox_read_from.isoformat()
        if settings.mailbox_read_from else None,
    }
    host = settings.mailbox_host or ""
    username = settings.mailbox_username or ""
    configured = bool(settings.mailbox_token) if settings.mailbox_kind != "imap" else bool(
        host and username and settings.mailbox_password)
    return {
        **signed_in,
        "configured": configured,
        "host": host,
        "port": int(settings.mailbox_port or 993),
        "username": username,
        "folder": settings.mailbox_folder or "INBOX",
        "last_read_at": town_iso(
            settings.mailbox_last_read_at, timezone
        ),
        "last_problem": settings.mailbox_last_problem,
    }


def _password(settings) -> str:
    payload = settings.mailbox_password
    if not payload:
        return ""
    try:
        data = decrypt_json(payload)
    except AtRestDecryptionError:
        return ""
    value = data.get("password") if isinstance(data, dict) else ""
    return value if isinstance(value, str) else ""


def _modified_utf7(name: str) -> str:
    """Encode an IMAP mailbox name in modified UTF-7 (RFC 3501)."""
    out: list[str] = []
    pending: list[str] = []

    def flush() -> None:
        if not pending:
            return
        raw = "".join(pending).encode("utf-16-be")
        encoded = base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",")
        out.append(f"&{encoded}-")
        pending.clear()

    for char in name:
        code = ord(char)
        if 0x20 <= code <= 0x7E:
            flush()
            out.append("&-" if char == "&" else char)
        else:
            pending.append(char)
    flush()
    return "".join(out)


def _imap_mailbox_name(folder: str) -> str:
    encoded = _modified_utf7(folder)
    return '"' + encoded.replace("\\", "\\\\").replace('"', '\\"') + '"'


async def save_mailbox(
    session: AsyncSession, settings, *, host: str, port: int, username: str,
    folder: str, password: str | None, actor, native_role: str,
) -> dict:
    await pile_lock(session)
    await session.refresh(settings)
    host = (host or "").strip()
    username = (username or "").strip()
    folder = (folder or "").strip()
    if not host or not username or not folder:
        raise ValueError("Enter the mail server, user name and folder.")
    if not 1 <= int(port) <= 65535:
        raise ValueError("Enter a mail server port from 1 to 65535.")
    if password is not None and password == "":
        password = None
    old_host = settings.mailbox_host or ""
    old_port = int(settings.mailbox_port or 993)
    old_user = settings.mailbox_username or ""
    old_folder = settings.mailbox_folder or "INBOX"
    has_password = bool(settings.mailbox_password)
    identity_changed = (
        host != old_host or int(port) != old_port or username != old_user
    )
    folder_changed = folder != old_folder
    if password is None:
        if not has_password:
            raise ValueError("Enter the mailbox password.")
        if identity_changed:
            raise ValueError("Enter the password again.")
    old = mailbox_view(settings)
    if settings.mailbox_kind != "imap":
        settings.mailbox_kind = "imap"
        settings.mailbox_token = None
        settings.mailbox_client_id = settings.mailbox_tenant_id = None
        settings.mailbox_address = settings.mailbox_read_from = None
        settings.mailbox_signed_in_as = settings.mailbox_signed_in_at = None
        settings.mailbox_shared = False
    settings.mailbox_host = host
    settings.mailbox_port = int(port)
    settings.mailbox_username = username
    settings.mailbox_folder = folder
    if password is not None:
        settings.mailbox_password = encrypt_json({"password": password})
    if password is not None or identity_changed or folder_changed:
        settings.mailbox_uidvalidity = None
        settings.mailbox_last_uid = None
    settings.mailbox_last_problem = None
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    new = mailbox_view(settings)
    await write_audit_log(
        session=session, action="request-pile-save-mailbox", resource_type="request_pile_settings",
        resource_id=str(settings.id), user_id=getattr(actor, "id", None),
        details={"old": old, "new": new, "kind": "imap", "native_role": native_role},
        commit=False,
    )
    return new


async def forget_mailbox(
    session: AsyncSession, settings, *, actor, native_role: str
) -> dict:
    await pile_lock(session)
    await session.refresh(settings)
    old = mailbox_view(settings)
    settings.mailbox_password = None
    settings.mailbox_token = None
    settings.mailbox_signed_in_as = settings.mailbox_signed_in_at = None
    settings.mailbox_uidvalidity = None
    settings.mailbox_last_uid = None
    settings.mailbox_last_problem = None
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    new = mailbox_view(settings)
    await write_audit_log(
        session=session, action="request-pile-forget-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={"old": old, "new": new, "kind": settings.mailbox_kind, "native_role": native_role},
        commit=False,
    )
    return new


def _parse_uids(data) -> list[int]:
    if not data or not data[0]:
        return []
    text = data[0].decode("ascii", "ignore") if isinstance(data[0], bytes) else str(data[0])
    values = []
    for token in text.split():
        if token.isdigit():
            values.append(int(token))
    return sorted(set(values))


def _fetch_size(conn: imaplib.IMAP4_SSL, uid: int) -> int | None:
    typ, data = conn.uid("FETCH", str(uid), "(RFC822.SIZE)")
    if typ != "OK" or not data:
        return None
    for item in data:
        body = item.decode("ascii", "ignore") if isinstance(item, bytes) else str(item)
        match = re.search(r"RFC822\.SIZE\s+(\d+)", body, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return None


def _fetch_body(conn: imaplib.IMAP4_SSL, uid: int) -> bytes | None:
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
    if typ != "OK" or not data:
        return None
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


def _fetch_headers(conn: imaplib.IMAP4_SSL, uid: int) -> bytes | None:
    typ, data = conn.uid(
        "FETCH", str(uid), "(BODY.PEEK[HEADER.FIELDS (FROM DATE SUBJECT MESSAGE-ID)])"
    )
    if typ != "OK" or not data:
        return None
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


def _message_filename(uid: int | str, raw: bytes) -> str:
    subject = ""
    try:
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        subject = str(parsed.get("Subject") or "")
    except Exception:  # noqa: BLE001
        subject = ""
    clean = re.sub(r"[^A-Za-z0-9 _.-]+", " ", subject).strip()[:60]
    return f"{clean or 'message'}-{uid}.eml"


def _problem_row_from_headers(
    conn: imaplib.IMAP4_SSL, uid: int, reason: str, timezone: str,
) -> tuple[ReadRow, bytes | None] | None:
    headers = _fetch_headers(conn, uid)
    if headers is None:
        return None
    row = problem_row(headers, reason, timezone)
    return (row, headers) if row is not None else None


def problem_row(headers: bytes, reason: str, timezone: str) -> ReadRow | None:
    try:
        parsed = BytesParser(policy=policy.default).parsebytes(headers)
    except Exception:  # noqa: BLE001
        return None
    sender_name, sender_email = parseaddr(str(parsed.get("From", "") or ""))
    subject = str(parsed.get("Subject", "") or "").strip()
    date_raw = " ".join(str(parsed.get("Date", "") or "").split())
    received_at = None
    if date_raw:
        received_at, _ = _parse_email_date(date_raw, town_zone(timezone))
    message_id = str(parsed.get("Message-ID", "") or "").strip() or None
    problem = reason if not subject else f'{reason} Subject: "{subject}".'
    row = ReadRow(
        position=1,
        sender_name=sender_name.strip() or None,
        sender_email=sender_email.strip() or None,
        received_at=received_at,
        received_text=date_raw or None,
        request_text="",
        message_id=message_id,
        problem=problem,
    )
    row.source_hash = hashlib.sha256(headers).hexdigest()
    return row


def _bare_problem_row(uid: int | str, reason: str) -> ReadRow:
    row = ReadRow(position=1, request_text="", problem=reason)
    row.source_hash = hashlib.sha256(f"mailbox-problem:{uid}:{reason}".encode()).hexdigest()
    return row


def _read_sync(config: dict, *, last_uid: int, uidvalidity: int | None) -> dict:
    """Blocking IMAP read. Runs inside asyncio.to_thread."""
    host = config["host"]
    port = int(config["port"])
    username = config["username"]
    password = config["password"]
    folder = config["folder"]
    timezone = config.get("timezone") or "UTC"
    context = ssl.create_default_context()
    try:
        conn = imaplib.IMAP4_SSL(
            host, port, ssl_context=context, timeout=SOCKET_TIMEOUT_SECONDS
        )
    except ssl.SSLError as exc:
        raise MailboxTlsError(str(exc)) from None
    try:
        try:
            conn.login(username, password)
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error as exc:
            raise MailboxLoginError(str(exc)) from None
        typ, _ = conn.select(_imap_mailbox_name(folder), readonly=True)
        if typ != "OK":
            raise imaplib.IMAP4.error("select failed")
        current_uidvalidity = uidvalidity
        with contextlib.suppress(Exception):
            response = conn.response("UIDVALIDITY")
            values = response[1] if isinstance(response, tuple) else None
            if values:
                text = values[0].decode("ascii", "ignore") if isinstance(values[0], bytes) else str(values[0])
                token = text.strip().split()[0] if text.strip() else ""
                if token.isdigit():
                    current_uidvalidity = int(token)
        start_uid = last_uid or 0
        if uidvalidity is not None and current_uidvalidity != uidvalidity:
            start_uid = 0
        typ, data = conn.uid("SEARCH", None, "UID", f"{start_uid + 1}:*")
        if typ != "OK":
            raise imaplib.IMAP4.error("search failed")
        uids = [uid for uid in _parse_uids(data) if uid > start_uid]
        messages: list[tuple[str, bytes]] = []
        problems: list[ReadRow] = []
        checksums: list[str] = []
        total_bytes = 0
        last_processed = start_uid
        remaining = 0
        skipped = 0
        for index, uid in enumerate(uids):
            loaded = len(messages) + len(problems)
            if loaded >= MAX_MESSAGES_PER_CALL:
                remaining = len(uids) - index
                break
            size = _fetch_size(conn, uid)
            if size is not None and size > MAX_BYTES_PER_CALL:
                built = _problem_row_from_headers(conn, uid, _TOO_LARGE_TEXT, timezone)
                if built is None:
                    problems.append(_bare_problem_row(uid, _TOO_LARGE_TEXT))
                    checksums.append(f"uid:{uid}")
                else:
                    problems.append(built[0])
                    checksums.append(hashlib.sha256(built[1]).hexdigest())
                last_processed = uid
                skipped += 1
                continue
            if size is not None and messages and total_bytes + size > MAX_BYTES_PER_CALL:
                remaining = len(uids) - index
                break
            raw = _fetch_body(conn, uid)
            if raw is None:
                built = _problem_row_from_headers(conn, uid, _NO_MESSAGE_TEXT, timezone)
                if built is None:
                    # Do not move past a message the server did not give.
                    remaining = len(uids) - index
                    break
                problems.append(built[0])
                checksums.append(hashlib.sha256(built[1]).hexdigest())
                last_processed = uid
                skipped += 1
                continue
            if total_bytes + len(raw) > MAX_BYTES_PER_CALL:
                if messages:
                    remaining = len(uids) - index
                    break
                built = _problem_row_from_headers(conn, uid, _TOO_LARGE_TEXT, timezone)
                if built is None:
                    remaining = len(uids) - index
                    break
                problems.append(built[0])
                checksums.append(hashlib.sha256(built[1]).hexdigest())
                last_processed = uid
                skipped += 1
                continue
            messages.append((_message_filename(uid, raw), raw))
            checksums.append(hashlib.sha256(raw).hexdigest())
            total_bytes += len(raw)
            last_processed = uid
        return {
            "messages": messages, "problems": problems, "checksums": sorted(set(checksums)),
            "last_uid": last_processed, "uidvalidity": current_uidvalidity,
            "remaining": remaining, "skipped": skipped,
        }
    finally:
        with contextlib.suppress(Exception):
            conn.logout()


def read_message(read_count: int, remaining: int, skipped: int) -> str:
    parts = [f"{read_count} message{' was' if read_count == 1 else 's were'} read into the preview."]
    if remaining:
        parts.append(
            f"{remaining} message{' is' if remaining == 1 else 's are'} left in the mailbox "
            "for the next read."
        )
    if skipped:
        parts.append(
            f"{skipped} message{' was' if skipped == 1 else 's were'} not read in full and "
            f"{'is' if skipped == 1 else 'are'} listed with a problem in the preview."
        )
    return " ".join(parts)


async def read_mailbox(
    session: AsyncSession, settings, *, actor, native_role: str
) -> tuple[object, int, str]:
    """Read new messages into a preview. Returns (import, remaining, message)."""
    if settings.mailbox_kind != "imap":
        from townlight_records.request_pile.mail_read import read_signed_in

        return await read_signed_in(session, settings, actor=actor, native_role=native_role)
    if not (settings.mailbox_host and settings.mailbox_username and settings.mailbox_password):
        raise ValueError("No mailbox login is saved. Add the mailbox login first.")
    config = {
        "host": settings.mailbox_host,
        "port": int(settings.mailbox_port or 993),
        "username": settings.mailbox_username,
        "password": _password(settings),
        "folder": settings.mailbox_folder or "INBOX",
        "timezone": effective_timezone(settings),
    }
    if not config["password"]:
        await pile_lock(session)
        await session.refresh(settings)
        settings.mailbox_last_problem = _FAILED_MESSAGE
        settings.updated_at = datetime.now(UTC)
        await session.flush()
        raise MailboxError(_FAILED_MESSAGE)
    try:
        result = await asyncio.to_thread(
            _read_sync, config, last_uid=int(settings.mailbox_last_uid or 0),
            uidvalidity=settings.mailbox_uidvalidity,
        )
    except MailboxTlsError:
        await _record_failure(session, settings, actor, native_role, _TLS_MESSAGE, "tls")
        raise MailboxError(_TLS_MESSAGE) from None
    except MailboxLoginError:
        await _record_failure(
            session, settings, actor, native_role, _LOGIN_FAILED_MESSAGE, "login"
        )
        raise MailboxError(_LOGIN_FAILED_MESSAGE) from None
    except Exception:  # noqa: BLE001
        await _record_failure(session, settings, actor, native_role, _FAILED_MESSAGE, "other")
        raise MailboxError(_FAILED_MESSAGE) from None
    # The network read is done. Parse outside the lock so the lock is held only for writes.
    parsed = await parse_import(
        result["messages"], settings=settings, timezone=config["timezone"], mapping=None,
        source_name=f"Mailbox {config['folder']}",
        prepared_rows=result["problems"], source_checksums=result["checksums"],
    )
    await pile_lock(session)
    await session.refresh(settings)
    still_same = (
        (settings.mailbox_host or "") == config["host"]
        and int(settings.mailbox_port or 993) == config["port"]
        and (settings.mailbox_username or "") == config["username"]
        and (settings.mailbox_folder or "INBOX") == config["folder"]
        and _password(settings) == config["password"]
        and settings.mailbox_kind == "imap"
    )
    if not still_same:
        raise MailboxError(_CHANGED_MESSAGE)
    if effective_timezone(settings) != parsed.timezone:
        # The read mark did not move, so the next read offers the same mail.
        raise MailboxError(_SETTINGS_CHANGED_MESSAGE)
    now = datetime.now(UTC)
    settings.mailbox_last_read_at = now
    settings.mailbox_last_problem = None
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = now
    await session.flush()
    import_row = await save_preview(
        session, parsed, actor=actor, source_kind="mailbox",
        mailbox_last_uid=result["last_uid"],
        mailbox_uidvalidity=result["uidvalidity"],
        mailbox_host=config["host"], mailbox_port=config["port"],
        mailbox_username=config["username"], mailbox_folder=config["folder"],
        native_role=native_role,
    )
    remaining = int(result["remaining"])
    skipped = int(result["skipped"])
    read_count = len(result["messages"])
    message = read_message(read_count, remaining, skipped)
    await write_audit_log(
        session=session, action="request-pile-read-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={
            "ok": True, "kind": "imap", "import_id": str(import_row.id), "messages": read_count,
            "problems": len(result["problems"]), "remaining": remaining,
            "skipped": skipped, "native_role": native_role,
        }, commit=False,
    )
    return import_row, remaining, message


async def _record_failure(
    session, settings, actor, native_role: str, message: str, reason: str
) -> None:
    await pile_lock(session)
    await session.refresh(settings)
    settings.mailbox_last_problem = message
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    await write_audit_log(
        session=session, action="request-pile-read-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={"ok": False, "kind": "imap", "reason": reason, "native_role": native_role}, commit=False,
    )

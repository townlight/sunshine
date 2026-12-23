"""Read-only mailbox reading for the request pile.

Only EXAMINE and BODY.PEEK[] are used. Nothing is stored, copied, moved,
expunged, deleted or appended on the mail server. No message is sent.
"""

from __future__ import annotations

import asyncio
import contextlib
import imaplib
import re
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser

from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.logger import write_audit_log
from townlight_records.request_pile.importing import preview_import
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


class MailboxError(Exception):
    """The mailbox could not be read. The text is safe to show a clerk."""


def mailbox_view(settings) -> dict:
    """Mailbox summary. Never includes the password."""
    host = settings.mailbox_host or ""
    username = settings.mailbox_username or ""
    configured = bool(host and username and settings.mailbox_password)
    return {
        "configured": configured,
        "host": host,
        "port": int(settings.mailbox_port or 993),
        "username": username,
        "folder": settings.mailbox_folder or "INBOX",
        "last_read_at": (
            settings.mailbox_last_read_at.isoformat()
            if settings.mailbox_last_read_at else None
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


async def save_mailbox(
    session: AsyncSession, settings, *, host: str, port: int, username: str,
    folder: str, password: str | None, actor, native_role: str,
) -> dict:
    host = (host or "").strip()
    username = (username or "").strip()
    folder = (folder or "").strip()
    if not host or not username or not folder:
        raise ValueError("Enter the mail server, user name and folder.")
    if not 1 <= int(port) <= 65535:
        raise ValueError("Enter a mail server port from 1 to 65535.")
    if password is not None and password == "":
        password = None
    if password is None and not settings.mailbox_password:
        raise ValueError("Enter the mailbox password.")
    old = mailbox_view(settings)
    settings.mailbox_host = host
    settings.mailbox_port = int(port)
    settings.mailbox_username = username
    settings.mailbox_folder = folder
    if password is not None:
        settings.mailbox_password = encrypt_json({"password": password})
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
        details={"old": old, "new": new, "native_role": native_role}, commit=False,
    )
    return new


async def forget_mailbox(
    session: AsyncSession, settings, *, actor, native_role: str
) -> dict:
    old = mailbox_view(settings)
    settings.mailbox_password = None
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
        details={"old": old, "new": new, "native_role": native_role}, commit=False,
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


def _message_filename(uid: int, raw: bytes) -> str:
    subject = ""
    try:
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        subject = str(parsed.get("Subject") or "")
    except Exception:  # noqa: BLE001
        subject = ""
    clean = re.sub(r"[^A-Za-z0-9 _.-]+", " ", subject).strip()[:60]
    return f"{clean or 'message'}-{uid}.eml"


def _read_sync(config: dict, *, last_uid: int, uidvalidity: int | None) -> dict:
    """Blocking IMAP read. Runs inside asyncio.to_thread."""
    host = config["host"]
    port = int(config["port"])
    username = config["username"]
    password = config["password"]
    folder = config["folder"]
    conn = imaplib.IMAP4_SSL(host, port, timeout=SOCKET_TIMEOUT_SECONDS)
    try:
        conn.login(username, password)
        typ, _ = conn.select(folder, readonly=True)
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
        total_bytes = 0
        last_processed = start_uid
        remaining = 0
        skipped = 0
        for index, uid in enumerate(uids):
            if len(messages) >= MAX_MESSAGES_PER_CALL:
                remaining = len(uids) - index
                break
            size = _fetch_size(conn, uid)
            if size is not None and size > MAX_BYTES_PER_CALL:
                last_processed = uid
                skipped += 1
                continue
            if size is not None and messages and total_bytes + size > MAX_BYTES_PER_CALL:
                remaining = len(uids) - index
                break
            raw = _fetch_body(conn, uid)
            if raw is None:
                last_processed = uid
                skipped += 1
                continue
            if total_bytes + len(raw) > MAX_BYTES_PER_CALL:
                if messages:
                    remaining = len(uids) - index
                    break
                last_processed = uid
                skipped += 1
                continue
            messages.append((_message_filename(uid, raw), raw))
            total_bytes += len(raw)
            last_processed = uid
        return {
            "messages": messages, "last_uid": last_processed,
            "uidvalidity": current_uidvalidity, "remaining": remaining, "skipped": skipped,
        }
    finally:
        with contextlib.suppress(Exception):
            conn.logout()


async def read_mailbox(
    session: AsyncSession, settings, *, actor, native_role: str
) -> tuple[object, int, str]:
    """Read new messages into a preview. Returns (import, remaining, message)."""
    if not (settings.mailbox_host and settings.mailbox_username and settings.mailbox_password):
        raise ValueError("No mailbox login is saved. Add the mailbox login first.")
    config = {
        "host": settings.mailbox_host,
        "port": int(settings.mailbox_port or 993),
        "username": settings.mailbox_username,
        "password": _password(settings),
        "folder": settings.mailbox_folder or "INBOX",
    }
    if not config["password"]:
        settings.mailbox_last_problem = _FAILED_MESSAGE
        await session.flush()
        raise MailboxError(_FAILED_MESSAGE)
    try:
        result = await asyncio.to_thread(
            _read_sync, config, last_uid=int(settings.mailbox_last_uid or 0),
            uidvalidity=settings.mailbox_uidvalidity,
        )
    except Exception:  # noqa: BLE001
        settings.mailbox_last_problem = _FAILED_MESSAGE
        settings.updated_at = datetime.now(UTC)
        await session.flush()
        await write_audit_log(
            session=session, action="request-pile-read-mailbox",
            resource_type="request_pile_settings", resource_id=str(settings.id),
            user_id=getattr(actor, "id", None),
            details={"ok": False, "native_role": native_role}, commit=False,
        )
        raise MailboxError(_FAILED_MESSAGE) from None
    settings.mailbox_last_uid = result["last_uid"]
    settings.mailbox_uidvalidity = result["uidvalidity"]
    settings.mailbox_last_read_at = datetime.now(UTC)
    settings.mailbox_last_problem = None
    settings.updated_by = getattr(actor, "id", None)
    settings.updated_at = datetime.now(UTC)
    await session.flush()
    import_row = await preview_import(
        session, result["messages"], actor=actor, settings=settings, mapping=None,
        source_kind="mailbox",
        source_name=f"Mailbox {settings.mailbox_folder or 'INBOX'}",
    )
    remaining = int(result["remaining"])
    skipped = int(result["skipped"])
    read_count = len(result["messages"])
    parts = [f"{read_count} message{' was' if read_count == 1 else 's were'} read into the preview."]
    if remaining:
        parts.append(
            f"{remaining} message{' is' if remaining == 1 else 's are'} left in the mailbox "
            "for the next read."
        )
    if skipped:
        parts.append(f"{skipped} message{' was' if skipped == 1 else 's were'} too large to read.")
    message = " ".join(parts)
    await write_audit_log(
        session=session, action="request-pile-read-mailbox",
        resource_type="request_pile_settings", resource_id=str(settings.id),
        user_id=getattr(actor, "id", None),
        details={
            "ok": True, "import_id": str(import_row.id), "messages": len(result["messages"]),
            "remaining": remaining, "skipped": skipped, "native_role": native_role,
        }, commit=False,
    )
    return import_row, remaining, message

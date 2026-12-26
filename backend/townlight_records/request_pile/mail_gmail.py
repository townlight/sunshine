"""Read a Google mailbox through the Gmail API. Only GET."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
from urllib.parse import quote, urlencode

from townlight_records.request_pile.mail_web import MailCallError, google_reason

ROOT = "https://gmail.googleapis.com/gmail/v1/users/me"
# What Google counts for one call.
_LABELS, _LIST, _RAW = 1, 5, 60
_MAX_PAGES = 500


def _checked(answer) -> dict:
    if answer.status_code == 403:
        blocked = google_reason(answer) == "domainPolicy"
        raise MailCallError("blocked" if blocked else "no-access")
    if answer.status_code == 404:
        raise MailCallError("no-access")
    if answer.status_code != 200 or answer.cut:
        raise MailCallError("bad-answer")
    return answer.json()


def _entries(data: dict, name: str) -> list[dict]:
    # Google leaves an empty list out.
    entries = data.get(name, [])
    if not isinstance(entries, list) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
            for entry in entries):
        raise MailCallError("bad-answer")
    return entries


async def _label(access, box) -> str:
    data = _checked(await access.get(f"{ROOT}/labels", units=_LABELS))
    wanted = box.folder.casefold()
    for entry in _entries(data, "labels"):
        if str(entry.get("name") or "").casefold() == wanted:
            return entry["id"]
    raise MailCallError("folder")


async def list_ids(access, box):
    """The id of each message with the label since that day. Google promises no order."""
    query = {"labelIds": await _label(access, box), "maxResults": 500,
             "q": f"after:{int(box.since.timestamp()) - 1}"}
    for _page in range(_MAX_PAGES):
        data = _checked(await access.get(f"{ROOT}/messages?{urlencode(query)}", units=_LIST))
        for entry in _entries(data, "messages"):
            yield entry["id"]
        token = data.get("nextPageToken")
        if not token:
            return
        query["pageToken"] = str(token)
    raise MailCallError("bad-answer")


def _raw(body: bytes) -> bytes:
    try:
        text = json.loads(body)["raw"]
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, KeyError, TypeError, binascii.Error):
        return b""


def _start(body: bytes) -> bytes:
    """The first lines of a message out of an answer that was cut."""
    found = re.search(rb'"raw"\s*:\s*"([A-Za-z0-9_-]+)', body)
    text = found.group(1) if found else b""
    return base64.urlsafe_b64decode(text[:len(text) // 4 * 4])


async def load(access, box, message_id: str, limit: int) -> tuple[str, bytes]:
    """("ok", all) or ("large", the start) or ("gone", b"") or ("failed", b"")."""
    answer = await access.get(
        f"{ROOT}/messages/{quote(message_id, safe='')}?format=raw",
        limit=limit * 4 // 3 + 64 * 1024, units=_RAW)
    if answer.status_code == 403:
        raise MailCallError(
            "blocked" if google_reason(answer) == "domainPolicy" else "no-access")
    if answer.status_code == 404:
        return "gone", b""
    if answer.status_code != 200:
        return "failed", b""
    if answer.cut:
        return "large", _start(answer.body)
    raw = await asyncio.to_thread(_raw, answer.body)
    if len(raw) > limit:
        return "large", raw
    return ("ok", raw) if raw else ("failed", b"")

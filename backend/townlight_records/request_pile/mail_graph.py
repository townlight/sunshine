"""Read a Microsoft 365 mailbox through Microsoft Graph. Only GET."""

from __future__ import annotations

from datetime import UTC
from urllib.parse import quote, urlencode

from townlight_records.request_pile.mail_web import MailCallError

ROOT = "https://graph.microsoft.com/v1.0/users"
# Without this an id changes when somebody moves the message.
HEADERS = {"Prefer": 'IdType="ImmutableId"'}
_MAX_PAGES = 500


def _user(box) -> str:
    return f"{ROOT}/{quote(box.address, safe='@')}"


async def _pages(access, address: str):
    """Each entry of each page. `access` refuses a next page outside of the fixed list."""
    for _page in range(_MAX_PAGES):
        answer = await access.get(address, headers=HEADERS)
        if answer.status_code in (403, 404):
            raise MailCallError("no-access")
        entries = answer.json().get("value")
        if answer.status_code != 200 or answer.cut or not isinstance(entries, list):
            raise MailCallError("bad-answer")
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                raise MailCallError("bad-answer")
            yield entry
        address = answer.json().get("@odata.nextLink")
        if not address:
            return
        if not isinstance(address, str):
            raise MailCallError("bad-answer")
    raise MailCallError("bad-answer")


async def _folder(access, box) -> str:
    wanted = box.folder.casefold()
    if wanted == "inbox":
        return "inbox"  # This name works in each language of the mailbox.
    query = urlencode({"$select": "id,displayName", "$top": 100}, safe="$,", quote_via=quote)
    async for entry in _pages(access, f"{_user(box)}/mailFolders?{query}"):
        if str(entry.get("displayName") or "").casefold() == wanted:
            return entry["id"]
    raise MailCallError("folder")


async def list_ids(access, box):
    """The id of each message in the folder since that day, the oldest first."""
    folder = await _folder(access, box)
    since = box.since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = urlencode({
        "$select": "id,receivedDateTime", "$filter": f"receivedDateTime ge {since}",
        "$orderby": "receivedDateTime", "$top": 1000,
    }, safe="$,:", quote_via=quote)
    address = f"{_user(box)}/mailFolders/{quote(folder, safe='')}/messages?{query}"
    async for entry in _pages(access, address):
        yield entry["id"]


async def load(access, box, message_id: str, limit: int) -> tuple[str, bytes]:
    """("ok", all) or ("large", the start) or ("gone", b"") or ("failed", b"")."""
    answer = await access.get(
        f"{_user(box)}/messages/{quote(message_id, safe='')}/$value",
        headers=HEADERS, limit=limit)
    if answer.status_code == 403:
        raise MailCallError("no-access")
    if answer.status_code == 404:
        return "gone", b""
    if answer.status_code != 200 or not answer.body:
        return "failed", b""
    return ("large" if answer.cut else "ok"), answer.body

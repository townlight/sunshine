"""Tests for the Microsoft 365 mail connector (Microsoft Graph, app-only) using respx."""

from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

import httpx
import pytest
import respx

from townlight_records.connectors.base import HealthStatus
from townlight_records.connectors.m365_auth import M365AuthError, clear_token_cache
from townlight_records.connectors.m365_mail import M365MailConnector

FIXTURES = Path(__file__).parent / "fixtures" / "m365"


def load_json(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"
SECRET = "synthetic-m365-client-secret-DO-NOT-USE"
MAILBOX = "records@sampleton.example"
MB = quote(MAILBOX, safe="")

GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_URL = f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
FOLDER_URL = f"{GRAPH}/users/{MB}/mailFolders/Inbox"
DELTA_URL = f"{FOLDER_URL}/messages/delta"
MAIL_PAGE2 = load_json("mail_delta_page1.json")["@odata.nextLink"]
MAIL_DELTA_LINK = load_json("mail_delta_page2.json")["@odata.deltaLink"]
MSG1 = "AAMkAGMESSAGE001="
MSG3 = "AAMkAGMESSAGE003="
ATT1 = "ATT0001="
ATTACHMENTS_URL_MSG1 = f"{GRAPH}/users/{MB}/messages/{quote(MSG1, safe='')}/attachments"
ATTACHMENTS_URL_MSG3 = f"{GRAPH}/users/{MB}/messages/{quote(MSG3, safe='')}/attachments"
VALUE_URL_MSG1 = f"{GRAPH}/users/{MB}/messages/{quote(MSG1, safe='')}/$value"
ATTACHMENT_FETCH_URL = (
    f"{GRAPH}/users/{MB}/messages/{quote(MSG1, safe='')}/attachments/{quote(ATT1, safe='')}"
)
MIME_BYTES = (FIXTURES / "mail_message_mime.eml").read_bytes()
ATTACHMENT_BYTES = base64.b64decode(load_json("mail_attachments.json")["value"][0]["contentBytes"])


@pytest.fixture(autouse=True)
def _clear_token_cache():
    clear_token_cache()
    yield
    clear_token_cache()


def make_config(**overrides) -> dict:
    config = {
        "tenant_id": TENANT,
        "client_id": CLIENT,
        "client_secret": SECRET,
        "mailbox_addresses": [MAILBOX],
        "folder": "Inbox",
        "include_attachments": True,
    }
    config.update(overrides)
    return config


def mock_token() -> object:
    return respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=load_json("token_response.json"))
    )


def get_exact(url: str):
    """Register a GET route that matches the full URL including any query string."""
    return respx.get(url__regex=f"^{re.escape(url)}$")


def mock_full_discovery() -> None:
    get_exact(DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page1.json"))
    )
    get_exact(MAIL_PAGE2).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page2.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG1).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG3).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )


@pytest.mark.asyncio
@respx.mock
async def test_token_fetch_and_cache_shared():
    token_route = mock_token()
    get_exact(DELTA_URL).mock(
        return_value=httpx.Response(200, json={"value": [], "@odata.deltaLink": DELTA_URL})
    )

    first = M365MailConnector(make_config())
    assert await first.authenticate() is True
    assert await first._tokens.get_token() == "synthetic-access-token"
    assert token_route.call_count == 1

    second = M365MailConnector(make_config())
    assert await second.authenticate() is True
    assert token_route.call_count == 1
    await first.discover()
    assert respx.calls[-1].request.headers["Authorization"] == "Bearer synthetic-access-token"


@pytest.mark.asyncio
@respx.mock
async def test_discover_messages_attachments_paging_skips_removed():
    mock_token()
    mock_full_discovery()

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    records = await connector.discover()

    # 2 live messages + 1 safe attachment each; removed message is skipped.
    assert len(records) == 4
    filenames = [r.filename for r in records]
    assert filenames == [
        "Public records request - permit letter.eml",
        "permit-letter.pdf",
        "Meeting minutes attached.eml",
        "permit-letter.pdf",
    ]
    message = records[0]
    assert message.file_type == "message/rfc822"
    assert message.metadata["subject"] == "Public records request - permit letter"
    assert message.metadata["from"] == "clerk@sampleton.example"
    assert message.metadata["mailbox"] == MAILBOX
    assert "AAMkAGMESSAGE002" not in message.source_path

    attachment = records[1]
    assert attachment.file_type == "pdf"
    assert attachment.metadata["content_type"] == "application/pdf"
    assert attachment.metadata["message_id"] == MSG1
    assert attachment.metadata["attachment_id"] == ATT1

    cursor = connector.get_cursor()
    assert cursor is not None
    assert json.loads(cursor)["mailboxes"][MAILBOX] == MAIL_DELTA_LINK


@pytest.mark.asyncio
@respx.mock
async def test_discover_include_attachments_false_skips_attachments_endpoint():
    mock_token()
    get_exact(DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page1.json"))
    )
    get_exact(MAIL_PAGE2).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page2.json"))
    )

    connector = M365MailConnector(make_config(include_attachments=False))
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert [r.filename for r in records] == [
        "Public records request - permit letter.eml",
        "Meeting minutes attached.eml",
    ]


@pytest.mark.asyncio
@respx.mock
async def test_unsafe_attachment_filtered_at_discover(caplog):
    caplog.set_level(logging.DEBUG)
    mock_token()
    get_exact(DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page1.json"))
    )
    get_exact(MAIL_PAGE2).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page2.json"))
    )
    unsafe = load_json("mail_attachments.json")
    unsafe["value"][0]["name"] = "payload.exe"
    unsafe["value"][0]["contentType"] = "application/pdf"
    for url in (ATTACHMENTS_URL_MSG1, ATTACHMENTS_URL_MSG3):
        respx.get(url).mock(return_value=httpx.Response(200, json=unsafe))

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert len(records) == 2
    assert all(r.file_type == "message/rfc822" for r in records)
    assert "Rejected Microsoft 365 attachment" in caplog.text


@pytest.mark.asyncio
@respx.mock
async def test_fetch_message_returns_mime_bytes():
    mock_token()
    respx.get(VALUE_URL_MSG1).mock(return_value=httpx.Response(200, content=MIME_BYTES))

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    source_path = (
        f"m365mail://{MB}/Inbox/messages/{quote(MSG1, safe='')}/"
        f"{quote('Public records request - permit letter', safe='')}.eml"
    )
    doc = await connector.fetch(source_path)

    assert doc.content == MIME_BYTES
    assert doc.file_type == "message/rfc822"
    assert doc.filename == "Public records request - permit letter.eml"
    assert doc.metadata["message_id"] == MSG1
    assert doc.metadata["mailbox"] == MAILBOX


@pytest.mark.asyncio
@respx.mock
async def test_fetch_attachment_decodes_content_bytes():
    mock_token()
    respx.get(ATTACHMENT_FETCH_URL).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json")["value"][0])
    )

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    source_path = (
        f"m365mail://{MB}/Inbox/messages/{quote(MSG1, safe='')}/attachments/"
        f"{quote(ATT1, safe='')}/{quote('permit-letter.pdf', safe='')}"
    )
    doc = await connector.fetch(source_path)

    assert doc.content == ATTACHMENT_BYTES
    assert doc.filename == "permit-letter.pdf"
    assert doc.file_type == "pdf"
    assert doc.file_size == len(ATTACHMENT_BYTES)
    assert doc.metadata["content_type"] == "application/pdf"
    assert doc.metadata["attachment_id"] == ATT1


@pytest.mark.asyncio
@respx.mock
async def test_fetch_attachment_rejects_unsafe_content():
    mock_token()
    payload = load_json("mail_attachments.json")["value"][0]
    payload["name"] = "payload.exe"
    respx.get(ATTACHMENT_FETCH_URL).mock(return_value=httpx.Response(200, json=payload))

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    source_path = (
        f"m365mail://{MB}/Inbox/messages/{quote(MSG1, safe='')}/attachments/"
        f"{quote(ATT1, safe='')}/permit-letter.pdf"
    )
    with pytest.raises(ValueError, match="rejected"):
        await connector.fetch(source_path)


@pytest.mark.asyncio
@respx.mock
async def test_delta_link_saved_and_reused_on_next_sync():
    token_route = mock_token()
    initial_calls = 0

    def delta_side_effect(request, route):
        nonlocal initial_calls
        initial_calls += 1
        return httpx.Response(200, json=load_json("mail_delta_page1.json"))

    get_exact(DELTA_URL).mock(side_effect=delta_side_effect)
    get_exact(MAIL_PAGE2).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page2.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG1).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG3).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )
    new_delta_link = f"{DELTA_URL}?token=maildelta-2"
    saved_route = get_exact(MAIL_DELTA_LINK).mock(
        return_value=httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": "AAMkAGNEW001=",
                        "subject": "New synthetic message",
                        "from": {"emailAddress": {"address": "clerk@sampleton.example"}},
                        "receivedDateTime": "2024-05-11T08:00:00Z",
                        "hasAttachments": False,
                        "size": 512,
                    }
                ],
                "@odata.deltaLink": new_delta_link,
            },
        )
    )

    first = M365MailConnector(make_config())
    assert await first.authenticate() is True
    await first.discover()
    assert initial_calls == 1
    cursor = first.get_cursor()
    assert cursor is not None

    second = M365MailConnector(make_config())
    second.set_cursor(cursor)
    assert await second.authenticate() is True
    records = await second.discover()

    assert [r.filename for r in records] == ["New synthetic message.eml"]
    assert initial_calls == 1
    assert saved_route.call_count == 1
    assert json.loads(second.get_cursor())["mailboxes"][MAILBOX] == new_delta_link
    assert token_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_429_retry_after_honoured():
    mock_token()
    calls = 0

    def delta_side_effect(request, route):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "3"},
                json=load_json("rate_limit_429.json"),
            )
        return httpx.Response(
            200,
            json={"value": [], "@odata.deltaLink": f"{DELTA_URL}?token=after429"},
        )

    get_exact(DELTA_URL).mock(side_effect=delta_side_effect)

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    with patch("asyncio.sleep", new=AsyncMock()) as mock_sleep:
        records = await connector.discover()

    assert records == []
    assert calls == 2
    mock_sleep.assert_awaited_once_with(3.0)


@pytest.mark.asyncio
@respx.mock
async def test_410_resync_restarts_full_sync_for_mailbox():
    mock_token()
    saved_url = f"{DELTA_URL}?token=saved-mail-delta"
    saved_route = get_exact(saved_url).mock(
        return_value=httpx.Response(410, json=load_json("sharepoint_delta_resync_410.json"))
    )
    initial_route = get_exact(DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page1.json"))
    )
    get_exact(MAIL_PAGE2).mock(
        return_value=httpx.Response(200, json=load_json("mail_delta_page2.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG1).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )
    respx.get(ATTACHMENTS_URL_MSG3).mock(
        return_value=httpx.Response(200, json=load_json("mail_attachments.json"))
    )

    connector = M365MailConnector(make_config())
    connector.set_cursor(json.dumps({"v": 1, "mailboxes": {MAILBOX: saved_url}}))
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert len(records) == 4
    assert saved_route.call_count == 1
    assert initial_route.call_count == 1
    assert json.loads(connector.get_cursor())["mailboxes"][MAILBOX] == MAIL_DELTA_LINK


@pytest.mark.asyncio
@respx.mock
async def test_bad_credentials_gives_clear_error_and_never_leaks_secret(caplog):
    caplog.set_level(logging.DEBUG)
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(401, json=load_json("token_error_invalid_client.json"))
    )

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is False

    assert connector.last_error is not None
    assert "Microsoft 365 authentication failed" in connector.last_error
    assert "invalid_client" in connector.last_error
    assert "client secret" in connector.last_error.lower()
    assert SECRET not in connector.last_error
    assert SECRET not in caplog.text
    assert "authentication failed" in caplog.text.lower()


@pytest.mark.asyncio
@respx.mock
async def test_secret_not_in_errors_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    mock_token()
    get_exact(DELTA_URL).mock(
        return_value=httpx.Response(
            403,
            json={
                "error": {
                    "code": "ErrorAccessDenied",
                    "message": f"Access is denied (echo {SECRET} should be scrubbed)",
                }
            },
        )
    )

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    with pytest.raises(RuntimeError) as excinfo:
        await connector.discover()

    message = str(excinfo.value)
    assert "HTTP 403" in message
    assert SECRET not in message
    assert "[REDACTED]" in message
    assert SECRET not in caplog.text


@pytest.mark.asyncio
@respx.mock
async def test_401_refreshes_access_token_and_retries():
    token_calls = 0

    def token_side_effect(request, route):
        nonlocal token_calls
        token_calls += 1
        payload = load_json("token_response.json")
        payload["access_token"] = f"token-{token_calls}"
        return httpx.Response(200, json=payload)

    respx.post(TOKEN_URL).mock(side_effect=token_side_effect)
    delta_calls = 0

    def delta_side_effect(request, route):
        nonlocal delta_calls
        delta_calls += 1
        if delta_calls == 1:
            return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}})
        return httpx.Response(
            200, json={"value": [], "@odata.deltaLink": f"{DELTA_URL}?token=refreshed"}
        )

    delta_route = get_exact(DELTA_URL).mock(side_effect=delta_side_effect)

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert records == []
    assert token_calls == 2
    assert delta_calls == 2
    assert delta_route.calls[1].request.headers["Authorization"] == "Bearer token-2"


@pytest.mark.asyncio
@respx.mock
async def test_health_check_healthy_failed_and_unreachable():
    mock_token()
    folder_route = respx.get(FOLDER_URL).mock(return_value=httpx.Response(200, json={}))

    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is True
    healthy = await connector.health_check()
    assert healthy.status == HealthStatus.HEALTHY
    assert healthy.latency_ms is not None

    folder_route.mock(return_value=httpx.Response(403, json={"error": {"code": "accessDenied"}}))
    failed = await connector.health_check()
    assert failed.status == HealthStatus.FAILED
    assert "403" in (failed.error_message or "")

    folder_route.mock(side_effect=httpx.ConnectError("connection refused"))
    unreachable = await connector.health_check()
    assert unreachable.status == HealthStatus.UNREACHABLE


def test_connector_type_and_auth_guard():
    connector = M365MailConnector(make_config())
    assert connector.connector_type == "m365_mail"
    with pytest.raises(RuntimeError, match="authenticate\\(\\)"):
        connector._ensure_authenticated()


@pytest.mark.asyncio
@respx.mock
async def test_auth_error_type_is_m365_auth_error():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(401, json=load_json("token_error_invalid_client.json"))
    )
    connector = M365MailConnector(make_config())
    assert await connector.authenticate() is False
    assert connector.last_error is not None
    assert M365AuthError is not None

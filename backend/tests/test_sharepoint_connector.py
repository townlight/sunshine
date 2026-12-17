"""Tests for the SharePoint connector (Microsoft Graph, app-only) using respx."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

import httpx
import pytest
import respx

from townlight_records.connectors import m365_auth
from townlight_records.connectors.base import HealthStatus
from townlight_records.connectors.m365_auth import (
    M365AuthError,
    M365TokenProvider,
    clear_token_cache,
)
from townlight_records.connectors.sharepoint import SharePointConnector

FIXTURES = Path(__file__).parent / "fixtures" / "m365"


def load_json(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"
SECRET = "synthetic-m365-client-secret-DO-NOT-USE"
SITE_URL = "https://sampleton.sharepoint.com/sites/records"
SITE_ID = (
    "sampleton.sharepoint.com,33333333-3333-3333-3333-333333333333,"
    "44444444-4444-4444-4444-444444444444"
)
DRIVE = "b!SyntheticRecordsDrive0000000000001"
ARCHIVE_DRIVE = "b!SyntheticArchiveDrive0000000000002"

GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_URL = f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
SITE_GRAPH_URL = f"{GRAPH}/sites/sampleton.sharepoint.com:/sites/records"
DRIVES_URL = f"{GRAPH}/sites/{quote(SITE_ID, safe='')}/drives"
INITIAL_DELTA_URL = f"{GRAPH}/drives/{quote(DRIVE, safe='')}/root/delta"
PAGE2_URL = load_json("sharepoint_delta_page1.json")["@odata.nextLink"]
DELTA_LINK = load_json("sharepoint_delta_page2.json")["@odata.deltaLink"]
SAVED_DELTA_URL = f"{INITIAL_DELTA_URL}?token=saved-delta"
CONTENT_URL = (
    f"{GRAPH}/drives/{quote(DRIVE, safe='')}/items/{quote('01ITEM0001MEETING', safe='')}/content"
)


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
        "site_urls": [SITE_URL],
        "library_names": ["Records Library"],
    }
    config.update(overrides)
    return config


def mock_token(route) -> None:
    route.mock(return_value=httpx.Response(200, json=load_json("token_response.json")))


def get_exact(url: str):
    """Register a GET route that matches the full URL including any query string."""
    return respx.get(url__regex=f"^{re.escape(url)}$")


@pytest.mark.asyncio
@respx.mock
async def test_token_fetch_and_caching_shared_by_connectors():
    token_route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=load_json("token_response.json"))
    )
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(return_value=httpx.Response(200, json={"value": []}))

    first = SharePointConnector(make_config())
    assert await first.authenticate() is True
    assert token_route.call_count == 1
    assert await first._tokens.get_token() == "synthetic-access-token"
    assert token_route.call_count == 1

    second = SharePointConnector(make_config())
    assert await second.authenticate() is True
    assert token_route.call_count == 1  # shared cache, same credentials

    await first.discover()
    request = respx.calls[-1].request
    assert request.headers["Authorization"] == "Bearer synthetic-access-token"


@pytest.mark.asyncio
@respx.mock
async def test_token_cache_expires_and_refetches(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(m365_auth, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    calls = 0

    def token_side_effect(request, route):
        nonlocal calls
        calls += 1
        payload = load_json("token_response.json")
        payload["expires_in"] = 3600
        payload["access_token"] = f"token-{calls}"
        return httpx.Response(200, json=payload)

    respx.post(TOKEN_URL).mock(side_effect=token_side_effect)
    provider = M365TokenProvider(TENANT, CLIENT, SECRET)

    assert await provider.get_token() == "token-1"
    assert await provider.get_token() == "token-1"
    assert calls == 1

    clock[0] = 5000.0  # past expiry (1000 + 3600 - 60)
    assert await provider.get_token() == "token-2"
    assert calls == 2


@pytest.mark.asyncio
@respx.mock
async def test_discover_resolves_site_pages_delta_and_skips_deleted_and_folders():
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    get_exact(INITIAL_DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page1.json"))
    )
    get_exact(PAGE2_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page2.json"))
    )

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    records = await connector.discover()

    names = [r.filename for r in records]
    assert names == ["meeting-minutes-2024-05-07.txt", "permit-letter-APP-2024-0142.pdf"]
    assert "draft-notes.txt" not in names  # deleted facet skipped
    assert "Public Records" not in names  # folder facet skipped

    first = records[0]
    assert first.source_path == (
        f"sharepoint://{quote(DRIVE, safe='')}/{quote('01ITEM0001MEETING', safe='')}/"
        f"{quote('meeting-minutes-2024-05-07.txt', safe='')}"
    )
    assert first.file_type == "txt"
    assert first.file_size == 142
    assert first.metadata["drive_id"] == DRIVE
    assert first.metadata["item_id"] == "01ITEM0001MEETING"
    assert first.last_modified is not None

    cursor = connector.get_cursor()
    assert cursor is not None
    parsed_cursor = json.loads(cursor)
    assert parsed_cursor["drives"][DRIVE] == DELTA_LINK


@pytest.mark.asyncio
@respx.mock
async def test_library_names_filter_only_uses_matching_drive():
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    archive_delta = f"{GRAPH}/drives/{quote(ARCHIVE_DRIVE, safe='')}/root/delta"
    archive_route = respx.get(archive_delta).mock(
        return_value=httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": "01ARCHIVEITEM",
                        "name": "archive-index.txt",
                        "size": 10,
                        "file": {},
                    }
                ],
                "@odata.deltaLink": f"{archive_delta}?token=archive-done",
            },
        )
    )

    connector = SharePointConnector(make_config(library_names=["Archive"]))
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert [r.filename for r in records] == ["archive-index.txt"]
    assert archive_route.call_count == 1
    assert not any(str(call.request.url).startswith(INITIAL_DELTA_URL) for call in respx.calls)


@pytest.mark.asyncio
@respx.mock
async def test_folder_path_filter_limits_discovered_files():
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    get_exact(INITIAL_DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page1.json"))
    )
    get_exact(PAGE2_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page2.json"))
    )

    connector = SharePointConnector(make_config(folder_path="/Public Records/Permits/"))
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert [r.filename for r in records] == ["permit-letter-APP-2024-0142.pdf"]


@pytest.mark.asyncio
@respx.mock
async def test_delta_link_saved_and_reused_on_next_sync():
    token_route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=load_json("token_response.json"))
    )
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    initial_calls = 0

    def initial_side_effect(request, route):
        nonlocal initial_calls
        initial_calls += 1
        return httpx.Response(200, json=load_json("sharepoint_delta_page1.json"))

    get_exact(INITIAL_DELTA_URL).mock(side_effect=initial_side_effect)
    get_exact(PAGE2_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page2.json"))
    )
    new_delta_link = f"{INITIAL_DELTA_URL}?token=delta-final-2"
    saved_route = get_exact(DELTA_LINK).mock(
        return_value=httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": "01NEWITEM",
                        "name": "new-agenda.txt",
                        "size": 12,
                        "file": {},
                        "parentReference": {"path": f"/drives/{DRIVE}/root:/Public Records"},
                    }
                ],
                "@odata.deltaLink": new_delta_link,
            },
        )
    )

    first = SharePointConnector(make_config())
    assert await first.authenticate() is True
    first_records = await first.discover()
    assert len(first_records) == 2
    assert initial_calls == 1
    cursor = first.get_cursor()
    assert cursor is not None

    second = SharePointConnector(make_config())
    second.set_cursor(cursor)
    assert await second.authenticate() is True
    records = await second.discover()

    assert [r.filename for r in records] == ["new-agenda.txt"]
    assert initial_calls == 1  # initial delta URL was NOT used again
    assert saved_route.call_count == 1
    assert json.loads(second.get_cursor())["drives"][DRIVE] == new_delta_link
    assert token_route.call_count == 1  # token cache shared across connectors


@pytest.mark.asyncio
@respx.mock
async def test_410_resync_restarts_full_sync_for_drive():
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    saved_route = get_exact(SAVED_DELTA_URL).mock(
        return_value=httpx.Response(410, json=load_json("sharepoint_delta_resync_410.json"))
    )
    initial_route = get_exact(INITIAL_DELTA_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page1.json"))
    )
    get_exact(PAGE2_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_delta_page2.json"))
    )

    connector = SharePointConnector(make_config())
    connector.set_cursor(json.dumps({"v": 1, "drives": {DRIVE: SAVED_DELTA_URL}}))
    assert await connector.authenticate() is True
    records = await connector.discover()

    assert [r.filename for r in records] == [
        "meeting-minutes-2024-05-07.txt",
        "permit-letter-APP-2024-0142.pdf",
    ]
    assert saved_route.call_count == 1
    assert initial_route.call_count == 1
    assert json.loads(connector.get_cursor())["drives"][DRIVE] == DELTA_LINK


@pytest.mark.asyncio
@respx.mock
async def test_410_on_initial_sync_raises_clear_error():
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )
    respx.get(DRIVES_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_drives.json"))
    )
    get_exact(INITIAL_DELTA_URL).mock(
        return_value=httpx.Response(410, json=load_json("sharepoint_delta_resync_410.json"))
    )

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    with pytest.raises(RuntimeError, match="HTTP 410"):
        await connector.discover()


@pytest.mark.asyncio
@respx.mock
async def test_fetch_downloads_file_content():
    mock_token(respx.post(TOKEN_URL))
    content = b"Synthetic meeting minutes: motion to approve minutes carried."
    respx.get(CONTENT_URL).mock(return_value=httpx.Response(200, content=content))

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    source_path = (
        f"sharepoint://{quote(DRIVE, safe='')}/{quote('01ITEM0001MEETING', safe='')}/"
        f"{quote('meeting-minutes-2024-05-07.txt', safe='')}"
    )
    doc = await connector.fetch(source_path)

    assert doc.content == content
    assert doc.filename == "meeting-minutes-2024-05-07.txt"
    assert doc.file_type == "txt"
    assert doc.file_size == len(content)
    assert doc.metadata["item_id"] == "01ITEM0001MEETING"
    assert doc.metadata["drive_id"] == DRIVE


@pytest.mark.asyncio
@respx.mock
async def test_fetch_missing_item_raises_file_not_found():
    mock_token(respx.post(TOKEN_URL))
    missing_url = (
        f"{GRAPH}/drives/{quote(DRIVE, safe='')}/items/{quote('MISSING', safe='')}/content"
    )
    respx.get(missing_url).mock(return_value=httpx.Response(404, json={"error": {}}))

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    source_path = f"sharepoint://{quote(DRIVE, safe='')}/{quote('MISSING', safe='')}/missing.txt"
    with pytest.raises(FileNotFoundError):
        await connector.fetch(source_path)


@pytest.mark.asyncio
@respx.mock
async def test_429_retry_after_honoured():
    mock_token(respx.post(TOKEN_URL))
    calls = 0

    def site_side_effect(request, route):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "2"},
                json=load_json("rate_limit_429.json"),
            )
        return httpx.Response(200, json=load_json("sharepoint_site.json"))

    respx.get(SITE_GRAPH_URL).mock(side_effect=site_side_effect)
    respx.get(DRIVES_URL).mock(return_value=httpx.Response(200, json={"value": []}))

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    with patch("asyncio.sleep", new=AsyncMock()) as mock_sleep:
        records = await connector.discover()

    assert records == []
    assert calls == 2
    mock_sleep.assert_awaited_once_with(2.0)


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
    site_calls = 0

    def site_side_effect(request, route):
        nonlocal site_calls
        site_calls += 1
        if site_calls == 1:
            return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}})
        return httpx.Response(200, json=load_json("sharepoint_site.json"))

    site_route = respx.get(SITE_GRAPH_URL).mock(side_effect=site_side_effect)
    respx.get(DRIVES_URL).mock(return_value=httpx.Response(200, json={"value": []}))

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    await connector.discover()

    assert token_calls == 2
    assert site_calls == 2
    assert site_route.calls[1].request.headers["Authorization"] == "Bearer token-2"


@pytest.mark.asyncio
@respx.mock
async def test_bad_credentials_gives_clear_error_and_never_leaks_secret(caplog):
    caplog.set_level(logging.DEBUG)
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(401, json=load_json("token_error_invalid_client.json"))
    )

    connector = SharePointConnector(make_config())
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
    mock_token(respx.post(TOKEN_URL))
    respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(
            403,
            json={
                "error": {
                    "code": "accessDenied",
                    "message": f"Access denied (echo {SECRET} should be scrubbed)",
                }
            },
        )
    )

    connector = SharePointConnector(make_config())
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
async def test_health_check_healthy_failed_and_unreachable():
    mock_token(respx.post(TOKEN_URL))
    site_route = respx.get(SITE_GRAPH_URL).mock(
        return_value=httpx.Response(200, json=load_json("sharepoint_site.json"))
    )

    connector = SharePointConnector(make_config())
    assert await connector.authenticate() is True
    healthy = await connector.health_check()
    assert healthy.status == HealthStatus.HEALTHY
    assert healthy.latency_ms is not None

    site_route.mock(return_value=httpx.Response(403, json={"error": {"code": "accessDenied"}}))
    failed = await connector.health_check()
    assert failed.status == HealthStatus.FAILED
    assert "403" in (failed.error_message or "")

    site_route.mock(side_effect=httpx.ConnectError("connection refused"))
    unreachable = await connector.health_check()
    assert unreachable.status == HealthStatus.UNREACHABLE


def test_connector_type_and_auth_guard():
    connector = SharePointConnector(make_config())
    assert connector.connector_type == "sharepoint"
    with pytest.raises(RuntimeError, match="authenticate\\(\\)"):
        connector._ensure_authenticated()


@pytest.mark.asyncio
@respx.mock
async def test_token_provider_raises_clear_error_directly():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(401, json=load_json("token_error_invalid_client.json"))
    )
    provider = M365TokenProvider(TENANT, CLIENT, SECRET)
    with pytest.raises(M365AuthError) as excinfo:
        await provider.get_token()
    assert "invalid_client" in str(excinfo.value)
    assert SECRET not in str(excinfo.value)

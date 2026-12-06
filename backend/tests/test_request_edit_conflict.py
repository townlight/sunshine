"""One edit rule for Records requests: a stale save is refused, not applied."""

import asyncio
import uuid

import pytest
import sqlalchemy as sa
from httpx import AsyncClient

from tests.conftest import test_session_maker

CONFLICT_MESSAGE = "This request was changed by someone else. Reload it and try again."


async def _create_request(client: AsyncClient, token: str, dept_id: uuid.UUID) -> str:
    resp = await client.post(
        "/requests/",
        json={
            "requester_name": "Edit Conflict",
            "description": "original description",
            "department_id": str(dept_id),
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _read(client: AsyncClient, token: str, request_id: str) -> dict:
    resp = await client.get(
        f"/requests/{request_id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _patch(
    client: AsyncClient, token: str, request_id: str, body: dict, headers: dict | None = None
):
    return await client.patch(
        f"/requests/{request_id}",
        json=body,
        headers={"Authorization": f"Bearer {token}", **(headers or {})},
    )


@pytest.mark.asyncio
async def test_read_gives_version_one(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    data = await _read(client, admin_token, request_id)
    assert data["version"] == 1


@pytest.mark.asyncio
async def test_save_with_version_one_gives_two(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    resp = await _patch(
        client, admin_token, request_id,
        {"expected_version": 1, "description": "edited once"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 2
    assert resp.json()["description"] == "edited once"


@pytest.mark.asyncio
async def test_second_save_with_old_version_is_refused(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    first = await _patch(
        client, admin_token, request_id,
        {"expected_version": 1, "description": "first writer"},
    )
    assert first.status_code == 200, first.text

    async with test_session_maker() as session:
        audits_before = await session.scalar(
            sa.text(
                "SELECT count(*) FROM audit_log "
                "WHERE resource_type = 'request' AND resource_id = :rid"
            ),
            {"rid": request_id},
        )

    stale = await _patch(
        client, admin_token, request_id,
        {"expected_version": 1, "description": "second writer"},
    )
    assert stale.status_code == 409, stale.text
    assert stale.json() == {
        "detail": {
            "code": "edit_conflict",
            "message": CONFLICT_MESSAGE,
            "current_version": 2,
        }
    }

    # Nothing saved, no audit row for the refused save.
    data = await _read(client, admin_token, request_id)
    assert data["description"] == "first writer"
    assert data["version"] == 2

    async with test_session_maker() as session:
        audits_after = await session.scalar(
            sa.text(
                "SELECT count(*) FROM audit_log "
                "WHERE resource_type = 'request' AND resource_id = :rid"
            ),
            {"rid": request_id},
        )
    assert audits_after == audits_before


@pytest.mark.asyncio
async def test_if_match_header_is_accepted(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    first = await _patch(
        client, admin_token, request_id,
        {"expected_version": 1, "description": "first"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 2

    via_header = await _patch(
        client, admin_token, request_id,
        {"description": "second"},
        headers={"If-Match": "2"},
    )
    assert via_header.status_code == 200, via_header.text
    assert via_header.json()["version"] == 3
    assert via_header.json()["description"] == "second"


@pytest.mark.asyncio
async def test_save_without_version_still_works(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    resp = await _patch(client, admin_token, request_id, {"description": "old client"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["description"] == "old client"
    assert resp.json()["version"] == 2


@pytest.mark.asyncio
async def test_two_simultaneous_saves_exactly_one_wins(
    client: AsyncClient, admin_token: str, dept_a: uuid.UUID, department_read_grant
):
    await department_read_grant(admin_token, dept_a)
    request_id = await _create_request(client, admin_token, dept_a)

    first, second = await asyncio.gather(
        _patch(client, admin_token, request_id, {"expected_version": 1, "description": "writer A"}),
        _patch(client, admin_token, request_id, {"expected_version": 1, "description": "writer B"}),
    )

    codes = sorted([first.status_code, second.status_code])
    assert codes == [200, 409], (first.text, second.text)
    loser = first if first.status_code == 409 else second
    assert loser.json()["detail"]["code"] == "edit_conflict"
    assert loser.json()["detail"]["current_version"] == 2

    data = await _read(client, admin_token, request_id)
    assert data["version"] == 2
    winner = "writer A" if first.status_code == 200 else "writer B"
    assert data["description"] == winner

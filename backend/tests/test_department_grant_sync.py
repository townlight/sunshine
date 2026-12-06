# SPDX-License-Identifier: Apache-2.0
"""The department grant ledger must equal today's Records department access."""

import uuid

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select

from townlight_core.auth.department_scope import active_department_grants
from townlight_records.auth.dependencies import require_department_or_404
from townlight_records.auth.department_grant_sync import (
    sync_all_department_grants,
    sync_user_department_grants,
)
from townlight_records.config import settings
from townlight_records.models.user import User, UserRole
from tests.conftest import _create_test_user, test_session_maker

SCOPE = "records-test"
RECORDED_BY = "synthetic-test-administrator"


def _use_scope(monkeypatch) -> None:
    monkeypatch.setattr(settings, "authority_scope_id", SCOPE)


async def _sync_all() -> int:
    async with test_session_maker() as session:
        count = await sync_all_department_grants(
            session, scope_id=SCOPE, recorded_by=RECORDED_BY
        )
        await session.commit()
        return count


async def _user_by_email(email: str) -> User:
    async with test_session_maker() as session:
        result = await session.execute(select(User).where(User.email == email))
        return result.scalar_one()


async def _make_request(client: AsyncClient, token: str, department_id: uuid.UUID) -> str:
    resp = await client.post(
        "/requests/",
        json={
            "requester_name": "Grant Sync",
            "description": f"request in {department_id}",
            "department_id": str(department_id),
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _can_open(client: AsyncClient, token: str, request_id: str) -> bool:
    resp = await client.get(
        f"/requests/{request_id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code in (200, 404), resp.text
    return resp.status_code == 200


async def _staff_without_department(client: AsyncClient, password: str = "staffpass123") -> tuple[str, str]:
    email = f"staff-null-{uuid.uuid4().hex[:8]}@test.com"
    await _create_test_user(email, password, "Staff Null", UserRole.STAFF)
    login = await client.post("/auth/jwt/login", data={"username": email, "password": password})
    return email, login.json()["access_token"]


async def _me(client: AsyncClient, token: str) -> dict:
    resp = await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _event_count(subject: str) -> int:
    async with test_session_maker() as session:
        result = await session.execute(
            sa.text(
                "SELECT count(*) FROM townlight_core_department_grant_events "
                "WHERE scope_id = :scope AND subject = :subject"
            ),
            {"scope": SCOPE, "subject": subject},
        )
        return result.scalar_one()


@pytest.mark.asyncio
async def test_ledger_matches_records_rule_for_admin_and_staff(
    client: AsyncClient,
    admin_token: str,
    staff_token_dept_a: str,
    staff_token_dept_b: str,
    dept_a: uuid.UUID,
    dept_b: uuid.UUID,
    monkeypatch,
):
    _use_scope(monkeypatch)
    null_email, null_token = await _staff_without_department(client)

    request_a = await _make_request(client, staff_token_dept_a, dept_a)
    request_b = await _make_request(client, staff_token_dept_b, dept_b)

    await _sync_all()

    admin_email = (await _me(client, admin_token))["email"]
    staff_a_email = (await _me(client, staff_token_dept_a))["email"]

    for email, token in (
        (admin_email, admin_token),
        (staff_a_email, staff_token_dept_a),
        (null_email, null_token),
    ):
        user = await _user_by_email(email)
        for department_id, request_id in ((dept_a, request_a), (dept_b, request_b)):
            try:
                require_department_or_404(user, department_id)
                expected = True
            except HTTPException:
                expected = False
            assert await _can_open(client, token, request_id) is expected, (
                f"{email} on {department_id}: ledger and Records rule disagree"
            )


@pytest.mark.asyncio
async def test_sync_twice_adds_no_events(
    client: AsyncClient, staff_token_dept_a: str, dept_a: uuid.UUID, monkeypatch
):
    _use_scope(monkeypatch)
    email = (await _me(client, staff_token_dept_a))["email"]

    first = await _sync_all()
    assert first >= 1
    after_first = await _event_count(email)

    await _sync_all()

    assert await _event_count(email) == after_first


@pytest.mark.asyncio
async def test_new_department_is_open_to_every_admin(
    client: AsyncClient, admin_token: str, monkeypatch
):
    _use_scope(monkeypatch)
    await _sync_all()

    created = await client.post(
        "/departments/",
        json={"name": "Parks", "code": "PARKS"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert created.status_code == 201, created.text
    dept_c = uuid.UUID(created.json()["id"])

    request_c = await _make_request(client, admin_token, dept_c)
    assert await _can_open(client, admin_token, request_c)


@pytest.mark.asyncio
async def test_new_staff_user_gets_only_their_department(
    client: AsyncClient,
    staff_token_dept_a: str,
    staff_token_dept_b: str,
    dept_a: uuid.UUID,
    dept_b: uuid.UUID,
    monkeypatch,
):
    _use_scope(monkeypatch)
    request_a = await _make_request(client, staff_token_dept_a, dept_a)
    request_b = await _make_request(client, staff_token_dept_b, dept_b)

    await _sync_all()

    assert await _can_open(client, staff_token_dept_b, request_b)
    assert not await _can_open(client, staff_token_dept_b, request_a)


@pytest.mark.asyncio
async def test_moving_a_user_between_departments_swaps_their_grants(
    client: AsyncClient,
    admin_token: str,
    staff_token_dept_a: str,
    staff_token_dept_b: str,
    dept_a: uuid.UUID,
    dept_b: uuid.UUID,
    monkeypatch,
):
    _use_scope(monkeypatch)
    request_a = await _make_request(client, staff_token_dept_a, dept_a)
    request_b = await _make_request(client, staff_token_dept_b, dept_b)
    email = (await _me(client, staff_token_dept_a))["email"]

    await _sync_all()
    assert await _can_open(client, staff_token_dept_a, request_a)

    user = await _user_by_email(email)
    moved = await client.patch(
        f"/admin/users/{user.id}",
        json={"department_id": str(dept_b)},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert moved.status_code == 200, moved.text

    assert not await _can_open(client, staff_token_dept_a, request_a)
    assert await _can_open(client, staff_token_dept_a, request_b)

    async with test_session_maker() as session:
        grants = await active_department_grants(session, scope_id=SCOPE, subject=email)
    assert {g.department_id for g in grants if g.action == "grant"} == {dept_b}


@pytest.mark.asyncio
async def test_public_user_gets_no_grant(client: AsyncClient, dept_a: uuid.UUID, monkeypatch):
    _use_scope(monkeypatch)
    email = f"public-{uuid.uuid4().hex[:8]}@test.com"
    password = "publicpass123"
    await _create_test_user(email, password, "Public User", UserRole.PUBLIC)

    async with test_session_maker() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        await sync_user_department_grants(
            session, user, scope_id=SCOPE, recorded_by=RECORDED_BY
        )
        await session.commit()

    assert await _event_count(email) == 0


@pytest.mark.asyncio
async def test_empty_scope_writes_nothing(client: AsyncClient, admin_token: str, monkeypatch):
    monkeypatch.setattr(settings, "authority_scope_id", "")
    async with test_session_maker() as session:
        count = await sync_all_department_grants(
            session, scope_id="", recorded_by=RECORDED_BY
        )
        await session.commit()
    assert count == 0
    async with test_session_maker() as session:
        result = await session.execute(
            sa.text("SELECT count(*) FROM townlight_core_department_grant_events")
        )
        assert result.scalar_one() == 0

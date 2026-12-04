"""P2-S5B: signed audit checkpoint storage and verification."""

from __future__ import annotations

import base64

import pytest
from townlight_core.audit import (
    generate_keypair,
    private_key_to_pem,
    public_key_to_pem,
)

PASSWORD = "checkpoint-test-password"


def _configure_checkpoint_keys(tmp_path, monkeypatch):
    """Write a throwaway encrypted keypair and point settings at it."""

    from townlight_records.config import settings

    private_key, public_key = generate_keypair()
    key_file = tmp_path / "checkpoint_key.pem"
    key_file.write_bytes(private_key_to_pem(private_key, PASSWORD))
    password_file = tmp_path / "checkpoint_key_password"
    password_file.write_text(PASSWORD, encoding="utf-8")
    public_file = tmp_path / "checkpoint_key.pub.pem"
    public_file.write_text(public_key_to_pem(public_key), encoding="ascii")

    monkeypatch.setattr(settings, "audit_checkpoint_key_file", str(key_file))
    monkeypatch.setattr(
        settings, "audit_checkpoint_key_password_file", str(password_file)
    )
    return private_key, public_key, public_file


async def _write_entries(count: int = 3):
    from tests.conftest import test_session_maker
    from townlight_records.audit.logger import write_audit_log

    async with test_session_maker() as session:
        for index in range(count):
            await write_audit_log(
                session=session, action=f"checkpoint_test_{index}", resource_type="test"
            )


@pytest.mark.asyncio
async def test_create_then_verify_passes(client, tmp_path, monkeypatch):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoints import create_checkpoint, verify_latest

    _, public_key, _ = _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(3)

    async with test_session_maker() as session:
        checkpoint = await create_checkpoint(session)
        assert checkpoint.id is not None
        assert checkpoint.entry_count == 3
        assert len(checkpoint.head_hash) == 64
        assert len(checkpoint.key_id) == 16
        assert checkpoint.payload_json["entry_count"] == 3
        assert checkpoint.payload_json["chain_id"] == "records"
        assert checkpoint.payload_json["head_hash"] == checkpoint.head_hash

    async with test_session_maker() as session:
        result = await verify_latest(session, public_key)
        assert result.is_valid is True, result.error_message
        assert result.entries_checked == 3
        assert result.checkpoint_id == checkpoint.id


@pytest.mark.asyncio
async def test_create_and_verify_via_admin_endpoints(
    client, admin_token, tmp_path, monkeypatch
):
    from sqlalchemy import func, select

    from tests.conftest import test_session_maker
    from townlight_records.models.audit import AuditLog

    _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(2)
    headers = {"Authorization": f"Bearer {admin_token}"}

    async with test_session_maker() as session:
        expected_count = await session.scalar(
            select(func.count()).select_from(AuditLog)
        )

    created = await client.post("/audit/checkpoints", headers=headers)
    assert created.status_code == 201
    body = created.json()
    assert body["entry_count"] == expected_count

    listed = await client.get("/audit/checkpoints", headers=headers)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [body["id"]]

    verified = await client.post("/audit/checkpoints/verify", headers=headers)
    assert verified.status_code == 200
    assert verified.json()["is_valid"] is True
    assert verified.json()["checkpoint_id"] == body["id"]


@pytest.mark.asyncio
async def test_changed_audit_row_fails(client, tmp_path, monkeypatch):
    from sqlalchemy import select, update

    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoints import create_checkpoint, verify_latest
    from townlight_records.models.audit import AuditLog

    _, public_key, _ = _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(3)

    async with test_session_maker() as session:
        await create_checkpoint(session)

    async with test_session_maker() as session:
        row = await session.scalar(
            select(AuditLog).order_by(AuditLog.id.asc()).limit(1)
        )
        await session.execute(
            update(AuditLog)
            .where(AuditLog.id == row.id)
            .values(details={"tampered": True})
        )
        await session.commit()

    async with test_session_maker() as session:
        result = await verify_latest(session, public_key)
        assert result.is_valid is False
        assert "audit chain verification failed" in result.error_message


@pytest.mark.asyncio
async def test_changed_checkpoint_fails(client, tmp_path, monkeypatch):
    from sqlalchemy import update

    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoints import create_checkpoint, verify_latest
    from townlight_records.models.audit import AuditCheckpoint

    _, public_key, _ = _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(2)

    async with test_session_maker() as session:
        checkpoint = await create_checkpoint(session)

    async with test_session_maker() as session:
        await session.execute(
            update(AuditCheckpoint)
            .where(AuditCheckpoint.id == checkpoint.id)
            .values(signature=base64.b64encode(b"\x00" * 64).decode("ascii"))
        )
        await session.commit()

    async with test_session_maker() as session:
        result = await verify_latest(session, public_key)
        assert result.is_valid is False
        assert "does not verify" in result.error_message


@pytest.mark.asyncio
async def test_wrong_public_key_fails(client, tmp_path, monkeypatch):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoints import create_checkpoint, verify_latest

    _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(2)
    _, other_public_key = generate_keypair()

    async with test_session_maker() as session:
        await create_checkpoint(session)

    async with test_session_maker() as session:
        result = await verify_latest(session, other_public_key)
        assert result.is_valid is False
        assert "does not verify" in result.error_message


@pytest.mark.asyncio
async def test_non_admin_is_refused(client, staff_token, tmp_path, monkeypatch):
    _configure_checkpoint_keys(tmp_path, monkeypatch)
    headers = {"Authorization": f"Bearer {staff_token}"}

    assert (
        await client.post("/audit/checkpoints", headers=headers)
    ).status_code == 403
    assert (await client.get("/audit/checkpoints", headers=headers)).status_code == 403
    assert (
        await client.post("/audit/checkpoints/verify", headers=headers)
    ).status_code == 403


@pytest.mark.asyncio
async def test_create_without_key_settings_gives_clear_error(
    client, admin_token, monkeypatch
):
    from townlight_records.config import settings

    monkeypatch.setattr(settings, "audit_checkpoint_key_file", "")
    monkeypatch.setattr(settings, "audit_checkpoint_key_password_file", "")

    response = await client.post(
        "/audit/checkpoints",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 503
    assert "AUDIT_CHECKPOINT_KEY_FILE is not set" in response.json()["detail"]

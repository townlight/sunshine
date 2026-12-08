"""P2-S5D: scheduled signed audit checkpoints."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from townlight_core.audit import (
    generate_keypair,
    private_key_to_pem,
    public_key_to_pem,
)

PASSWORD = "checkpoint-schedule-test-password"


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
    monkeypatch.setattr(settings, "audit_checkpoint_interval_hours", 24)
    return private_key, public_key, public_file


async def _write_entries(count: int = 3):
    from tests.conftest import test_session_maker
    from townlight_records.audit.logger import write_audit_log

    async with test_session_maker() as session:
        for index in range(count):
            await write_audit_log(
                session=session,
                action=f"checkpoint_schedule_test_{index}",
                resource_type="test",
            )


async def _checkpoint_count() -> int:
    from tests.conftest import test_session_maker
    from townlight_records.models.audit import AuditCheckpoint

    async with test_session_maker() as session:
        return int(
            await session.scalar(select(func.count()).select_from(AuditCheckpoint))
            or 0
        )


@pytest.mark.asyncio
async def test_due_with_new_entries_creates_one_verifiable_checkpoint(
    client, tmp_path, monkeypatch
):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoint_schedule import run_once
    from townlight_records.audit.checkpoints import verify_latest

    _, public_key, _ = _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(3)

    async with test_session_maker() as session:
        result = await run_once(session, datetime.now(UTC))

    assert result.created is True
    assert result.checkpoint_id is not None
    assert await _checkpoint_count() == 1

    async with test_session_maker() as session:
        verified = await verify_latest(session, public_key)
    assert verified.is_valid is True, verified.error_message
    assert verified.checkpoint_id == result.checkpoint_id


@pytest.mark.asyncio
async def test_not_due_does_nothing(client, tmp_path, monkeypatch):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoint_schedule import run_once
    from townlight_records.audit.checkpoints import create_checkpoint

    _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(2)

    async with test_session_maker() as session:
        first = await create_checkpoint(session)

    # The chain grows after the checkpoint, so a checkpoint is due by content...
    await _write_entries(1)

    async with test_session_maker() as session:
        # ...but one hour later is still inside the 24-hour interval.
        result = await run_once(session, datetime.now(UTC) + timedelta(hours=1))

    assert result.created is False
    assert "not older than the interval" in result.reason
    assert await _checkpoint_count() == 1
    assert first.id is not None


@pytest.mark.asyncio
async def test_no_new_entries_does_nothing(client, tmp_path, monkeypatch):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoint_schedule import run_once
    from townlight_records.audit.checkpoints import create_checkpoint

    _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(2)

    async with test_session_maker() as session:
        await create_checkpoint(session)

    async with test_session_maker() as session:
        # Well past the interval, but the chain has not grown.
        result = await run_once(session, datetime.now(UTC) + timedelta(hours=48))

    assert result.created is False
    assert "no audit entries newer" in result.reason
    assert await _checkpoint_count() == 1


@pytest.mark.asyncio
async def test_no_key_settings_does_nothing_and_does_not_raise(
    client, tmp_path, monkeypatch
):
    from townlight_records.audit.checkpoint_schedule import run_once
    from townlight_records.config import settings
    from tests.conftest import test_session_maker

    monkeypatch.setattr(settings, "audit_checkpoint_key_file", "")
    monkeypatch.setattr(settings, "audit_checkpoint_key_password_file", "")
    monkeypatch.setattr(settings, "audit_checkpoint_interval_hours", 24)
    await _write_entries(2)

    async with test_session_maker() as session:
        result = await run_once(session, datetime.now(UTC))

    assert result.created is False
    assert "key settings are not configured" in result.reason
    assert await _checkpoint_count() == 0


@pytest.mark.asyncio
async def test_interval_zero_does_not_start_the_loop(client, monkeypatch):
    from townlight_records.audit.checkpoint_schedule import (
        start_checkpoint_schedule,
        stop_checkpoint_schedule,
    )
    from townlight_records.config import settings

    monkeypatch.setattr(settings, "audit_checkpoint_interval_hours", 0)

    task = await start_checkpoint_schedule()
    assert task is None
    await stop_checkpoint_schedule(task)


@pytest.mark.asyncio
async def test_concurrent_runs_make_one_checkpoint(client, tmp_path, monkeypatch):
    from tests.conftest import test_session_maker
    from townlight_records.audit.checkpoint_schedule import run_once

    _configure_checkpoint_keys(tmp_path, monkeypatch)
    await _write_entries(3)
    now = datetime.now(UTC)

    async def _run() -> bool:
        async with test_session_maker() as session:
            return (await run_once(session, now)).created

    first, second = await asyncio.gather(_run(), _run())

    assert [first, second].count(True) == 1
    assert await _checkpoint_count() == 1

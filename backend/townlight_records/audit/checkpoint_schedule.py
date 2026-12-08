"""Scheduled signed audit checkpoints (P2-S5D).

Records signs a checkpoint of its audit hash chain on a fixed cadence when the
checkpoint signing key is configured, with no staff action. ``run_once`` is the
single decision point: it creates at most one checkpoint per call, and only
when the keys are set, the chain has entries newer than the newest checkpoint,
and that checkpoint is older than ``AUDIT_CHECKPOINT_INTERVAL_HOURS``.

Concurrent service processes are kept from making two checkpoints for the same
moment by a transaction-level PostgreSQL advisory lock. The second process
tries the lock, does not get it, and skips.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.audit.checkpoints import create_checkpoint
from townlight_records.config import settings
from townlight_records.models.audit import AuditCheckpoint, AuditLog

logger = logging.getLogger(__name__)

# Fixed database-local lock key for the scheduled checkpoint decision. Distinct
# from the audit chain write lock (``_AUDIT_CHAIN_LOCK``) so the two do not
# interleave; the checkpoint's own chain lock is taken inside
# ``create_checkpoint`` while this one is still held.
CHECKPOINT_SCHEDULE_LOCK = 0x544C4155444350  # "TLAUDCP"

# How often the loop re-evaluates whether a checkpoint is due. The actual
# cadence is ``AUDIT_CHECKPOINT_INTERVAL_HOURS``; this is only the poll period.
CHECK_INTERVAL_SECONDS = 15 * 60


@dataclass(frozen=True)
class ScheduleRunResult:
    """Outcome of one scheduled-checkpoint decision."""

    created: bool
    reason: str
    checkpoint_id: int | None = None


def _dialect_name(session: AsyncSession) -> str:
    bind = session.bind if session.bind is not None else session.get_bind()
    return bind.dialect.name


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def run_once(
    session: AsyncSession, now: datetime | None = None
) -> ScheduleRunResult:
    """Create a checkpoint when it is due; otherwise return why it is not.

    Never raises for the ordinary "nothing to do" cases (keys absent, interval
    disabled, chain unchanged, checkpoint still fresh).
    """

    now = now if now is not None else datetime.now(UTC)

    if settings.audit_checkpoint_interval_hours <= 0:
        return ScheduleRunResult(False, "checkpoint interval is disabled")

    if not (
        settings.audit_checkpoint_key_file
        and settings.audit_checkpoint_key_password_file
    ):
        return ScheduleRunResult(False, "checkpoint key settings are not configured")

    # Serialise the decision across service processes. The lock is
    # transaction-scoped and is released when ``create_checkpoint`` commits or
    # when this session is rolled back below.
    if _dialect_name(session) == "postgresql":
        acquired = await session.scalar(
            select(func.pg_try_advisory_xact_lock(CHECKPOINT_SCHEDULE_LOCK))
        )
        if not acquired:
            return ScheduleRunResult(
                False, "another process holds the checkpoint schedule lock"
            )
    # SQLite has no advisory locks and has no concurrent service processes in
    # the test suite, so the decision runs unserialised there.

    latest = await session.scalar(
        select(AuditCheckpoint).order_by(AuditCheckpoint.id.desc()).limit(1)
    )
    entry_count = int(
        await session.scalar(select(func.count()).select_from(AuditLog)) or 0
    )

    if entry_count == 0:
        await session.rollback()
        return ScheduleRunResult(False, "audit log has no entries")

    if latest is not None:
        if entry_count <= latest.entry_count:
            await session.rollback()
            return ScheduleRunResult(
                False, "no audit entries newer than the newest checkpoint"
            )
        interval = timedelta(hours=settings.audit_checkpoint_interval_hours)
        if now - _as_utc(latest.created_at) < interval:
            await session.rollback()
            return ScheduleRunResult(
                False, "newest checkpoint is not older than the interval"
            )

    checkpoint = await create_checkpoint(session)
    return ScheduleRunResult(True, "", checkpoint.id)


async def _checkpoint_loop(
    session_factory: Callable[[], AsyncSession],
    *,
    check_interval_seconds: float = CHECK_INTERVAL_SECONDS,
) -> None:
    while True:
        try:
            async with session_factory() as session:
                result = await run_once(session)
            if result.created:
                logger.info(
                    "Created scheduled audit checkpoint %s", result.checkpoint_id
                )
            else:
                logger.debug("Scheduled audit checkpoint skipped: %s", result.reason)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one failed run must not stop the loop
            logger.exception("Scheduled audit checkpoint run failed; will retry")
        await asyncio.sleep(check_interval_seconds)


async def start_checkpoint_schedule(
    session_factory: Callable[[], AsyncSession] | None = None,
) -> asyncio.Task | None:
    """Start the background checkpoint loop, or return None when disabled."""

    if settings.audit_checkpoint_interval_hours <= 0:
        logger.info("Scheduled audit checkpoints are disabled (interval is 0)")
        return None

    if session_factory is None:
        from townlight_records.database import async_session_maker

        session_factory = async_session_maker

    return asyncio.create_task(
        _checkpoint_loop(session_factory), name="audit-checkpoint-schedule"
    )


async def stop_checkpoint_schedule(task: asyncio.Task | None) -> None:
    """Cancel the background loop and wait for it to finish."""

    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


__all__ = [
    "CHECKPOINT_SCHEDULE_LOCK",
    "CHECK_INTERVAL_SECONDS",
    "ScheduleRunResult",
    "run_once",
    "start_checkpoint_schedule",
    "stop_checkpoint_schedule",
]

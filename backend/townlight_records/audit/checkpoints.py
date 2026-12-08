"""Signed audit checkpoints for the Records audit hash chain.

A checkpoint states that, at a given time, the Records ``audit_log`` chain
contained ``entry_count`` entries and ended in ``head_hash``. It is signed with
an Ed25519 key from ``AUDIT_CHECKPOINT_KEY_FILE`` (an encrypted private PEM),
and verified against the matching public key and the live chain.

The payload follows Townlight Core's ``make_checkpoint`` shape. Records stores
persisted audit rows rather than Core ``AuditEvent`` objects, so the dict is
built here and signed with Core's ``sign_checkpoint``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from townlight_core.audit import (
    CHECKPOINT_FORMAT,
    ZERO_HASH,
    CheckpointVerificationError,
    SignedCheckpoint,
    private_key_from_pem,
    sign_checkpoint,
    verify_checkpoint,
)

from townlight_records.audit.logger import (
    _AUDIT_CHAIN_LOCK,
    get_last_hash,
    verify_chain,
)
from townlight_records.config import settings
from townlight_records.models.audit import AuditCheckpoint, AuditLog

# Scope recorded in the signed payload, matching the Core chain scope naming.
CHECKPOINT_SCOPE = "records"


class CheckpointError(RuntimeError):
    """Raised when a checkpoint cannot be created or verified."""


class CheckpointNotConfiguredError(CheckpointError):
    """Raised when the checkpoint signing key settings are absent."""


def _read_secret_file(path_value: str, setting_name: str) -> str:
    if not path_value:
        raise CheckpointNotConfiguredError(
            f"{setting_name} is not set. Configure an encrypted Ed25519 private "
            "PEM and password file before creating audit checkpoints."
        )
    path = Path(path_value)
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise CheckpointError(
            f"{setting_name} points to an unreadable file: {path}"
        ) from exc
    if not value:
        raise CheckpointError(f"{setting_name} points to an empty file: {path}")
    return value


def load_private_key() -> Ed25519PrivateKey:
    """Load the encrypted checkpoint private key from configured settings."""

    pem = _read_secret_file(
        settings.audit_checkpoint_key_file, "AUDIT_CHECKPOINT_KEY_FILE"
    )
    password = _read_secret_file(
        settings.audit_checkpoint_key_password_file,
        "AUDIT_CHECKPOINT_KEY_PASSWORD_FILE",
    )
    try:
        return private_key_from_pem(pem, password)
    except (ValueError, TypeError) as exc:
        raise CheckpointError(
            "AUDIT_CHECKPOINT_KEY_FILE is not a valid encrypted Ed25519 private PEM "
            "for AUDIT_CHECKPOINT_KEY_PASSWORD_FILE"
        ) from exc


def load_public_key() -> Ed25519PublicKey:
    """Derive the checkpoint public key from the configured private key."""

    return load_private_key().public_key()


async def create_checkpoint(session: AsyncSession) -> AuditCheckpoint:
    """Sign the current chain head and append a checkpoint row."""

    # Fail before touching the database when signing is not configured.
    private_key = load_private_key()

    # The same advisory lock that serialises audit writers keeps entry_count
    # and head_hash consistent with the committed chain.
    await session.execute(select(func.pg_advisory_xact_lock(_AUDIT_CHAIN_LOCK)))
    head_hash = await get_last_hash(session)
    entry_count = int(
        await session.scalar(select(func.count()).select_from(AuditLog)) or 0
    )

    created_at = datetime.now(UTC)
    payload = {
        "format": CHECKPOINT_FORMAT,
        "chain_id": CHECKPOINT_SCOPE,
        "entry_count": entry_count,
        "head_hash": head_hash,
        "created_at": created_at.isoformat().replace("+00:00", "Z"),
    }
    signed = sign_checkpoint(payload, private_key)

    checkpoint = AuditCheckpoint(
        created_at=created_at,
        entry_count=entry_count,
        head_hash=head_hash,
        key_id=signed.key_id,
        signature=signed.signature,
        payload_json=signed.payload,
    )
    session.add(checkpoint)
    await session.commit()
    await session.refresh(checkpoint)
    return checkpoint


async def list_checkpoints(
    session: AsyncSession, *, limit: int = 50
) -> list[AuditCheckpoint]:
    """Return checkpoints newest first."""

    result = await session.execute(
        select(AuditCheckpoint).order_by(AuditCheckpoint.id.desc()).limit(limit)
    )
    return list(result.scalars().all())


@dataclass(frozen=True)
class CheckpointVerification:
    is_valid: bool
    entries_checked: int
    checkpoint_id: int | None
    error_message: str = ""


async def _chain_head_at(session: AsyncSession, entry_count: int) -> str:
    if entry_count == 0:
        return ZERO_HASH
    head = await session.scalar(
        select(AuditLog.entry_hash)
        .order_by(AuditLog.id.asc())
        .offset(entry_count - 1)
        .limit(1)
    )
    if head is None:
        raise CheckpointError(
            f"chain has fewer than {entry_count} entries covered by the checkpoint"
        )
    return head


async def verify_latest(
    session: AsyncSession, public_key: Ed25519PublicKey
) -> CheckpointVerification:
    """Verify the audit chain and the newest stored checkpoint against it."""

    chain_ok, entries_checked, chain_error = await verify_chain(session)
    if not chain_ok:
        return CheckpointVerification(
            False,
            entries_checked,
            None,
            f"audit chain verification failed: {chain_error}",
        )

    checkpoint = await session.scalar(
        select(AuditCheckpoint).order_by(AuditCheckpoint.id.desc()).limit(1)
    )
    if checkpoint is None:
        return CheckpointVerification(
            False, entries_checked, None, "no audit checkpoint has been stored"
        )

    try:
        signed = SignedCheckpoint(
            payload=checkpoint.payload_json,
            key_id=checkpoint.key_id,
            signature=checkpoint.signature,
        )
        verify_checkpoint(signed, public_key)
    except (CheckpointVerificationError, ValueError, TypeError) as exc:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            f"checkpoint {checkpoint.id} does not verify: {exc}",
        )

    payload = signed.payload
    if payload.get("chain_id") != CHECKPOINT_SCOPE:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            f"checkpoint scope {payload.get('chain_id')!r} is not {CHECKPOINT_SCOPE!r}",
        )
    if payload.get("entry_count") != checkpoint.entry_count:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            "stored entry_count does not match the signed payload",
        )
    if payload.get("head_hash") != checkpoint.head_hash:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            "stored head_hash does not match the signed payload",
        )
    if checkpoint.entry_count > entries_checked:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            f"chain has {entries_checked} entries but checkpoint covers "
            f"{checkpoint.entry_count}",
        )

    try:
        actual_head = await _chain_head_at(session, checkpoint.entry_count)
    except CheckpointError as exc:
        return CheckpointVerification(
            False, entries_checked, checkpoint.id, str(exc)
        )

    if actual_head != checkpoint.head_hash:
        return CheckpointVerification(
            False,
            entries_checked,
            checkpoint.id,
            f"chain head {actual_head!r} does not match checkpoint "
            f"{checkpoint.head_hash!r}",
        )

    return CheckpointVerification(True, entries_checked, checkpoint.id, "")


__all__ = [
    "CHECKPOINT_SCOPE",
    "CheckpointError",
    "CheckpointNotConfiguredError",
    "CheckpointVerification",
    "create_checkpoint",
    "list_checkpoints",
    "load_private_key",
    "load_public_key",
    "verify_latest",
]

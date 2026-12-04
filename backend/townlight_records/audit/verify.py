"""Verify the Records audit hash chain and its newest signed checkpoint.

Usage::

    python -m townlight_records.audit.verify --public-key checkpoint.pub.pem
    python -m townlight_records.audit.verify  # uses the configured key

Exit status is 0 when the chain and the newest checkpoint verify, 1 when
verification fails, and 2 when the command cannot run (bad key, no
configuration, database unreachable).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from townlight_core.audit import public_key_from_pem

from townlight_records.audit.checkpoints import (
    CheckpointError,
    load_public_key,
    verify_latest,
)
from townlight_records.config import settings


def _load_public_key(public_key_path: str | None):
    if public_key_path:
        try:
            return public_key_from_pem(Path(public_key_path).read_text(encoding="ascii"))
        except OSError as exc:
            raise CheckpointError(
                f"cannot read public key file: {public_key_path}"
            ) from exc
        except (TypeError, ValueError) as exc:
            raise CheckpointError(
                f"public key file is not an Ed25519 public PEM: {public_key_path}"
            ) from exc
    return load_public_key()


async def _run(public_key_path: str | None, database_url: str | None):
    engine = create_async_engine(database_url or settings.database_url)
    try:
        session_maker = async_sessionmaker(engine, class_=AsyncSession)
        async with session_maker() as session:
            public_key = _load_public_key(public_key_path)
            return await verify_latest(session, public_key)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m townlight_records.audit.verify",
        description="Verify the audit hash chain and its newest signed checkpoint.",
    )
    parser.add_argument(
        "--public-key",
        help=(
            "Path to an Ed25519 public key PEM. Defaults to the key derived from "
            "AUDIT_CHECKPOINT_KEY_FILE."
        ),
    )
    parser.add_argument(
        "--database-url",
        help="Database URL. Defaults to DATABASE_URL / settings.",
    )
    args = parser.parse_args(argv)

    try:
        result = asyncio.run(_run(args.public_key, args.database_url))
    except CheckpointError as exc:
        print(f"audit verify: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI reports any startup failure
        print(f"audit verify: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if result.is_valid:
        print(
            "audit verify: OK "
            f"({result.entries_checked} entries checked, "
            f"checkpoint {result.checkpoint_id} verified)"
        )
        return 0

    print(f"audit verify: FAILED: {result.error_message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

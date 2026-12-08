# SPDX-License-Identifier: Apache-2.0
"""Keep Core's department grant ledger equal to Records' current department access.

Today Records decides department access from ``users.department_id``
(:func:`townlight_records.auth.dependencies.require_department_scope`): an admin
sees every department, every other staff member sees only their own assigned
department, and a user with no department sees none. This module writes the same
answer into the persisted Core grant ledger so the ledger can be used without
anyone gaining or losing access.

The ledger is the only source ``townlight_records.auth.department_authority``
trusts, so every department access change must be followed by a sync in the same
transaction. Syncing is idempotent: a repeat run appends no new events.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_core.auth.department_scope import (
    active_department_grants,
    record_department_grant,
    revoke_department_grant,
)
from townlight_records.models.departments import Department
from townlight_records.models.user import User, UserRole

logger = logging.getLogger(__name__)


async def expected_departments(session: AsyncSession, user: User) -> set[uuid.UUID]:
    """Departments this user may read under today's Records rule, read from the database.

    Admin: every department. Public users hold no department authority. Every other
    staff role: exactly their assigned department (none when unassigned).
    """

    if user.role == UserRole.PUBLIC:
        return set()
    if user.role == UserRole.ADMIN:
        result = await session.execute(select(Department.id))
        return {row[0] for row in result.all()}
    if user.department_id is None:
        return set()
    return {user.department_id}


async def sync_user_department_grants(
    session: AsyncSession,
    user: User,
    *,
    scope_id: str,
    recorded_by: str,
) -> None:
    """Make this user's active Core grants exactly match their expected departments.

    Grants every expected department without a matching active grant (roles
    ``[user.role]``, refreshed when the stored role changed) and revokes every active
    grant for a department the user is no longer expected to read. The caller commits.
    """

    if not (scope_id or "").strip():
        logger.warning(
            "department grant sync skipped for %s: authority_scope_id is not configured",
            user.id,
        )
        return

    expected = await expected_departments(session, user)
    granted_roles = {user.role.value}
    active = await active_department_grants(session, scope_id=scope_id, subject=user.email)
    active_grants = {g.department_id: g for g in active if g.action == "grant"}

    for department_id in sorted(expected, key=str):
        current = active_grants.get(department_id)
        if current is not None and set(current.roles) == granted_roles:
            continue
        await record_department_grant(
            session,
            scope_id=scope_id,
            subject=user.email,
            department_id=department_id,
            roles=[user.role.value],
            recorded_by=recorded_by,
        )

    for department_id in sorted(active_grants, key=str):
        if department_id in expected:
            continue
        await revoke_department_grant(
            session,
            scope_id=scope_id,
            subject=user.email,
            department_id=department_id,
            recorded_by=recorded_by,
        )


async def sync_all_department_grants(
    session: AsyncSession,
    *,
    scope_id: str,
    recorded_by: str,
) -> int:
    """Sync every user, returning how many users were synced. Used once at upgrade."""

    if not (scope_id or "").strip():
        logger.warning("department grant sync skipped: authority_scope_id is not configured")
        return 0

    result = await session.execute(select(User).order_by(User.created_at))
    users = list(result.scalars().all())
    for user in users:
        await sync_user_department_grants(
            session, user, scope_id=scope_id, recorded_by=recorded_by
        )
    return len(users)

"""Startup catalog load must survive an API restart.

The Records lifespan calls ``load_catalog`` on every startup against the
already-populated database. On a linguistic collation (e.g. en_US.utf8 in CI),
the second load must be an exact-repeat no-op returning 0, not a catalog
version mismatch.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from townlight_records.catalog.loader import load_catalog
from townlight_records.models.connectors import SystemCatalog


@pytest.mark.asyncio
async def test_load_catalog_survives_restart(db_session_factory):
    # First startup: empty database, catalog rows inserted.
    async with db_session_factory() as session:
        inserted = await load_catalog(session)
    assert inserted > 0

    # Second startup: fresh session, same database, must verify and return 0.
    async with db_session_factory() as session:
        reloaded = await load_catalog(session)
    assert reloaded == 0

    # Row count is unchanged after the repeat load.
    async with db_session_factory() as session:
        count = (
            await session.execute(select(func.count()).select_from(SystemCatalog))
        ).scalar_one()
    assert count == inserted

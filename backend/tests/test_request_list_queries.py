"""P2-S1O: GET /requests/ loads a whole page's documents in one query.

Before this change ``list_requests`` called ``validate_request`` per row, and
each call ran its own ``request_documents`` query (52 statements for a
50-row page). These tests pin the batched behaviour and the unchanged
failure semantics.
"""
import uuid

import pytest
import sqlalchemy as sa
from httpx import AsyncClient
from sqlalchemy import event

import tests.conftest as conftest


async def _create_admin(client: AsyncClient) -> tuple[str, uuid.UUID]:
    """Create an admin user directly, return (token, user_id)."""
    from tests.conftest import _create_test_user, test_session_maker
    from townlight_records.models.user import User, UserRole

    email = f"list-admin-{uuid.uuid4().hex[:8]}@test.com"
    password = "adminpass123"
    await _create_test_user(email, password, "List Admin", UserRole.ADMIN)
    async with test_session_maker() as session:
        user_id = (await session.execute(
            sa.select(User.id).where(User.email == email)
        )).scalar_one()
    login = await client.post(
        "/auth/jwt/login", data={"username": email, "password": password}
    )
    return login.json()["access_token"], user_id


async def _seed_requests(
    *, count: int, user_id: uuid.UUID, dept_id: uuid.UUID,
    failing_index: int | None = None,
) -> None:
    """Seed ``count`` requests, each with one attached document.

    The document at ``failing_index`` carries Inspections provenance so the
    no-provider test session makes validation fail with the usual 503.
    """
    from tests.conftest import test_session_maker
    from townlight_records.models.document import DataSource, Document, SourceType
    from townlight_records.models.request import RecordsRequest, RequestDocument

    async with test_session_maker() as session:
        source = DataSource(
            name=f"List Src {uuid.uuid4().hex[:8]}",
            source_type=SourceType.MANUAL_DROP,
            connection_config={},
            created_by=user_id,
        )
        session.add(source)
        await session.flush()
        for i in range(count):
            req = RecordsRequest(
                requester_name=f"Requester {i}",
                description=f"List query probe {i}",
                department_id=dept_id,
                created_by=user_id,
            )
            session.add(req)
            await session.flush()
            metadata = None
            if i == failing_index:
                metadata = {
                    "inspections_source": {"source_id": "missing", "sha256": "0" * 64}
                }
            doc = Document(
                source_id=source.id,
                source_path=f"/list-probe/{i}.pdf",
                filename=f"list-probe-{i}.pdf",
                file_type="pdf",
                file_hash=uuid.uuid4().hex,
                file_size=1,
                department_id=dept_id,
                metadata_=metadata,
            )
            session.add(doc)
            await session.flush()
            session.add(RequestDocument(
                request_id=req.id, document_id=doc.id, attached_by=user_id,
            ))
        await session.commit()


@pytest.mark.asyncio
async def test_request_list_loads_page_documents_in_one_query(
    client: AsyncClient, dept_a: uuid.UUID
):
    """A 20-row page runs exactly one request_documents query, not one per row."""
    token, user_id = await _create_admin(client)
    await _seed_requests(count=20, user_id=user_id, dept_id=dept_a)

    statements: list[str] = []

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    sync_engine = conftest._test_engine.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _before_cursor_execute)
    try:
        resp = await client.get(
            "/requests/?limit=50", headers={"Authorization": f"Bearer {token}"}
        )
    finally:
        event.remove(sync_engine, "before_cursor_execute", _before_cursor_execute)

    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == 20

    document_queries = [s for s in statements if "request_documents" in s.lower()]
    assert len(document_queries) == 1, (
        f"expected one request_documents query, got {len(document_queries)}:\n"
        + "\n".join(document_queries)
    )


@pytest.mark.asyncio
async def test_request_list_still_fails_on_invalid_document(
    client: AsyncClient, dept_a: uuid.UUID
):
    """A page containing an evidence-invalid document still returns the same 503."""
    token, user_id = await _create_admin(client)
    await _seed_requests(
        count=3, user_id=user_id, dept_id=dept_a, failing_index=1,
    )

    resp = await client.get(
        "/requests/?limit=50", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"] == (
        "Inspections evidence unavailable or restricted; "
        "no cached release permitted."
    )

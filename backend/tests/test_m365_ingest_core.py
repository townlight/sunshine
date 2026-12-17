"""Files from Microsoft 365 sources must save through Townlight Core's pipeline.

Core's ingest_file loads the parent DataSource through Core's own model. Before
Core learned the sharepoint and m365_mail source types, that load raised
LookupError and ingest_file_from_bytes swallowed it, so every file from these
sources was silently dropped. This test uses the real test database.
"""

import uuid

import pytest
from sqlalchemy import text

from tests.conftest import build_data_source
from townlight_records.ingestion.tasks import ingest_file_from_bytes
from townlight_records.models.document import SourceType


@pytest.mark.asyncio
@pytest.mark.parametrize("source_type", [SourceType.SHAREPOINT, SourceType.M365_MAIL])
async def test_m365_file_ingests_through_core(db_session, source_type, monkeypatch):
    # No embedding model in tests: return fixed 768-dimension vectors.
    async def fake_embed_batch(texts, model=None):
        return [[0.0] * 768 for _ in texts]

    monkeypatch.setattr("townlight_core.ingest.pipeline.embed_batch", fake_embed_batch)
    user_id = (await db_session.execute(text("SELECT id FROM users LIMIT 1"))).scalar_one()
    source_id = uuid.uuid4()
    await build_data_source(
        db_session,
        id=source_id,
        name=f"m365-{source_type.value}-{source_id.hex[:8]}",
        source_type=source_type,
        connection_config={},
        is_active=True,
        created_by=user_id,
    )
    await db_session.commit()

    doc = await ingest_file_from_bytes(
        session=db_session,
        content=b"Select Board minutes, January 6. The board approved the warrant.",
        filename="minutes-2026-01-06.txt",
        file_type="txt",
        source_id=source_id,
        source_path=f"{source_type.value}/minutes-2026-01-06.txt",
    )

    assert doc is not None, "ingest_file_from_bytes returned None (the ingest raised)"
    assert doc.source_id == source_id
    assert doc.connector_type == source_type.value

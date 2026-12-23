"""Fetch the few town records that name the same codes and addresses as the requests."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.document import Document, DocumentChunk
from townlight_records.request_pile.links import Link, learn_links, named_things
from townlight_records.request_pile.reading import RequestText

MOST_PARTS = 20_000


# Each value is one phrase. The records table keeps a word index (migration 004), so the
# database does not read every record. PostgreSQL itself builds and escapes each phrase.
_HAS_ONE = text("""
    document_chunks.content_tsvector @@ (
        SELECT string_agg('(' || phrase::text || ')', ' | ')::tsquery
        FROM (SELECT phraseto_tsquery('english', value) AS phrase
              FROM unnest(CAST(:wanted AS text[])) AS value) AS phrases
        WHERE numnode(phrase) > 0)
""")


async def _parts_with(session: AsyncSession, words: Iterable[str]) -> dict | None:
    """Parts of town records that hold one of the words, as (name, text).

    A record of one department gets no name: it can stop a link, and never makes one.
    """
    wanted = sorted({word.strip() for word in words if word.strip()})
    if not wanted:
        return {}
    rows = await session.execute(
        select(DocumentChunk.id, Document.display_name, Document.filename,
               Document.department_id, DocumentChunk.content_text)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(_HAS_ONE.bindparams(wanted=wanted))
        .order_by(DocumentChunk.id).limit(MOST_PARTS + 1)
    )
    found = {row.id: (None if row.department_id else row.display_name or row.filename,
                      row.content_text) for row in rows}
    # Half of the records can point the wrong way, so too many (None) means no link at all.
    return None if len(found) > MOST_PARTS else found


async def record_links(session: AsyncSession, items: Sequence[RequestText]) -> tuple[Link, ...]:
    """Codes and addresses that the town's records say are the same place."""
    codes, addresses = await asyncio.to_thread(named_things, items)
    if not codes or not addresses:
        return ()
    parts = await _parts_with(session, codes.values())
    if not parts:
        return ()
    # Other codes at the same address decide if a link is safe, so read those parts too.
    # The index reads "12-14 Merrowby Lane" as 12 and -14.
    rivals = await _parts_with(session, addresses | {f"-{start}" for start in addresses})
    if rivals is None:
        return ()
    parts |= rivals
    return await asyncio.to_thread(learn_links, list(parts.values()), set(codes))

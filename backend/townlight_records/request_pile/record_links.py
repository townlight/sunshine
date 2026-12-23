"""Fetch the few town records that name the same codes and addresses as the requests."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence

from sqlalchemy import Text, any_, cast, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.document import Document, DocumentChunk
from townlight_records.request_pile.links import Link, learn_links, named_things
from townlight_records.request_pile.reading import RequestText

MOST_PARTS = 20_000


def _like(value: str) -> str:
    for mark in ("\\", "%", "_"):
        value = value.replace(mark, "\\" + mark)
    return f"%{value}%"


async def _parts_with(session: AsyncSession, words: Iterable[str]) -> dict:
    """Parts of town records that hold one of the words, without records of one department."""
    wanted = sorted({_like(word) for word in words if word})
    if not wanted:
        return {}
    rows = await session.execute(
        select(DocumentChunk.id, Document.display_name, Document.filename,
               DocumentChunk.content_text)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.department_id.is_(None),
               DocumentChunk.content_text.ilike(any_(cast(wanted, ARRAY(Text)))))
        .order_by(DocumentChunk.id).limit(MOST_PARTS + 1)
    )
    found = {row.id: (row.display_name or row.filename, row.content_text) for row in rows}
    # Half of the records can point the wrong way, so too many means no link at all.
    return {} if len(found) > MOST_PARTS else found


async def record_links(session: AsyncSession, items: Sequence[RequestText]) -> tuple[Link, ...]:
    """Codes and addresses that the town's records say are the same place."""
    codes, addresses = await asyncio.to_thread(named_things, items)
    if not codes or not addresses:
        return ()
    parts = await _parts_with(session, codes.values())
    if not parts:
        return ()
    # Other codes at the same address decide if a link is safe, so read those parts too.
    parts |= await _parts_with(session, addresses)
    return await asyncio.to_thread(learn_links, sorted(parts.values()), set(codes))

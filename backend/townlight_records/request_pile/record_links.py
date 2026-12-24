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
MOST_NOTES = 4
NOTE_LENGTH = 450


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
    rows = await _rows_with(session, wanted)
    found = {row.id: (None if row.department_id else row.display_name or row.filename,
                      row.content_text) for row in rows}
    # Half of the records can point the wrong way, so too many (None) means no link at all.
    return None if len(found) > MOST_PARTS else found


async def _rows_with(session: AsyncSession, wanted: list[str]) -> list:
    return list(await session.execute(
        select(DocumentChunk.id, DocumentChunk.document_id, Document.display_name,
               Document.filename, Document.department_id, DocumentChunk.content_text)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(_HAS_ONE.bindparams(wanted=wanted))
        .order_by(DocumentChunk.id).limit(MOST_PARTS + 1)
    ))


def _near_code(content: str, code: str) -> str | None:
    """A short piece of a record around the code. None when the code is not in it."""
    content = " ".join(content.split())
    letters = [(place, ch) for place, ch in enumerate(content.lower()) if ch.isalnum()]
    start = "".join(ch for _place, ch in letters).find(code)
    if start < 0:
        return None
    if len(content) <= NOTE_LENGTH:
        return content
    first = max(0, min(letters[start][0] - NOTE_LENGTH // 2, len(content) - NOTE_LENGTH))
    return content[first:first + NOTE_LENGTH]


async def number_notes(session: AsyncSession, items: Sequence[RequestText],
                       only_a_number: dict[str, frozenset[str]]) -> dict[str, str]:
    """For a request that gives only a number: the short record text that holds this number.

    Only the local AI on this computer reads the note. A number that also stands in a record of
    one department gets no note, because every Records user can read what follows from it.
    """
    spelled, _starts = await asyncio.to_thread(named_things, items)
    wanted = {code: spelled[code] for codes in only_a_number.values() for code in codes
              if code in spelled and len(code) >= 5}
    if not wanted:
        return {}
    rows = await _rows_with(session, sorted(set(wanted.values())))
    if len(rows) > MOST_PARTS:
        return {}
    notes = {}
    for key, codes in only_a_number.items():
        found: dict[object, tuple[str, str]] = {}
        closed = False
        for code in sorted(codes & wanted.keys()):
            for row in rows:
                piece = _near_code(row.content_text, code)
                if piece is not None:
                    closed = closed or row.department_id is not None
                    found.setdefault(row.document_id, (str(row.document_id), piece))
        if not closed and 1 <= len(found) <= MOST_NOTES:
            notes[key] = " ".join(piece for _id, piece in sorted(found.values())[:2])
    return notes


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

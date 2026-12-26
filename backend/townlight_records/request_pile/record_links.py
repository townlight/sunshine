"""Fetch the few town records that name the same codes and addresses as the requests."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Sequence

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.document import Document, DocumentChunk
from townlight_records.request_pile.links import Link, learn_links, named_things
from townlight_records.request_pile.reading import RequestText
from townlight_records.request_pile.steps import run

MOST_PARTS = 20_000
MOST_CODES = 5_000  # With more, half of a question could point the wrong way. So: no links.
MOST_NOTES = 4
NOTE_LENGTH = 450
_GOES_ON_RE = re.compile(r"-?[^\W_]")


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


def _pieces(content: str, codes: Iterable[str]) -> Iterable[tuple[str, str]]:
    """Each code that stands in a record as a whole number, with a short piece of text around it."""
    content = " ".join(content.split())
    letters = [(place, ch) for place, ch in enumerate(content.lower()) if ch.isalnum()]
    plain = "".join(ch for _place, ch in letters)
    for code in codes:
        start = plain.find(code)
        while start >= 0:
            first, last = letters[start][0], letters[start + len(code) - 1][0]
            # WM-8821 is not in "WM-88213", and not in "WM-8821-3".
            if not (_GOES_ON_RE.match(content, last + 1) or content[:first][-1:].isalnum()):
                left = max(0, min(first - NOTE_LENGTH // 2, len(content) - NOTE_LENGTH))
                yield code, content[left:left + NOTE_LENGTH]
                break
            start = plain.find(code, start + 1)


def _notes(rows: Sequence, wanted: set[str],
           only_a_number: dict[str, frozenset[str]]) -> dict[str, str]:
    records: dict[str, dict[str, str]] = {code: {} for code in wanted}
    closed: set[str] = set()
    for row in rows:
        for code, piece in _pieces(row.content_text, wanted):
            records[code].setdefault(str(row.document_id), piece)
            if row.department_id is not None:
                closed.add(code)
    notes = {}
    for key, codes in only_a_number.items():
        found: dict[str, str] = {}
        for code in sorted(codes & wanted):
            for record, piece in records[code].items():
                found.setdefault(record, piece)
        if not codes & closed and 1 <= len(found) <= MOST_NOTES:
            notes[key] = " ".join(piece for _record, piece in sorted(found.items())[:2])
    return notes


async def number_notes(session: AsyncSession, items: Sequence[RequestText],
                       only_a_number: dict[str, frozenset[str]]) -> dict[str, str]:
    """For a request that gives only a number: the short record text that holds this number.

    Only the local AI on this computer reads the note. A number that also stands in a record of
    one department gets no note, because every Records user can read what follows from it.
    """
    spelled, _starts = await run(named_things, items)
    wanted = {code: spelled[code] for codes in only_a_number.values() for code in codes
              if code in spelled and len(code) >= 5}
    if not wanted:
        return {}
    rows = await _rows_with(session, sorted(set(wanted.values())))
    if len(rows) > MOST_PARTS:
        return {}
    return await asyncio.to_thread(_notes, rows, set(wanted), only_a_number)


async def record_links(session: AsyncSession, items: Sequence[RequestText]) -> tuple[Link, ...]:
    """Codes and addresses that the town's records say are the same place."""
    codes, addresses = await run(named_things, items)
    parts = await link_parts(session, codes, addresses)
    return await run(learn_links, parts, set(codes)) if parts else ()


async def link_parts(session: AsyncSession, codes: dict[str, str], addresses: set[str]) -> list:
    """Parts of the town's records that can tie one of the codes to one of the addresses."""
    if not codes or not addresses or len(codes) > MOST_CODES or len(addresses) > MOST_CODES:
        return []
    parts = await _parts_with(session, codes.values())
    if not parts:
        return []
    # Other codes at the same address decide if a link is safe, so read those parts too.
    # The index reads "12-14 Merrowby Lane" as 12 and -14.
    rivals = await _parts_with(session, addresses | {f"-{start}" for start in addresses})
    if rivals is None:
        return []
    return list((parts | rivals).values())

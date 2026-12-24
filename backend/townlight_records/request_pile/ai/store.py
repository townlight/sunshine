"""Saved state and saved answers of the local AI step."""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.request_pile import RequestPileAI, RequestPileAIAnswer

from .client import MODELS, NEAR_MODEL, READ_MODEL
from .finder import Pair, Question

MOST_NEAR = 150
# One answer can take minutes on a computer without a graphics card.
ALIVE_SECONDS = 1200
START_SECONDS = 300


def answer_key(question: Question) -> str:
    return question.key(READ_MODEL.digest)


def vector_key(words: str) -> str:
    return hashlib.sha256(f"near\n{NEAR_MODEL.digest}\n{words}".encode()).hexdigest()


async def read_state(session: AsyncSession) -> RequestPileAI | None:
    return await session.scalar(
        select(RequestPileAI).execution_options(populate_existing=True))


async def state_row(session: AsyncSession) -> RequestPileAI:
    """The one row, locked. Made at the first use."""
    await session.execute(insert(RequestPileAI).values(id=1).on_conflict_do_nothing())
    return (await session.execute(
        select(RequestPileAI).with_for_update().execution_options(populate_existing=True)
    )).scalar_one()


def state_view(state: RequestPileAI | None, *, may_change: bool) -> dict:
    """What the screen shows."""
    on = bool(state and state.enabled)
    seen = state.seen_at if state else None
    now = datetime.now(UTC)
    alive = bool(seen and (now - seen).total_seconds() < ALIVE_SECONDS)
    if on and state.phase == "waiting":  # Just turned on: the worker looks every few seconds.
        alive = (now - state.changed_at).total_seconds() < START_SECONDS
    return {
        "enabled": on,
        "phase": state.phase if on else "off",
        "step": state.step if on else 0,
        "done": state.done if on else 0,
        "total": state.total if on else 0,
        "seconds_left": state.seconds_left if on else None,
        "problem": state.problem if on else "",
        "finished_at": state.finished_at.isoformat() if on and state.finished_at else None,
        "worker_running": alive,
        "may_change": may_change,
        "download_bytes": sum(model.size for model in MODELS),
        "models": [{"name": model.name, "bytes": model.size} for model in MODELS],
    }


async def all_answers(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(select(RequestPileAIAnswer.key, RequestPileAIAnswer.answer)
                                 .where(RequestPileAIAnswer.vector.is_(None)))
    return {key: answer for key, answer in rows}


async def save_answer(session: AsyncSession, key: str, answer: str) -> None:
    """The first saved answer stays, so the same question always has the same answer."""
    await session.execute(insert(RequestPileAIAnswer).values(key=key, answer=answer)
                          .on_conflict_do_nothing())


async def save_vectors(session: AsyncSession, found: Sequence[tuple[str, list[float]]]) -> None:
    if found:
        await session.execute(
            insert(RequestPileAIAnswer).on_conflict_do_nothing(),
            [{"key": key, "vector": vector} for key, vector in found])


async def vectors_here(session: AsyncSession, keys: Sequence[str]) -> set[str]:
    return set((await session.execute(
        select(RequestPileAIAnswer.key).where(
            RequestPileAIAnswer.key.in_(list(keys)), RequestPileAIAnswer.vector.is_not(None))
    )).scalars())


_NEAREST = text("""
    WITH mine AS MATERIALIZED (
        SELECT key, vector FROM request_pile_ai_answers WHERE key = ANY(:every)
    )
    SELECT one.key AS a, other.key AS b, 1 - other.distance AS near
    FROM (SELECT * FROM mine WHERE key = ANY(:some)) AS one
    CROSS JOIN LATERAL (
        SELECT mine.key, mine.vector <=> one.vector AS distance FROM mine
        WHERE mine.key <> one.key ORDER BY distance, mine.key LIMIT :most
    ) AS other
""")


async def nearest(session: AsyncSession, keys: dict[str, list[str]],
                  some: Sequence[str]) -> dict[Pair, float]:
    """The nearest texts for each text in `some`. `keys` gives the requests with each text."""
    rows = await session.execute(
        _NEAREST, {"every": list(keys), "some": list(some), "most": MOST_NEAR})
    near = {}
    for row in rows:
        for one in keys[row.a]:
            for other in keys[row.b]:
                near[min(one, other), max(one, other)] = float(row.near)
    for key in some:
        same = keys[key]
        near.update({(a, b): 1.0 for a in same for b in same if a < b})
    return near


async def forget_unused(session: AsyncSession, used: Iterable[str]) -> int:
    """Delete saved answers about requests that are no longer open."""
    await session.execute(text("CREATE TEMP TABLE pile_ai_used (key text) ON COMMIT DROP"))
    rows = [{"key": key} for key in used]
    if rows:
        await session.execute(text("INSERT INTO pile_ai_used VALUES (:key)"), rows)
    gone = await session.execute(delete(RequestPileAIAnswer).where(
        ~select(1).where(text("pile_ai_used.key = request_pile_ai_answers.key"))
        .select_from(text("pile_ai_used")).exists()))
    return gone.rowcount

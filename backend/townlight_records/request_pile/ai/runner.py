"""The background worker of the local AI step.

It reads open requests, asks the model on this computer, and saves each answer at once. No
database lock is held while the model works. At the end it rebuilds the undecided piles from the
saved answers. It decides nothing: a person confirms or dismisses each pile.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.document import DocumentChunk
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestPileAI
from townlight_records.request_pile.grouping import read_requests
from townlight_records.request_pile.queries import (
    build_context,
    get_settings_row,
    open_condition,
    open_requests,
    pile_lock,
    request_texts,
)
from townlight_records.request_pile.record_links import number_notes, record_links

from . import store
from .client import MODELS, LocalAI, ModelFailed, NotReachable
from .finder import Finder, Question, only_number

logger = logging.getLogger(__name__)

AT_ONCE = 2
VECTORS_AT_ONCE = 32
IDLE = 5.0
LOOK_AGAIN = 3.0
AFTER_PROBLEM = 60.0
OTHER_MODEL_REST = 60.0
MOST_FAILURES = 5
TRIES = 3

NOT_REACHABLE = ("The local AI program on the city computer does not answer. "
                 "Ask your Townlight administrator to look at System Health.")
NOT_TESTED = ("The downloaded model is not the version that we tested, so it is not used. "
              "Repeats are found by the normal rules.")
DOWNLOAD_FAILED = ("The models could not be downloaded. Check the internet connection and the "
                   "free disk space. Townlight tries again by itself.")
FAILS_OFTEN = ("The local AI fails again and again on this computer. It may need more memory. "
               "Repeats are found by the normal rules. Townlight tries again by itself.")
WENT_WRONG = "Something went wrong in the local AI step. Townlight tries again by itself."


class _Stop(Exception):
    """Turned off, or the open requests changed. Saved answers stay."""


class _Problem(Exception):
    """A plain sentence for the screen."""


@dataclass
class _Work:
    finder: Finder
    answers: dict[str, str]
    used: set[str]
    texts: dict[str, str]


async def signature(session: AsyncSession) -> str:
    """Changes when an open request or the stored town records change."""
    one = func.hashtextextended(func.concat(
        RecordsRequest.id, "/", RecordsRequest.date_received, "/", RecordsRequest.description), 0)
    count, total = (await session.execute(
        select(func.count(), func.sum(one)).where(open_condition()))).one()
    parts = await session.scalar(select(func.count()).select_from(DocumentChunk))
    return f"{count}/{total}/{parts}"


class Runner:
    def __init__(self, sessions: Callable[[], AsyncSession], ai: LocalAI | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._sessions = sessions
        self._ai = ai or LocalAI()
        self._sleep = sleep
        self._mark = ""
        self._looked = 0.0
        self._shown = 0.0
        self._others: frozenset[tuple[str, str]] = frozenset()
        self._tries: Counter[str] = Counter()

    async def close(self) -> None:
        await self._ai.close()

    async def run(self) -> None:
        while True:
            try:
                wait = await self.once()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001
                # The words of an error can hold request text, so only its kind is logged.
                logger.error("Local AI step failed (%s); will try again", type(error).__name__)
                with contextlib.suppress(Exception):
                    await self._show(phase="problem", problem=WENT_WRONG)
                wait = AFTER_PROBLEM
            await self._sleep(wait)

    async def once(self) -> float:
        """One look. Gives the seconds until the next look."""
        async with self._sessions() as session:
            state = await store.read_state(session)
            if state is None or not state.enabled:
                return IDLE
            self._mark = await signature(session)
            ready = state.phase == "ready" and state.signature == self._mark
        if ready:
            if time.monotonic() - self._shown > AFTER_PROBLEM:
                await self._show()
            return IDLE
        try:
            await self._get_models()
            await self._compare()
        except _Stop:
            return 0.0
        except _Problem as problem:
            await self._show(phase="problem", problem=str(problem))
            return AFTER_PROBLEM
        except NotReachable:
            await self._show(phase="problem", problem=NOT_REACHABLE)
            return AFTER_PROBLEM
        except ModelFailed:
            await self._show(phase="problem", problem=FAILS_OFTEN)
            return AFTER_PROBLEM
        return IDLE

    async def _show(self, **values) -> None:
        """Save how far the work is. It never turns the step on or off."""
        self._shown = time.monotonic()
        async with self._sessions() as session:
            await session.execute(
                update(RequestPileAI).where(RequestPileAI.enabled)
                .values(seen_at=datetime.now(UTC), **values))
            await session.commit()

    async def _look(self, *, force: bool = False) -> None:
        """Stop when the town turned it off, or when requests came in."""
        if not force and time.monotonic() - self._looked < LOOK_AGAIN:
            return
        self._looked = time.monotonic()
        async with self._sessions() as session:
            state = await store.read_state(session)
            if state is None or not state.enabled or await signature(session) != self._mark:
                raise _Stop

    async def _get_models(self) -> None:
        missing = await self._ai.missing()
        if not missing:
            return
        total = sum(model.size for model in MODELS)
        before = total - sum(model.size for model in missing)
        await self._show(phase="downloading", problem="", step=0, done=before, total=total,
                         seconds_left=None)
        for model in missing:
            shown = time.monotonic()
            try:
                async with contextlib.aclosing(self._ai.download(model)) as news:
                    async for here in news:
                        if time.monotonic() - shown > 2:
                            shown = time.monotonic()
                            await self._look()
                            await self._show(done=before + min(here, model.size))
            except ModelFailed as error:
                raise _Problem(DOWNLOAD_FAILED) from error
            before += model.size
        if await self._ai.missing():
            raise _Problem(NOT_TESTED)

    async def _read(self) -> _Work:
        async with self._sessions() as session:
            ctx = build_context(await get_settings_row(session))
            items = request_texts(await open_requests(session), ctx)
            links = await record_links(session, items) if items else ()
            reading = await asyncio.to_thread(read_requests, items, links)
            things = {thing.key: thing for thing in reading.things}
            notes = await number_notes(session, items, {
                key: thing.codes for key, thing in things.items() if only_number(thing)})
            answers = await store.all_answers(session)
            await session.rollback()
        used: set[str] = set()

        def answer(question: Question) -> str | None:
            key = store.answer_key(question)
            used.add(key)
            return answers.get(key)

        finder = await asyncio.to_thread(
            Finder, items, things, reading.rule_groups(), notes, answer)
        return _Work(finder, answers, used, {key: finder.text(key) for key in finder.copies})

    async def _near(self, work: _Work) -> None:
        """Find the nearest texts for each text."""
        keys: dict[str, list[str]] = {}
        words = {}
        for request, words_of in work.texts.items():
            key = store.vector_key(words_of)
            keys.setdefault(key, []).append(request)
            words[key] = words_of
        work.used.update(keys)
        async with self._sessions() as session:
            here = await store.vectors_here(session, list(keys))
        todo = [key for key in keys if key not in here]
        await self._show(phase="comparing", problem="", step=1, done=len(here), total=len(keys),
                         seconds_left=None)
        for start in range(0, len(todo), VECTORS_AT_ONCE):
            await self._look()
            await self._give_way()
            part = todo[start:start + VECTORS_AT_ONCE]
            found = await self._ai.vectors([words[key] for key in part])
            async with self._sessions() as session:
                await store.save_vectors(session, list(zip(part, found, strict=True)))
                await session.commit()
            await self._show(done=len(here) + start + len(part))
        near = {}
        every = list(keys)
        for start in range(0, len(every), 200):
            async with self._sessions() as session:
                near.update(await store.nearest(session, keys, every[start:start + 200]))
        await asyncio.to_thread(work.finder.set_near, near)

    async def _compare(self) -> None:
        work = await self._read()
        if len(work.texts) > 1:
            await self._near(work)
        step = 1
        while True:
            wanted, weights, _waiting = await asyncio.to_thread(work.finder.step)
            if not wanted:
                break
            step += 1
            await self._ask_all(work, list(dict.fromkeys(wanted)), step)
        groups = await asyncio.to_thread(work.finder.groups, weights)
        await self._finish(work, groups)

    async def _give_way(self) -> None:
        """Staff drafts use another model on the same computer. They go first."""
        now = await self._ai.others_in_use()
        while now - self._others:
            self._others = now
            await self._sleep(OTHER_MODEL_REST)
            await self._look(force=True)
            await self._show()
            now = await self._ai.others_in_use()
        self._others = now

    async def _ask_all(self, work: _Work, wanted: Sequence[Question], step: int) -> None:
        await self._show(phase="comparing", problem="", step=step, done=0, total=len(wanted),
                         seconds_left=None)
        queue = list(reversed(wanted))
        done = failures = 0
        started = shown = time.monotonic()

        async def worker() -> None:
            nonlocal done, failures, shown
            while queue:
                question = queue.pop()
                key = store.answer_key(question)
                await self._look()
                await self._give_way()
                try:
                    answer = await self._ai.ask(question)
                    failures = 0
                except ModelFailed:
                    failures += 1
                    self._tries[key] += 1
                    if failures >= MOST_FAILURES:
                        raise
                    if self._tries[key] < TRIES:
                        queue.insert(0, question)
                        continue
                    # Only this question fails. "none" never joins two requests.
                    answer = "none"
                async with self._sessions() as session:
                    await store.save_answer(session, key, answer)
                    await session.commit()
                work.answers[key] = answer
                done += 1
                if time.monotonic() - shown > 2:
                    shown = time.monotonic()
                    left = (shown - started) / done * (len(wanted) - done)
                    await self._show(done=done, seconds_left=int(left))

        tasks = [asyncio.create_task(worker()) for _ in range(AT_ONCE)]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _finish(self, work: _Work, groups: list[list[str]]) -> None:
        from townlight_records.request_pile import service

        async with self._sessions() as session:
            await pile_lock(session)
            state = await store.state_row(session)
            if not state.enabled or await signature(session) != self._mark:
                await session.rollback()
                raise _Stop
            alone = set(work.finder.things) - {key for group in groups for key in group}
            state.groups = groups + [[key] for key in sorted(alone)]
            state.signature = self._mark
            state.phase = "ready"
            state.problem = ""
            state.seconds_left = None
            state.finished_at = state.seen_at = datetime.now(UTC)
            await session.flush()
            await service.rebuild_piles(session)
            await store.forget_unused(session, work.used)
            await session.commit()


async def start_pile_ai(sessions: Callable[[], AsyncSession] | None = None) -> asyncio.Task:
    """Start the worker. While the town has it turned off, it only looks at one switch."""
    if sessions is None:
        from townlight_records.database import async_session_maker

        sessions = async_session_maker
    runner = Runner(sessions)

    async def work() -> None:
        try:
            await runner.run()
        finally:
            await runner.close()

    return asyncio.create_task(work(), name="request-pile-local-ai")


async def stop_pile_ai(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

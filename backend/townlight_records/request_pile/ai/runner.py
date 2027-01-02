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
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.document import Document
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
from .prompts import SAME_THING

logger = logging.getLogger(__name__)

AT_ONCE = 2
SEEN_EVERY = 30.0
# The model program cannot load another model while this one always has a question. So all
# questions end now and then, the model leaves, and a staff draft that waits gets its turn.
WORK_TIME = 45.0
BREAK = 4.0
VECTORS_AT_ONCE = 32
IDLE = 5.0
LOOK_AGAIN = 3.0
AFTER_PROBLEM = 60.0
# A new version at the source does not go away in a minute, and each try is a 7 GB download.
AFTER_WRONG_VERSION = 6 * 3600.0
# New requests start a new round, but not so often that no round can end.
SAME_WORK = 600.0
OTHER_MODEL_REST = 60.0
MOST_FAILURES = 5
TRIES = 3
TRY_AGAIN = 6 * 3600.0

NOT_REACHABLE = ("The local AI program on the city computer does not answer. "
                 "Ask your Townlight administrator to look at System Health.")
NOT_TESTED = ("The downloaded model is not the version that we tested, so it is not used. "
              "The piles you have now stay.")
DOWNLOAD_FAILED = ("The models could not be downloaded. Check the internet connection and the "
                   "free disk space. Townlight tries again by itself.")
FAILS_OFTEN = ("The local AI fails again and again on this computer. It may need more memory. "
               "The piles you have now stay. Townlight tries again by itself.")
WENT_WRONG = "Something went wrong in the local AI step. Townlight tries again by itself."


class _Stop(Exception):
    """Turned off, or the open requests changed. Saved answers stay."""


class _Problem(Exception):
    """A plain sentence for the screen."""


# Proves that the model works when one question fails. It is as hard as a real question.
_PROOF = Question(
    SAME_THING,
    "Request A:\n<<<\nMinutes of the council meeting of May 4, 2027.\n>>>\n\n"
    "Request B:\n<<<\nThe budget for the swimming pool in 2026.\n>>>",
    ("same", "different"), True)


@dataclass
class _Work:
    finder: Finder
    answers: dict[str, str]
    used: set[str]
    texts: dict[str, str]


async def signature(session: AsyncSession) -> str:
    """Changes when an open request or the stored town records change."""
    zone = build_context(await get_settings_row(session)).timezone
    one = func.hashtextextended(func.concat(
        RecordsRequest.id, "/", RecordsRequest.date_received, "/", RecordsRequest.description), 0)
    count, total = (await session.execute(
        select(func.count(), func.sum(one)).where(open_condition()))).one()
    records = (await session.execute(select(
        func.count(), func.sum(Document.chunk_count), func.max(Document.ingested_at),
        func.max(Document.updated_at)))).one()
    return "/".join(map(str, (count, total, zone, *records)))


class Runner:
    def __init__(self, sessions: Callable[[], AsyncSession], ai: LocalAI | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._sessions = sessions
        self._ai = ai or LocalAI()
        self._sleep = sleep
        self._me = uuid.uuid4().hex
        self._tries: dict[str, tuple[int, float]] = {}
        self._changed_at: datetime | None = None
        self._until = 0.0
        self._mark = ""
        self._looked = 0.0
        self._others: frozenset[tuple[str, str]] = frozenset()
        self._one_waits = asyncio.Lock()
        self._marked = 0.0
        self._hold: tuple[float, object] = (0.0, None)

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            async with self._sessions() as session:
                await session.execute(update(RequestPileAI).where(
                    RequestPileAI.worker == self._me).values(worker=None))
                await session.commit()
        await self._ai.close()

    async def _mine(self) -> bool:
        """Take the work, unless another server process does it now."""
        async with self._sessions() as session:
            old = datetime.now(UTC) - timedelta(seconds=store.ALIVE_SECONDS)
            taken = await session.execute(
                update(RequestPileAI)
                .where(RequestPileAI.enabled, or_(
                    RequestPileAI.worker.is_(None), RequestPileAI.worker == self._me,
                    RequestPileAI.seen_at.is_(None), RequestPileAI.seen_at < old))
                .values(worker=self._me, seen_at=datetime.now(UTC)))
            await session.commit()
            return taken.rowcount == 1

    def _still_mine(self, state: RequestPileAI) -> bool:
        """False after "off", also when somebody turned it on again at once."""
        return (state.enabled and state.worker == self._me
                and state.changed_at == self._changed_at)

    async def _stay_seen(self) -> None:
        """One answer can take minutes. Show that this worker lives."""
        while True:
            await asyncio.sleep(SEEN_EVERY)
            with contextlib.suppress(Exception):
                await self._show()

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
            await self._rest(wait)

    async def _rest(self, wait: float) -> None:
        """Wait, but not after somebody turned the step off and on again."""
        until = time.monotonic() + wait
        await self._sleep(min(wait, IDLE))
        while time.monotonic() < until:
            with contextlib.suppress(Exception):
                async with self._sessions() as session:
                    state = await store.read_state(session)
                if state is None or not self._still_mine(state):
                    return
            await self._sleep(min(IDLE, max(0.0, until - time.monotonic())))

    async def once(self) -> float:
        """One look. Gives the seconds until the next look."""
        async with self._sessions() as session:
            state = await store.read_state(session)
            if state is None or not state.enabled:
                return IDLE
        if not await self._mine():
            return IDLE
        async with self._sessions() as session:
            until, changed_at = self._hold
            if time.monotonic() < until and changed_at == state.changed_at:
                return AFTER_PROBLEM
            self._changed_at = state.changed_at
            self._mark = await signature(session)
            self._marked = time.monotonic()
            ready = state.phase == "ready" and state.signature == self._mark
        if ready:
            return IDLE
        self._until = time.monotonic() + WORK_TIME
        seen = asyncio.create_task(self._stay_seen())
        try:
            await self._get_models()
            await self._compare()
        except _Stop:
            return IDLE
        except _Problem as problem:
            await self._show(phase="problem", problem=str(problem))
            return AFTER_PROBLEM
        except NotReachable:
            await self._show(phase="problem", problem=NOT_REACHABLE)
            return AFTER_PROBLEM
        except ModelFailed:
            await self._show(phase="problem", problem=FAILS_OFTEN)
            return AFTER_PROBLEM
        finally:
            seen.cancel()
        # Records that arrive all day must not keep this computer busy all day.
        return min(AFTER_PROBLEM, max(IDLE, time.monotonic() - self._marked))

    async def _show(self, **values) -> None:
        """Save how far the work is. It never turns the step on or off.

        Work from before an "off" saves nothing, also when somebody turned it on again at once.
        """
        async with self._sessions() as session:
            await session.execute(
                update(RequestPileAI)
                .where(RequestPileAI.enabled, RequestPileAI.worker == self._me,
                       RequestPileAI.changed_at == self._changed_at)
                .values(seen_at=datetime.now(UTC), **values))
            await session.commit()

    async def _look(self, *, force: bool = False) -> None:
        """Stop when the town turned it off, or when requests came in."""
        if not force and time.monotonic() - self._looked < LOOK_AGAIN:
            return
        self._looked = time.monotonic()
        async with self._sessions() as session:
            state = await store.read_state(session)
            if state is None or not self._still_mine(state):
                raise _Stop
            if (time.monotonic() - self._marked > SAME_WORK
                    and await signature(session) != self._mark):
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
            async with self._sessions() as session:
                state = await store.read_state(session)
            self._hold = (time.monotonic() + AFTER_WRONG_VERSION, state and state.changed_at)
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
            found = await self._vectors([(key, words[key]) for key in part])
            async with self._sessions() as session:
                await store.save_vectors(session, found)
                await session.commit()
            await self._show(done=len(here) + start + len(part))
        near = {}
        every = list(keys)
        for start in range(0, len(every), 200):
            async with self._sessions() as session:
                near.update(await store.nearest(session, keys, every[start:start + 200]))
        await asyncio.to_thread(work.finder.set_near, near)

    async def _vectors(self, part: list[tuple[str, str]]) -> list[tuple[str, list[float]]]:
        """One bad text must not stop the rest. It gets no near texts, so it stays alone."""
        try:
            found = await self._ai.vectors([text for _key, text in part])
            return [(key, vector) for (key, _text), vector in zip(part, found, strict=True)]
        except ModelFailed:
            await self._show()
            await self._ai.vectors(["Minutes of the council meeting"])  # Fails when nothing works.
            if len(part) == 1:
                return []
            half = len(part) // 2
            return await self._vectors(part[:half]) + await self._vectors(part[half:])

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
        """Rest for a minute after each use of another model, such as a staff draft."""
        async with self._one_waits:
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
            while queue and time.monotonic() < self._until:
                question = queue.pop()
                key = store.answer_key(question)
                await self._look()
                await self._give_way()
                tries, since = self._tries.get(key, (0, 0.0))
                if time.monotonic() - since > TRY_AGAIN:
                    tries = 0
                try:
                    if tries >= TRIES:
                        raise ModelFailed
                    answer = await self._ai.ask(question)
                    failures = 0
                    async with self._sessions() as session:
                        await store.save_answer(session, key, answer)
                        await session.commit()
                except ModelFailed:
                    if tries < TRIES:
                        tries, failures = tries + 1, failures + 1
                        self._tries[key] = tries, time.monotonic()
                        await self._show()
                        if failures >= MOST_FAILURES or tries >= TRIES:
                            try:
                                await self._ai.ask(_PROOF)
                            except ModelFailed:  # The model does not work at all.
                                self._tries.clear()
                                raise
                            failures = 0
                    if tries < TRIES:
                        queue.insert(0, question)
                        continue
                    # Only this question fails. "none" never joins two requests. It is not
                    # saved, so a later round asks again.
                    answer = "none"
                work.answers[key] = answer
                done += 1
                if time.monotonic() - shown > 2:
                    shown = time.monotonic()
                    left = (shown - started) / done * (len(wanted) - done)
                    await self._show(done=done, seconds_left=int(left))

        while queue:
            # The time goes on from step to step, because short steps follow each other at once.
            if time.monotonic() >= self._until:
                await self._sleep(BREAK)
                self._until = time.monotonic() + WORK_TIME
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
            if not self._still_mine(state):
                await session.rollback()
                raise _Stop
            # Requests can have come in since. They join by the rules, and the saved mark is
            # then an old one, so the next look starts a new round for them.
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

    async def work() -> None:
        try:
            runner = Runner(sessions)
        except Exception as error:  # noqa: BLE001 - a wrong address must not stop Townlight
            logger.error("The local AI step cannot start (%s)", type(error).__name__)
            return
        try:
            await runner.run()
        finally:
            await runner.close()

    return asyncio.create_task(work(), name="request-pile-local-ai")


async def stop_pile_ai(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as error:  # noqa: BLE001 - the rest of the shutdown must go on
        logger.error("The local AI step did not stop cleanly (%s)", type(error).__name__)

"""Suggest piles for the open requests: calculate without a lock, then check and save under it.

With thousands of requests the calculation takes long, and a person who works on a pile must not
wait for it. `RequestPileSettings.piles_wanted` counts up when new requests came in, and
`piles_done` is the count that the saved piles know. So a stop at any place loses nothing.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestPile, RequestPileMember
from townlight_records.request_pile.ai import store as ai_store
from townlight_records.request_pile.ai.finder import with_rule_groups
from townlight_records.request_pile.grouping import (
    AI_REASON,
    Pile,
    build_piles,
    read_requests,
    suggest_piles,
)
from townlight_records.request_pile.links import learn_links, named_things
from townlight_records.request_pile.queries import (
    PileContext,
    build_context,
    get_settings_row,
    open_condition,
    pile_lock,
    request_texts,
)
from townlight_records.request_pile.reading import RequestText
from townlight_records.request_pile.record_links import link_parts
from townlight_records.request_pile.steps import Stopped, Work

logger = logging.getLogger(__name__)
_TRIES = 5


def log_bad_text(request_id, error: Exception) -> None:
    """Without the words of the request, and without the text of the error: it can hold them."""
    logger.error("Townlight could not read the words of request %s (%s). It gets no suggestion.",
                 request_id, type(error).__name__)


def _find_piles(items, links, ai_groups: list | None) -> list[Pile]:
    """Piles by the rules, or by the last answers of the local AI when it is on."""
    if ai_groups is None:
        return suggest_piles(items, links)
    reading = read_requests(items, links)
    return build_piles(reading, with_rule_groups(
        ai_groups, reading.rule_groups(), {thing.key: thing for thing in reading.things}))


def _calculate(items, parts, codes, ai_groups) -> list[Pile]:
    links = learn_links(parts, codes) if parts else ()
    return _without_bad_texts(lambda some: _find_piles(some, links, ai_groups), items)


def _without_bad_texts(function, items: list[RequestText]):
    """One text that makes the reading fail must not stop the piles of all others for ever."""
    try:
        return function(items)
    except Stopped:
        raise
    except Exception:
        good = [item for item in items if _can_be_read(item)]
        if len(good) == len(items):
            raise
        return function(good)


def _can_be_read(item: RequestText) -> bool:
    try:
        named_things([item])
        read_requests([item], ())
    except Stopped:
        raise
    except Exception as error:  # noqa: BLE001 - whatever the text did, the others go on
        log_bad_text(item.key, error)
        return False
    return True


async def _open_texts(session: AsyncSession, ctx: PileContext) -> list[RequestText]:
    rows = await session.execute(
        select(RecordsRequest.id, RecordsRequest.description, RecordsRequest.date_received)
        .where(open_condition()).order_by(RecordsRequest.id))
    return request_texts(rows.all(), ctx)


def _answers(state) -> tuple:
    """What the piles use of the local AI."""
    if state is None or not state.enabled or not state.finished_at:
        return (None, None)
    return (state.finished_at, state.groups)


class PileJob:
    """The piles for the requests that are open at the start. Holds no lock and changes nothing."""

    def __init__(self, items: list[RequestText], town: uuid.UUID, wanted: int, answers: tuple,
                 ai_groups: list | None, lease: float | None):
        self.town, self.wanted, self.answers = town, wanted, answers
        self._items, self._groups, self._lease = items, ai_groups, lease
        self._parts_read = False
        self._work = Work(_without_bad_texts, named_things, items, lease=lease)

    @classmethod
    async def start(cls, session: AsyncSession, *, ai_groups: list | None = None,
                    lease: float | None = None) -> PileJob:
        settings = await get_settings_row(session)
        # The count first: a request that comes now can be read too early, but never too late.
        wanted = settings.piles_wanted
        answers = _answers(await ai_store.read_state(session))
        items = await _open_texts(session, build_context(settings))
        return cls(items, settings.id, wanted, answers,
                   answers[1] if ai_groups is None else ai_groups, lease)

    async def ready(self, session: AsyncSession, seconds: float | None = None) -> bool:
        """Work on, at most so many seconds. False: not done yet, call again. A cancel lets the
        calculation rest, and the next call goes on at the same place."""
        end = None if seconds is None else time.monotonic() + seconds

        async def done() -> bool:
            return await self._work.done(
                None if end is None else max(0.0, end - time.monotonic()))

        if not await done():
            return False
        if not self._parts_read:
            codes, addresses = self._work.result()
            parts = await link_parts(session, codes, addresses)
            self._work = Work(_calculate, self._items, parts, set(codes), self._groups,
                              lease=self._lease)
            self._parts_read = True
            return await done()
        return True

    def stop(self) -> None:
        self._work.stop()

    async def save(self, session: AsyncSession, *, new_answers: bool = False) -> bool:
        """Put the piles into the database. The caller holds the pile lock.

        False: somebody saved newer piles, or the local AI has other answers now. When a
        request was answered or changed since then, each pile with it is left out as a whole: it can
        be just the one that held the others together. Then the piles still wait.
        """
        settings = await get_settings_row(session)
        if settings.piles_done > self.wanted:
            return False
        if not new_answers and _answers(await ai_store.read_state(session)) != self.answers:
            return False
        now = {item.key: item for item in await _open_texts(session, build_context(settings))}
        good = {item.key for item in self._items if now.get(item.key) == item}
        found = []
        for pile in self._work.result():
            if good.issuperset(pile.member_keys):
                found.append(pile)
        await _save_piles(session, found, set(now))
        settings.piles_done = self.wanted
        if len(good) < len(self._items):
            settings.piles_wanted += 1
        settings.piles_saved_at = datetime.now(UTC)
        await session.flush()
        return True


async def piles_are_wanted(session: AsyncSession) -> None:
    """New requests came in. The caller holds the pile lock."""
    (await get_settings_row(session)).piles_wanted += 1
    await session.flush()


async def piles_wait(session: AsyncSession) -> bool:
    """The saved piles do not know everything yet."""
    settings = await get_settings_row(session)
    return settings.piles_wanted > settings.piles_done


async def rebuild_piles(session: AsyncSession) -> bool:
    """Suggest the undecided piles again, until nothing waits. Takes the pile lock only to save.

    False: requests changed again and again during the work, so the piles still wait. The caller
    says it to the person. The caller has nothing unsaved and commits after it.
    """
    for number in range(_TRIES):
        if number and not await piles_wait(session):
            return True
        job = await PileJob.start(session)
        try:
            await job.ready(session)
            await pile_lock(session)
            await job.save(session)
        finally:
            job.stop()
        await session.commit()  # Gives the lock back.
    return not await piles_wait(session)


def _piles_of_each(found: list[Pile]) -> dict[tuple[str, str], list[frozenset[str]]]:
    """The found piles of each request. One set for each pile, not one for each request in it."""
    result: dict[tuple[str, str], list[frozenset[str]]] = {}
    for pile in found:
        keys = frozenset(pile.member_keys)
        for key in keys:
            result.setdefault((pile.relation, key), []).append(keys)
    return result


async def _drop_old_ai_members(session: AsyncSession, piles: dict, found: list[Pile],
                               open_now: set[str]) -> None:
    """Take back what the local AI suggested for a kept pile, when nothing supports it now.

    What a person decided stays. While the AI is on, a pile with only answered requests keeps
    its new members, because nobody compares answered requests again.
    """
    state = await ai_store.read_state(session)
    ai_on = state is not None and state.enabled
    rows = list(await session.scalars(
        select(RequestPileMember).join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .where(RequestPile.state == "confirmed", RequestPileMember.state != "removed")
        .execution_options(populate_existing=True)))
    kept: dict[uuid.UUID, set[str]] = {}
    for member in rows:
        if member.state == "confirmed":
            kept.setdefault(member.pile_id, set()).add(str(member.request_id))
    found_with = _piles_of_each(found)
    for member in rows:
        if member.state != "suggested" or not (member.reason or "").startswith(AI_REASON):
            continue
        if ai_on and not kept.get(member.pile_id, set()) & open_now:
            continue
        beside = kept.get(member.pile_id, set())
        if not any(not beside.isdisjoint(keys)
                   for keys in found_with.get((member.relation, str(member.request_id)), ())):
            await session.delete(member)
            piles[member.pile_id].version += 1
    await session.flush()


async def _save_piles(session: AsyncSession, suggestions: list[Pile], open_now: set[str]) -> None:
    existing_piles = list((await session.execute(
        select(RequestPile).execution_options(populate_existing=True)
    )).scalars().all())
    suggested_piles = [pile for pile in existing_piles if pile.state == "suggested"]
    if suggested_piles:
        await session.execute(delete(RequestPileMember).where(RequestPileMember.pile_id.in_(
            select(RequestPile.id).where(RequestPile.state == "suggested"))))
        await session.execute(delete(RequestPile).where(RequestPile.state == "suggested"))
        existing_piles = [pile for pile in existing_piles if pile.state != "suggested"]
    pile_by_id = {pile.id: pile for pile in existing_piles}
    await _drop_old_ai_members(session, pile_by_id, suggestions, open_now)
    decided_members = list((await session.execute(
        select(RequestPileMember, RequestPile)
        .join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
        .where(RequestPile.state.in_(("confirmed", "dismissed")))
        .execution_options(populate_existing=True)
    )).all())
    confirmed_live: dict[tuple, RequestPile] = {}
    occupied: set[tuple] = set()
    removed_by_pile: dict[uuid.UUID, set] = {}
    # The dismissed piles of each request. Two requests in the same one stay apart.
    dismissed: dict[tuple, set[uuid.UUID]] = {}
    for member, pile in decided_members:
        key = (member.request_id, pile.relation)
        if member.state == "removed":
            if pile.state == "confirmed":
                removed_by_pile.setdefault(pile.id, set()).add(member.request_id)
            continue
        if pile.state == "confirmed":
            occupied.add(key)
            if member.state != "removed":
                if member.state == "confirmed":
                    confirmed_live[key] = pile
            else:
                removed_by_pile.setdefault(pile.id, set()).add(member.request_id)
        else:
            dismissed.setdefault(key, set()).add(pile.id)
    assigned: set[tuple] = set()
    for suggestion in suggestions:
        relation = suggestion.relation
        keys = list(suggestion.member_keys)
        pairs = []
        for key in keys:
            try:
                pairs.append((uuid.UUID(key), key))
            except ValueError:
                continue
        if len(pairs) < 2:
            continue
        confirmed_counts: dict = {}
        for rid, _key in pairs:
            pile = confirmed_live.get((rid, relation))
            if pile is not None:
                confirmed_counts[pile.id] = confirmed_counts.get(pile.id, 0) + 1
        if confirmed_counts:
            target_id = max(confirmed_counts, key=lambda pid: (confirmed_counts[pid], str(pid)))
            target = pile_by_id[target_id]
            current_members = set((await session.execute(
                select(RequestPileMember.request_id).where(
                    RequestPileMember.pile_id == target.id,
                    RequestPileMember.state != "removed",
                ).execution_options(populate_existing=True)
            )).scalars().all())
            removed = removed_by_pile.get(target.id, set())
            refused = set().union(*(dismissed.get((rid, relation), ()) for rid in current_members))
            added_any = False
            for rid, key in pairs:
                if (rid, relation) in occupied or (rid, relation) in assigned:
                    continue
                if rid in current_members or rid in removed:
                    continue
                if refused & dismissed.get((rid, relation), set()):
                    continue
                session.add(RequestPileMember(
                    pile_id=target.id, relation=relation, request_id=rid,
                    reason=suggestion.reasons.get(key, ""), state="suggested",
                ))
                current_members.add(rid)
                refused |= dismissed.get((rid, relation), set())
                assigned.add((rid, relation))
                added_any = True
            if added_any:
                target.version = target.version + 1
            continue
        eligible = [
            (rid, key) for rid, key in pairs
            if (rid, relation) not in occupied and (rid, relation) not in assigned
        ]
        if len(eligible) < 2:
            continue
        clean: list[tuple] = []
        refused = set()
        for rid, key in eligible:
            if refused & dismissed.get((rid, relation), set()):
                continue
            refused |= dismissed.get((rid, relation), set())
            clean.append((rid, key))
        if len(clean) < 2:
            continue
        pile = RequestPile(id=uuid.uuid4(), relation=relation, label=suggestion.label,
                           state="suggested", version=1)
        session.add(pile)
        for rid, key in clean:
            session.add(RequestPileMember(
                pile_id=pile.id, relation=relation, request_id=rid,
                reason=suggestion.reasons.get(key, ""), state="suggested",
            ))
            assigned.add((rid, relation))
    await session.flush()

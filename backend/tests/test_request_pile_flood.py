"""A flood of requests: the work stays small, rests, goes on and stops. Counts steps, not seconds."""
from __future__ import annotations

import asyncio
import itertools
import logging
import random
import threading
import time
from datetime import date

import pytest
from sqlalchemy import func, select, text

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_pile_safety import _actor, _csv
from townlight_records.audit.logger import write_audit_log
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestPile, RequestPileMember
from townlight_records.request_pile import (
    grouping,
    importing,
    links,
    matching,
    piling,
    service,
    steps,
)
from townlight_records.request_pile.grouping import Pile, read_requests, suggest_piles
from townlight_records.request_pile.queries import get_settings_row
from townlight_records.request_pile.reading import RequestText, read_ask

from . import request_pile_reference as reference
from . import test_request_pile_matching as pairs
from .test_request_pile_grouping import invented_requests

DAY = date(2026, 12, 1)
FORM = ("Please send me all emails, contracts and invoices about the water main replacement at "
        "300 Alder Street from January 1, 2024 through June 30, 2024. ")
VAGUE = "Please look into the noise, the smell and the many trucks behind our quiet little garden."

SAMPLES = invented_requests() + [
    RequestText("", text, pairs.RECEIVED)
    for test in (pairs.test_other_words_for_the_same_request_join,
                 pairs.test_a_conflict_keeps_requests_apart)
    for mark in test.pytestmark for texts in mark.args[1] for text in texts]


def _items(texts):
    return [RequestText(f"{place:06d}", text, DAY) for place, text in enumerate(texts)]


def _word(number: int) -> str:
    return "".join(chr(97 + number // 26 ** place % 26) for place in range(4))


@pytest.fixture
def compared(monkeypatch):
    """How often two requests were compared."""
    calls = {"likeness": 0, "conflict": 0}
    for name in calls:
        real = getattr(matching, name)

        def counted(a, b, name=name, real=real):
            calls[name] += 1
            return real(a, b)

        monkeypatch.setattr(matching, name, counted)
    return calls


def _groups(piles, relation="same_request"):
    return sorted(len(pile.member_keys) for pile in piles if pile.relation == relation)


def test_two_thousand_equal_requests_are_one_pile_after_a_few_comparisons(compared):
    piles = suggest_piles(_items([FORM] * 2_000))
    assert _groups(piles) == [2_000]
    assert sum(compared.values()) < 50


def test_equal_requests_that_the_rules_do_not_join_stay_apart(compared):
    piles = suggest_piles(_items([VAGUE] * 2_000 + [FORM] * 2))
    assert _groups(piles) == [2]
    assert sum(compared.values()) < 1_000


def test_letters_with_other_free_words_are_one_pile(compared):
    piles = suggest_piles(_items(f"{FORM}Greetings, garden {_word(n)}." for n in range(2_000)))
    assert _groups(piles) == [2_000]
    assert sum(compared.values()) < 20_000


def test_two_thousand_different_requests_on_one_shelf_have_a_limit(compared):
    piles = suggest_piles(_items(
        f"Please send the invoices for 300 Alder Street in 2024 with notes by Pat {_word(n).title()}orn."
        for n in range(2_000)))
    assert _groups(piles) == []  # Each one names another person.
    assert _groups(piles, "same_subject") == [2_000]
    assert sum(compared.values()) <= 2_000 * matching.WINDOW * 4


def test_two_thousand_requests_about_other_places_are_hardly_compared(compared):
    streets = ("Alder", "Birch", "Cannery", "Dorset", "Elmira", "Foxglove", "Garnet", "Hollis")
    piles = suggest_piles(_items(
        f"Please send the building permits for {2_100 + n} {streets[n % 8]} Street in {2005 + n % 20}."
        for n in range(2_000)))
    assert _groups(piles) == []
    assert sum(compared.values()) < 60_000


def test_a_person_in_a_big_shelf_never_joins_the_wrong_pile():
    texts = [f"{FORM}Greetings, garden {_word(n)}." for n in range(600)]
    texts += [FORM.replace("300 Alder", "302 Alder"), FORM.replace("June 30", "July 31")]
    groups = [pile.member_keys for pile in suggest_piles(_items(texts))
              if pile.relation == "same_request"]
    assert groups == [tuple(f"{n:06d}" for n in range(600))]


def _shelf_piles(texts):
    """The piles as sets of places, and the things that were compared."""
    items = _items(texts)
    return [{int(key) for key in pile.member_keys} for pile in suggest_piles(items)
            if pile.relation == "same_request"], read_requests(items).things


GREETING = ("Please send the town budget, contracts and all invoices for 2024. "
            "Greetings from {}.")


def test_two_subjects_on_a_crowded_shelf_stay_two_piles():
    """One letter with both words comes first. It must not hold the two subjects together."""
    piles, things = _shelf_piles([GREETING.format("badgers and herons")] + [
        GREETING.format(f"{'badgers' if n % 2 else 'herons'} and {_word(n)}orn")
        for n in range(599)])
    assert len(matching._shelves(things)[0]) == 600 > matching.MOST_ON_SHELF
    pile, = piles
    assert pile == {0, *range(1, 600, 2)}
    assert "heron" in frozenset.intersection(*(things[place].extra for place in pile))


def test_no_free_word_in_common_is_never_a_bundle(monkeypatch):
    """Three words in a ring: each two letters share one, and no word is in all three."""
    things = read_requests(_items(GREETING.format(words) for words in (
        "badgers and herons", "herons and otters", "otters and badgers"))).things
    assert all(matching.likeness(*two) > 0 for two in itertools.combinations(things, 2))
    monkeypatch.setattr(matching, "MOST_ON_SHELF", 2)
    ones, groups = matching._letters(things, [[0], [1], [2]])
    assert groups == [[0, 1], [2]] and [one.extra for one in ones] == [
        {"heron"}, {"otter", "badger"}]


def test_a_crowded_shelf_gives_the_piles_of_every_pair():
    """650 letters on one shelf. The old rules look at each pair and know no crowded shelf."""
    chance = random.Random(3)
    texts = [GREETING.format(" and ".join(
        chance.sample(("badgers", "herons", "otters", "foxes"), chance.choice((1, 1, 2, 3)))
        + ([f"{_word(n)}orn"] if chance.random() < 0.6 else []))) for n in range(650)]
    piles, things = _shelf_piles(texts)
    assert len(matching._shelves(things)[0]) == 650 > matching.MOST_ON_SHELF
    assert sorted(map(len, piles)) == [51, 79, 297]
    assert sorted(map(sorted, piles)) == sorted(
        sorted(group) for group in reference.group_same(things) if len(group) > 1)


def _names(count: int, start: int = 0) -> str:
    return " ".join(f"Zorv Q{_word(start + n)}x." for n in range(count))


def _steps_of(function, *args) -> int:
    async def run():
        work = steps.Work(function, *args)
        await work.done()
        work.result()
        return work.steps
    return asyncio.run(run())


def test_thousands_of_names_with_the_same_first_word_cost_no_more_than_their_words():
    texts = [_names(1_400, 1_400 * n) for n in range(10)]
    learned = [_names(100, 100_000 + 100 * n) for n in range(30)]  # Each one is under the limit.
    assert _steps_of(suggest_piles, _items(texts + learned)) < 200_000


def test_a_crowded_request_gets_no_pile_but_the_same_text_again_does():
    crowded = FORM + _names(1_000)
    assert read_ask(RequestText("a", crowded, DAY)).crowded
    piles = suggest_piles(_items([FORM, crowded, FORM, crowded, crowded + " Thank you, garden."]))
    assert sorted(pile.member_keys for pile in piles if pile.relation == "same_request") == [
        ("000000", "000002"), ("000001", "000003")]
    assert not any("000004" in pile.member_keys for pile in piles)


def test_no_sample_is_crowded():
    assert SAMPLES and not any(read_ask(item).crowded for item in SAMPLES)


@pytest.mark.parametrize("words", [
    "a" * 20_000, "Q" * 20_000, "1-" * 10_000, "A-1-" * 5_000, "INC-2024-0012 " * 1_400,
    "1 Alder St, " * 1_600, "Of of " * 3_300, "to " * 6_600, "January 3, 2024 to " * 1_050,
    "\n" * 20_000, "a@" * 10_000, "Town of A " * 2_000, ". " * 10_000, "1/2/" * 5_000,
])
def test_one_strange_text_is_read_soon(words):
    done = threading.Event()

    def read():
        suggest_piles(_items([words[:20_000], words[:19_990]]))
        done.set()

    threading.Thread(target=read, daemon=True).start()
    assert done.wait(20), "The reading of one text must not take a minute."


# --- the results for normal piles stay ----------------------------------------------------------


def test_equal_requests_as_one_give_the_groups_of_every_pair():
    chance = random.Random(20261225)
    items = list(SAMPLES)
    for _round in range(60):
        some = chance.sample(items, min(len(items), chance.randint(2, 40)))
        many = [item for item in some for _copy in range(chance.choice((1, 1, 1, 2, 3, 7)))]
        chance.shuffle(many)
        things = read_requests([RequestText(f"{place:04d}", item.text, item.received_on)
                                for place, item in enumerate(many)]).things
        assert matching.group_same(things) == reference.group_same(things)


# --- rest, go on, stop ----------------------------------------------------------------------------


def _count(to: int) -> int:
    for _one in range(to):
        steps.step()
        threading.Event().wait(0.0001)
    return to


def test_a_big_pile_is_read_once_and_not_once_for_each_request_in_it():
    keys = tuple(str(n) for n in range(5000))
    big = Pile("same_request", keys, "", {})
    other = Pile("same_request", ("1", "x"), "", {})
    each = piling._piles_of_each([big, other])
    assert len({id(one) for sets in each.values() for one in sets}) == 2
    assert each["same_request", "1"] == [set(keys), {"1", "x"}]


async def test_after_a_cancel_no_step_is_done_and_the_next_try_goes_on():
    work, tries = steps.Work(_count, 3_000), 0
    while True:
        tries += 1
        task = asyncio.create_task(work.done())
        await asyncio.sleep(0.05)
        if task.done():
            break
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.01)
        here = work.steps
        await asyncio.sleep(0.05)
        assert work.steps == here < 3_000
    assert tries > 2 and work.result() == 3_000


async def test_a_cancel_of_a_single_calculation_ends_its_thread():
    before = threading.active_count()
    task = asyncio.create_task(steps.run(_count, 1_000_000))
    await asyncio.sleep(0.05)
    assert threading.active_count() == before + 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)
    assert threading.active_count() == before


async def test_a_calculation_that_nobody_asks_for_rests():
    work = steps.Work(_count, 1_000_000, lease=0.05)
    await asyncio.sleep(0.2)
    here = work.steps
    await asyncio.sleep(0.05)
    assert 0 < work.steps == here
    work.stop()


async def test_the_flag_is_looked_at_all_the_time():
    """The longest part without a look at the flag, in the reading and in the comparing."""
    for texts in ([_names(1_400, 1_400 * n) for n in range(3)],
                  [f"{FORM}Greetings, garden {_word(n)}." for n in range(600)]):
        work = steps.Work(suggest_piles, _items(texts))
        await asyncio.sleep(0.3)
        work.stop()
        for _wait in range(100):
            if not work._thread.is_alive():
                break
            await asyncio.sleep(0.05)
        with pytest.raises(steps.Stopped):
            work.result()


async def test_an_error_in_the_thread_comes_out():
    with pytest.raises(ZeroDivisionError):
        await steps.run(lambda: 1 // 0)


@pytest.mark.parametrize("change", ["go_on", "stop"])
async def test_a_change_in_the_middle_of_a_look_is_not_lost(monkeypatch, change):
    """The time runs out, and in the same moment somebody asks again or stops the calculation."""
    changed, others = threading.Event(), []

    class Clock:
        @staticmethod
        def monotonic():
            if threading.current_thread().name == "request-pile-work" and not changed.is_set():
                changed.set()
                other = threading.Thread(target=getattr(work, change), daemon=True)
                other.start()
                others.append(other)
                other.join(0.1)  # With the lock it waits for the end of this look.
                return late
            return real()

    real = time.monotonic
    ready = threading.Event()

    def calculate():
        ready.wait(5)
        steps.step()
        return "done"

    work = steps.Work(calculate, lease=1_000)
    late = real() + 1_500
    monkeypatch.setattr(steps, "time", Clock)
    ready.set()
    for _wait in range(100):
        if not work._thread.is_alive():
            break
        await asyncio.sleep(0.02)
    alive = work._thread.is_alive()
    work.stop()
    assert changed.is_set() and not alive
    if change == "stop":
        with pytest.raises(steps.Stopped):
            work.result()
    else:
        assert work.result() == "done"




# --- an import ------------------------------------------------------------------------------------

ALDER = "Send the 2015 road plan for Alder Street."


@pytest.fixture
def slow(monkeypatch):
    """The calculation of the piles takes until `slow.set()`."""
    gate, calculate = threading.Event(), piling._calculate
    gate.set()
    gate.steps = 0

    def wait(*args):
        while not gate.is_set():
            steps.step()
            gate.steps += 1
            threading.Event().wait(0.002)
        return calculate(*args)

    monkeypatch.setattr(piling, "_calculate", wait)
    monkeypatch.setattr(service, "AT_ONCE", 1)  # An import in steps, as with very many requests.
    yield gate
    gate.set()


async def _preview(*names):
    async with session_factory() as session:
        preview = await importing.preview_import(
            session, [(f"{names[0]}.csv", _csv([
                ["2027-08-23", f"{name} Quill", f"{name}@example.org", ALDER] for name in names]))],
            actor=await _actor(session), settings=await get_settings_row(session))
        await session.commit()
        return preview.id


async def _add(import_id):
    async with session_factory() as session:
        result = await service.add_import_with_suggestions(
            session, import_id, actor=await _actor(session), native_role="records-staff")
        await session.commit()
        return result


async def _pile():
    """The one pile: its id and version, and the state of each member by name."""
    async with session_factory() as session:
        pile, = await session.scalars(select(RequestPile).where(
            RequestPile.relation == "same_request"))
        members = await session.execute(
            select(RecordsRequest.requester_name, RequestPileMember.state)
            .join(RequestPileMember, RequestPileMember.request_id == RecordsRequest.id)
            .where(RequestPileMember.pile_id == pile.id))
        return pile.id, pile.version, dict(members.tuples().all())


async def _until(gate):
    while not gate.steps:
        await asyncio.sleep(0.02)


async def test_a_person_can_confirm_a_pile_while_an_import_calculates(native_api, slow):
    await _add(await _preview("Ada", "Ben"))
    pile_id, version, _members = await _pile()
    second = await _preview("Fay")
    slow.clear()
    task = asyncio.create_task(_add(second))
    await _until(slow)
    async with session_factory() as session:
        await session.execute(text("SET LOCAL lock_timeout = '300ms'"))
        # The new request is in the list already, and a person can work.
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 3
        await service.decide_pile(session, pile_id, "confirm", [], version,
                                  actor=await _actor(session), native_role="records-staff")
        await session.commit()
    slow.set()
    assert (await asyncio.wait_for(task, 20))["piles"] == 1
    assert await _pile() == (pile_id, version + 2, {
        "Ada Quill": "confirmed", "Ben Quill": "confirmed", "Fay Quill": "suggested"})


async def test_an_import_that_stops_in_the_piles_is_finished_by_the_same_call(native_api, slow):
    first = await _preview("Ada", "Ben")
    slow.clear()
    task = asyncio.create_task(_add(first))
    await _until(slow)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    slow.set()
    result = await _add(first)
    assert (result["added"], result["piles"]) == (2, 1)
    assert set((await _pile())[2]) == {"Ada Quill", "Ben Quill"}


async def test_a_dismissed_flood_stays_apart_without_a_look_at_each_pair(native_api):
    names = [f"N{_word(n)}" for n in range(300)]
    await _add(await _preview(*names))
    pile_id, version, members = await _pile()
    assert len(members) == 300
    async with session_factory() as session:
        await service.decide_pile(session, pile_id, "dismiss", [], version,
                                  actor=await _actor(session), native_role="records-staff")
        await session.commit()
    await _add(await _preview("Ada", "Ben"))
    async with session_factory() as session:
        suggested = (await session.scalars(
            select(RequestPileMember.request_id)
            .join(RequestPile, RequestPile.id == RequestPileMember.pile_id)
            .where(RequestPile.state == "suggested", RequestPile.relation == "same_request"))).all()
        # The two new ones and one of the old ones: two of the old ones never come together again.
        assert len(suggested) == 3


# --- piles that wait, and texts that nobody can read ------------------------------------------------


async def _waits():
    async with session_factory() as session:
        return await piling.piles_wait(session)


async def _touch(name, words):
    async with session_factory() as session:
        await session.execute(text(
            "UPDATE records_requests SET description = :words WHERE requester_name = :name"),
            {"words": words, "name": name})
        await session.commit()


def _during(monkeypatch, *changes):
    """Something changes during the first calculations. Gives the list of the calculations."""
    left, calls, ready = list(changes), [], piling.PileJob.ready

    async def meanwhile(self, session, *args):
        result = await ready(self, session, *args)
        calls.append(1)
        if left:
            await left.pop(0)()
        return result

    monkeypatch.setattr(piling.PileJob, "ready", meanwhile)
    return calls


async def test_an_import_goes_on_until_no_pile_waits(native_api, slow, monkeypatch):
    calls = _during(monkeypatch, lambda: _touch("Ada Quill", ALDER + " Thank you."))
    result = await _add(await _preview("Ada", "Ben", "Cy"))
    assert len(calls) == 2 and not await _waits()
    assert result["piles"] == 1 and service.PILES_WAIT not in result["message"]
    assert result["piles_wait"] is False


async def test_after_the_last_try_the_clerk_hears_that_the_piles_wait(
        native_api, slow, monkeypatch):
    calls = _during(monkeypatch, *(
        lambda n=n: _touch("Ada Quill", f"{ALDER} Garden {_word(n)}.") for n in range(5)))
    preview = await _preview("Ada", "Ben", "Cy")
    result = await _add(preview)
    assert len(calls) == 5 and await _waits()
    assert result["message"].endswith(service.PILES_WAIT)
    assert result["piles_wait"] is True
    # The sentence is true: the same import again finishes them.
    result = await _add(preview)
    assert not await _waits() and service.PILES_WAIT not in result["message"]
    assert result["piles_wait"] is False


async def _turn(enabled):
    async with session_factory() as session:
        view = await service.set_ai(session, enabled, actor=await _actor(session),
                                    native_role="local-admin")
        await session.commit()
        return view


async def test_ai_off_says_when_piles_wait_and_a_second_off_finishes_them(
        native_api, slow, monkeypatch):
    await _add(await _preview("Ada", "Ben", "Cy"))
    await _turn(True)
    _during(monkeypatch, *(
        lambda n=n: _touch("Ada Quill", f"{ALDER} Garden {_word(n)}.") for n in range(5)))
    view = await _turn(False)
    assert (view["enabled"], view["message"]) == (False, service.PILES_WAIT_AI) and await _waits()
    assert view["piles_wait"] is True
    view = await _turn(False)
    assert (view["message"], view["piles_wait"]) == ("", False) and not await _waits()


@pytest.mark.parametrize("what", ["ai", "import"])
async def test_the_audit_log_is_free_while_the_piles_are_calculated(native_api, monkeypatch, what):
    """In one transaction, with few requests. Each other change in Townlight waits for the log."""
    await _add(await _preview("Ada", "Ben"))
    await _turn(True)
    second, free = await _preview("Cy"), []

    async def write():
        async with session_factory() as session:
            await session.execute(text("SET LOCAL lock_timeout = '500ms'"))
            await write_audit_log(session=session, action="other-work", resource_type="x",
                                  resource_id="x", user_id=None, commit=False)
            free.append(True)
            await session.rollback()

    calls = _during(monkeypatch, write)
    await (_turn(False) if what == "ai" else _add(second))
    assert calls and free == [True]


@pytest.mark.parametrize("where", [
    (links, "read_ask"), (grouping, "read_ask_with_names"), (service, "suggest_marks")])
async def test_one_text_that_nobody_can_read_does_not_stop_the_others(
        native_api, monkeypatch, caplog, where):
    module, name = where
    real = getattr(module, name)

    def fails(item, *args):
        if "Zebra" in item.text:
            raise ValueError(item.text)
        return real(item, *args)

    await _add(await _preview("Zoe"))
    await _touch("Zoe Quill", "Zebra secret words.")
    monkeypatch.setattr(module, name, fails)
    with caplog.at_level(logging.ERROR):
        result = await _add(await _preview("Ada", "Ben"))
    assert result["piles"] == 1 and not await _waits()
    assert set((await _pile())[2]) == {"Ada Quill", "Ben Quill"}
    assert "could not read the words of request" in caplog.text
    assert "ValueError" in caplog.text and "Zebra" not in caplog.text

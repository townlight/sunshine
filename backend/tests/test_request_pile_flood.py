"""A flood of requests: the work stays small, rests, goes on and stops. Counts steps, not seconds."""
from __future__ import annotations

import asyncio
import random
import threading
from datetime import date

import pytest

from townlight_records.request_pile import matching, steps
from townlight_records.request_pile.grouping import read_requests, suggest_piles
from townlight_records.request_pile.reading import RequestText, read_ask

from . import test_request_pile_matching as pairs
from .request_pile_reference import group_same as group_every_pair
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


@pytest.mark.parametrize("text", [
    "a" * 20_000, "Q" * 20_000, "1-" * 10_000, "A-1-" * 5_000, "INC-2024-0012 " * 1_400,
    "1 Alder St, " * 1_600, "Of of " * 3_300, "to " * 6_600, "January 3, 2024 to " * 1_050,
    "\n" * 20_000, "a@" * 10_000, "Town of A " * 2_000, ". " * 10_000, "1/2/" * 5_000,
])
def test_one_strange_text_is_read_soon(text):
    done = threading.Event()

    def read():
        suggest_piles(_items([text[:20_000], text[:19_990]]))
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
        assert matching.group_same(things) == group_every_pair(things)


# --- rest, go on, stop ----------------------------------------------------------------------------


def _count(to: int) -> int:
    for _one in range(to):
        steps.step()
        threading.Event().wait(0.0001)
    return to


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



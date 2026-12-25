"""Reuse of released copies: a named person says who may have a copy, Townlight only offers it.

`mark_01` and so on in a test name is the pass mark in the plan for the reuse of cleared records.
All names, places and files are made up.
"""

import asyncio
import json
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy import func, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_answers import Desk, _alembic, everything, stored
from tests.test_townlight_core_migration_gates import _ephemeral_db_sync_url
from tests.test_townlight_core_migration_gates import fresh_db as fresh_db  # noqa: PLC0414
from townlight_records.audit.logger import verify_chain
from townlight_records.models.audit import AuditLog
from townlight_records.models.records_files import ReleaseCopyReuse
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import RequestMark
from townlight_records.request_pile import answers, released_before
from townlight_records.request_pile.grouping import same_requests, suggest_piles
from townlight_records.request_pile.reading import RequestText
from townlight_records.requests import reuse

PLAN = "Please send the 2020 road plan for Alder Street."
MINE = "Please send my personnel file from 2020."


class Office(Desk):
    """A records office that answers requests with released copies."""

    async def request(self, words=PLAN, **changes):
        return await super().request(words, **changes)

    async def answered(self, words=PLAN, title="Road plan", *, status="release-ready copy",
                       close=True, **changes):
        """A request that a person answered with one released copy. Nobody said who may have it."""
        request_id = await self.request(words, **changes)
        await self.attach(request_id, title, status=status)
        await self.decided(request_id, status)
        await self.press(await self.view(request_id))
        if close:
            await self.finish(request_id)
        return request_id

    async def decided(self, request_id, status="release-ready copy", basis="Open record"):
        await self.act(request_id, "add-records-exemption-decision", {
            "exemptionSource": "FILE-1", "exemptionKind": "Read by a person",
            "exemptionFinding": "Read", "exemptionBasis": basis,
            "exemptionDecision": "redact" if status == "redacted copy" else "release"})

    async def copies(self, request_id, expected=200):
        body = await self.call("GET", f"/requests/{request_id}/copies", expected)
        return body["items"] if expected == 200 else body

    async def say(self, request_id, audience="anyone", expected=200, copy=None, **changes):
        copy = copy or (await self.copies(request_id))[0]
        return await self.call(
            "PUT", f"/requests/{request_id}/copies/{copy['copy_id']}/reuse", expected, json={
                "audience": audience, "reason": "", "checked": False, "version": copy["version"],
                **changes})

    async def before(self, request_id, expected=200):
        return await self.call("GET", f"/requests/{request_id}/released-before", expected)

    async def shared(self, words=PLAN, title="Road plan", **changes):
        """An answered request, and a person said that anyone may have its copy."""
        request_id = await self.answered(words, title, **changes)
        return request_id, await self.say(request_id)


@pytest.fixture
def office(native_api):
    return Office(native_api)


async def audit_entries(action):
    async with session_factory() as session:
        assert (await verify_chain(session))[0]
        return list(await session.scalars(
            select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)))


# --- the answer of a person ---------------------------------------------------------------------


async def test_mark_01_a_released_copy_has_no_answer_until_a_person_gives_one(office):
    request_id = await office.answered()
    item, = await office.copies(request_id)
    assert (item["audience"], item["version"], item["decided_by"], item["decided_on"]) == (
        None, 0, "", None)
    assert (item["title"], item["can_offer"], item["why_not"], item["warning"]) == (
        "Road plan", True, None, "")
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(ReleaseCopyReuse)) == 0


async def test_mark_18_closing_asks_for_no_answer(office):
    request_id = await office.answered(close=False)
    assert await office.finish(request_id) == ["export", "package", "fulfil", "close"]
    assert (await stored(request_id)).status == RequestStatus.CLOSED


async def test_a_named_person_answers_and_can_change_the_answer(office):
    request_id = await office.answered()
    before = await everything()
    said = await office.say(request_id)
    assert (said["audience"], said["version"], said["decided_by"], said["reason"]) == (
        "anyone", 1, "Synthetic Records Officer", "")
    assert said["decided_on"] is not None and [said] == await office.copies(request_id)
    said = await office.say(request_id, "withdrawn", reason="  The map was wrong.  ")
    assert (said["audience"], said["version"], said["reason"]) == (
        "withdrawn", 2, "The map was wrong.")
    # To take a "no" back, the person must say that they checked.
    assert said["needs_check"] is True
    assert await office.say(request_id, expected=422) == released_before.CHECK_FIRST
    assert (await office.say(request_id, checked=True))["audience"] == "anyone"
    assert (await office.say(request_id, "requester_only"))["version"] == 4
    # An answer changes no request: no status, no public line, no approval.
    assert await everything() == before

    entries = await audit_entries("release-copy-reuse-set")
    item, = await office.copies(request_id)
    assert [(e.details["old"], e.details["new"], e.details["reason"]) for e in entries] == [
        (None, "anyone", ""), ("anyone", "withdrawn", "The map was wrong."),
        ("withdrawn", "anyone", ""), ("anyone", "requester_only", "")]
    assert all(e.user_id == office.actor_id and not e.ai_generated for e in entries)
    assert all((e.details["copy_id"], e.details["sha256"], e.details["warning_shown"]) == (
        item["copy_id"], item["sha256"], False) for e in entries)
    # The list of audit entries shows the note, so it names no copy.
    assert not any("Road plan" in e.details["note"] for e in entries)


async def test_an_answer_that_is_refused_saves_nothing(office):
    request_id = await office.answered()
    other = await office.answered(title="Bridge plan")
    copy, = await office.copies(request_id)
    before = await everything()
    assert await office.say(request_id, "withdrawn", 422) == released_before.SAY_WHY
    assert await office.say(request_id, "withdrawn", 422, reason=" \n ") == released_before.SAY_WHY
    assert await office.say(request_id, expected=409, version=1) == released_before.CHOICE_CHANGED
    assert await office.say(other, expected=404, copy=copy) == released_before.NO_COPY
    assert await office.say(str(uuid.uuid4()), expected=404, copy=copy) == (
        "This request was not found.")
    assert await office.say(request_id, expected=422, reason="x" * 2001) == released_before.REASON_LONG
    assert await office.say(request_id, expected=422, reason="a\x00b") == released_before.REASON_SIGNS
    for wrong in ({"audience": "all"}, {"audience": None}, {"checked": "yes"}, {"version": -1},
                  {"extra": 1}):
        await office.say(request_id, expected=422, **wrong)
    assert (await office.copies(request_id))[0]["version"] == 0
    assert await everything() == before
    assert await audit_entries("release-copy-reuse-set") == []


async def test_an_open_request_gets_no_answer_yet(office):
    request_id = await office.answered(close=False)
    item, = await office.copies(request_id)
    assert (item["can_offer"], item["why_not"]) == (False, reuse.NOT_ANSWERED)
    for audience in ("anyone", "requester_only", "withdrawn"):
        assert await office.say(request_id, audience, 422, reason="x") == reuse.NOT_ANSWERED


async def test_only_a_signed_in_clerk_can_read_or_answer(office):
    request_id = await office.answered()
    copy, = await office.copies(request_id)
    office.headers = {}
    await office.copies(request_id, 401)
    await office.say(request_id, expected=401, copy=copy)
    await office.before(request_id, 401)
    await office.call("GET", "/requests", 401, params={"view": "answered"})


@pytest.mark.parametrize(("words", "title", "name"), [
    (MINE, "File 7", "Eve Marsh"),
    ("Send OUR water bills for 2020.", "File 7", "Eve Marsh"),
    ("Send all records about me from 2020.", "File 7", "Eve Marsh"),
    ("Quiero copias de mi expediente de 2020.", "File 7", "Eve Marsh"),
    ("The 2020 report on Marsh, please.", "File 7", "Eve Marsh"),
    (PLAN, "marsh_e 2020", "Eve Marsh"),
    (PLAN, "File 7", "Kai Txt"),
    ("The 2020 report on Will.", "File 7", "Will May"),
    ("The 2020 report on Rene Zuniga.", "File 7", "René Zúñiga"),
])
async def test_the_warning_asks_for_one_more_check(office, words, title, name):
    request_id = await office.answered(words, title, name=name)
    item, = await office.copies(request_id)
    assert (item["warning"], item["needs_check"]) == (reuse.WARNING, True)
    assert await office.say(request_id, expected=422) == released_before.CHECK_FIRST
    assert (await office.say(request_id, "requester_only"))["audience"] == "requester_only"
    assert (await office.say(request_id, checked=True))["audience"] == "anyone"
    assert [e.details["warning_shown"] for e in await audit_entries("release-copy-reuse-set")] == [
        True, True]


def test_words_that_only_look_like_my_words_give_no_warning():
    for words in ("Send me the 2020 mining plan.", "The hour log of the Myrtle Street tour.",
                  "Email me the minutes of the board."):
        assert not reuse.own_words(words)
    for words in ("MY file", "file about\nme", "It is mine.", "Send ｍｙ file", "nuestras cuentas"):
        assert reuse.own_words(words)


def test_mark_19_no_sentence_says_that_a_copy_is_safe():
    sentences = {value for module in (reuse, released_before) for name, value in vars(module).items()
                 if name.isupper() and not name.startswith("_") and isinstance(value, str)}
    assert len(sentences) > 8
    for sentence in sentences:
        assert len(sentence) <= 300 and not set(sentence) & set("<>{}`\\") and "://" not in sentence
        assert not any(word in sentence.lower() for word in (
            "safe", "no warning", "no private", "cleared", "sure"))


async def test_two_answers_from_the_same_start(office):
    request_id = await office.answered()
    copy, = await office.copies(request_id)
    path = f"/desktop/v1/request-pile/requests/{request_id}/copies/{copy['copy_id']}/reuse"
    results = await asyncio.gather(*(office.api.put(path, headers=office.headers, json={
        "audience": audience, "reason": "", "checked": False, "version": 0})
        for audience in ("anyone", "requester_only")))
    assert sorted(result.status_code for result in results) == [200, 409]
    assert (await office.copies(request_id))[0]["version"] == 1


# --- what may be offered -------------------------------------------------------------------------


async def change(statement, **values):
    async with session_factory() as session:
        done = await session.execute(sa.text(statement), values)
        assert done.rowcount > 0, statement
        await session.commit()


async def verified(copy_id, **options):
    async with session_factory() as session:
        return await reuse.verified_release(session, uuid.UUID(copy_id), **options)


async def test_mark_02_only_the_answer_anyone_makes_a_copy_ready_to_offer(office):
    request_id = await office.answered()
    copy_id = (await office.copies(request_id))[0]["copy_id"]
    assert await verified(copy_id) is None
    await office.say(request_id)
    found = await verified(copy_id)
    assert (str(found.copy.id), str(found.request.id), found.title) == (
        copy_id, request_id, "Road plan")
    await office.say(request_id, "requester_only")
    assert await verified(copy_id) is None
    await office.say(request_id)
    await office.say(request_id, "withdrawn", reason="Wrong map")
    assert await verified(copy_id) is None
    assert await verified(str(uuid.uuid4())) is None


ARTIFACT = "UPDATE request_artifacts SET {} WHERE request_id = :r AND kind = 'release-package'"
COPY = "UPDATE request_release_copies SET {} WHERE id = :c"


@pytest.mark.parametrize(("statement", "why"), [
    ("UPDATE records_requests SET fulfilled_at = NULL WHERE id = :r", "NOT_ANSWERED"),
    ("UPDATE records_requests SET response_draft = 'Other words' WHERE id = :r", "NO_APPROVAL"),
    ("UPDATE records_requests SET approved_at = NULL WHERE id = :r", "NO_APPROVAL"),
    ("DELETE FROM request_publications WHERE request_id = :r", "NO_APPROVAL"),
    ("UPDATE records_requests SET description = 'Other words' WHERE id = :r", "NOT_IN_PACKAGE"),
    (ARTIFACT.format("completed_at = NULL, export_path = NULL"), "NOT_IN_PACKAGE"),
    (ARTIFACT.format("response_sha256 = repeat('a', 64)"), "NOT_IN_PACKAGE"),
    (ARTIFACT.format("copies_sha256 = repeat('a', 64)"), "NOT_IN_PACKAGE"),
    (ARTIFACT.format("content = 'nothing'"), "NOT_IN_PACKAGE"),
    (ARTIFACT.format("created_at = created_at - interval '1 day'"), "NOT_IN_PACKAGE"),
    # How the import of an old Townlight file stores its packages.
    (ARTIFACT.format("response_sha256 = '', copies_sha256 = NULL, words_sha256 = NULL"),
     "OLD_FILE"),
    ("UPDATE documents SET department_id = gen_random_uuid()", "IN_DEPARTMENT"),
    (COPY.format("file_name = 'plan.pdf (typed reference marker)'"), "MARKER"),
    ("UPDATE documents SET file_hash = (SELECT sha256 FROM request_release_copies WHERE id = :c)",
     "NOT_BLACKED_OUT"),
    (("INSERT INTO request_release_copies (id, request_id, attachment_id, original_path,"
     " stored_path,"
     " file_name, sha256, status, note, added_by, size_bytes, actor_id, position)"
     " SELECT gen_random_uuid(), request_id, attachment_id, 'x', 'x', 'x', 'x', status, '', 'x', 1,"
     " actor_id, position + 1 FROM request_release_copies WHERE id = :c"), "REPLACED"),
    ("""UPDATE documents SET metadata = '{"planning_source": {"source_id": "p", "sha256": "x"}}'""",
     "SOURCE_CLOSED"),
])
async def test_marks_12_13_each_missing_proof_stops_the_offer(office, statement, why):
    request_id = await office.answered(status="redacted copy")
    item = await office.say(request_id)
    assert await verified(item["copy_id"]) is not None
    await change(statement, **{key: uuid.UUID(value) for key, value in (
        ("r", request_id), ("c", item["copy_id"])) if f":{key}" in statement})
    assert await verified(item["copy_id"]) is None
    if why == "REPLACED":
        return
    now, = await office.copies(request_id)
    assert (now["can_offer"], now["why_not"]) == (False, getattr(reuse, why))
    # A "no" stays possible, a new "yes" does not.
    assert await office.say(request_id, expected=422) == getattr(reuse, why)
    if why != "NOT_ANSWERED":
        await office.say(request_id, "withdrawn", reason="Not right")
        assert await office.say(request_id, expected=422, checked=True) == getattr(reuse, why)


async def test_mark_13_a_replaced_copy_gets_no_yes(office):
    request_id = await office.request()
    await office.decided(request_id)
    attachment = await office.attach(request_id)
    old, = await office.copies(request_id)
    await office.attach_copy(request_id, attachment)
    await office.press(await office.view(request_id))
    await office.finish(request_id)
    new, = await office.copies(request_id)
    assert new["copy_id"] != old["copy_id"]
    assert await office.say(request_id, expected=422, copy=old) == reuse.REPLACED
    assert (await office.say(request_id))["copy_id"] == new["copy_id"]


async def test_one_no_counts_for_the_same_file_in_another_answer(office):
    one, item = await office.shared()
    two, other = await office.shared()
    await change("UPDATE request_release_copies SET sha256 = :sha WHERE id = :c",
                 sha=item["sha256"], c=uuid.UUID(other["copy_id"]))
    assert await verified(item["copy_id"]) is not None
    await office.say(two, "requester_only")
    assert await verified(item["copy_id"]) is None
    now, = await office.copies(one)
    assert now["why_not"] == reuse.SAID_NO
    # The reason gives nothing of the other answer away.
    assert (await stored(two)).public_tracking_number not in now["why_not"]


async def test_two_departments_do_not_share_a_copy(office):
    request_id, item = await office.shared()
    one, two = uuid.uuid4(), uuid.uuid4()
    for first, second, fits in ((None, one, True), (one, None, True), (one, one, True),
                                (one, two, False)):
        await change("UPDATE records_requests SET department_id = :d WHERE id = :r",
                     d=first, r=uuid.UUID(request_id))
        found = await verified(
            item["copy_id"], for_request=RecordsRequest(department_id=second))
        assert (found is not None) is fits


# --- finding an earlier answer -------------------------------------------------------------------


def secrets_of(item, *more):
    return [item["title"], item["file_name"], item["sha256"], item["copy_id"], *more]


def assert_nothing_of(body, item, *more):
    for value in secrets_of(item, *more):
        assert value not in json.dumps(body), value


async def test_a_copy_that_anyone_may_have_is_offered_with_its_facts(office):
    request_id, item = await office.shared(title="Alder road plan", name="Ada Quill")
    new = await office.request(name="Bea Quill")
    before = await everything()
    body = await office.before(new)
    assert (body["looked_at"], body["limit_reached"], body["why_none"]) == (1, False, None)
    offer, = body["items"]
    today = datetime.now(ZoneInfo("UTC")).date().isoformat()
    number = (await stored(request_id)).public_tracking_number
    assert offer == {
        **{key: item[key] for key in ("copy_id", "title", "file_name", "size_bytes", "sha256",
                                      "status")},
        "number": number, "released_on": today, "released_by": "Synthetic Records Officer",
        "why": offer["why"], "version": 1, "attached": False, "decisions_note": "",
        "decisions": [{"decision": "release", "basis": "Open record", "person": "records staff",
                       "on": today}],
        "new_basis": f"Same copy as released in {number}"}
    assert "Same period: calendar year 2020." in offer["why"] or "2020" in offer["why"]
    assert "Quill" not in json.dumps(body) and "stored_path" not in offer
    assert await everything() == before


async def test_mark_01_after_the_update_nothing_is_offered(office):
    request_id = await office.answered()
    new = await office.request()
    body = await office.before(new)
    assert body == {"looked_at": 0, "limit_reached": False, "why_none": None, "items": []}
    item, = await office.copies(request_id)
    await office.say(request_id)
    assert [offer["copy_id"] for offer in (await office.before(new))["items"]] == [item["copy_id"]]


@pytest.mark.parametrize("audience", [None, "requester_only", "withdrawn"])
async def test_mark_02_a_copy_without_a_yes_leaves_no_trace(office, audience):
    request_id = await office.answered(title="Alder road plan", name="Ada Quill")
    if audience is not None:
        await office.say(request_id)
        await office.say(request_id, audience, reason="It shows a private yard")
    item, = await office.copies(request_id)
    twin, new = await office.request(name="Bea Quill"), await office.request(name="Cy Quill")
    await office.pile(request_id, twin, new)
    body = await office.before(new)
    assert body == {"looked_at": 0, "limit_reached": False, "why_none": None, "items": []}
    number = (await stored(request_id)).public_tracking_number
    for path in (f"/requests/{new}", f"/requests/{new}/answer", f"/requests/{new}/copies"):
        assert_nothing_of(await office.call("GET", path), item, number, "private yard")


async def test_mark_02_a_yes_and_a_no_in_one_answer(office):
    request_id = await office.request()
    await office.attach(request_id, "Alder road plan")
    await office.attach(request_id, "Alder claim of a neighbour")
    await office.decided(request_id, basis="Open record")
    await office.decided(request_id, basis="The neighbour agreed to the claim")
    await office.press(await office.view(request_id))
    await office.finish(request_id)
    plan, claim = await office.copies(request_id)
    await office.say(request_id, copy=plan)
    new = await office.request()
    offer, = (await office.before(new))["items"]
    # A decision has no link to a document, so none is shown: it could be about the other copy.
    assert (offer["title"], offer["decisions"], offer["decisions_note"]) == (
        "Alder road plan", [], released_before.OTHER_DECISIONS)
    assert_nothing_of(offer, claim, "neighbour")
    await office.say(request_id, "requester_only", copy=claim)
    offer, = (await office.before(new))["items"]
    assert_nothing_of(offer, claim, "neighbour")
    claim = (await office.copies(request_id))[1]
    await office.say(request_id, copy=claim)
    offers = (await office.before(new))["items"]
    assert [len(offer["decisions"]) for offer in offers] == [2, 2]


async def test_decisions_that_do_not_fit_the_copy_are_not_shown(office):
    request_id = await office.request()
    await office.attach(request_id)
    await office.decided(request_id)
    await office.act(request_id, "add-records-exemption-decision", {
        "exemptionSource": "A private letter", "exemptionKind": "x", "exemptionFinding": "y",
        "exemptionDecision": "exempt", "exemptionBasis": "It is about a neighbour"})
    await office.press(await office.view(request_id))
    await office.finish(request_id)
    await office.say(request_id)
    offer, = (await office.before(await office.request()))["items"]
    assert [row["decision"] for row in offer["decisions"]] == ["release"]
    assert "neighbour" not in json.dumps(offer) and "private letter" not in json.dumps(offer)


async def test_mark_03_a_personnel_file_is_offered_to_nobody(office):
    request_id = await office.answered(MINE, "Personnel file", name="Ada Quill")
    await office.say(request_id, "requester_only")
    item, = await office.copies(request_id)
    for name in ("Bea Quill", "Ada Quill"):
        body = await office.before(await office.request(MINE, name=name))
        assert (body["items"], body["looked_at"]) == ([], 0)
        assert_nothing_of(body, item)


async def test_mark_04_my_words_get_no_offer_by_either_way(office):
    words = "Please send my 2020 road plan for Alder Street."
    request_id = await office.answered()
    await office.say(request_id)
    item, = await office.copies(request_id)
    new = await office.request(words)
    await office.pile(request_id, new)
    body = await office.before(new)
    assert body == {"looked_at": 0, "limit_reached": False, "items": [],
                    "why_none": released_before.ABOUT_SELF}
    assert_nothing_of(body, item)


async def test_a_vague_an_unread_an_empty_and_a_done_request_get_no_offer(office):
    request_id, _item = await office.shared()
    vague, unread, empty = [await office.request(words) for words in (PLAN, PLAN, " \n")]
    async with session_factory() as session:
        session.add(RequestMark(request_id=uuid.UUID(vague), kind="too_vague", reason="x",
                                state="suggested"))
        await session.commit()
    await office.unread_file(unread)
    for new, why in ((vague, released_before.TOO_VAGUE), (unread, answers.UNREAD_FILE),
                     (empty, released_before.NO_TEXT),
                     (request_id, "This request is already answered or closed.")):
        body = await office.before(new)
        assert (body["items"], body["looked_at"], body["why_none"]) == ([], 0, why)
    await office.decide(vague, "too_vague", "dismiss")
    await office.decide(unread, "needs_reading", "dismiss")
    assert len((await office.before(vague))["items"]) == 1
    assert len((await office.before(unread))["items"]) == 1


async def test_marks_12_13_a_copy_that_fails_a_check_leaves_no_trace(office):
    request_id, item = await office.shared()
    new = await office.request()
    await office.pile(request_id, new)
    assert len((await office.before(new))["items"]) == 1
    await change("UPDATE documents SET department_id = gen_random_uuid()")
    body = await office.before(new)
    assert (body["items"], body["looked_at"]) == ([], 0)
    await change("UPDATE documents SET department_id = NULL")
    await change(COPY.format("file_name = 'plan (typed reference marker)'"),
                 c=uuid.UUID(item["copy_id"]))
    body = await office.before(new)
    assert body["items"] == [] and body["why_none"] is None
    assert_nothing_of(body, {**item, "file_name": "plan (typed"})


@pytest.mark.parametrize("words", [
    "Please send the 2024 budget for the water fund.",      # another year
    "Please send the 2023 overtime report for the water fund.",
    "Please send the inspection cards for 14 Kestrel Lane in 2023.",
])
async def test_mark_15_the_same_subject_is_not_enough(office, words):
    await office.shared("Please send the 2023 budget for the water fund.", "Budget 2023")
    await office.shared("Please send the police reports for 14 Kestrel Lane in 2023.", "Reports",
                        name="Bea Quill")
    body = await office.before(await office.request(words))
    assert (body["looked_at"], body["items"], body["why_none"]) == (2, [], None)
    same = await office.before(
        await office.request("Please send the 2023 budget for the water fund."))
    assert [offer["title"] for offer in same["items"]] == ["Budget 2023"]


async def test_a_confirmed_pile_is_the_second_way_in(office):
    request_id, item = await office.shared()
    other = "Could you mail the drawings of the works near the school?"
    new = await office.request(other)
    assert (await office.before(new))["items"] == []
    for options in ({"state": "suggested"}, {"relation": "same_subject"}):
        await office.pile(request_id, new, **options)
    await office.pile(request_id, suggested=(new,))
    await office.pile(new, suggested=(request_id,))
    assert (await office.before(new))["items"] == []
    await office.pile(request_id, new)
    offer, = (await office.before(new))["items"]
    number = (await stored(request_id)).public_tracking_number
    assert (offer["copy_id"], offer["why"]) == (
        item["copy_id"], f"A person confirmed that this request and {number} ask for the same.")
    # Found in both ways, it stands there once.
    both = await office.request()
    await office.pile(request_id, both)
    offer, = (await office.before(both))["items"]
    assert offer["why"].startswith("A person confirmed") and "2020" in offer["why"]


async def test_mark_17_no_ai_is_needed_or_used(office, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("no model may be called")

    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", no_network)
    monkeypatch.setattr("httpx.HTTPTransport.handle_request", no_network)
    await office.shared()
    assert len((await office.before(await office.request()))["items"]) == 1
    async with session_factory() as session:
        assert not await session.scalar(sa.text("SELECT count(*) FROM request_pile_ai WHERE enabled"))


async def test_the_search_has_a_limit_and_says_so(office, monkeypatch):
    await office.shared("Please send the 2019 budget for the water fund.", "Old")
    await office.shared(title="New")
    monkeypatch.setattr(released_before, "MOST_LOOKED_AT", 1)
    body = await office.before(await office.request())
    assert (body["looked_at"], body["limit_reached"]) == (1, True)
    assert [offer["title"] for offer in body["items"]] == ["New"]
    monkeypatch.setattr(released_before, "MOST_LOOKED_AT", 2)
    assert (await office.before(await office.request()))["limit_reached"] is False


def test_one_against_many_gives_the_same_answer_as_the_piles():
    items = [RequestText(str(index), text, date(2027, 6, 1)) for index, text in enumerate(SAMPLES)]
    together = {frozenset(pile.member_keys) for pile in suggest_piles(items)
                if pile.relation == "same_request"}
    for item in items:
        mates = set().union(*(group for group in together if item.key in group)) - {item.key}
        found = same_requests(item, [other for other in items if other.key != item.key])
        assert set(found) == mates, item.text
    assert together == {frozenset({"0", "1"}), frozenset({"2", "3"})}


SAMPLES = (
    "Please send the police report for 14 Kestrel Lane in March 2022.",
    "I want the police report for 14 Kestrel Lane, March 2022.",
    "Please send the 2020 road plan for Alder Street.",
    "The 2020 road plan for Alder Street, please.",
    "Please send the police report for 16 Kestrel Lane in March 2022.",
    "Please send the police report for 14 Kestrel Lane in March 2023.",
)


def test_the_largest_search_takes_at_most_five_seconds():
    streets = ["Kestrel Lane", "Thistle Court", "Mallow Street", "Fennwick Road"]
    records = ["building permits and inspection cards", "septic records and property card",
               "drainage report", "invoices and correspondence", "police log and call sheets"]
    items = [RequestText(f"T{index:04d}", (
        f"Hello, please send me the {records[index % 5]} for {10 + index % 400} "
        f"{streets[index % 4]} for calendar year {2000 + index % 25}. " + "Thank you. " * 5),
        date(2027, 6, 15)) for index in range(released_before.MOST_LOOKED_AT + 1)]
    started = time.perf_counter()
    found = same_requests(items[0], items[1:])
    elapsed = time.perf_counter() - started
    print(f"one against {len(items) - 1}: {elapsed:.2f} s, {len(found)} found")
    assert elapsed < 5.0, elapsed


# --- the list of answered requests --------------------------------------------------------------


async def test_the_answered_list_finds_a_request_again(office):
    old = await office.answered(name="Ada Quill")
    new = await office.answered(name="Bea Quill", close=False)
    await office.request(name="Cy Quill")
    await office.finish(new)
    async with session_factory() as session:
        (await session.get(RecordsRequest, uuid.UUID(old))).fulfilled_at = (
            datetime.now(UTC) - timedelta(days=9))
        await session.commit()
    listed = await office.call("GET", "/requests", params={"view": "answered"})
    assert [item["id"] for item in listed["items"]] == [new, old] and listed["total"] == 2
    assert {item["due_state"] for item in listed["items"]} == {"closed"}
    # The counts are about open requests, as in every other view.
    everyone = await office.call("GET", "/requests")
    assert listed["counts"] == everyone["counts"] and everyone["total"] == 1
    page = await office.call("GET", "/requests", params={
        "view": "answered", "search": "quill", "offset": 1, "limit": 1})
    assert [item["id"] for item in page["items"]] == [old] and page["total"] == 2
    await office.call("GET", "/requests", 422, params={"view": "closed"})


# --- migration ----------------------------------------------------------------------------------


def test_mark_01_migration_035_up_down_and_up_again_with_old_rows(fresh_db):
    name = fresh_db.rsplit("/", 1)[1]
    done = _alembic(fresh_db, "upgrade", "034_draft_answers")
    assert done.returncode == 0, done.stderr
    engine = sa.create_engine(_ephemeral_db_sync_url(name), poolclass=sa.pool.NullPool)
    ids = {key: uuid.uuid4() for key in ("u", "r", "s", "d", "l", "c")}

    def run(statement):
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement), {
                key: value for key, value in ids.items() if f":{key}" in statement})
            return result.all() if result.returns_rows else None

    run("INSERT INTO users (id, email, hashed_password, is_active, is_superuser, is_verified, role,"
        " full_name) VALUES (:u, 'old@test.internal', 'x', true, false, true, 'staff', 'Old')")
    run("INSERT INTO records_requests (id, requester_name, description, status, created_by,"
        " fulfilled_at) VALUES (:r, 'Eve Marsh', 'Old words', 'fulfilled', :u, now())")
    run("INSERT INTO data_sources (id, name, source_type, connection_config, created_by, is_active)"
        " VALUES (:s, 'Old', 'manual_drop', '{}', :u, true)")
    run("INSERT INTO documents (id, source_id, source_path, filename, file_type, file_hash)"
        " VALUES (:d, :s, 'old', 'old', 'txt', 'x')")
    run("INSERT INTO request_documents (id, request_id, document_id, attached_by)"
        " VALUES (:l, :r, :d, :u)")
    run("INSERT INTO request_file_evidence (id, request_id, position, title, original_path,"
        " citation, added_by) VALUES (:l, :r, 1, 'Old', 'old', '', 'x')")
    copy = ("INSERT INTO request_release_copies (id, request_id, attachment_id, original_path,"
            " stored_path, file_name, sha256, status, note, added_by, size_bytes, actor_id,"
            " position{column}) VALUES ({id}, :r, :l, 'old', '{path}', 'old', 'x',"
            " 'release-ready copy', '', 'x', 1, :u, 1{value})")
    first = copy.format(column="", value="", id=":c", path="p")
    run(first)
    old = run("SELECT * FROM request_release_copies")
    for command in (("upgrade", "035_release_reuse"), ("downgrade", "034_draft_answers"),
                    ("upgrade", "head")):
        done = _alembic(fresh_db, *command)
        assert done.returncode == 0, done.stderr
        rows = run("SELECT * FROM request_release_copies")
        assert [tuple(row)[:len(old[0])] for row in rows] == [tuple(row) for row in old]
        with pytest.raises(sa.exc.IntegrityError):
            run(first.replace(":c", "gen_random_uuid()"))
    # No old copy gets an answer.
    assert run("SELECT * FROM release_copy_reuse") == []
    assert rows[0].reused_from_id is None

    again = copy.format(column=", reused_from_id", value=", :c", id="gen_random_uuid()", path="p")
    answer = ("INSERT INTO release_copy_reuse (copy_id, audience, reason, decided_by)"
              " VALUES (:c, '{}', '{}', :u)")
    for refused in (answer.format("all", ""), answer.format("withdrawn", " ")):
        with pytest.raises(sa.exc.IntegrityError):
            run(refused)
    for saved, table in ((again, "request_release_copies WHERE reused_from_id IS NOT NULL"),
                         (answer.format("requester_only", ""), "release_copy_reuse")):
        run(saved)
        done = _alembic(fresh_db, "downgrade", "034_draft_answers")
        assert done.returncode != 0 and "preserve them and repair forward" in done.stderr
        run(f"DELETE FROM {table}")
    assert _alembic(fresh_db, "downgrade", "034_draft_answers").returncode == 0
    engine.dispose()

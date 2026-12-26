"""Reuse of released copies: a named person says who may have a copy, Townlight only offers it.

`mark_01` and so on in a test name is the pass mark in the plan for the reuse of cleared records.
All names, places and files are made up.
"""

import asyncio
import hashlib
import json
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy import func, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_records_artifacts import prepare, write_test_export
from tests.test_desktop_records_files import staged_file
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_answers import Desk, _alembic, _waiting, everything, stored
from tests.test_townlight_core_migration_gates import _ephemeral_db_sync_url
from tests.test_townlight_core_migration_gates import fresh_db as fresh_db  # noqa: PLC0414
from townlight_records.audit.logger import verify_chain
from townlight_records.database import get_async_session
from townlight_records.models.audit import AuditLog
from townlight_records.models.document import Document
from townlight_records.models.records_artifacts import RequestArtifact
from townlight_records.models.records_evidence import RequestExemptionDecision
from townlight_records.models.records_files import ReleaseCopyReuse, RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestDocument, RequestStatus
from townlight_records.models.request_pile import RequestMark
from townlight_records.models.user import User
from townlight_records.request_pile import answers, released_before, service
from townlight_records.request_pile.grouping import same_requests, suggest_piles
from townlight_records.request_pile.reading import RequestText
from townlight_records.request_pile.schemas import AttachReleasedIn, CopyReuseIn
from townlight_records.requests import artifacts, reuse, workflow
from townlight_records.requests.native_public import public_state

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

    async def take(self, request_id, offer, expected=200, **changes):
        """Press "Attach this copy"."""
        return await self.call(
            "POST", f"/requests/{request_id}/released-before/{offer['copy_id']}", expected, json={
                "sha256": offer["sha256"], "version": offer["version"], "reason": "", **changes})

    async def act_artifact(self, request_id, expected):
        """Ask for the release package. Gives the sentence of the server."""
        answer = await self.api.post(f"/desktop/v1/requests/{request_id}/artifacts",
                                     headers=self.headers, json={"kind": "release-package"})
        assert answer.status_code == expected, answer.text
        return answer.json()["detail"]

    async def reused(self, title="Road plan", **changes):
        """An answered request, its shared copy, and a new request that holds the copy too."""
        first, item = await self.shared(title=title, **changes)
        new = await self.request(name="Cy Quill")
        offer, = (await self.before(new))["items"]
        await self.take(new, offer, reason="Own reason")
        return first, item, new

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
        # The name of the document is added apart (see reuse.OPEN_AGAINST). Check the words alone.
        words = sentence.replace("{title}", "")
        assert len(words) <= 300 and not set(words) & set("<>{}`\\") and "://" not in words
        assert not any(word in words.lower() for word in (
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
    assert now["waiting"] == reuse.SAID_NO
    # The reason gives nothing of the other answer away.
    assert (await stored(two)).public_tracking_number not in now["waiting"]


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
        "new_basis": "Same copy as released before", "needs_title": False, "title_note": "",
        "new_file_name": item["file_name"]}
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
    # The time of the processor. Other jobs on the test machine must not change the result.
    started = time.process_time()
    found = same_requests(items[0], items[1:])
    elapsed = time.process_time() - started
    print(f"one against {len(items) - 1}: {elapsed:.2f} s, {len(found)} found")
    assert elapsed < 5.0, elapsed


# --- attach -------------------------------------------------------------------------------------

EVERY_TABLE = """SELECT table_name FROM information_schema.tables
    WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"""


async def every_row():
    """Every row of every table of the database."""
    async with session_factory() as session:
        tables = list(await session.scalars(sa.text(EVERY_TABLE)))
        return {table: {str(tuple(row)) for row in await session.execute(
            sa.text(f'SELECT * FROM "{table}"'))} for table in tables}


async def rows_of_the_town():
    """Every row but the audit log, because every call to the server is logged there."""
    return {table: rows for table, rows in (await every_row()).items() if table != "audit_log"}


async def original_of(request_id):
    async with session_factory() as session:
        return (await session.execute(sa.text(
            "SELECT d.file_hash, d.source_path, d.filename, e.original_path, c.original_path"
            " FROM request_documents l JOIN documents d ON d.id = l.document_id"
            " JOIN request_file_evidence e ON e.id = l.id"
            " JOIN request_release_copies c ON c.attachment_id = l.id WHERE l.request_id = :r"),
            {"r": uuid.UUID(request_id)})).one()


async def released_file(copy_id):
    async with session_factory() as session:
        return Path((await session.get(RequestReleaseCopy, uuid.UUID(copy_id))).stored_path)


async def test_marks_05_08_09_the_released_copy_goes_through_to_the_answer(office):
    first, item = await office.shared()
    original = await original_of(first)
    new = await office.request(name="Cy Quill")
    offer, = (await office.before(new))["items"]
    before = await every_row()
    assert await office.take(new, offer) == {
        "attached": True, "copy_id": item["copy_id"], "sha256": item["sha256"]}

    now = await stored(new)
    # Attaching releases and closes nothing, and approves nothing.
    assert (now.status, now.approved_at, now.fulfilled_at, now.closed_at) == (
        RequestStatus.IN_REVIEW, None, None, None)
    copy, = await office.copies(new)
    assert [copy[key] for key in ("sha256", "size_bytes", "file_name", "status", "title")] == [
        item[key] for key in ("sha256", "size_bytes", "file_name", "status", "title")]
    # Who may have it is asked at the first copy only.
    assert (copy["reused"], copy["stopped"], copy["can_offer"], copy["why_not"]) == (
        True, False, False, reuse.MADE_ELSEWHERE)
    assert (copy["first_number"], item["first_number"]) == (offer["number"], "")
    assert await office.say(new, "requester_only", 422, copy=copy) == reuse.MADE_ELSEWHERE

    assert (await office.view(new))["kind"] == "copies"
    await office.press(await office.view(new))
    assert await office.finish(new) == ["export", "package", "fulfil", "close"]
    assert (await stored(new)).fulfilled_at is not None

    after = await every_row()
    added = {table: rows - before[table] for table, rows in after.items()}
    async with session_factory() as session:
        assert str(tuple((await session.execute(sa.text(
            "SELECT * FROM records_requests WHERE id = :r"), {"r": uuid.UUID(first)})).one())
        ) in before["records_requests"]
    # No row of another request changed or went away.
    for table in ("documents", "request_documents", "request_file_evidence", "request_artifacts",
                  "request_release_copies", "request_exemption_decisions", "release_copy_reuse",
                  "request_publications", "request_letters"):
        assert before[table] <= after[table], table
    # Nothing of the original is in a new row: no hash, no path, no name.
    everywhere = json.dumps({table: sorted(rows) for table, rows in added.items()})
    for value in original:
        assert value not in everywhere, value
        assert json.dumps(value)[1:-1] not in everywhere, value
    assert item["sha256"] in everywhere
    # The number of the earlier request is in the audit log only: the files, the decision, the
    # timeline and the notices of this request can reach the requester.
    for table, rows in added.items():
        assert table == "audit_log" or not any(offer["number"] in row for row in rows), table
    async with session_factory() as session:
        seen = await public_state(session, await session.get(RecordsRequest, uuid.UUID(new)))
        assert offer["number"] not in seen[0].model_dump_json()
        assert "Same copy as released before" in seen[0].citations
        decisions = list(await session.scalars(select(RequestExemptionDecision).where(
            RequestExemptionDecision.request_id == uuid.UUID(new))))
        package = await session.scalar(select(RequestArtifact).where(
            RequestArtifact.request_id == uuid.UUID(new),
            RequestArtifact.kind == "release-package"))
        rows = (await session.execute(select(Document).join(
            RequestDocument, RequestDocument.document_id == Document.id).where(
            RequestDocument.request_id == uuid.UUID(new)))).scalars().all()
    decision, = decisions
    assert (decision.decision, decision.basis, decision.reviewer_label, decision.actor_id) == (
        "release", "Same copy as released before", "Synthetic Records Officer",
        office.actor_id)
    assert item["sha256"] in package.content
    document, = rows
    assert (document.file_hash, document.metadata_ or None, document.department_id) == (
        item["sha256"], None, None)
    entry, = await audit_entries("released-copy-attach")
    assert (entry.details["first_copy_id"], entry.details["first_request_id"],
            entry.details["sha256"], entry.resource_id) == (
        item["copy_id"], first, item["sha256"], new)
    assert entry.details["first_request_number"] == offer["number"] in entry.details["note"]
    assert (await office.copies(first))[0]["given_to_answers"] == 1


async def test_mark_05_no_route_gives_the_original_or_a_path_away(office):
    first, item, new = await office.reused()
    original = await original_of(first)
    stored_path = str(await released_file(item["copy_id"]))
    for path in (f"/requests/{new}/answer", f"/requests/{new}/copies", f"/requests/{new}",
                 f"/requests/{new}/released-before", f"/requests/{first}/copies"):
        body = json.dumps(await office.call("GET", path))
        for value in (*original, stored_path):
            assert json.dumps(value)[1:-1] not in body, (path, value)
    view = await office.api.get(f"/desktop/v1/requests/{new}", headers=office.headers)
    assert view.status_code == 200, view.text
    for value in original:
        assert json.dumps(value)[1:-1] not in view.text, value


@pytest.mark.parametrize("damage", ["byte", "gone", "longer"])
async def test_mark_06_a_changed_file_is_not_attached(office, damage):
    _first, item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    path = await released_file(item["copy_id"])
    contents = path.read_bytes()
    if damage == "gone":
        path.unlink()
    else:
        path.write_bytes(contents + b"x" if damage == "longer"
                         else bytes([contents[0] ^ 1]) + contents[1:])
    before = await rows_of_the_town()
    assert await office.take(new, offer, 409) == released_before.FILE_CHANGED
    assert await rows_of_the_town() == before
    path.write_bytes(contents)
    await office.take(new, offer)


async def test_mark_06_a_file_that_changes_during_the_attach_is_not_attached(office, monkeypatch):
    _first, item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    path, read = await released_file(item["copy_id"]), released_before._read_released_file

    def read_then_change(*args):
        seen = read(*args)
        path.write_bytes(b"changed after the check")
        return seen

    monkeypatch.setattr(released_before, "_read_released_file", read_then_change)
    before = await rows_of_the_town()
    assert await office.take(new, offer, 409) == released_before.FILE_CHANGED
    assert await rows_of_the_town() == before


async def test_mark_07_a_redacted_copy_needs_the_own_reason(office):
    first = await office.answered(status="redacted copy")
    await office.say(first)
    new = await office.request()
    offer, = (await office.before(new))["items"]
    assert (offer["status"], offer["new_basis"]) == ("redacted copy", "")
    assert offer["decisions"][0]["basis"] == "Open record"
    before = await rows_of_the_town()
    for reason in ("", "  \n "):
        assert await office.take(new, offer, 422, reason=reason) == released_before.OWN_REASON
    assert await rows_of_the_town() == before
    await office.take(new, offer, reason=" The phone number is private. ")
    async with session_factory() as session:
        decision, = list(await session.scalars(select(RequestExemptionDecision).where(
            RequestExemptionDecision.request_id == uuid.UUID(new))))
    assert (decision.decision, decision.basis) == ("redact", "The phone number is private.")


async def test_a_copy_that_is_not_offered_gives_one_answer_only(office):
    first, item = await office.shared()
    other = await office.answered("Please send the 2021 bridge plan.", "Bridge plan")
    unanswered, = await office.copies(other)
    new = await office.request()
    offer, = (await office.before(new))["items"]
    await office.say(other)
    fits_no_words = (await office.copies(other))[0]
    before = await rows_of_the_town()
    for wrong in ({**offer, "copy_id": str(uuid.uuid4())}, {**offer, "sha256": "a" * 64},
                  {**offer, "version": 2}, {**unanswered, "version": 1}, fits_no_words):
        assert await office.take(new, wrong, 409) == released_before.NOT_OFFERED
    assert await rows_of_the_town() == before
    await office.say(first, "requester_only")
    changed = (await office.copies(first))[0]
    for wrong in (offer, changed):
        assert await office.take(new, wrong, 409) == released_before.NOT_OFFERED
    await office.say(first)
    # The person must see the newest answer first.
    assert await office.take(new, offer, 409) == released_before.NOT_OFFERED
    assert item["copy_id"] == offer["copy_id"]
    await office.take(str(uuid.uuid4()), offer, 404)
    assert await office.take(other, offer, 409) == "This request is already answered or closed."


async def test_mark_04_my_words_stop_the_attach_too(office):
    first, _item = await office.shared()
    offer, = (await office.before(await office.request()))["items"]
    new = await office.request("Please send my 2020 road plan for Alder Street.")
    await office.pile(first, new)
    assert await office.take(new, offer, 422) == released_before.ABOUT_SELF


async def test_mark_16_attaching_twice_gives_one_copy(office):
    _first, _item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    url = f"/desktop/v1/request-pile/requests/{new}/released-before/{offer['copy_id']}"
    results = await asyncio.gather(*(office.api.post(url, headers=office.headers, json={
        "sha256": offer["sha256"], "version": 1, "reason": ""}) for _ in range(2)))
    assert sorted(result.status_code for result in results) == [200, 409]
    assert await office.take(new, offer, 409) == released_before.ATTACHED
    assert (await office.before(new))["items"][0]["attached"] is True
    async with session_factory() as session:
        for table in ("request_documents", "request_release_copies", "request_file_evidence",
                      "request_exemption_decisions"):
            assert await session.scalar(sa.text(
                f"SELECT count(*) FROM {table} WHERE request_id = :r"),
                {"r": uuid.UUID(new)}) == 1, table


async def test_the_same_copy_goes_to_two_requests(office):
    first, _item, one = await office.reused()
    two = await office.request(name="Di Quill")
    offer, = (await office.before(two))["items"]
    await office.take(two, offer)
    for request_id in (one, two):
        await office.press(await office.view(request_id))
        await office.finish(request_id)
    item, = await office.copies(first)
    assert item["given_to_answers"] == 2
    # A third request finds the first copy only, once.
    offer, = (await office.before(await office.request()))["items"]
    assert offer["copy_id"] == item["copy_id"]


# --- closing with a reused copy -----------------------------------------------------------------


async def ready(office, request_id):
    """Approve, and make the files. The next step is the closing."""
    await office.press(await office.view(request_id))
    for kind in ("response", "release-package"):
        await office.make_file(request_id, kind)


async def test_mark_10_a_withdrawn_copy_stops_the_closing(office):
    first, _item, new = await office.reused()
    await ready(office, new)
    assert (await office.view(new))["next_step"] == "fulfil"
    await office.say(first, "withdrawn", reason="The map was wrong")
    assert (await office.view(new))["next_step"] == "approve"
    copy, = await office.copies(new)
    assert (copy["stopped"], copy["first_number"]) == (True, "")
    assert (await office.view(new))["before_close"] == [reuse.STOPPED]
    refused = await office.act_artifact(new, 400)
    assert reuse.STOPPED in refused
    before = await everything()
    refused = await office.act(new, "fulfill-records-request", expected=400)
    assert reuse.STOPPED in json.dumps(refused) and "map was wrong" not in json.dumps(refused)
    assert await everything() == before
    assert (await stored(new)).fulfilled_at is None
    # A newer copy for the same document opens the way again.
    async with session_factory() as session:
        attachment = await session.scalar(select(RequestDocument.id).where(
            RequestDocument.request_id == uuid.UUID(new)))
    await office.attach_copy(new, attachment)
    await office.press(await office.view(new))
    await office.finish(new)
    assert (await stored(new)).fulfilled_at is not None


async def test_mark_10_no_letter_for_a_copy_that_is_not_offered_any_more(office):
    first, _item, new = await office.reused()
    view = await office.view(new)
    assert view["kind"] == "copies"
    await office.say(first, "requester_only")
    now = await office.view(new)
    assert (now["kind"], now["why"], now["kinds"][0]) == (None, reuse.STOPPED, {
        "kind": "copies", "can_use": False, "why_not": reuse.STOPPED})
    # Nobody wrote an answer yet, and the list says it already.
    assert now["before_close"] == [reuse.STOPPED]
    assert await office.press(view, 422) == reuse.STOPPED
    assert (await stored(new)).approved_at is None and await office.letters(new) == []


async def test_mark_10_the_web_app_cannot_answer_with_a_withdrawn_copy(
        office, client, admin_token):
    first, _item, new = await office.reused()
    await office.press(await office.view(new))
    assert (await stored(new)).status == RequestStatus.APPROVED

    async def answer_in_the_web_app():
        return await client.patch(f"/requests/{new}", json={"status": "fulfilled"},
                                  headers={"Authorization": f"Bearer {admin_token}"})

    await office.say(first, "withdrawn", reason="Wrong")
    refused = await answer_in_the_web_app()
    assert (refused.status_code, refused.json()["detail"]) == (400, reuse.STOPPED)
    assert (await stored(new)).status == RequestStatus.APPROVED
    await office.say(first, checked=True)
    assert (await answer_in_the_web_app()).status_code == 200


async def test_the_file_of_a_reused_copy_is_checked_before_the_closing(office):
    first, item, new = await office.reused()
    assert (await office.view(new))["before_close"] == []
    await office.press(await office.view(new))
    path = await released_file(item["copy_id"])
    contents = path.read_bytes()
    path.write_bytes(b"other")
    missing, = (await office.view(new))["before_close"]
    assert missing == (f"The file of the release copy {item['file_name']} is missing or was changed. "
                       "Attach the release copy again.")
    assert missing in await office.act_artifact(new, 400)
    # The way out: a new copy in this request. The first request keeps its own row.
    async with session_factory() as session:
        attachment = await session.scalar(select(RequestDocument.id).where(
            RequestDocument.request_id == uuid.UUID(new)))
    await office.attach_copy(new, attachment)
    await office.press(await office.view(new))
    assert (await office.view(new))["before_close"] == []
    await office.finish(new)
    assert path.read_bytes() == b"other" != contents
    assert (await office.copies(first))[0]["sha256"] == item["sha256"]


async def test_mark_11_a_withdrawn_first_copy_stops_a_reuse_of_a_reuse(office):
    first, item, second = await office.reused()
    await office.press(await office.view(second))
    await office.finish(second)
    third = await office.request("The drawings of the works near the school, please.")
    await office.pile(second, third)
    offer, = (await office.before(third))["items"]
    assert (offer["copy_id"], offer["number"]) == (
        item["copy_id"], (await stored(first)).public_tracking_number)
    await office.take(third, offer)
    async with session_factory() as session:
        reused = set(await session.scalars(select(RequestReleaseCopy.reused_from_id).where(
            RequestReleaseCopy.reused_from_id.is_not(None))))
    assert reused == {uuid.UUID(item["copy_id"])}
    await ready(office, third)
    fourth = await office.request("The drawings of the works near the school, please.")
    await office.pile(second, third, fourth)
    assert len((await office.before(fourth))["items"]) == 1
    await office.say(first, "withdrawn", reason="Wrong")
    assert (await office.before(fourth))["items"] == []
    assert reuse.STOPPED in json.dumps(
        await office.act(third, "fulfill-records-request", expected=400))
    # The answer that is already out stays as it is.
    assert (await stored(second)).fulfilled_at is not None


async def test_the_rules_of_build_1_hold_for_a_reused_copy(office):
    _first, _item, new = await office.reused()
    await ready(office, new)
    # Another copy after the approval: the letter no longer fits.
    await office.attach(new, "Second plan")
    await office.act(new, "fulfill-records-request", expected=400)
    await office.press(await office.view(new))
    await office.finish(new)
    assert (await stored(new)).fulfilled_at is not None


async def test_mark_14_a_source_that_closes_stops_offer_attach_and_closing(office):
    words = "Made-up planning item"
    digest = hashlib.sha256(words.encode()).hexdigest()
    item = {"source_id": "PLAN-1", "text": words, "sha256": digest, "visibility": "public"}

    def provider(source_id):
        return [item]

    async def session_with_source():
        async with session_factory() as session:
            session.info["planning_source_provider"] = provider
            yield session

    # The route that closes a request takes the source from the app, the others from the session.
    office.app.state.desktop_planning_sources = provider
    office.app.dependency_overrides[get_async_session] = session_with_source
    first, _copy = await office.shared()
    await change("UPDATE documents SET file_hash = :sha, metadata = CAST(:data AS jsonb) WHERE id IN"
                 " (SELECT document_id FROM request_documents WHERE request_id = :r)",
                 r=uuid.UUID(first), sha=digest, data=json.dumps(
                     {"planning_source": {"source_id": "PLAN-1", "sha256": digest}}))
    new, late = await office.request(), await office.request()
    offer, = (await office.before(new))["items"]
    await office.take(new, offer)
    await ready(office, new)
    # The new document has no source data. Only the check of the first one can stop it.
    item["visibility"] = "restricted"
    assert (await office.before(late))["items"] == []
    assert await office.take(late, offer, 409) == released_before.NOT_OFFERED
    assert (await office.copies(first))[0]["why_not"] == reuse.SOURCE_CLOSED
    assert reuse.STOPPED in json.dumps(
        await office.act(new, "fulfill-records-request", expected=400))
    item["visibility"] = "public"
    await office.act(new, "fulfill-records-request")


# --- two sessions at the same moment ------------------------------------------------------------


def _said(audience, version=1, **changes):
    return CopyReuseIn(audience=audience, reason="Wrong", checked=True, version=version, **changes)


async def _withdraw(session, office, first, item):
    return await released_before.set_reuse(
        session, uuid.UUID(first), uuid.UUID(item["copy_id"]), _said("withdrawn"),
        actor=await session.get(User, office.actor_id), native_role="records-staff")


async def _attach(session, office, new, offer):
    return await released_before.attach_released(
        session, uuid.UUID(new), uuid.UUID(offer["copy_id"]),
        AttachReleasedIn(sha256=offer["sha256"], version=offer["version"]),
        actor=await session.get(User, office.actor_id), native_role="records-staff",
        profile_root=office.app.state.desktop_profile_root)


async def test_a_withdrawal_before_the_attach_wins(office):
    first, item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    async with session_factory() as one, session_factory() as two:
        await _withdraw(one, office, first, item)
        # The second session still sees "anyone" when it starts, and waits.
        task = asyncio.create_task(_attach(two, office, new, offer))
        await _waiting("advisory")
        await one.commit()
        with pytest.raises(service.ConflictError, match="no longer offered"):
            await task
        await two.rollback()
    assert await office.copies(new) == []


async def test_an_attach_before_the_withdrawal_is_stopped_at_the_closing(office):
    first, item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    async with session_factory() as one, session_factory() as two:
        await _attach(one, office, new, offer)
        task = asyncio.create_task(_withdraw(two, office, first, item))
        await _waiting("advisory")
        await one.commit()
        assert (await task)["audience"] == "withdrawn"
        await two.commit()
    now = await office.view(new)
    assert (now["why"], now["next_step"]) == (reuse.STOPPED, "approve")


async def _fulfil(session, office, new):
    req = await session.get(RecordsRequest, uuid.UUID(new), with_for_update=True)
    actor = workflow.RecordsActor(await session.get(User, office.actor_id), "records-staff")
    return await artifacts.fulfill(session, req, actor)


async def test_a_withdrawal_waits_for_a_closing_that_came_first(office):
    first, item, new = await office.reused()
    await ready(office, new)
    async with session_factory() as one, session_factory() as two:
        await _fulfil(one, office, new)
        # The closing holds the answer row, so the withdrawal cannot pass it.
        task = asyncio.create_task(_withdraw(two, office, first, item))
        await _waiting("transactionid")
        await one.commit()
        assert (await task)["given_to_answers"] == 1
        await two.commit()
    assert (await stored(new)).fulfilled_at is not None


async def test_a_closing_waits_for_a_withdrawal_that_came_first(office):
    first, item, new = await office.reused()
    await ready(office, new)
    async with session_factory() as one, session_factory() as two:
        await _withdraw(one, office, first, item)
        task = asyncio.create_task(_fulfil(two, office, new))
        await _waiting("transactionid")
        await one.commit()
        with pytest.raises(ValueError, match="no longer offered"):
            await task
        await two.rollback()
    assert (await stored(new)).fulfilled_at is None


async def test_the_locks_of_an_attach_are_taken_in_order(office):
    _first, _item = await office.shared()
    new = await office.request()
    offer, = (await office.before(new))["items"]
    seen = []
    async with session_factory() as session:
        connection = await session.connection()

        @sa.event.listens_for(connection.sync_connection, "before_cursor_execute")
        def watch(_conn, _cursor, statement, parameters, _context, _many):
            if "pg_advisory_xact_lock(7265636)" in statement:
                seen.append("source")
            elif "pg_advisory_xact_lock" in statement:
                seen.append("pile" if "1346985029" in str(parameters) else "audit")
            elif "FROM records_requests" in statement and "FOR UPDATE" in statement:
                seen.append("request")
            elif "FROM release_copy_reuse" in statement and "FOR SHARE" in statement:
                seen.append("reuse")

        await _attach(session, office, new, offer)
        await session.rollback()
    assert list(dict.fromkeys(seen)) == ["pile", "request", "reuse", "source", "audit"]


# --- the file of a released copy ----------------------------------------------------------------


async def fetch(office, copy_id):
    return await office.api.get(f"/desktop/v1/request-pile/copies/{copy_id}/file",
                                headers=office.headers)


async def test_the_file_of_a_copy_that_anyone_may_have(office):
    first, item, new = await office.reused()
    path = await released_file(item["copy_id"])
    original = await original_of(first)
    reused_copy, = await office.copies(new)
    for copy_id in (item["copy_id"], reused_copy["copy_id"]):
        answer = await fetch(office, copy_id)
        assert answer.status_code == 200 and answer.content == path.read_bytes()
        assert (answer.headers["x-content-sha256"], answer.headers["content-length"]) == (
            item["sha256"], str(item["size_bytes"]))
        assert (answer.headers["x-content-type-options"], answer.headers["cache-control"]) == (
            "nosniff", "no-store")
        # Not the original, and no path or name in a header.
        assert hashlib.sha256(answer.content).hexdigest() != original[0]
        for value in (*original, path.name, "copy-"):
            assert value not in str(answer.headers), value
    entries = await audit_entries("release-copy-saved")
    assert len(entries) == 2
    for entry in entries:
        assert (entry.details["copy_id"], entry.details["sha256"], entry.user_id) == (
            item["copy_id"], item["sha256"], office.actor_id)
        assert str(path) not in str(entry.details) and path.name not in str(entry.details)
    office.headers = {}
    assert (await fetch(office, item["copy_id"])).status_code == 401


async def test_mark_02_no_file_of_a_copy_without_a_yes(office):
    first, item, new = await office.reused()
    reused_copy, = await office.copies(new)
    unanswered = await office.answered("Please send the 2021 bridge plan.", "Bridge plan")
    bridge, = await office.copies(unanswered)
    unknown = await fetch(office, uuid.uuid4())
    assert (unknown.status_code, unknown.json()["detail"]) == (404, released_before.NO_COPY)

    async def refused(copy_id):
        answer = await fetch(office, copy_id)
        assert (answer.status_code, answer.content) == (404, unknown.content)
        assert "x-content-sha256" not in answer.headers

    await refused(bridge["copy_id"])
    for audience in ("requester_only", "withdrawn"):
        await office.say(first, audience, reason="Wrong")
        await refused(item["copy_id"])
        await refused(reused_copy["copy_id"])
    # A document has no route here, so its number gives nothing.
    async with session_factory() as session:
        for number in await session.scalars(select(RequestDocument.id)):
            await refused(number)
    assert await audit_entries("release-copy-saved") == []


async def test_mark_06_a_damaged_or_outside_file_is_not_given(office, tmp_path):
    _first, item = await office.shared()
    path = await released_file(item["copy_id"])
    contents = path.read_bytes()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(contents)
    path.write_bytes(contents[:-1] + b"?")

    async def damaged():
        answer = await fetch(office, item["copy_id"])
        assert (answer.status_code, answer.json()["detail"]) == (409, released_before.FILE_DAMAGED)

    await damaged()
    path.write_bytes(contents + b"x")
    await damaged()
    path.unlink()
    await damaged()
    await change(COPY.format("stored_path = :p"), c=uuid.UUID(item["copy_id"]), p=str(outside))
    await damaged()
    assert await audit_entries("release-copy-saved") == []


# --- found by the second review -----------------------------------------------------------------


async def attachment_of(request_id):
    async with session_factory() as session:
        return await session.scalar(select(RequestDocument.id).where(
            RequestDocument.request_id == uuid.UUID(request_id)))


@pytest.mark.parametrize(("title", "file_name", "secrets"), [
    ("Road plan for REQ-0001", "REQ-0001 answer.pdf", ["REQ-0001"]),
    ("Road plan, asked by Eve Marsh", "marsh_plan.pdf", ["Marsh", "marsh"]),
])
async def test_the_first_title_and_file_name_do_not_reach_the_next_requester(
        office, title, file_name, secrets):
    first = await office.request(name="Eve Marsh")
    attachment = await office.attach(first, title, copy=False)
    await office.attach_copy(first, attachment, file_name=file_name)
    await office.decided(first)
    await office.press(await office.view(first))
    await office.finish(first)
    await office.say(first, checked=True)
    new = await office.request(name="Cy Quill")
    offer, = (await office.before(new))["items"]
    assert (offer["needs_title"], offer["title_note"]) == (True, released_before.TITLE_NOTE)
    before = await rows_of_the_town()
    assert await office.take(new, offer, 422) == released_before.TITLE_NOTE
    assert await office.take(new, offer, 422, title="  ") == released_before.TITLE_NOTE
    for wrong in (title, f"Plan ({secrets[0].lower()})"):
        assert await office.take(new, offer, 422, title=wrong) == released_before.OTHER_TITLE
    assert await rows_of_the_town() == before

    everything_before = await every_row()
    await office.take(new, offer, title="  Alder Street\n plan ")
    copy, = await office.copies(new)
    assert (copy["title"], copy["file_name"]) == ("Alder Street plan", "released-copy.pdf")
    assert offer["new_file_name"] == copy["file_name"]
    await office.press(await office.view(new))
    await office.finish(new)
    for table, rows in (await every_row()).items():
        for row in rows - everything_before[table]:
            assert table == "audit_log" or not any(word in row for word in secrets), (table, row)
    async with session_factory() as session:
        seen, = await public_state(session, await session.get(RecordsRequest, uuid.UUID(new)))
        assert not any(word in seen.model_dump_json() for word in secrets)


async def test_only_the_file_name_names_the_first_request(office):
    first = await office.request(name="Eve Marsh")
    attachment = await office.attach(first, "Road plan", copy=False)
    await office.attach_copy(first, attachment, file_name="answer REQ 0001.PDF")
    await office.decided(first)
    await office.press(await office.view(first))
    await office.finish(first)
    await office.say(first)
    new = await office.request(name="Cy Quill")
    offer, = (await office.before(new))["items"]
    assert (offer["needs_title"], offer["title_note"]) == (False, "")
    await office.take(new, offer)
    copy, = await office.copies(new)
    assert (copy["title"], copy["file_name"]) == ("Road plan", "released-copy.pdf")
    assert offer["new_file_name"] == copy["file_name"]


async def test_a_clerk_can_always_give_a_new_title(office):
    first, item = await office.shared()
    new = await office.request(name="Cy Quill")
    offer, = (await office.before(new))["items"]
    assert await office.take(new, offer, 422, title="x" * 301) == released_before.TITLE_LONG
    assert await office.take(new, offer, 422, title="a\x00b") == released_before.TITLE_SIGNS
    await office.take(new, offer, title="Plan of the works")
    copy, = await office.copies(new)
    assert (copy["title"], copy["file_name"]) == ("Plan of the works", item["file_name"])
    assert offer["new_file_name"] == copy["file_name"]
    assert (await office.copies(first))[0]["title"] == "Road plan"


@pytest.mark.parametrize(("contact", "text", "hit"), [
    ("eve.marsh@example.org", "copy for eve.marsh@example.org", True),
    ("e.bright77@example.org", "plan ebright77", True),
    ("x" * 20_000 + " eve.marsh@example.org", "copy for eve.marsh", True),
    ("info@example.org", "Info about the plan", False),
    ("Call (303) 555-0142", "sent to 303.555.0142", True),
    ("Call (303) 555-0142", "555 0142", True),
    ("Call (303) 555-0142", "Plan 2020, sheet 0142", False),
    ("14 Kestrel Lane", "Plan of 14 Kestrel Ln", True),
    ("14 Kestrel Lane", "Plan of Kestrel Lane", False),
    ("", "REQ-0007 plan", True),
    ("", "req_0412.pdf", True),
    ("", "Answer 0412", True),
    ("", "Budget 2020", False),
    ("", "Plan for Bo Li", True),
    ("", "BoLi.pdf", True),
    ("", "Lighting board plan", False),
])
def test_what_names_the_first_request_or_its_person(contact, text, hit):
    req = RecordsRequest(requester_name="Bo Li", requester_contact=contact,
                         public_tracking_number="REQ-0412")
    assert reuse.names_first_request(req, text) is hit


@pytest.mark.parametrize("step", ["approve", "web", "patch", "export", "package", "complete"])
async def test_no_older_way_approves_or_exports_a_withdrawn_copy(
        office, client, admin_token, step):
    first, _item, new = await office.reused()
    await office.press(await office.view(new))
    plan = await prepare(office.api, office.proof, new, "release-package")
    if step in ("web", "patch"):
        await change("UPDATE records_requests SET status = 'drafted' WHERE id = :r",
                     r=uuid.UUID(new))
    await office.say(first, "withdrawn", reason="Wrong")
    before = await rows_of_the_town()
    headers = {"Authorization": f"Bearer {admin_token}"}
    if step == "approve":
        said = json.dumps(await office.act(new, "approve-records-response", expected=400))
    elif step in ("web", "patch"):
        answer = (await client.post(f"/requests/{new}/approve", headers=headers) if step == "web"
                  else await client.patch(f"/requests/{new}", json={"status": "approved"},
                                          headers=headers))
        assert answer.status_code == 400, answer.text
        said = answer.text
    else:
        url, body = f"/desktop/v1/requests/{new}/artifacts", {
            "kind": "response" if step == "export" else "release-package"}
        if step == "complete":
            url, body = f"{url}/{plan['artifact_id']}/complete", {
                "export_path": str(write_test_export(office.app, plan))}
        answer = await office.api.post(url, headers=office.headers, json=body)
        assert answer.status_code == 400, answer.text
        said = answer.text
    assert reuse.STOPPED in said
    now = await rows_of_the_town()
    if step in ("web", "patch"):  # the fixture of the web app may add its own user
        now, before = ({k: v for k, v in rows.items() if k != "users"} for rows in (now, before))
    assert now == before


async def test_attaching_takes_back_an_approval_from_outside_the_pile(office):
    await office.shared()
    new = await office.request(name="Cy Quill")
    await office.attach(new, "Second plan")
    await office.decided(new)
    await office.act(new, "draft-records-response",
                     {"responseDraft": "One plan is here.", "citation": "FILE-1"})
    await office.act(new, "approve-records-response")
    for kind in ("response", "release-package"):
        await office.make_file(new, kind)
    offer, = (await office.before(new))["items"]
    await office.take(new, offer)
    row = await stored(new)
    assert (row.approved_at, row.approved_response_sha256) == (None, None)
    await office.act(new, "fulfill-records-request", expected=400)


async def test_the_count_of_answers_that_got_the_copy(office, client, admin_token):
    first, _item, web = await office.reused()
    replaced = await office.request(name="Di Quill")
    offer, = (await office.before(replaced))["items"]
    await office.take(replaced, offer)
    await office.attach_copy(replaced, await attachment_of(replaced))
    await office.press(await office.view(replaced))
    await office.finish(replaced)
    assert (await office.copies(first))[0]["given_to_answers"] == 0
    await office.press(await office.view(web))
    for status in ("fulfilled", "closed"):
        done = await client.patch(f"/requests/{web}", json={"status": status},
                                  headers={"Authorization": f"Bearer {admin_token}"})
        assert done.status_code == 200, done.text
        assert (await office.copies(first))[0]["given_to_answers"] == 1


async def same_file(office):
    """Two answers that released the same bytes."""
    one, two = await office.answered(), await office.answered()
    item, other = (await office.copies(one))[0], (await office.copies(two))[0]
    path = await released_file(other["copy_id"])
    path.write_bytes((await released_file(item["copy_id"])).read_bytes())
    await change("UPDATE request_release_copies SET sha256 = :sha WHERE id = :c",
                 sha=item["sha256"], c=uuid.UUID(other["copy_id"]))
    await change("UPDATE request_artifacts SET copies_sha256 = NULL, content = replace(content,"
                 " :old, :new) WHERE request_id = :r",
                 old=other["sha256"], new=item["sha256"], r=uuid.UUID(two))
    await change("DELETE FROM request_letters WHERE request_id = :r", r=uuid.UUID(two))
    return one, two


async def test_two_no_for_the_same_file_can_be_taken_back(office):
    one, two = await same_file(office)
    for request_id in (one, two):
        await office.say(request_id, "withdrawn", reason="Wrong")
    new = await office.request()
    said = await office.say(one, checked=True)
    assert (said["audience"], said["can_offer"], said["waiting"]) == (
        "anyone", True, reuse.SAID_NO)
    assert (await office.before(new))["items"] == []
    assert (await fetch(office, said["copy_id"])).status_code == 404
    assert (await office.say(two, checked=True))["waiting"] == ""
    assert (await office.copies(one))[0]["waiting"] == ""
    assert len((await office.before(new))["items"]) == 2


async def test_the_same_bytes_attached_by_hand_do_not_pass_the_closing(office):
    first, item = await office.shared()
    contents = (await released_file(item["copy_id"])).read_bytes()
    new = await office.request(name="Cy Quill")
    attachment = await office.attach(new, "Plan", copy=False)
    made = await office.api.post(
        f"/desktop/v1/requests/{new}/documents/{attachment}/release-copy", headers=office.headers,
        json={"status": "release-ready copy", "note": "",
              "file": staged_file(office.app, "by-hand.txt", contents)})
    assert made.status_code == 200, made.text
    await office.decided(new)
    await ready(office, new)
    await office.say(first, "withdrawn", reason="Wrong")
    view = await office.view(new)
    assert (view["next_step"], view["before_close"]) == ("approve", [reuse.WITHDRAWN_FILE])
    assert (await office.copies(new))[0]["stopped"] is True
    refused = await office.act(new, "fulfill-records-request", expected=400)
    assert reuse.WITHDRAWN_FILE in json.dumps(refused)
    # "Only this requester" is about the other person. It stops no copy that a clerk attached.
    await office.say(first, "requester_only")
    await office.act(new, "fulfill-records-request")


async def file_of_document(attachment):
    async with session_factory() as session:
        return Path(await session.scalar(
            select(Document.source_path)
            .join(RequestDocument, RequestDocument.document_id == Document.id)
            .where(RequestDocument.id == uuid.UUID(str(attachment))))).read_bytes()


async def attach_original(office, request_id, attachment):
    """The original itself as the release copy of its document."""
    made = await office.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=office.headers, json={
            "status": "release-ready copy", "note": "",
            "file": staged_file(office.app, f"{uuid.uuid4().hex}.txt",
                                await file_of_document(attachment))})
    assert made.status_code == 200, made.text


async def late_decision(request_id, decision, source):
    """A decision in an answer that is closed already."""
    await change("INSERT INTO request_exemption_decisions (id, request_id, position, source, kind,"
                 " finding, decision, basis, reviewer_label) VALUES (gen_random_uuid(), :r, 9,"
                 " :s, 'x', 'x', :d, 'x', 'x')", r=uuid.UUID(request_id), s=source, d=decision)


async def original_released(office):
    """An answer that gave out the original of a document. Nobody blacked out anything yet."""
    first = await office.request()
    attachment = await office.attach(first, "Plan", copy=False)
    await attach_original(office, first, attachment)
    await office.decided(first)
    await office.press(await office.view(first))
    await office.finish(first)
    return first, await file_of_document(attachment)


async def black_out(office, contents):
    """Another request where a person blacks out parts of a document with these bytes."""
    other = await office.request("Please send the budget of the swimming pool.")
    made = await office.api.post(
        f"/desktop/v1/requests/{other}/documents", headers=office.headers, json={
            "title": "Another name", "citation": "FILE-1",
            "file": staged_file(office.app, f"{uuid.uuid4().hex}.txt", contents)})
    assert made.status_code == 200, made.text
    await office.attach_copy(other, made.json()["request"]["documents"][-1]["attachment_id"],
                             status="redacted copy")


async def test_an_original_that_is_blacked_out_in_another_request_is_not_offered(office):
    first, contents = await original_released(office)
    await black_out(office, contents)
    item, = await office.copies(first)
    assert (item["can_offer"], item["why_not"]) == (False, reuse.ORIGINAL)
    assert await office.say(first, expected=422) == reuse.ORIGINAL
    # A "no" stays possible.
    await office.say(first, "withdrawn", reason="Not right")


async def test_an_original_that_is_blacked_out_later_stops_offer_attach_file_and_closing(office):
    first, contents = await original_released(office)
    item = await office.say(first)
    new, late = await office.request(name="Cy Quill"), await office.request(name="Dee Quill")
    offer, = (await office.before(new))["items"]
    await office.take(new, offer)
    await ready(office, new)
    assert (await office.view(new))["next_step"] == "fulfil"
    await black_out(office, contents)
    assert (await office.before(late))["items"] == []
    assert await office.take(late, offer, 409) == released_before.NOT_OFFERED
    assert (await fetch(office, item["copy_id"])).status_code == 404
    view = await office.view(new)
    assert (view["next_step"], view["before_close"]) == ("approve", [reuse.STOPPED])
    assert reuse.STOPPED in json.dumps(
        await office.act(new, "fulfill-records-request", expected=400))
    assert (await stored(new)).fulfilled_at is None


@pytest.mark.parametrize(("source", "offered"), [
    ("Plan", False), ("Plan, page 3", False), ("Page 3", False), ("Map", True)])
@pytest.mark.parametrize("decision", ["redact", "exempt"])
async def test_an_original_with_the_decision_to_black_out_is_not_offered(
        office, source, offered, decision):
    first = await office.request()
    await office.attach(first, "Map", status="redacted copy")
    await change("UPDATE request_file_evidence SET citation = 'MAP-1' WHERE request_id = :r",
                 r=uuid.UUID(first))
    attachment = await office.attach(first, "Plan", copy=False)
    await attach_original(office, first, attachment)
    await office.act(first, "add-records-exemption-decision", {
        "exemptionSource": "Map", "exemptionKind": "Read by a person",
        "exemptionFinding": "Read", "exemptionBasis": "Law", "exemptionDecision": "release"})
    await office.press(await office.view(first))
    await office.finish(first)
    # An open request stops earlier. This is an answer from before that check.
    await late_decision(first, decision, source)
    item, = [copy for copy in await office.copies(first) if copy["title"] == "Plan"]
    why = reuse.NOT_OFFERED_ORIGINAL[decision]
    assert (item["can_offer"], item["why_not"]) == ((True, None) if offered else (False, why))
    if not offered:
        assert await office.say(first, expected=422, copy=item) == why


async def test_a_decision_to_black_out_after_the_yes_stops_the_offer_and_the_closing(office):
    first, _contents = await original_released(office)
    item = await office.say(first)
    new = await office.request(name="Cy Quill")
    offer, = (await office.before(new))["items"]
    await office.take(new, offer)
    await ready(office, new)
    await late_decision(first, "redact", "Plan")
    assert await verified(item["copy_id"]) is None
    assert reuse.STOPPED in json.dumps(
        await office.act(new, "fulfill-records-request", expected=400))


async def test_a_withdrawal_does_not_wait_for_the_reading_of_a_file(office, monkeypatch):
    first, item = await office.shared()
    loop, read = asyncio.get_running_loop(), released_before._open_released_file

    async def withdraw():
        async with session_factory() as session:
            await session.execute(sa.text("SET LOCAL lock_timeout = '1s'"))
            answer = await session.scalar(select(ReleaseCopyReuse).with_for_update())
            answer.audience, answer.reason = "withdrawn", "Wrong"
            await session.commit()

    def slow(*args):
        stream = read(*args)
        asyncio.run_coroutine_threadsafe(withdraw(), loop).result(20)
        return stream

    monkeypatch.setattr(released_before, "_open_released_file", slow)
    answer = await fetch(office, item["copy_id"])
    assert (answer.status_code, answer.json()["detail"]) == (404, released_before.NO_COPY)
    assert (await office.copies(first))[0]["audience"] == "withdrawn"
    assert await audit_entries("release-copy-saved") == []


async def test_an_earlier_answer_with_many_copies_is_checked_once(office, monkeypatch):
    first = await office.request()
    for index in range(4):
        await office.attach(first, f"Plan {index}")
    await office.decided(first)
    await office.press(await office.view(first))
    await office.finish(first)
    for copy in await office.copies(first):
        await office.say(first, copy=copy)
    calls, check = [], reuse.verified_release

    async def counted(*args, **options):
        calls.append(args[1])
        return await check(*args, **options)

    monkeypatch.setattr(reuse, "verified_release", counted)
    offers = (await office.before(await office.request()))["items"]
    assert [len(offer["decisions"]) for offer in offers] == [1] * 4
    assert len(calls) <= 8


@pytest.mark.parametrize(("words", "title", "warned"), [
    ("The report on Bo Li.", "File 7", True), (PLAN, "bo_li file", True),
    ("The board and the lights.", "File 7", False), ("A Li-ion battery plan.", "File 7", False),
])
async def test_a_short_name_gives_the_warning_too(office, words, title, warned):
    item, = await office.copies(await office.answered(words, title, name="Bo Li"))
    assert bool(item["warning"]) is warned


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

"""Requests from the town website: what comes in, what goes out, and who decides it.

`mark_02` and so on in a test name is the pass mark in the plan for the public website. The marks
of the public server have their tests in the townlight repository. All names are made up.
"""

import asyncio
import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import func, select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_records_files import staged_file
from tests.test_desktop_records_public import public_headers
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_released_before import (
    PLAN,
    Office,
    audit_entries,
    change,
    late_decision,
    released_file,
)
from tests.test_request_answers import _alembic, _waiting, everything, stored
from tests.test_townlight_core_migration_gates import _ephemeral_db_sync_url
from tests.test_townlight_core_migration_gates import fresh_db as fresh_db  # noqa: PLC0414
from townlight_records.database import bind_sources
from townlight_records.models.audit import AuditLog
from townlight_records.models.records_evidence import RequestExemptionDecision
from townlight_records.models.records_files import RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import RequestPileMember
from townlight_records.models.request_website import (
    RequestWebAccess,
    RequestWebClosedLink,
    RequestWebReceipt,
    RequestWebRelease,
)
from townlight_records.request_pile import piling, steps
from townlight_records.request_pile import service as pile
from townlight_records.request_pile.queries import pile_lock
from townlight_records.requests import artifacts, files, private_page, reuse, website

PAGE_KEYS = {"number", "status", "received_at", "due", "due_checked", "closed_at", "messages",
             "can_reply", "answer", "files", "taken_back"}


def an_hour_ago():
    return (datetime.now(UTC) - timedelta(hours=1)).replace(microsecond=0)


class Town(Office):
    """A records office with a page on the town website. It plays the pump too."""

    async def request(self, words=PLAN, **changes):
        """A request that did not come from the website, with a number that no other one gets."""
        self.others = getattr(self, "others", 0) + 1
        return await super().request(
            words, **{"public_tracking_number": f"REQ-8{self.others:03d}", **changes})

    async def run(self, function, *args, **kwargs):
        async with session_factory() as session:
            bind_sources(session, self.app.state)
            return await function(session, *args, **kwargs)

    async def refused(self, code, function, *args, **kwargs):
        with pytest.raises(website.WebsiteError) as caught:
            await self.run(function, *args, **kwargs)
        assert (caught.value.code, str(caught.value), caught.value.args) == (code, code, (code,))

    def form(self, words=PLAN, **changes):
        return {"text": words, "name": "Eve Marsh", "contact": "eve@example.org",
                "received_at": an_hour_ago().isoformat(), "token": secrets.token_urlsafe(32),
                **changes}

    async def send(self, words=PLAN, **changes):
        """Send one request. Gives its id and its token."""
        form = self.form(words, **changes)
        result = await self.run(website.create, uuid.uuid4(), form)
        async with session_factory() as session:
            request_id = await session.scalar(select(RecordsRequest.id).where(
                RecordsRequest.public_tracking_number == result["number"]))
        return str(request_id), form["token"]

    async def page(self, token):
        page = await self.run(website.read, {"token": token})
        assert set(page) == PAGE_KEYS
        return page

    async def say_more(self, token, words="It was in May.", command_id=None):
        return await self.run(
            website.reply, command_id or uuid.uuid4(), {"token": token, "text": words})

    def part(self, token, file, number=1):
        return self.run(website.file_part, {
            "token": token, "release_id": file["id"], "part": number}, profile_root=self.root)

    async def web_answered(self, words=PLAN, *, status="release-ready copy", close=True, copies=1,
                           **changes):
        """A request from the website that a person answered. Nothing is on its page yet."""
        request_id, token = await self.send(words, **changes)
        for number in range(copies):
            await self.attach(request_id, f"Road plan {number + 1}", status=status)
        await self.decided(request_id, status)
        await self.press(await self.view(request_id))
        if close:
            await self.finish(request_id)
        return request_id, token

    async def detail(self, request_id):
        return await self.call("GET", f"/requests/{request_id}")

    async def post(self, request_id, path, body, expected=200):
        answer = await self.api.post(f"/desktop/v1/requests/{request_id}/website/{path}",
                                     headers=self.headers, json=body)
        assert answer.status_code == expected, answer.text
        return answer.json() if expected == 200 else answer.json()["detail"]

    async def put(self, request_id, expected=200, **changes):
        """Tick everything that the screen offers, and press the button."""
        detail = await self.detail(request_id)
        return await self.post(request_id, "release", {
            "version": detail["version"], "answer": True, "days": 30,
            "copy_ids": [copy["copy_id"] for copy in detail["website"]["copies"]
                         if copy["can_put"]], **changes}, expected)

    async def take_back(self, request_id, release_id, reason="Wrong map", expected=200):
        return await self.post(
            request_id, f"releases/{release_id}/withdraw", {"reason": reason}, expected)

    async def with_page(self, **changes):
        """An answered request with its answer and one file on the page."""
        request_id, token = await self.web_answered(**changes)
        await self.put(request_id)
        file, = (await self.page(token))["files"]
        return request_id, token, file


@pytest.fixture
def town(native_api):
    return Town(native_api)


async def count(model):
    async with session_factory() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def rows(model):
    async with session_factory() as session:
        return list(await session.scalars(select(model)))


async def every_text():
    """All that is saved in the database, as one text."""
    async with session_factory() as session:
        tables = list(await session.scalars(sa.text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")))
        return "\n".join([str(value) for table in tables for value in await session.scalars(
            sa.text(f'SELECT t::text FROM "{table}" t'))])


# --- sending ------------------------------------------------------------------------------------


async def test_mark_02_a_request_gets_a_number_and_a_date_from_the_time_of_the_website(town):
    await town.call("PUT", "/settings", json={"version": 1, "rule_id": "co_cora", "not_kept": []})
    received = datetime.now(UTC).replace(microsecond=0) - timedelta(days=3)
    form = town.form(received_at=received.isoformat())
    result = await town.run(website.create, uuid.uuid4(), form)
    assert set(result) == {"number", "status", "received_at", "due", "due_checked"}
    assert (result["number"], result["status"], result["due_checked"]) == (
        "REQ-0001", "received", False)
    assert datetime.fromisoformat(result["received_at"]) == received
    (saved,) = await rows(RecordsRequest)
    assert (saved.date_received, saved.requester_name, saved.requester_contact) == (
        received, "Eve Marsh", "eve@example.org")
    assert (saved.requester_email, saved.created_by, saved.submitted_via) == (
        None, None, "Town website")
    item, = (await town.call("GET", "/requests"))["items"]
    assert item["due_on"] == result["due"] is not None
    page = await town.page(form["token"])
    assert {key: page[key] for key in result} == result
    assert (page["messages"], page["can_reply"], page["answer"], page["files"],
            page["taken_back"], page["closed_at"]) == ([], True, None, [], [], None)


async def test_a_new_law_rule_and_a_new_received_date_count_the_date_again(town):
    request_id, token = await town.send()
    assert (await town.page(token))["due"] is None
    await town.call("PUT", "/settings", json={"version": 1, "rule_id": "co_cora"})
    first = (await town.page(token))["due"]
    assert first is not None
    detail = await town.detail(request_id)
    day = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
    await town.call("POST", f"/requests/{request_id}/received-date", json={
        "received_on": day, "version": detail["version"]})
    page = await town.page(token)
    assert page["due"] < first and page["received_at"].startswith(day)


async def test_a_time_in_the_future_is_not_used_and_staff_can_read_why(town):
    near = (datetime.now(UTC) + timedelta(minutes=4)).replace(microsecond=0)
    far = (datetime.now(UTC) + timedelta(minutes=30)).replace(microsecond=0)
    kept, _token = await town.send(received_at=near.isoformat())
    changed, _token = await town.send(received_at=far.isoformat())
    assert (await stored(kept)).date_received == near
    assert abs((await stored(changed)).date_received - datetime.now(UTC)) < timedelta(minutes=2)
    async with session_factory() as session:
        notes = list(await session.scalars(sa.text(
            "SELECT description FROM request_timeline ORDER BY created_at")))
    assert "in the future" not in notes[0] and "in the future" in notes[1]


async def test_mark_03_the_same_command_makes_one_request(town):
    command, form = uuid.uuid4(), town.form()
    first = await town.run(website.create, command, form)
    assert await town.run(website.create, str(command), form) == first
    # The receipt is old and gone. The request itself still answers.
    await change("DELETE FROM request_web_receipts")
    assert await town.run(website.create, command, form) == first
    assert await count(RecordsRequest) == await count(RequestWebAccess) == 1
    assert len(await audit_entries("submit-website-records-request")) == 1


async def test_two_equal_commands_at_the_same_time_make_one_request(town):
    command, form = uuid.uuid4(), town.form()
    first, second = await asyncio.gather(
        *(town.run(website.create, command, form) for _ in range(2)))
    assert first == second and await count(RecordsRequest) == 1


async def test_one_number_cannot_stand_for_two_commands(town):
    command, form = uuid.uuid4(), town.form()
    await town.run(website.create, command, form)
    await town.refused("invalid", website.create, command, {**form, "text": "Other words"})
    await town.refused("invalid", website.create, command, town.form())
    # A known token cannot open a second request.
    await town.refused("invalid", website.create, uuid.uuid4(), form)
    await change("DELETE FROM request_web_receipts")
    await town.refused("invalid", website.create, command, town.form())
    assert await count(RecordsRequest) == 1


async def test_a_database_fault_goes_out_as_it_is_and_saves_nothing(town, monkeypatch):
    command, form = uuid.uuid4(), town.form()
    fault = sa.exc.OperationalError("x", {}, OSError("gone"))

    async def broken(*_args, **_kwargs):
        raise fault

    with monkeypatch.context() as patch:
        patch.setattr(website.pile, "_recount_due_dates", broken)
        with pytest.raises(sa.exc.OperationalError) as caught:
            await town.run(website.create, command, form)
        assert caught.value is fault
    assert await count(RecordsRequest) == await count(RequestWebReceipt) == 0
    await town.run(website.create, command, form)
    assert await count(RecordsRequest) == await count(RequestWebReceipt) == 1


async def test_a_busy_database_is_a_fault_and_not_an_answer(town, monkeypatch):
    async def short(session):
        await session.execute(sa.text("SET LOCAL lock_timeout = '50ms'"))

    monkeypatch.setattr(website, "_patient", short)
    async with session_factory() as other:
        await pile_lock(other)
        with pytest.raises(sa.exc.DBAPIError):
            await town.run(website.create, uuid.uuid4(), town.form())
    assert await count(RecordsRequest) == 0


async def test_mark_05_no_email_and_no_notice_for_a_new_request(town):
    request_id, token = await town.send()
    async with session_factory() as session:
        assert await session.scalar(sa.text("SELECT count(*) FROM notification_log")) == 0
    # The whole way to the answer queues local notices only, and none has an address.
    await town.say_more(token)
    await town.attach(request_id)
    await town.decided(request_id)
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    await town.put(request_id)
    async with session_factory() as session:
        sent = (await session.execute(sa.text(
            "SELECT recipient_email, channel FROM notification_log"))).all()
    assert sent and set(sent) == {("", "local notification outbox")}


GOOD_TOKEN = "A" * 43


@pytest.mark.parametrize("wrong", [
    {"text": ""}, {"text": " \n "}, {"text": "x" * 20_001}, {"text": None}, {"text": 5},
    {"text": "\x00"}, {"name": "x" * 201}, {"name": None}, {"contact": "x" * 501},
    {"token": ""}, {"token": "A" * 42}, {"token": "A" * 44}, {"token": "A" * 42 + "="},
    {"token": "A" * 42 + "é"}, {"token": "A" * 42 + "\n"}, {"received_at": ""},
    {"received_at": "2026-12-25T10:00:00"}, {"received_at": "yesterday"},
    {"received_at": "9999-12-31T23:59:59-07:00"}, {"received_at": "0001-01-01T00:00:00+07:00"},
    {"received_at": "2026-12-25T10:00:00+00:00" + " " * 99}, {"received_at": 5}, {"extra": "x"},
])
async def test_a_request_that_breaks_a_limit_is_refused_for_good(town, wrong):
    await town.refused("invalid", website.create, uuid.uuid4(), town.form(**wrong))
    assert await count(RecordsRequest) == 0


async def test_a_wrong_shape_is_refused_for_good(town):
    form = town.form()
    for payload in (None, [], "x", {}, {key: form[key] for key in form if key != "name"}):
        await town.refused("invalid", website.create, uuid.uuid4(), payload)
    for command in ("x", None, 5):
        await town.refused("invalid", website.create, command, form)
    for payload in ({}, {"token": None}, {"token": "x", "more": 1}):
        await town.refused("invalid", website.read, payload)
    _id, token = await town.send()
    for words in ("", "  ", "x" * 8_001):
        await town.refused("invalid", website.reply, uuid.uuid4(), {"token": token, "text": words})
    good = {"token": token, "release_id": str(uuid.uuid4()), "part": 1}
    for wrong in ({"part": 0}, {"part": 26}, {"part": True}, {"part": "1"}, {"release_id": "x"}):
        await town.refused("invalid", website.file_part, {**good, **wrong}, profile_root=town.root)
    await town.refused("gone", website.file_part, good, profile_root=town.root)


async def test_signs_that_the_database_cannot_save_do_not_stop_the_command(town):
    request_id, token = await town.send("A\x00B\ud800C\r\nD", name=" Eve\n Marsh ", contact="a\tb")
    saved = await stored(request_id)
    assert (saved.description, saved.requester_name, saved.requester_contact) == (
        "AB\ufffdC\nD", "Eve Marsh", "a b")
    page = await town.say_more(token, "x\x00y\udfff")
    assert page["messages"][0]["text"] == "xy\ufffd"
    longest, _token = await town.send("é" * 20_000, name="", contact="")
    saved = await stored(longest)
    assert (len(saved.description), saved.requester_name) == (20_000, "Name not given")


async def test_mark_06_a_request_that_the_website_took_is_not_lost_when_it_is_off(town):
    assert (await town.call("GET", "/settings"))["website"] == {
        "on": False, "contact": "", "version": 1}
    _id, token = await town.send()
    assert (await town.page(token))["status"] == "received"


async def test_marks_24_25_old_requests_and_a_second_offer_after_a_restore(town):
    commands = [(uuid.uuid4(), town.form(
        f"Plan {day}", received_at=(an_hour_ago() - timedelta(days=day)).isoformat()))
        for day in (3, 2, 1)]
    for command, form in commands[:2]:
        await town.run(website.create, command, form)
    # The website offers all of them again.
    for command, form in commands:
        result = await town.run(website.create, command, form)
        assert datetime.fromisoformat(result["received_at"]) == datetime.fromisoformat(
            form["received_at"])
    assert await count(RecordsRequest) == 3


# --- messages and status ------------------------------------------------------------------------


async def ask(town, request_id, words="Which year do you mean?"):
    await town.act(request_id, "request-records-clarification", {"clarificationNote": words})


async def test_the_question_of_the_town_and_the_answer_of_the_requester(town):
    request_id, token = await town.send()
    other, other_token = await town.send("The 2019 bridge plan.", name="Cy Quill")
    await ask(town, request_id)
    page = await town.page(token)
    assert (page["status"], page["can_reply"]) == ("question", True)
    assert [(m["from"], m["text"]) for m in page["messages"]] == [
        ("town", "Which year do you mean?")]
    listed = await town.call("GET", "/requests")
    assert listed["website"] == {"on": False, "new_since_yesterday": 2, "answered_you": 0}

    before = await stored(request_id)
    page = await town.say_more(token, "The year 2020.")
    assert [(m["from"], m["text"]) for m in page["messages"]] == [
        ("town", "Which year do you mean?"), ("you", "The year 2020.")]
    after = await stored(request_id)
    assert (after.status, after.version, after.description) == (
        before.status, before.version, before.description)
    listed = await town.call("GET", "/requests", params={"view": "answered_you"})
    assert listed["website"]["answered_you"] == listed["total"] == 1
    assert [item["id"] for item in listed["items"]] == [request_id]
    # A second question waits for a new answer. The next step of a person ends it too.
    await ask(town, request_id, "Which street?")
    assert (await town.call("GET", "/requests"))["website"]["answered_you"] == 0
    await town.say_more(token, "Alder Street.")
    await town.act(request_id, "record-records-search", {"sourceNote": "Shelf 4"})
    assert (await town.call("GET", "/requests"))["website"]["answered_you"] == 0
    assert (await town.page(token))["status"] == "searching"
    # Mark 8: nothing of this on the page of another person.
    page = await town.page(other_token)
    assert (page["number"], page["messages"]) == ((await stored(other)).public_tracking_number, [])


async def test_the_same_answer_twice_is_saved_once(town):
    request_id, token = await town.send()
    command = uuid.uuid4()
    first = await town.say_more(token, "It was in May.", command)
    # A repeat reads the page of now: the question of a person came between.
    await ask(town, request_id)
    again = await town.say_more(token, "It was in May.", command)
    assert again["messages"][:1] == first["messages"] and len(again["messages"]) == 2
    await town.refused("invalid", website.reply, command, {"token": token, "text": "Other"})
    receipt = next(row for row in await rows(RequestWebReceipt) if row.command_id == command)
    assert receipt.result == {}
    entry, = await audit_entries("add-website-records-message")
    assert "May" not in json.dumps(entry.details)


async def test_an_old_answer_that_the_website_sends_again_is_not_saved_twice(town):
    request_id, token = await town.web_answered(close=False)
    command = uuid.uuid4()
    await town.say_more(token, "Thank you.", command)
    await town.finish(request_id)
    # The request takes no new message, but this one is not new.
    again = await town.say_more(token, "Thank you.", command)
    assert len(again["messages"]) == 1 and again["can_reply"] is False
    detail = await town.detail(request_id)
    made = await town.post(request_id, "new-link", {"version": detail["version"]})
    await town.refused("not-found", website.reply, command, {"token": token, "text": "Thank you."})
    assert len((await town.page(made["token"]))["messages"]) == 1


async def test_every_status_has_one_word_for_the_website(town):
    request_id, token = await town.send()
    words = {"received": "received", "assigned": "received", "clarification_needed": "question",
             "searching": "searching", "in_review": "checking", "ready_for_release": "checking",
             "drafted": "checking", "approved": "checking", "fulfilled": "finished",
             "closed": "finished"}
    assert set(words) == {status.value for status in RequestStatus}
    for status, word in words.items():
        await change("UPDATE records_requests SET status = :s WHERE id = :r",
                     s=status, r=uuid.UUID(request_id))
        page = await town.page(token)
        assert (page["status"], page["can_reply"]) == (word, word != "finished"), status


async def test_a_closed_request_takes_no_message_and_words_change_no_approval(town):
    request_id, token = await town.web_answered(close=False)
    before = await stored(request_id)
    await town.say_more(token, "I also want the bridge plan.")
    after = await stored(request_id)
    assert (after.approved_response_sha256, after.approved_at, after.status) == (
        before.approved_response_sha256, before.approved_at, before.status)
    await town.finish(request_id)
    command = uuid.uuid4()
    await town.refused("closed", website.reply, command, {"token": token, "text": "More"})
    assert len((await town.page(token))["messages"]) == 1
    assert (await town.page(token))["can_reply"] is False


@pytest.mark.parametrize("older_screen", [False, True])
async def test_a_message_after_the_approval_is_shown_for_every_approved_letter(town, older_screen):
    request_id, token = await town.send()
    await town.attach(request_id)
    await town.decided(request_id)

    async def approve():
        if older_screen:
            await town.act(request_id, "draft-records-response",
                           {"responseDraft": "My own words", "citation": "FILE-1"})
            await town.act(request_id, "approve-records-response")
        else:
            await town.press(await town.view(request_id))

    async def told():
        return (await town.view(request_id))["why"].count(artifacts.NEW_MESSAGE)

    await town.say_more(token, "Is there any news?")
    assert await told() == 0
    await approve()
    assert await told() == 0
    await town.say_more(token, "I also want the bridge plan.")
    assert await told() == 1
    # The person read it and approves again.
    await approve()
    assert await told() == 0
    await town.say_more(token, "Thank you!")
    assert await told() == 1
    # It stops nothing, and a closed request does not show it.
    assert await town.finish(request_id) == ["export", "package", "fulfil", "close"]
    assert await told() == 0


async def test_one_person_cannot_fill_a_page_without_end(town, monkeypatch):
    monkeypatch.setattr(website, "MAX_REPLIES", 2)
    _id, token = await town.send()
    await town.say_more(token)
    assert (await town.say_more(token))["can_reply"] is False
    await town.refused("closed", website.reply, uuid.uuid4(), {"token": token, "text": "More"})


# --- the token ----------------------------------------------------------------------------------


async def test_marks_07_08_11_a_token_opens_one_request_and_is_saved_nowhere(town, caplog):
    caplog.set_level(logging.DEBUG)
    request_id, token = await town.send()
    for wrong in ("", "x", GOOD_TOKEN, token[:-1] + ("A" if token[-1] != "A" else "B"),
                  token + "\n", website.token_hash(token), "é" * 43):
        await town.refused("not-found", website.read, {"token": wrong})
        await town.refused("not-found", website.reply, uuid.uuid4(), {"token": wrong, "text": "x"})
        await town.refused("not-found", website.file_part, {
            "token": wrong, "release_id": str(uuid.uuid4()), "part": 1}, profile_root=town.root)
    await town.say_more(token)
    detail = await town.detail(request_id)
    made = await town.post(request_id, "new-link", {"version": detail["version"]})
    saved = await every_text()
    for secret in (token, made["token"]):
        assert secret not in saved and secret not in caplog.text
        assert secret not in json.dumps(await town.detail(request_id))
    assert website.token_hash(made["token"]) in saved


async def test_mark_34_a_new_link_closes_the_old_one_at_once(town):
    request_id, old = await town.send()
    detail = await town.detail(request_id)
    path = f"/desktop/v1/requests/{request_id}/website/new-link"
    answer = await town.api.post(path, headers=town.headers, json={"version": detail["version"]})
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert set(body) == {"token", "path", "website"}
    assert body["path"] == f"/records-requests/private/{body['token']}/"
    assert website.token_hash(body["token"]) is not None
    await town.refused("not-found", website.read, {"token": old})
    assert (await town.page(body["token"]))["number"] == "REQ-0001"
    assert body["website"]["link_changed_by"] == "Synthetic Records Officer"
    state = await town.run(website.intake_state)
    assert state == {"open": False, "contact": "", "closed_links": [website.token_hash(old)]}
    # The old screen of a second clerk.
    assert await town.post(request_id, "new-link", {"version": detail["version"]}, 409) == (
        private_page.SOMEONE_ELSE)
    entry, = await audit_entries("new-private-link")
    assert entry.user_id == town.actor_id
    # After 30 days the website does not need the hash any more, but it never opens a new request.
    await change("UPDATE request_web_closed_links SET closed_at = now() - interval '31 days'")
    assert (await town.run(website.intake_state))["closed_links"] == []
    await town.refused("invalid", website.create, uuid.uuid4(), town.form(token=old))


async def test_a_repeat_of_the_first_command_after_a_new_link(town):
    command, form = uuid.uuid4(), town.form()
    first = await town.run(website.create, command, form)
    request, = await rows(RecordsRequest)
    await town.post(request.id, "new-link", {"version": request.version})
    await change("DELETE FROM request_web_receipts")
    assert await town.run(website.create, command, form) == first
    await town.refused("not-found", website.read, {"token": form["token"]})


# --- the answer and the files -------------------------------------------------------------------


async def test_mark_12_nothing_is_on_the_page_before_a_person_ticks_it(town):
    request_id, token = await town.web_answered(copies=2)
    page = await town.page(token)
    assert (page["status"], page["answer"], page["files"]) == ("finished", None, [])
    detail = await town.detail(request_id)
    assert detail["source"]["kind"] == "website"
    box = detail["website"]
    assert (box["can_put"], box["why_not"], box["days"], box["releases"]) == (True, None, 30, [])
    assert box["answer_text"] == (await stored(request_id)).response_draft
    assert [(copy["title"], copy["kind"], copy["can_put"]) for copy in box["copies"]] == [
        ("Road plan 1", "release-ready copy", True), ("Road plan 2", "release-ready copy", True)]

    done = await town.put(request_id, answer=False, copy_ids=[box["copies"][1]["copy_id"]], days=7)
    assert done["version"] == detail["version"] + 1
    release, = done["website"]["releases"]
    assert (release["kind"], release["state"], release["put_by"], release["first_sent_at"]) == (
        "file", "on_page", "Synthetic Records Officer", None)
    page = await town.page(token)
    file, = page["files"]
    assert (page["status"], page["answer"], file["id"]) == ("ready", None, release["id"])
    until = datetime.fromisoformat(file["until"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < until <= timedelta(days=7)
    await town.put(request_id, copy_ids=[])
    page = await town.page(token)
    assert page["answer"]["text"] == box["answer_text"] and len(page["files"]) == 1
    entries = await audit_entries("release-to-private-page")
    assert entries[0].user_id == town.actor_id
    assert entries[0].details["copy_ids"] == [box["copies"][1]["copy_id"]]
    assert entries[0].details["sha256"] == [file["sha256"]] and "until" in entries[0].details


async def test_a_file_arrives_in_parts_with_the_right_bytes(town, monkeypatch):
    monkeypatch.setattr(website, "PART_BYTES", 10)
    request_id, token, file = await town.with_page()
    assert file["size"] == 32
    parts = [await town.part(token, file, number) for number in (1, 2, 3, 4)]
    content = b"".join(base64.b64decode(part["content"]) for part in parts)
    assert hashlib.sha256(content).hexdigest() == file["sha256"] == parts[0]["sha256"]
    for number, part in enumerate(parts, 1):
        assert set(part) == {"release_id", "part", "parts", "part_sha256", "sha256", "size",
                             "name", "content"}
        assert (part["part"], part["parts"], part["size"], part["name"], part["release_id"]) == (
            number, 4, 32, file["name"], file["id"])
        assert hashlib.sha256(base64.b64decode(part["content"])).hexdigest() == part["part_sha256"]
    with pytest.raises(website.WebsiteError, match="^invalid$"):
        await town.part(token, file, 5)
    assert len(await audit_entries("private-page-file-sent")) == 1
    release = (await town.detail(request_id))["website"]["releases"][1]
    assert release["first_sent_at"] and release["last_sent_at"]
    # Mark 8: the link of another person opens no part of it, also with a page of their own.
    _id, other, _file = await town.with_page(name="Cy Quill")
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(other, file)


NEWER_COPY = (
    "INSERT INTO request_release_copies (id, request_id, attachment_id, original_path,"
    " stored_path, file_name, sha256, status, note, added_by, size_bytes, actor_id, position)"
    " SELECT gen_random_uuid(), request_id, attachment_id, 'x', 'x', 'x', 'x', status, '', 'x',"
    " 1, actor_id, position + 1 FROM request_release_copies WHERE request_id = :r")
BREAKS = [
    ("UPDATE records_requests SET response_draft = 'SECRET' WHERE id = :r", True),
    ("UPDATE records_requests SET approved_at = NULL WHERE id = :r", True),
    ("UPDATE records_requests SET fulfilled_at = NULL WHERE id = :r", True),
    ("UPDATE records_requests SET description = 'Other words' WHERE id = :r", True),
    ("DELETE FROM request_publications WHERE request_id = :r", True),
    ("UPDATE request_artifacts SET completed_at = NULL, export_path = NULL WHERE request_id = :r",
     True),
    ("UPDATE request_artifacts SET content = 'x' WHERE request_id = :r", False),
    ("UPDATE request_release_copies SET sha256 = repeat('a', 64) WHERE request_id = :r", True),
    ("UPDATE request_release_copies SET size_bytes = 5 WHERE request_id = :r", False),
    (("UPDATE request_release_copies SET file_name = 'a (typed reference marker)'"
     " WHERE request_id = :r"), False),
    (("INSERT INTO release_copy_reuse (copy_id, audience, reason, decided_by) SELECT c.id,"
     " 'withdrawn', 'x', c.actor_id FROM request_release_copies c WHERE request_id = :r"), False),
    (("UPDATE request_web_releases SET available_until = released_at + interval '1 microsecond'"
     " WHERE request_id = :r"), True),
    (("""UPDATE documents SET metadata = '{"planning_source": {"source_id": "p", "sha256": "x"}}'"""
     " WHERE id IN (SELECT document_id FROM request_documents WHERE request_id = :r)"), False),
    (NEWER_COPY, True),
    # The copy is the original of a blacked-out document.
    (("UPDATE documents SET file_hash = (SELECT sha256 FROM request_release_copies"
     " WHERE request_id = :r) WHERE id IN"
     " (SELECT document_id FROM request_documents WHERE request_id = :r)"), False),
]


@pytest.mark.parametrize(("statement", "answer_goes"), BREAKS)
async def test_marks_13_16_17_18_each_missing_proof_stops_the_page(town, statement, answer_goes):
    request_id, token, file = await town.with_page(status="redacted copy")
    assert (await town.page(token))["answer"] is not None
    await town.part(token, file)
    await change(statement, r=uuid.UUID(request_id))
    page = await town.page(token)
    assert page["files"] == [] and (page["answer"] is None) == answer_goes
    assert "SECRET" not in json.dumps(page)
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)
    # The clerk reads why, and cannot put it there again.
    box = (await town.detail(request_id))["website"]
    state = next(row for row in box["releases"] if row["kind"] == "file")
    assert state["state"] == ("over" if "available_until" in statement else "stopped")
    if state["state"] == "stopped":
        assert state["why_stopped"]
        await change("UPDATE request_web_releases SET available_until = released_at"
                     " + interval '1 microsecond' WHERE request_id = :r", r=uuid.UUID(request_id))
        copy_id = state["copy_id"]
        await town.put(request_id, 422, answer=False, copy_ids=[copy_id])


async def test_mark_13_an_open_request_puts_nothing_on_the_page(town):
    request_id, token = await town.web_answered(close=False)
    box = (await town.detail(request_id))["website"]
    assert (box["can_put"], box["why_not"], box["copies"], box["answer_text"]) == (
        False, website.NOT_ANSWERED, [], "")
    copy, = await town.copies(request_id)
    assert await town.put(request_id, 422, copy_ids=[copy["copy_id"]]) == website.NOT_ANSWERED
    assert await town.put(request_id, 422) == website.NOT_ANSWERED
    assert await count(RequestWebRelease) == 0
    page = await town.page(token)
    assert (page["status"], page["answer"]) == ("checking", None)


async def test_mark_14_a_changed_byte_stops_the_file(town):
    request_id, token, file = await town.with_page()
    async with session_factory() as session:
        path = Path(await session.scalar(sa.text("SELECT stored_path FROM request_release_copies")))
    good = path.read_bytes()
    path.chmod(0o600)
    for bad in (b"X" + good[1:], good + b"X", good[:-1], b""):
        path.write_bytes(bad)
        with pytest.raises(website.WebsiteError, match="^gone$"):
            await town.part(token, file)
    path.write_bytes(good)
    assert base64.b64decode((await town.part(token, file))["content"]) == good
    release = next(row for row in (await town.detail(request_id))["website"]["releases"]
                   if row["kind"] == "file")
    path.write_bytes(b"X" + good[1:])
    await town.take_back(request_id, release["id"])
    assert await town.put(request_id, 422, answer=False) == private_page.FILE_DAMAGED
    path.unlink()
    assert await town.put(request_id, 422, answer=False) == private_page.FILE_DAMAGED


async def test_mark_15_take_back_stops_the_next_part(town):
    request_id, token, file = await town.with_page()
    await town.part(token, file)
    assert await town.take_back(request_id, file["id"], " \n", 422) == private_page.SAY_WHY
    detail = await town.take_back(request_id, file["id"], "The MAPREASON was wrong.")
    row = next(row for row in detail["website"]["releases"] if row["kind"] == "file")
    assert (row["state"], row["taken_back_by"], row["reason"]) == (
        "taken_back", "Synthetic Records Officer", "The MAPREASON was wrong.")
    # A second one changes nothing and shows the first.
    again = await town.take_back(request_id, file["id"], "Other")
    assert again["website"] == detail["website"] and again["version"] == detail["version"]
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)
    page = await town.page(token)
    assert (page["files"], page["status"]) == ([], "ready") and page["answer"]
    assert [set(item) for item in page["taken_back"]] == [{"kind", "at"}]
    assert page["taken_back"][0]["kind"] == "file" and "MAPREASON" not in json.dumps(page)
    answer = next(row for row in detail["website"]["releases"] if row["kind"] == "answer")
    await town.take_back(request_id, answer["id"])
    page = await town.page(token)
    assert (page["answer"], page["status"]) == (None, "finished")
    entry = (await audit_entries("withdraw-from-private-page"))[0]
    assert (entry.user_id, entry.details["reason"]) == (town.actor_id, "The MAPREASON was wrong.")
    # A person can put it there again, by hand.
    await town.put(request_id)
    assert len((await town.page(token))["files"]) == 1


async def test_take_back_during_the_reading_of_a_part(town, monkeypatch):
    request_id, token, file = await town.with_page()
    loop, read = asyncio.get_running_loop(), files.read_checked_part

    def slow(*args):
        content = read(*args)
        # The reading holds no lock, so the clerk does not wait for it.
        asyncio.run_coroutine_threadsafe(town.take_back(request_id, file["id"]), loop).result(20)
        return content

    monkeypatch.setattr(files, "read_checked_part", slow)
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)
    assert await audit_entries("private-page-file-sent") == []


async def test_a_new_link_during_the_reading_of_a_part(town, monkeypatch):
    request_id, token, file = await town.with_page()
    version = (await town.detail(request_id))["version"]
    loop, read = asyncio.get_running_loop(), files.read_checked_part

    def slow(*args):
        asyncio.run_coroutine_threadsafe(
            town.post(request_id, "new-link", {"version": version}), loop).result(20)
        return read(*args)

    monkeypatch.setattr(files, "read_checked_part", slow)
    with pytest.raises(website.WebsiteError, match="^not-found$"):
        await town.part(token, file)


async def test_mark_17_the_answers_of_a_person_about_a_copy(town):
    request_id, token, file = await town.with_page()
    copy, = await town.copies(request_id)
    # "Only this requester" and "anyone" both let this requester have it.
    for audience in ("requester_only", "anyone"):
        copy = await town.say(request_id, audience, copy=copy, checked=True)
        await town.part(token, file)
    await town.say(request_id, "withdrawn", copy=copy, reason="Wrong map")
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)
    box = (await town.detail(request_id))["website"]
    assert (box["copies"][0]["can_put"], box["copies"][0]["why_not"]) == (
        False, reuse.PAGE_WITHDRAWN)
    row = next(row for row in box["releases"] if row["kind"] == "file")
    assert (row["state"], row["reason"], row["taken_back_by"]) == (
        "taken_back", "Wrong map", "Synthetic Records Officer")
    assert len(await audit_entries("withdraw-from-private-page")) == 1
    # A later "yes" does not bring it back. A person must tick it again.
    for audience in ("requester_only", "anyone"):
        copy, = await town.copies(request_id)
        await town.say(request_id, audience, copy=copy, checked=True)
        assert (await town.page(token))["files"] == []
    await town.put(request_id, answer=False)
    assert len((await town.page(token))["files"]) == 1


async def test_mark_17_a_reused_copy_stops_with_its_first_copy(town):
    first, item = await town.shared()
    request_id, token = await town.send(name="Cy Quill")
    offer, = (await town.before(request_id))["items"]
    await town.take(request_id, offer, reason="Own reason")
    await town.decided(request_id)
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    await town.put(request_id)
    file, = (await town.page(token))["files"]
    assert file["sha256"] == item["sha256"]
    await town.part(token, file)
    await town.say(first, "withdrawn", reason="Wrong map")
    assert (await town.page(token))["files"] == []
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def test_a_withdrawal_takes_the_same_file_off_every_page(town):
    request_id, token, file = await town.with_page()
    other = await town.answered()
    await change("UPDATE request_release_copies SET sha256 = :s WHERE request_id = :r",
                 s=file["sha256"], r=uuid.UUID(other))
    await town.say(other, "withdrawn", reason="MAPREASON")
    page = await town.page(token)
    assert page["files"] == [] and [item["kind"] for item in page["taken_back"]] == ["file"]
    assert "MAPREASON" not in json.dumps(page) and page["answer"]
    copy, = await town.copies(other)
    await town.say(other, "requester_only", copy=copy)
    assert (await town.page(token))["files"] == []
    entry, = await audit_entries("withdraw-from-private-page")
    assert entry.resource_id == request_id


async def test_mark_17_the_same_bytes_withdrawn_in_another_answer(town):
    _id, token, file = await town.with_page()
    other = await town.answered()
    await change("UPDATE request_release_copies SET sha256 = :s WHERE request_id = :r",
                 s=file["sha256"], r=uuid.UUID(other))
    await town.part(token, file)
    await change("INSERT INTO release_copy_reuse (copy_id, audience, reason, decided_by) SELECT id,"
                 " 'withdrawn', 'x', actor_id FROM request_release_copies WHERE request_id = :r",
                 r=uuid.UUID(other))
    assert (await town.page(token))["files"] == []
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def test_mark_18_an_original_or_a_copy_of_another_request_is_never_chosen(town):
    request_id, _token = await town.web_answered(status="redacted copy")
    other = await town.answered()
    foreign, = await town.copies(other)
    async with session_factory() as session:
        documents = [str(value) for value in await session.scalars(sa.text(
            "SELECT id FROM documents UNION SELECT id FROM request_documents"))]
    for wrong in (foreign["copy_id"], str(uuid.uuid4()), *documents):
        assert await town.put(request_id, 404, copy_ids=[wrong]) == private_page.NO_COPY
    assert await count(RequestWebRelease) == 0


async def test_mark_18_the_original_of_another_document_in_this_request(town):
    """One person attached the readable original as the "release-ready copy" of a second document."""
    request_id, token = await town.send()
    await town.attach(request_id, "Blacked out", status="redacted copy")
    second = await town.attach(request_id, "Second", copy=False)
    async with session_factory() as session:
        path, name = (await session.execute(sa.text(
            "SELECT e.original_path, d.filename FROM request_file_evidence e"
            " JOIN request_documents r ON r.id = e.id JOIN documents d ON d.id = r.document_id"
            " WHERE e.title = 'Blacked out'"))).one()
    assert path and name
    original = await _original_bytes(town, "Blacked out")
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{second}/release-copy", headers=town.headers,
        json={"status": "release-ready copy", "note": "x",
              "file": staged_file(town.app, "second.txt", original)})
    assert made.status_code == 200, made.text
    await town.decided(request_id, "redacted copy")
    await town.decided(request_id)
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    copies = (await town.detail(request_id))["website"]["copies"]
    assert [(copy["title"], copy["why_not"]) for copy in copies] == [
        ("Blacked out", None), ("Second", reuse.PAGE_ORIGINAL)]
    assert await town.put(request_id, 422, copy_ids=[copies[1]["copy_id"]]) == reuse.PAGE_ORIGINAL
    assert (await town.page(token))["files"] == []


async def test_the_answer_on_the_page_is_exactly_the_text_that_was_ticked(town):
    _id, token, _file = await town.with_page()
    await change("UPDATE request_web_releases SET sha256 = repeat('b', 64) WHERE kind = 'answer'")
    page = await town.page(token)
    assert page["answer"] is None and page["files"]


async def test_an_answer_of_the_older_screen_follows_the_same_rules(town):
    request_id, token = await town.send()
    await town.attach(request_id)
    await town.decided(request_id)
    await town.act(request_id, "draft-records-response",
                   {"responseDraft": "My own words", "citation": "FILE-1"})
    await town.act(request_id, "approve-records-response")
    await town.finish(request_id)
    await town.put(request_id)
    page = await town.page(token)
    assert page["answer"]["text"] == "My own words"
    file, = page["files"]
    await town.part(token, file)
    await change(NEWER_COPY, r=uuid.UUID(request_id))
    assert (await town.page(token))["files"] == []
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def test_an_original_that_took_the_place_of_a_blacked_out_copy(town):
    request_id, _token = await town.send()
    attachment = await town.attach(request_id, "Plan", status="redacted copy")
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=town.headers, json={
            "status": "release-ready copy", "note": "x",
            "file": staged_file(town.app, "again.txt", await _original_bytes(town, "Plan"))})
    assert made.status_code == 200, made.text
    await town.decided(request_id)
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    copy, = (await town.detail(request_id))["website"]["copies"]
    assert copy["why_not"] == reuse.PAGE_ORIGINAL


async def _attach_original(town, request_id, title, status="release-ready copy"):
    """A document whose release copy is the original file itself."""
    attachment = await town.attach(request_id, title, copy=False)
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=town.headers, json={
            "status": status, "note": "x",
            "file": staged_file(town.app, f"{title}.txt", await _original_bytes(town, title))})
    assert made.status_code == 200, made.text


async def _say(town, request_id, decision, source):
    await town.act(request_id, "add-records-exemption-decision", {
        "exemptionSource": source, "exemptionKind": "Read by a person",
        "exemptionFinding": "Read", "exemptionBasis": "Law", "exemptionDecision": decision})


async def _finished_copies(town, request_id):
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    return {copy["title"]: copy for copy in (await town.detail(request_id))["website"]["copies"]}


async def test_one_title_inside_another_stops_both(town):
    """Nobody can tell if "Site plan" is the plan, or the site plan of 2020."""
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await _attach_original(town, request_id, "Site plan 2020")
    await town.decided(request_id)
    await _finished_copies(town, request_id)
    await late_decision(request_id, "redact", "Site plan")
    assert [copy["why_not"] for copy in (await town.detail(request_id))["website"]["copies"]] == [
        reuse.PAGE_AGAINST["redact"]] * 2


async def test_a_good_copy_that_was_also_attached_as_a_document_is_not_stopped(town):
    """The clerk of another request attached the blacked-out file as document and as its copy."""
    request_id, _token = await town.send()
    attachment = await town.attach(request_id, "Plan", status="redacted copy")
    async with session_factory() as session:
        good = await session.scalar(select(RequestReleaseCopy).where(
            RequestReleaseCopy.attachment_id == uuid.UUID(str(attachment))))
    contents = (await released_file(str(good.id))).read_bytes()
    other = await town.request("Please send the budget of the swimming pool.")
    made = await town.api.post(
        f"/desktop/v1/requests/{other}/documents", headers=town.headers, json={
            "title": "Both", "citation": "FILE-1",
            "file": staged_file(town.app, "both.txt", contents)})
    assert made.status_code == 200, made.text
    made = await town.api.post(
        f"/desktop/v1/requests/{other}/documents/"
        f"{made.json()['request']['documents'][-1]['attachment_id']}/release-copy",
        headers=town.headers, json={"status": "redacted copy", "note": "",
                                    "file": staged_file(town.app, "both.txt", contents)})
    assert made.status_code == 200, made.text
    await town.decided(request_id, "redacted copy")
    copies = await _finished_copies(town, request_id)
    assert (copies["Plan"]["can_put"], copies["Plan"]["why_not"]) == (True, None)


async def test_marked_as_blacked_out_but_the_same_as_its_original_stops(town):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan", status="redacted copy")
    await town.attach(request_id, "Map")
    await _say(town, request_id, "release", "Plan")
    copies = await _finished_copies(town, request_id)
    assert copies["Plan"]["why_not"] == reuse.PAGE_NOT_BLACKED_OUT


@pytest.mark.parametrize("decision", ["redact", "exempt"])
async def test_the_clerk_hears_of_the_original_while_the_request_is_open(town, decision):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await town.attach(request_id, "Blacked out", status="redacted copy")
    await _say(town, request_id, decision, "Plan")
    await _say(town, request_id, "release", "Blacked out")
    why = reuse.OPEN_AGAINST[decision].format(title="Plan")
    view = await town.view(request_id)
    assert why in view["before_close"]
    # The decision was a mistake. A later one takes its place, and the list keeps both.
    await _say(town, request_id, "release", "Plan")
    assert why not in (await town.view(request_id))["before_close"]
    copies = await _finished_copies(town, request_id)
    assert copies["Plan"]["can_put"]
    assert sorted(one.decision for one in await rows(RequestExemptionDecision)) == sorted(
        [decision, "release", "release"])
    assert len([one for one in await rows(AuditLog)
                if one.action == "add-records-exemption-decision"]) == 3


async def test_a_mistake_is_repaired_without_a_blacked_out_copy(town):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await _say(town, request_id, "redact", "Plan")
    await _say(town, request_id, "release", "PLAN")
    assert (await _finished_copies(town, request_id))["Plan"]["can_put"]


async def test_an_unsure_decision_needs_a_later_word_about_this_document(town):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await _say(town, request_id, "release", "Plan")
    await _say(town, request_id, "exempt", "The letters of the lawyer")
    why = reuse.OPEN_AGAINST["exempt"].format(title="Plan")
    assert why in (await town.view(request_id))["before_close"]
    await _say(town, request_id, "release", "Plan")
    assert (await _finished_copies(town, request_id))["Plan"]["can_put"]


async def test_a_release_takes_nothing_back_when_two_documents_have_the_title(town):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await _attach_original(town, request_id, "PLAN")
    await _say(town, request_id, "redact", "Plan")
    await _say(town, request_id, "release", "Plan")
    assert reuse.OPEN_AGAINST["redact"].format(title="Plan") in (
        await town.view(request_id))["before_close"]


async def test_an_original_that_is_blacked_out_in_another_request_stops(town):
    first = await town.request()
    await town.attach(first, "Plan", status="redacted copy")
    request_id, _token = await town.send()
    attachment = await town.attach(request_id, "The same plan", copy=False)
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=town.headers, json={
            "status": "release-ready copy", "note": "x",
            "file": staged_file(town.app, "again.txt", await _original_bytes(town, "Plan"))})
    assert made.status_code == 200, made.text
    await town.decided(request_id)
    copies = await _finished_copies(town, request_id)
    assert copies["The same plan"]["why_not"] == reuse.PAGE_ORIGINAL


@pytest.mark.parametrize(("source", "stopped"), [
    ("Plan", {"Plan"}), ("plan", {"Plan"}),
    # Nobody can tell which document it is, so each original stops.
    ("plan, page 3", {"Plan", "Map"}), ("Page 3", {"Plan", "Map"}), ("FILE-1", {"Plan", "Map"}),
])
async def test_an_original_with_the_decision_to_black_out_stops(town, source, stopped):
    request_id, _token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await _attach_original(town, request_id, "Map")
    await town.attach(request_id, "Blacked out", status="redacted copy")
    await _say(town, request_id, "release", "Blacked out")
    await _finished_copies(town, request_id)
    # An open request stops earlier. This is an answer from before that check.
    await late_decision(request_id, "redact", source)
    copies = {copy["title"]: copy for copy in (await town.detail(request_id))["website"]["copies"]}
    assert {title for title, copy in copies.items()
            if copy["why_not"] == reuse.PAGE_AGAINST["redact"]} == stopped
    assert copies["Blacked out"]["can_put"]


async def test_a_decision_to_black_out_after_the_putting_stops_the_file(town):
    request_id, token = await town.send()
    await _attach_original(town, request_id, "Plan")
    await town.decided(request_id)
    copy = (await _finished_copies(town, request_id))["Plan"]
    # Without such a decision a person sees one line, and decides.
    assert (copy["can_put"], copy["note"]) == (True, "This is the same file as the original.")
    await town.put(request_id)
    file, = (await town.page(token))["files"]
    await late_decision(request_id, "redact", "Plan")
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def test_a_copy_that_is_not_the_original_has_no_note(town):
    request_id, _token = await town.web_answered()
    copy, = (await town.detail(request_id))["website"]["copies"]
    assert (copy["can_put"], copy["note"]) == (True, "")


async def test_a_file_from_another_module_goes_out_while_its_source_is_public(town):
    request_id, token, file = await town.with_page()
    text = "Reviewed plan"
    digest = hashlib.sha256(text.encode()).hexdigest()
    source = {"source_id": "p", "sha256": digest, "text": text, "visibility": "public"}
    town.app.state.desktop_planning_sources = lambda **_wanted: [source]
    await change("""UPDATE documents SET file_hash = CAST(:h AS text), metadata = jsonb_build_object(
        'planning_source', jsonb_build_object('source_id', 'p', 'sha256', CAST(:h AS text)))
        WHERE id IN (SELECT document_id FROM request_documents WHERE request_id = :r)""",
                 h=digest, r=uuid.UUID(request_id))
    assert len((await town.page(token))["files"]) == 1
    await town.part(token, file)
    source["visibility"] = "staff"
    assert (await town.page(token))["files"] == []
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def test_a_session_without_the_sources_is_an_error_of_the_program(town):
    async with session_factory() as session:
        with pytest.raises(RuntimeError, match="bind_sources"):
            await website.read(session, {"token": GOOD_TOKEN})


async def test_take_back_waits_for_a_part_that_passed_the_last_check(town, monkeypatch):
    request_id, token, file = await town.with_page()
    await town.part(token, file)
    find, seen, tasks = website._find, [], []

    async def then_take_back(session, given):
        seen.append(given)
        if len(seen) == 2:
            tasks.append(asyncio.create_task(town.take_back(request_id, file["id"])))
            await _waiting("transactionid")
            assert not tasks[0].done()
        return await find(session, given)

    monkeypatch.setattr(website, "_find", then_take_back)
    assert (await town.part(token, file))["part"] == 1
    await tasks[0]
    with pytest.raises(website.WebsiteError, match="^gone$"):
        await town.part(token, file)


async def _original_bytes(town, title):
    async with session_factory() as session:
        sha256 = await session.scalar(sa.text(
            "SELECT d.file_hash FROM documents d JOIN request_documents r ON r.document_id = d.id"
            " JOIN request_file_evidence e ON e.id = r.id WHERE e.title = :t"), {"t": title})
    return next(path.read_bytes() for path in Path(town.root).rglob("*") if path.is_file()
                and hashlib.sha256(path.read_bytes()).hexdigest() == sha256)


async def test_mark_19_a_file_of_100_mib_arrives_and_a_bigger_one_is_refused(town):
    request_id, token = await town.send()
    attachment = await town.attach(request_id, copy=False)
    block = secrets.token_bytes(1024 * 1024)
    content = b"".join(bytes([number]) + block[1:] for number in range(100))
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=town.headers, json={"status": "release-ready copy", "note": "x",
                                    "file": staged_file(town.app, "big.bin", content)})
    assert made.status_code == 200, made.text
    await town.decided(request_id)
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    await town.put(request_id)
    file, = (await town.page(token))["files"]
    digest, parts = hashlib.sha256(), None
    for number in range(1, 26):
        part = await town.part(token, file, number)
        # The result of one part fits into one answer to the website.
        assert len(part["content"]) < 6 * 1024 * 1024
        digest.update(base64.b64decode(part["content"]))
        parts = part["parts"]
    assert parts == 25 and digest.hexdigest() == file["sha256"] == (
        hashlib.sha256(content).hexdigest())
    await town.take_back(request_id, file["id"])
    await change("UPDATE request_release_copies SET size_bytes = :s", s=100 * 1024 * 1024 + 1)
    copy, = (await town.detail(request_id))["website"]["copies"]
    assert (copy["can_put"], copy["why_not"]) == (False, website.TOO_BIG)
    assert await town.put(request_id, 422, answer=False,
                          copy_ids=[copy["copy_id"]]) == website.TOO_BIG


async def test_mark_29_two_people_put_the_answer_on_the_page_at_the_same_time(town):
    request_id, _token = await town.web_answered()
    version = (await town.detail(request_id))["version"]
    answers = await asyncio.gather(*(town.api.post(
        f"/desktop/v1/requests/{request_id}/website/release", headers=town.headers,
        json={"version": version, "answer": True, "copy_ids": [], "days": 30}) for _ in range(2)))
    assert sorted(answer.status_code for answer in answers) == [200, 409]
    late = next(answer for answer in answers if answer.status_code == 409)
    assert late.json()["detail"] == private_page.SOMEONE_ELSE
    assert await count(RequestWebRelease) == 1
    assert await town.put(request_id, 422, copy_ids=[]) == private_page.ON_PAGE


async def test_what_the_page_routes_refuse(town, monkeypatch):
    request_id, _token = await town.web_answered(copies=2)
    good = {"version": (await town.detail(request_id))["version"], "answer": True, "copy_ids": [],
            "days": 30}
    for wrong in ({"days": 0}, {"days": 91}, {"answer": "yes"}, {"copy_ids": ["TYPED"]},
                  {"extra": 1}, {"version": None}):
        said = await town.post(request_id, "release", {**good, **wrong}, 422)
        # The answer does not repeat what came in.
        assert said == "The information sent was not valid. Check each field and try again."
    assert await town.post(request_id, "release", {**good, "answer": False}, 422) == (
        private_page.NOTHING_TICKED)
    monkeypatch.setattr(private_page, "MAX_FILES", 1)
    assert await town.put(request_id, 422) == private_page.TOO_MANY
    first, second = (await town.detail(request_id))["website"]["copies"]
    await town.put(request_id, answer=False, copy_ids=[first["copy_id"]] * 2)
    assert await town.put(request_id, 422, copy_ids=[second["copy_id"]]) == private_page.TOO_MANY
    assert await town.put(request_id, 422, copy_ids=[first["copy_id"]]) == private_page.ON_PAGE
    release, = await rows(RequestWebRelease)
    other, _token = await town.send()
    assert await town.take_back(other, str(release.id), expected=404) == private_page.NO_RELEASE
    walk_in = await town.answered()
    assert (await town.detail(walk_in))["website"] is None
    assert await town.post(walk_in, "release", good, 422) == private_page.NOT_FROM_WEBSITE
    assert await town.post(walk_in, "new-link", {"version": 1}, 422) == (
        private_page.NOT_FROM_WEBSITE)
    missing = str(uuid.uuid4())
    await town.post(missing, "release", good, 404)
    await town.post(missing, "new-link", {"version": 1}, 404)
    await town.take_back(missing, missing, expected=404)
    town.headers = {}
    await town.post(request_id, "release", good, 401)
    await town.post(request_id, "new-link", {"version": 1}, 401)
    await town.take_back(request_id, str(release.id), expected=401)
    await town.call("PUT", "/website", 401, json={"on": False, "contact": "", "version": 1})


async def test_a_letter_without_files_can_go_on_the_page(town):
    await town.list_of({"label": "police reports", "phrases": ["police reports"],
                        "kept_by": "The county sheriff"})
    request_id, token = await town.send("Please send the police reports for 2020.")
    await town.run(website.sort_new_requests)
    await town.decide(request_id, "not_kept")
    await town.press(await town.view(request_id, kind="not_kept"))
    # The warning of build 1 sees a message from the website too, and stops nothing.
    await town.say_more(token, "Thank you!")
    assert (await town.view(request_id))["why"].endswith(artifacts.NEW_MESSAGE)
    await town.finish(request_id)
    await town.put(request_id)
    page = await town.page(token)
    assert "does not keep police reports" in page["answer"]["text"] and page["status"] == "ready"


@pytest.mark.parametrize(("name", "shown"), [
    ("plan.pdf", "plan.pdf"), ("C:\\Users\\clerk\\plan.pdf", "plan.pdf"), ("../../x.pdf", "x.pdf"),
    ('a"b\r\nSet-Cookie: x.pdf', "a b Set-Cookie x.pdf"), ("a\u202efdp.exe", "a fdp.exe"),
    ("", "file"), ("...", "file"), (" .pdf", "pdf"), ("é ü.pdf", "é ü.pdf"),
    ("x" * 300 + ".pdf", "x" * 116 + ".pdf"), ("x" * 300, "x" * 120),
])
def test_the_file_name_on_the_page_is_plain(name, shown):
    assert private_page.page_name(name) == shown


# --- privacy ------------------------------------------------------------------------------------


async def test_mark_09_nothing_of_the_staff_goes_out(town, caplog):
    """A marker word stands in every field of the staff that has to do with this request."""
    request_id, token = await town.web_answered(copies=2)
    await town.say(request_id, "requester_only", reason="MARKER reason")
    first, second = (await town.detail(request_id))["website"]["copies"]
    await town.put(request_id, copy_ids=[first["copy_id"]])
    file, = (await town.page(token))["files"]
    seen = [await town.page(token), await town.part(token, file)]
    rid = uuid.UUID(request_id)
    await change("UPDATE request_release_copies SET original_path = 'C:/MARKER', note = 'MARKER',"
                 " added_by = 'MARKER'")
    await change("UPDATE request_release_copies SET file_name = 'MARKER.txt' WHERE id = :c",
                 c=uuid.UUID(second["copy_id"]))
    await change("UPDATE request_file_evidence SET title = 'MARKER', original_path = 'MARKER',"
                 " citation = 'MARKER'")
    await change("UPDATE request_timeline SET description = 'MARKER', actor_label = 'MARKER'")
    await change("UPDATE request_public_status SET label = 'MARKER', summary = 'MARKER'")
    await change("UPDATE request_exemption_decisions SET basis = 'MARKER'")
    await change("UPDATE request_publications SET payload = 'MARKER'")
    await change("UPDATE request_artifacts SET export_path = 'MARKER' || id WHERE request_id = :r", r=rid)
    await change("UPDATE records_requests SET display_status = 'MARKER', deadline_basis = 'MARKER',"
                 " deadline_label = 'MARKER', scope_assessment = 'MARKER' WHERE id = :r", r=rid)
    async with session_factory() as session:
        for kind in ("search", "exemption", "citation", "approval", "export"):
            await session.execute(sa.text(
                "INSERT INTO request_evidence_notes (id, request_id, kind, position, content)"
                " VALUES (gen_random_uuid(), :r, :k, 90, 'MARKER')"), {"r": rid, "k": kind})
        for sender, internal in (("staff", True), ("requester", True), ("system", False)):
            await session.execute(sa.text(
                "INSERT INTO request_messages (id, request_id, sender_type, message_text,"
                " is_internal, sender_label) VALUES (gen_random_uuid(), :r, :s, 'MARKER', :i,"
                " 'MARKER')"), {"r": rid, "s": sender, "i": internal})
        await session.commit()
    seen += [await town.page(token), await town.part(token, file)]
    assert seen[2] == seen[0] and seen[2]["files"] and seen[2]["answer"]
    await town.take_back(request_id, file["id"], "MARKER")
    seen.append(await town.page(token))
    assert len(seen[-1]["taken_back"]) == 1
    # An open request with a draft, and its command for an answer.
    open_id, open_token = await town.send("Another plan")
    await town.act(open_id, "draft-records-response", {
        "responseDraft": "MARKER draft", "citation": "MARKER"})
    # The person signs in with the right name, so the marker comes after the last press.
    await change("UPDATE users SET full_name = 'MARKER Clerk', email = 'marker' || email")
    seen += [await town.page(token), await town.page(open_token), await town.say_more(open_token), await town.run(
        website.create, uuid.uuid4(), town.form())]
    assert "marker" not in json.dumps(seen).lower()
    receipts = [json.dumps(row.result) for row in await rows(RequestWebReceipt)]
    assert not any("plan" in text or "May" in text or "marker" in text.lower() for text in receipts)


async def test_mark_31_the_walk_up_screen_never_finds_a_website_request(town):
    public = public_headers(town.app)
    request_id, _token, _file = await town.with_page()
    open_id, _token = await town.send()
    for one in (request_id, open_id):
        number = (await stored(one)).public_tracking_number
        look = {"trackingNumber": number, "requesterContact": "eve@example.org"}
        for path, body in (("lookup", look), ("messages", {**look, "publicRequestMessage": "x"})):
            answers = [await town.api.post(f"/desktop/v1/public/{path}", headers=public, json=sent)
                       for sent in (body, {**body, "trackingNumber": "REQ-9999"})]
            assert [answer.status_code for answer in answers] == [200, 200], answers[0].text
            assert answers[0].json() == answers[1].json()
            assert answers[0].json()["accepted"] is False and "Alder" not in answers[0].text
    # A request from the walk-up screen is found as before.
    made = await town.api.post("/desktop/v1/public/requests", headers=public, json={
        "requester": "Cy Quill", "requesterContact": "cy@example.org", "summary": "Walk-up words"})
    assert made.status_code == 200 and "Alder" not in made.text
    found = await town.api.post("/desktop/v1/public/lookup", headers=public, json={
        "trackingNumber": next(row for row in await rows(RecordsRequest)
                               if row.requester_name == "Cy Quill").public_tracking_number,
        "requesterContact": "cy@example.org"})
    assert found.json()["accepted"] is True and "Walk-up words" in found.text


# --- the settings and the list ------------------------------------------------------------------


async def test_a_person_turns_the_website_on_and_off(town):
    contact = "Records office, 555-0100\nrecords@example.org"
    assert await town.call("PUT", "/website", 422, json={
        "on": True, "contact": " ", "version": 1}) == private_page.NEEDS_CONTACT
    assert await town.call("PUT", "/website", 422, json={
        "on": True, "contact": "x" * 501, "version": 1}) == private_page.CONTACT_LONG
    assert await town.call("PUT", "/website", 422, json={
        "on": True, "contact": "a\x00b", "version": 1}) == private_page.CONTACT_SIGNS
    assert (await town.run(website.intake_state))["open"] is False
    saved = await town.call("PUT", "/website", json={
        "on": True, "contact": f" {contact} ", "version": 1})
    assert saved["website"] == {"on": True, "contact": contact, "version": 2}
    assert saved == await town.call("GET", "/settings")
    # The other settings keep their own version.
    assert (saved["version"], saved["first_visit"]) == (1, True)
    assert await town.run(website.intake_state) == {
        "open": True, "contact": contact, "closed_links": []}
    assert await town.call("PUT", "/website", 409, json={
        "on": False, "contact": "", "version": 1}) == private_page.SETTINGS_CHANGED
    await town.call("PUT", "/website", json={"on": False, "contact": contact, "version": 2})
    assert (await town.run(website.intake_state))["open"] is False
    on, = await audit_entries("records-website-on")
    off, = await audit_entries("records-website-off")
    assert on.user_id == off.user_id == town.actor_id
    assert (on.details["old"]["on"], on.details["new"]["on"]) == (False, True)


async def test_the_line_above_the_list_counts_from_the_day_before(town):
    for _ in range(3):
        await town.send()
    await town.request()
    # A request that waited on the website for a week is new here.
    await town.send(received_at=(an_hour_ago() - timedelta(days=7)).isoformat())
    assert (await town.call("GET", "/requests"))["website"]["new_since_yesterday"] == 4
    await change("UPDATE request_web_access SET created_at = now() - interval '49 hours'"
                 " WHERE received_at < now() - interval '1 day'")
    assert (await town.call("GET", "/requests"))["website"]["new_since_yesterday"] == 3


async def test_marks_26_35_piles_come_after_the_batch_and_at_most_once_a_minute(town, monkeypatch):
    calls, calculate = [], piling._calculate

    def counted(*args):
        calls.append(1)
        return calculate(*args)

    monkeypatch.setattr(piling, "_calculate", counted)
    same = [(await town.send("Please send all 2020 emails about the Alder Street water tower."))[0]
            for _ in range(60)]
    other, _token = await town.send("The 2019 budget of the swimming pool.")
    vague, _token = await town.send("Send me everything.")
    assert calls == [] and (await town.call("GET", "/requests"))["counts"]["repeats"] == 0
    assert await town.run(website.sort_new_requests) == 0 and len(calls) == 1
    listed = await town.call("GET", "/requests", params={"view": "repeats", "limit": 100})
    assert {item["id"] for item in listed["items"]} == set(same)
    found = {entry["id"] for item in listed["items"] for entry in item["piles"]
             if entry["relation"] == "same_request"}
    assert len(found) == 1 and listed["items"][0]["piles"][0]["state"] == "suggested"
    assert other not in {item["id"] for item in listed["items"]}
    assert (await town.call("GET", "/requests"))["counts"]["too_vague"] == 1, vague

    # Nothing new: no work. Something new inside the minute: it waits in the database.
    assert await town.run(website.sort_new_requests) == 0
    late, _token = await town.send("Please send all 2020 emails about the Alder Street water tower.")
    assert await town.run(website.sort_new_requests) == 1 and len(calls) == 1
    await change("UPDATE request_pile_settings SET piles_saved_at = piles_saved_at"
                 " - interval '61 seconds'")
    assert await town.run(website.sort_new_requests) == 0 and len(calls) == 2
    listed = await town.call("GET", "/requests", params={"view": "repeats", "limit": 100})
    assert late in {item["id"] for item in listed["items"]}


async def test_old_receipts_and_closed_links_go_away_also_when_nothing_new_comes(town):
    request_id, _token = await town.send()
    await town.send()
    await town.run(website.sort_new_requests)
    await change("INSERT INTO request_web_closed_links VALUES (repeat('a', 64), :id,"
                 " now() - interval '91 days'), (repeat('b', 64), :id, now())",
                 id=uuid.UUID(request_id))
    await change("UPDATE request_web_receipts SET created_at = now() - interval '91 days'"
                 " WHERE command_id = (SELECT min(command_id::text)::uuid"
                 " FROM request_web_receipts)")
    assert await town.run(website.sort_new_requests) == 0
    assert await count(RequestWebReceipt) == 1 and await count(RecordsRequest) == 2
    assert [link.token_sha256 for link in await rows(RequestWebClosedLink)] == ["b" * 64]


# --- a flood -------------------------------------------------------------------------------------


@pytest.fixture
def slow(monkeypatch):
    """The calculation of the piles takes until `slow.set()`. It looks at the flag all the time."""
    gate, calculate = threading.Event(), piling._calculate
    gate.steps = 0

    def wait(*args):
        while not gate.is_set():
            steps.step()
            gate.steps += 1
            time.sleep(0.002)
        return calculate(*args)

    monkeypatch.setattr(piling, "_calculate", wait)
    monkeypatch.setattr(website, "SORT_SECONDS", 0.4)
    yield gate
    gate.set()
    website._drop_job()


async def lock_is_free():
    async with session_factory() as session:
        await session.execute(sa.text("SET LOCAL lock_timeout = '300ms'"))
        await pile_lock(session)
        return True


async def piles_of(relation="same_request"):
    async with session_factory() as session:
        found = {}
        for pile_id, request_id in await session.execute(
                select(RequestPileMember.pile_id, RequestPileMember.request_id)
                .where(RequestPileMember.relation == relation,
                       RequestPileMember.state != "removed")):
            found.setdefault(pile_id, set()).add(str(request_id))
        return sorted(found.values(), key=len)


async def test_a_stop_in_the_marks_keeps_what_is_done(town, monkeypatch):
    monkeypatch.setattr(website, "SORT_AT_ONCE", 4)
    for number in range(10):
        await town.send(f"Please send the {2001 + number} budget of the swimming pool.")
    refresh, calls = pile._refresh_marks, []

    async def fails(session, ctx, ids):
        calls.append(len(ids))
        if len(calls) == 3:
            raise asyncio.CancelledError
        return await refresh(session, ctx, ids)

    monkeypatch.setattr(pile, "_refresh_marks", fails)
    with pytest.raises(asyncio.CancelledError):
        await town.run(website.sort_new_requests)
    assert sum(row.sorted_at is not None for row in await rows(RequestWebAccess)) == 8
    assert await town.run(website.sort_new_requests) == 0 and calls == [4, 4, 2, 2]


async def test_the_lock_is_free_and_files_go_out_while_the_piles_are_calculated(town, slow):
    _answered, token, file = await town.with_page()
    same = {(await town.send("Please send the budget for 7 Oak Road for 2020."))[0]
            for _ in range(3)}
    website.SORT_SECONDS = 1.5  # The fixture puts it back.
    task = asyncio.create_task(town.run(website.sort_new_requests))
    while not slow.steps:
        await asyncio.sleep(0.02)
    # In the middle of the call, not only after it.
    assert await lock_is_free() and not task.done()
    assert await task > 0 and await piles_of() == []
    # The first sending of a file takes the pile lock too.
    assert (await asyncio.wait_for(town.part(token, file), 5))["part"] == 1
    slow.set()
    assert await town.run(website.sort_new_requests) == 0
    assert await piles_of() == [same]


async def test_a_cancel_stops_the_thread_and_the_next_round_goes_on(town, slow):
    same = {(await town.send("Please send the budget for 7 Oak Road for 2020."))[0]
            for _ in range(3)}
    website.SORT_SECONDS = 30  # The fixture puts it back.
    task = asyncio.create_task(town.run(website.sort_new_requests))
    while not slow.steps:
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    here, job = slow.steps, website._job
    await asyncio.sleep(0.1)
    assert slow.steps == here and await lock_is_free()
    slow.set()
    assert await town.run(website.sort_new_requests) == 0 and await piles_of() == [same]
    assert job is not None and website._job is None


async def test_what_changed_while_the_piles_were_calculated_is_checked(town, slow):
    words = "Please send the budget for 7 Oak Road for 2020."
    ids = [(await town.send(words))[0] for _ in range(5)]
    assert await town.run(website.sort_new_requests) > 0
    await change("UPDATE records_requests SET description = 'The 2019 pool plan.' WHERE id = :id",
                 id=uuid.UUID(ids[0]))
    await change("UPDATE records_requests SET status = 'closed', closed_at = now() WHERE id = :id",
                 id=uuid.UUID(ids[1]))
    slow.set()
    # One that changed can be the one that held the others together. So the pile waits as a whole.
    assert await town.run(website.sort_new_requests) > 0
    assert await piles_of() == []
    await change("UPDATE request_pile_settings SET piles_saved_at = now() - interval '61 seconds'")
    assert await town.run(website.sort_new_requests) == 0 and await piles_of() == [set(ids[2:])]


async def test_a_request_that_closes_during_the_calculation_drops_its_pile(town, slow):
    """Each of the two others is like the middle one, and not like the other."""
    words = "Please send the budget for 7 Oak Road for 2020."
    ids = [(await town.send(words))[0] for _ in range(3)]
    assert await town.run(website.sort_new_requests) > 0
    await change("UPDATE records_requests SET status = 'closed', closed_at = now() WHERE id = :id",
                 id=uuid.UUID(ids[1]))
    slow.set()
    assert await town.run(website.sort_new_requests) > 0 and await piles_of() == []
    await change("UPDATE request_pile_settings SET piles_saved_at = now() - interval '61 seconds'")
    assert await town.run(website.sort_new_requests) == 0
    assert await piles_of() == [{ids[0], ids[2]}]


async def test_older_piles_never_take_the_place_of_newer_ones(town, slow):
    words = "Please send the budget for 7 Oak Road for 2020."
    ids = [(await town.send(words))[0] for _ in range(2)]
    assert await town.run(website.sort_new_requests) > 0
    old = website._job
    website._job = None
    ids += [(await town.send(words))[0]]
    slow.set()
    assert await town.run(website.sort_new_requests) == 0 and await piles_of() == [set(ids)]
    website._job = old
    await change("UPDATE request_pile_settings SET piles_wanted = piles_wanted + 1,"
                 " piles_saved_at = NULL")
    assert await town.run(website.sort_new_requests) > 0 and await piles_of() == [set(ids)]


async def test_a_fault_in_the_calculation_does_not_stop_the_next_try(town, monkeypatch):
    calculate = piling._calculate
    monkeypatch.setattr(piling, "_calculate", lambda *args: 1 // 0)
    ids = {(await town.send("Please send the budget for 7 Oak Road for 2020."))[0]
           for _ in range(2)}
    with pytest.raises(ZeroDivisionError):
        await town.run(website.sort_new_requests)
    monkeypatch.setattr(piling, "_calculate", calculate)
    assert await town.run(website.sort_new_requests) == 0 and await piles_of() == [ids]


async def test_a_time_in_the_future_does_not_switch_the_limit_off(town):
    await town.send()
    await town.run(website.sort_new_requests)
    await change("UPDATE request_pile_settings SET piles_saved_at = now() + interval '3 years'")
    await change("UPDATE request_web_access SET sorted_at = now() + interval '3 years'")
    await town.send()
    assert await town.run(website.sort_new_requests) == 0  # A wrong clock does not stop the work.
    await town.send()
    assert await town.run(website.sort_new_requests) == 1  # And the limit is there again.


async def test_an_answer_of_the_requester_waits_for_the_clerk_who_works_on_it(town):
    request_id, token = await town.send()
    async with session_factory() as clerk:
        await clerk.scalar(select(RecordsRequest).where(
            RecordsRequest.id == uuid.UUID(request_id)).with_for_update())
        task = asyncio.create_task(town.say_more(token))
        await _waiting("transactionid")
        assert not task.done()
        await clerk.rollback()
    assert len((await task)["messages"]) == 1


def test_no_sentence_for_staff_breaks_the_rules_of_the_app():
    sentences = {value for module in (reuse, private_page, website)
                 for name, value in vars(module).items()
                 if name.isupper() and not name.startswith("_") and isinstance(value, str)}
    for sentence in sentences:
        assert len(sentence) <= 300 and not set(sentence) & set("<>{}`\\") and "://" not in sentence


def test_only_four_codes_go_out():
    assert website.WebsiteError.CODES == ("not-found", "closed", "gone", "invalid")
    with pytest.raises(AssertionError):
        website.WebsiteError("the token was abc")


async def test_reading_the_page_writes_nothing(town):
    _id, token, _file = await town.with_page()
    before = await everything()
    await town.page(token)
    assert await everything() == before


# --- migration ----------------------------------------------------------------------------------


def test_migration_036_up_down_and_up_again_with_old_rows(fresh_db):
    name = fresh_db.rsplit("/", 1)[1]
    assert _alembic(fresh_db, "upgrade", "035_release_reuse").returncode == 0
    engine = sa.create_engine(_ephemeral_db_sync_url(name), poolclass=sa.pool.NullPool)
    ids = {key: uuid.uuid4() for key in ("u", "r", "s", "w")}

    def run(statement):
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement), {
                key: value for key, value in ids.items() if f":{key}" in statement})
            return [tuple(row) for row in result.all()] if result.returns_rows else None

    run("INSERT INTO users (id, email, hashed_password, is_active, is_superuser, is_verified, role,"
        " full_name) VALUES (:u, 'old@test.internal', 'x', true, false, true, 'staff', 'Old')")
    run("INSERT INTO records_requests (id, requester_name, description, status, created_by)"
        " VALUES (:r, 'Eve Marsh', 'Old words', 'received', :u)")
    run("INSERT INTO request_pile_settings (id, singleton, rule_id, timezone, closed_dates,"
        " not_kept, open_weekdays, count_only_open_weekdays, version)"
        " VALUES (:s, 1, 'CO', '', '[]', '[]', '[0]', false, 4)")
    old = [run("SELECT * FROM records_requests"), run("SELECT * FROM request_pile_settings")]
    for command in (("upgrade", "036_records_website"), ("downgrade", "035_release_reuse"),
                    ("upgrade", "head")):
        done = _alembic(fresh_db, *command)
        assert done.returncode == 0, done.stderr
        now = [run("SELECT * FROM records_requests"), run("SELECT * FROM request_pile_settings")]
        assert now[0] == old[0]
        assert [row[:len(old[1][0])] for row in now[1]] == old[1]
    # Off, and no old request got a page.
    assert run("SELECT website_on, website_contact, website_version FROM request_pile_settings") == [
        (False, "", 1)]
    assert run("SELECT * FROM request_web_access") == []

    release = ("INSERT INTO request_web_releases (id, request_id, kind, sha256, size_bytes,"
               " released_by, released_at, available_until{more}) VALUES (:w, :r, '{kind}',"
               " repeat('a', 64), 1, :u, now(), now() + interval '{days} days'{values})")
    good = {"more": "", "kind": "answer", "days": 1, "values": ""}
    run("INSERT INTO request_web_access (request_id, command_id, token_sha256, received_at)"
        " VALUES (:r, :w, repeat('a', 64), now())")
    for refused in (
            "UPDATE request_pile_settings SET website_on = true",
            release.format(**{**good, "kind": "file"}), release.format(**{**good, "kind": "x"}),
            release.format(**{**good, "days": 0}),
            release.format(**{**good, "more": ", withdrawn_at", "values": ", now()"}),
            release.format(**{**good, "more": ", withdrawn_at, withdrawn_by, withdraw_reason",
                              "values": ", now(), :u, ' '"})):
        with pytest.raises(sa.exc.IntegrityError):
            run(refused)
    run(release.format(**good))
    done = _alembic(fresh_db, "downgrade", "035_release_reuse")
    assert done.returncode != 0 and "preserve them and repair forward" in done.stderr
    run("DELETE FROM request_web_releases")
    run("DELETE FROM request_web_access")
    assert _alembic(fresh_db, "downgrade", "035_release_reuse").returncode == 0
    engine.dispose()

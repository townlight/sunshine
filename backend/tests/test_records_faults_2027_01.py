"""The Records faults of the January 2027 list. Each test fails on the code from before."""
import time
import uuid
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_records_artifacts import prepare
from tests.test_desktop_records_lifecycle import intake, operation
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_pile_ai import _runner, _turn
from tests.test_request_pile_ai import program as program  # noqa: PLC0414
from tests.test_request_pile_import import EML, SETTINGS, _actor
from townlight_records.config import settings
from townlight_records.llm import client as llm_client
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestImportRow
from townlight_records.request_pile import grouping, links, service
from townlight_records.request_pile.ai import runner as runner_module
from townlight_records.request_pile.importing import add_import, preview_import
from townlight_records.request_pile.reading import RequestText
from townlight_records.requests import router as requests_router
from townlight_records.search import synthesizer


async def _letter(client, token):
    headers = {"Authorization": f"Bearer {token}"}
    request = (await client.post("/requests/", headers=headers, json={
        "requester_name": "Synthetic Person", "description": "Budget records"})).json()["id"]
    url = f"/requests/{request}/response-letter"
    made = await client.post(url, json={}, headers=headers)
    assert made.status_code == 201, made.text

    async def change(expected=200, **body):
        answer = await client.patch(f"{url}/{made.json()['id']}", json=body, headers=headers)
        assert answer.status_code == expected, answer.text
        return answer.json()

    return change


async def test_changed_words_of_a_letter_need_a_new_approval(client, admin_token):
    change = await _letter(client, admin_token)
    await change(409, status="sent")  # Nobody approved it.
    await change(edited_content="First words")
    assert (await change(status="approved"))["status"] == "approved"
    assert (await change(edited_content="First words"))["status"] == "approved"
    changed = await change(edited_content="Other words")
    assert changed["status"] == "draft" and changed["approved_by"] is None
    await change(409, status="sent")
    # One person can change and approve in one step.
    both = await change(edited_content="Last words", status="approved")
    assert both["status"] == "approved" and both["edited_content"] == "Last words"
    await change(409, edited_content="Words that nobody saw", status="sent")
    assert (await change(status="sent"))["edited_content"] == "Last words"
    await change(409, edited_content="Too late")


async def test_a_package_never_holds_an_answer_that_nobody_approved(native_api):
    api, proof, _actor_id, _app = native_api
    request_id = await intake(api, proof)
    await operation(api, proof, request_id, "record-records-search-session", {
        "searchQuery": "Trail", "searchLocations": "Files", "searchResultTitle": "Public record",
        "searchResultCitation": "SYN-1", "searchResultSummary": "Synthetic evidence"})
    await operation(api, proof, request_id, "add-records-exemption-decision", {
        "exemptionSource": "SYN-1", "exemptionKind": "Human review", "exemptionFinding": "None",
        "exemptionDecision": "release", "exemptionBasis": "Synthetic"})
    await operation(api, proof, request_id, "draft-records-response",
                    {"responseDraft": "Words that nobody approved"})
    await prepare(api, proof, request_id, "release-package", 400)
    await operation(api, proof, request_id, "approve-records-response")
    plan = await prepare(api, proof, request_id, "release-package")
    assert "Words that nobody approved" in plan["content"]


async def test_staff_can_save_how_to_reach_the_requester(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    for contact in ("pat@example.org", None):
        body = {"requester": "Pat", "summary": "Synthetic", "deadline": "2027-08-01"}
        if contact:
            body["requesterContact"] = contact
        made = await api.post("/desktop/v1/requests", json=body, headers=headers)
        assert made.status_code in (200, 201), made.text
    async with session_factory() as session:
        saved = (await session.scalars(select(RecordsRequest.requester_contact))).all()
    assert sorted(value or "" for value in saved) == ["", "pat@example.org"]


def _eml(number, text, extra=b""):
    return EML.replace(b"bea-1@", f"bea-{number}@".encode()).replace(
        b"Please send the 2015 road plan.", text).replace(b"Content-Type", extra + b"Content-Type")


async def _notices(session, actor, *files):
    made = await preview_import(session, list(files), actor=actor, settings=SETTINGS)
    rows = (await session.scalars(select(RequestImportRow).where(
        RequestImportRow.import_id == made.id).order_by(RequestImportRow.position))).all()
    return made, [row.notice or "" for row in rows]


async def test_a_second_email_tells_about_the_first_request(client):
    async with session_factory() as session:
        actor = await _actor(session)
        first, notices = await _notices(session, actor, ("first.eml", EML))
        assert "seems to be about" not in notices[0]
        await add_import(session, first.id, actor=actor, native_role="clerk")
        number = await session.scalar(select(RecordsRequest.public_tracking_number))
        _made, notices = await _notices(
            session, actor,
            ("answer.eml", _eml(2, b"I also need the map.",
                                b"In-Reply-To: <bea-1@example.com>\r\n")),
            ("number.eml", _eml(3, b"Any news?", f"Subject: Re: {number}\r\n".encode())),
            ("wrong.eml", _eml(4, b"The pool plan.", b"Subject: REQ-99999999\r\n")),
            ("same-list.eml", _eml(5, b"And the pump.", b"References: <bea-4@example.com>\r\n")),
            ("other.eml", _eml(6, b"The bridge plan.")))
    assert f"about request {number}" in notices[0] and f"about request {number}" in notices[1]
    assert "seems to be about" not in notices[2]
    assert "another email in this list" in notices[3]
    assert "seems to be about" not in notices[4]


TEXTS = ("Please send the crash report for 14 Oak Street from May 2027.",
         "Please send the crash report for 14 Oak Street from May 2027.",
         "Please send the UNREADABLE file.")


def test_one_bad_request_text_does_not_stop_the_piles(monkeypatch):
    real = grouping._build_items

    def build(items):
        if any("UNREADABLE" in item.text for item in items):
            raise RecursionError
        return real(items)

    monkeypatch.setattr(grouping, "_build_items", build)
    items = [RequestText(str(number), text, date(2027, 10, 12))
             for number, text in enumerate(TEXTS)]
    piles = [pile for pile in grouping.suggest_piles(items) if pile.relation == "same_request"]
    assert [set(pile.member_keys) for pile in piles] == [{"0", "1"}]


def test_one_bad_request_text_goes_to_a_person(monkeypatch):
    real = service.suggest_marks

    def marks(item, not_kept):
        if "UNREADABLE" in item.text:
            raise RecursionError
        return real(item, not_kept)

    monkeypatch.setattr(service, "suggest_marks", marks)
    jobs = [(key, RequestText(str(key), text, None), frozenset(), None)
            for key, text in enumerate(("UNREADABLE", "Please send it."))]
    found = service._marks_for_thread(jobs, ())
    assert found[0][:2] == (0, "needs_reading")
    assert [kind for key, kind, _reason, _evidence in found if key == 1]  # The next one goes on.


def test_one_bad_record_text_stops_only_the_links_of_its_codes(monkeypatch):
    card = "Building permit card. Parcel {}. Site address: {} Merrowby Lane."
    records = [("a", card.format("MB-0204", 14)), ("b", card.format("MB-0300", 20))]
    wanted = {code for _name, text in records
              for found in [links.CASE_CODE_RE.findall(text)] for code in [links.code_key(
                  next(links.CASE_CODE_RE.finditer(text)).group(0))] if found}
    assert {link.code for link in links.learn_links(records, wanted)} == wanted
    real = links._addresses

    def read(text):
        if "UNREADABLE" in text:
            raise RecursionError
        return real(text)

    monkeypatch.setattr(links, "_addresses", read)
    bad = ("c", "UNREADABLE parcel MB-0300 at 99 Birch Road.")
    left = {link.code for link in links.learn_links([*records, bad], wanted)}
    assert left == {links.code_key("MB-0204")}


async def test_off_and_on_again_ends_the_wait_after_a_problem(native_api, program):
    _api, _proof, actor_id, _app = native_api
    await _turn(actor_id, True)
    runner = _runner(program)
    await runner.once()
    looks = []

    async def sleep(_seconds):
        looks.append(time.monotonic())
        if len(looks) == 2:
            await _turn(actor_id, False)
            await _turn(actor_id, True)
        assert len(looks) < 10, "It waits although a person turned it off and on."

    runner._sleep = sleep
    await runner._rest(runner_module.AFTER_PROBLEM)
    assert len(looks) == 2
    await runner.close()


async def test_the_town_can_turn_the_ai_off(monkeypatch):
    monkeypatch.setattr(settings, "local_ai_enabled", False)

    def never(*_args, **_kwargs):
        raise AssertionError("The AI is off, so nothing may go to the model.")

    monkeypatch.setattr(llm_client, "_get_provider", never)
    monkeypatch.setattr(requests_router.httpx, "AsyncClient", never)
    with pytest.raises(llm_client.AITurnedOff):
        await llm_client.generate(system_prompt="x", user_content="y")
    request = SimpleNamespace(id=uuid.uuid4())
    assert await requests_router._try_llm_generation(request, []) is None
    hit = SimpleNamespace(filename="a.txt", page_number=None, content_text="Words")
    assert "unavailable" in await synthesizer.synthesize_answer("query", [hit])

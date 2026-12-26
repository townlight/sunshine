"""May this copy leave? One rule for approve, export, package, close, private page and offers.

The two tables below are written by hand. They say what must happen for each kind of copy after
each decision. The program never makes these values.
"""

import uuid

import pytest
import sqlalchemy as sa

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_records_files import staged_file
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_records_website import Town, _say, rows
from tests.test_released_before import file_of_document, late_decision
from tests.test_request_answers import stored
from townlight_records.models.records_artifacts import RequestArtifact
from townlight_records.models.request import RecordsRequest
from townlight_records.request_pile import answers, released_before
from townlight_records.requests import artifacts, reuse

SURE, UNSURE = "Plan", "Page 3"
# Every way out for one open request. GOES: the copy goes out. STOP: nothing goes out, and the clerk
# reads why. LEFT: this copy stays back, the clerk reads it, and the rest goes out.
GOES, STOP, LEFT = "goes", "stop", "left"
STATES = {
    "none": (),
    "release": (("release", SURE),),
    "redact exact": (("redact", SURE),),
    "redact unsure": (("redact", UNSURE),),
    "exempt exact": (("exempt", SURE),),
    "exempt unsure": (("exempt", UNSURE),),
    "redact exact, release": (("redact", SURE), ("release", SURE)),
    "redact unsure, release": (("redact", UNSURE), ("release", SURE)),
    "exempt exact, release": (("exempt", SURE), ("release", SURE)),
    "exempt unsure, release": (("exempt", UNSURE), ("release", SURE)),
}
#                          original twin  wrong black reused reused black
OPEN_TABLE = {
    "none":                   (GOES, GOES, GOES, GOES, GOES, GOES),
    "release":                (GOES, GOES, GOES, GOES, GOES, GOES),
    "redact exact":           (STOP, STOP, STOP, GOES, STOP, STOP),
    "redact unsure":          (STOP, STOP, STOP, GOES, STOP, STOP),
    "exempt exact":           (LEFT, LEFT, LEFT, GOES, LEFT, LEFT),
    "exempt unsure":          (STOP, STOP, STOP, GOES, STOP, STOP),
    "redact exact, release":  (GOES, GOES, GOES, GOES, GOES, GOES),
    # "Page 3" can also be about the other title of the same file. That needs its own word.
    "redact unsure, release": (GOES, STOP, GOES, GOES, GOES, GOES),
    "exempt exact, release":  (GOES, GOES, GOES, GOES, GOES, GOES),
    "exempt unsure, release": (GOES, STOP, GOES, GOES, GOES, GOES),
}
# The private page and the offers, when the decision came after the answer. True: it may go.
DONE_TABLE = {
    "none":                   (True, True, True, True, True, True),
    "release":                (True, True, True, True, True, True),
    "redact exact":           (False, False, False, True, False, False),
    "redact unsure":          (False, False, False, True, False, False),
    "exempt exact":           (False, False, False, True, False, False),
    "exempt unsure":          (False, False, False, True, False, False),
    "redact exact, release":  (True, True, True, True, True, True),
    "redact unsure, release": (True, False, True, True, True, True),
    "exempt exact, release":  (True, True, True, True, True, True),
    "exempt unsure, release": (True, False, True, True, True, True),
}
KINDS = ("original", "twin", "wrong", "black", "reused", "reused black")


def cases(table):
    return [pytest.param(kind, state, value, id=f"{kind}: {state}")
            for state, values in table.items()
            for kind, value in zip(KINDS, values, strict=True)]


@pytest.fixture
def town(native_api):
    return Town(native_api)


async def document(town, request_id, title, contents=None, citation="FILE-1"):
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents", headers=town.headers, json={
            "title": title, "citation": citation, "file": staged_file(
                town.app, f"{uuid.uuid4().hex}.txt", contents or uuid.uuid4().hex.encode())})
    assert made.status_code == 200, made.text
    return made.json()["request"]["documents"][-1]["attachment_id"]


async def copy_of(town, request_id, attachment, contents, status="release-ready copy"):
    made = await town.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=town.headers, json={"status": status, "note": "", "file": staged_file(
            town.app, f"{uuid.uuid4().hex}.txt", contents)})
    assert made.status_code == 200, made.text


async def original(town, request_id, title, contents=None):
    """A document whose release copy is the whole file."""
    attachment = await document(town, request_id, title, contents)
    await copy_of(town, request_id, attachment, await file_of_document(attachment))
    return attachment


async def build(town, kind):
    """A request from the website with an open paper and the copy of this kind.
    Gives the request, the title of the document with the copy, and the request to offer from."""
    request_id, _token = await town.send()
    await town.attach(request_id, "Open paper")
    title, first = SURE, request_id
    if kind == "original":
        await original(town, request_id, SURE)
    elif kind in ("twin", "wrong"):
        # The document "Plan" has a good copy. Its original is the copy of another document.
        title = "Twin" if kind == "twin" else "Map"
        plan = await town.attach(request_id, SURE)
        whole = await file_of_document(plan)
        other = await document(town, request_id, title, whole if kind == "twin" else None)
        await copy_of(town, request_id, other, whole)
    elif kind == "black":
        await town.attach(request_id, SURE, status="redacted copy")
    else:
        first = await town.request()
        black = kind == "reused black"
        if black:
            await town.attach(first, SURE, status="redacted copy")
        else:
            await original(town, first, SURE)
        await _say(town, first, "redact" if black else "release", SURE)
        await town.press(await town.view(first))
        await town.finish(first)
        await town.say(first)
        offer, = (await town.before(request_id))["items"]
        await town.take(request_id, offer, reason="Read by a person")
    # So that the package has a decision. It is about the open paper only.
    await _say(town, request_id, "release", "Open paper")
    return request_id, title, first


async def the_copy(town, request_id, title):
    return next(copy for copy in await town.copies(request_id) if copy["title"] == title)


async def ready(town, request_id):
    await town.press(await town.view(request_id))
    for kind in ("response", "release-package"):
        await town.make_file(request_id, kind)
    assert (await town.view(request_id))["next_step"] == "fulfil"


async def refusals(town, request_id):
    """What the clerk reads at each step that approves, exports, packs or closes."""
    view = await town.view(request_id)
    said = {"press": await town.api.post(
        f"/desktop/v1/request-pile/requests/{request_id}/answer", headers=town.headers, json={
            "kind": "copies", "text": "x", "pile_id": None,
            "words_sha256": artifacts.words_hash(await stored(request_id)),
            "expected_response_sha256": view["saved_response_sha256"], "basis_sha256": "0" * 64})}
    assert said["press"].status_code == 422, said["press"].text
    said["press"] = said["press"].json()
    for action in ("approve-records-response", "fulfill-records-request"):
        said[action] = await town.act(request_id, action, expected=400)
    for kind in ("response", "release-package"):
        made = await town.api.post(f"/desktop/v1/requests/{request_id}/artifacts",
                                   headers=town.headers, json={"kind": kind})
        assert made.status_code == 400, made.text
        said[kind] = made.json()
    return said


async def last_package(request_id):
    packages = [row for row in await rows(RequestArtifact)
                if str(row.request_id) == request_id and row.kind == "release-package"]
    return max(packages, key=lambda row: row.created_at).content


@pytest.mark.parametrize(("kind", "state", "wanted"), cases(OPEN_TABLE))
async def test_an_open_request(town, kind, state, wanted):
    request_id, title, _first = await build(town, kind)
    sha256 = (await the_copy(town, request_id, title))["sha256"]
    await ready(town, request_id)
    for decision, source in STATES[state]:
        await _say(town, request_id, decision, source)
    view = await town.view(request_id)
    if wanted == STOP:
        decision = STATES[state][0][0]
        named = title if "unsure, release" in state else SURE
        why = reuse.OPEN_AGAINST[decision].format(title=named)
        assert view["next_step"] == "approve" and why in view["before_close"]
        for step, said in (await refusals(town, request_id)).items():
            assert said == {"detail": reuse.STOPS[decision], "document": named}, step
        assert (await stored(request_id)).fulfilled_at is None
        return
    assert view["before_close"] == []
    listed = title in [copy["title"] for copy in view["copies"]]
    if wanted == LEFT:
        why = reuse.KEPT_BACK.format(title=SURE)
        assert not listed and why in view["why"] and title not in view["text"].splitlines()
        assert [(copy["title"], copy["why"]) for copy in view["kept_back"]] == [(title, why)]
        # The approval was for the file too. It does not count for what goes out now.
        assert view["next_step"] == "approve"
        assert (await stored(request_id)).approved_at is None
        await town.act(request_id, "fulfill-records-request", expected=400)
        await town.press(view)
    else:
        assert listed and view["kept_back"] == []
        # The copy stayed back for a moment, so the approval went away.
        again = state == "exempt exact, release" and kind != "black"
        assert view["next_step"] == ("approve" if again else "fulfil")
        if again:
            await town.press(view)
    await town.finish(request_id)
    assert (f"Release Sha256: {sha256}\n" in await last_package(request_id)) is (wanted == GOES)
    copies = {copy["title"]: copy for copy in (await town.detail(request_id))["website"]["copies"]}
    assert (copies[title]["can_put"], copies["Open paper"]["can_put"]) == (wanted == GOES, True)


@pytest.mark.parametrize(("kind", "state", "may_go"), cases(DONE_TABLE))
async def test_the_private_page_and_the_offers(town, kind, state, may_go):
    request_id, title, first = await build(town, kind)
    await ready(town, request_id)
    await town.finish(request_id)
    for decision, source in STATES[state]:
        await late_decision(request_id, decision, source)
    copies = {copy["title"]: copy for copy in (await town.detail(request_id))["website"]["copies"]}
    assert (copies[title]["can_put"], copies["Open paper"]["can_put"]) == (may_go, True)
    if not may_go:
        assert copies[title]["why_not"] == reuse.PAGE_AGAINST[STATES[state][0][0]]
    offered = (await town.copies(first))[-1]
    assert offered["can_offer"] is may_go, offered


# --- the clerk does what the sentence says --------------------------------------------------------


def said_name(sentence):
    """What the clerk copies out of the sentence."""
    return sentence.partition("Document: ")[2]


async def repair(town, request_id, decision):
    """Save this decision with the name in the sentence, until no sentence is left."""
    names = []
    while found := [why for why in (await town.view(request_id))["before_close"]
                    if "Document: " in why]:
        assert len(names) < 5, names
        names.append(said_name(found[0]))
        await _say(town, request_id, decision, names[-1])
    return names


@pytest.mark.parametrize("decision", ["redact", "exempt"])
@pytest.mark.parametrize("source", [UNSURE, SURE, "FILE-1"])
@pytest.mark.parametrize("titles", [
    ("Plan", "PLAN"), ("Plan", "Plan"), ("", "Plan"), ("<Plan>", r"C:\plan"), ("x" * 280, "Plan"),
    ("Plan", "Plan (attached document 1)"), ("Plan", "Attached document 1"),
], ids=str)
async def test_the_name_in_the_sentence_works_for_each_document(town, titles, source, decision):
    request_id, _token = await town.send()
    for title in titles:
        attachment = await original(town, request_id, title or "To empty")
        if not title:
            async with session_factory() as session:
                await session.execute(sa.text(
                    "UPDATE request_file_evidence SET title = '' WHERE id = :i"),
                    {"i": uuid.UUID(attachment)})
                await session.commit()
    await _say(town, request_id, decision, source)
    names = await repair(town, request_id, "release")
    assert len(names) == len(set(names)) <= 2
    assert all(0 < len(name) <= 200 for name in names)
    view = await town.view(request_id)
    if view["kept_back"]:
        # "exempt" named one document exactly. The sentence says how to give it out.
        await _say(town, request_id, "release", said_name(view["kept_back"][0]["why"]))
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    assert all(copy["can_put"] for copy in (await town.detail(request_id))["website"]["copies"])


async def test_one_of_two_documents_with_the_same_title_can_be_kept_back(town):
    request_id, _token = await town.send()
    await original(town, request_id, "Plan")
    await original(town, request_id, "Plan")
    await _say(town, request_id, "exempt", "Plan")
    why, = [why for why in (await town.view(request_id))["before_close"] if "Document: " in why]
    await _say(town, request_id, "exempt", said_name(why))
    await repair(town, request_id, "release")
    view = await town.view(request_id)
    assert (len(view["copies"]), len(view["kept_back"])) == (1, 1)
    await town.press(view)
    await town.finish(request_id)
    assert [copy["can_put"] for copy in (await town.detail(request_id))["website"]["copies"]] == [
        False, True]


@pytest.mark.parametrize("decision", ["redact", "exempt"])
async def test_a_later_release_answers_an_unsure_decision_in_the_package_too(town, decision):
    request_id, _token = await town.send()
    await original(town, request_id, "Plan")
    await _say(town, request_id, decision, "Page 3")
    await _say(town, request_id, "release", "Plan")
    await town.press(await town.view(request_id))
    assert await town.finish(request_id) == ["export", "package", "fulfil", "close"]


async def test_the_package_still_asks_for_the_copies_that_the_decisions_need(town):
    request_id, _token = await town.send()
    plan = await document(town, request_id, "Plan")
    await copy_of(town, request_id, plan, b"other words", "release-ready copy")
    await _say(town, request_id, "redact", "Plan")
    needs = "Attach a {} before packaging these decisions."
    assert needs.format("redacted copy") in (await town.view(request_id))["before_close"]
    await copy_of(town, request_id, plan, b"black", "redacted copy")
    assert (await town.view(request_id))["before_close"] == []
    await _say(town, request_id, "release", "Something without a document")
    assert needs.format("release-ready copy") in (await town.view(request_id))["before_close"]


# --- a copy that stays back -----------------------------------------------------------------------


async def test_the_clerk_reads_at_each_step_that_a_copy_stays_back(town):
    request_id, _token = await town.send()
    await town.attach(request_id, "Open paper")
    await original(town, request_id, "Plan")
    await _say(town, request_id, "release", "Open paper")
    await town.press(await town.view(request_id))
    why = reuse.KEPT_BACK.format(title="Plan")
    saved = await town.act(request_id, "add-records-exemption-decision", {
        "exemptionSource": "Plan", "exemptionKind": "Read", "exemptionFinding": "Read",
        "exemptionBasis": "Law", "exemptionDecision": "exempt"})
    assert why in saved["message"] and "Approve the answer again" in saved["message"]
    await town.press(await town.view(request_id))
    await town.finish(request_id)
    text = await last_package(request_id)
    assert "Release Status: kept back, not in this answer" in text
    assert "Release Artifact Count: 1" in text
    # The way back is the same way: a new decision, and a new approval.


async def test_an_older_answer_without_a_letter_of_the_pile_leaves_the_copy_out_too(town):
    """The old screen writes and approves the words. A package from before the decision is no use."""
    request_id, _token = await town.send()
    await town.attach(request_id, "Open paper")
    await original(town, request_id, "Plan")
    await _say(town, request_id, "release", "Open paper")

    async def approve():
        await town.act(request_id, "draft-records-response", {
            "responseDraft": "Here is the paper.", "citation": "FILE-1"})
        await town.act(request_id, "approve-records-response")

    await approve()
    for kind in ("response", "release-package"):
        await town.make_file(request_id, kind)
    await _say(town, request_id, "exempt", "Plan")
    await town.act(request_id, "fulfill-records-request", expected=400)
    await approve()
    await town.act(request_id, "fulfill-records-request", expected=400)
    for kind in ("response", "release-package"):
        await town.make_file(request_id, kind)
    sha256 = (await the_copy(town, request_id, "Plan"))["sha256"]
    assert f"Release Sha256: {sha256}\n" not in await last_package(request_id)
    # The decision was a mistake. The package without the copy is no use then.
    await _say(town, request_id, "release", "Plan")
    await approve()
    await town.act(request_id, "fulfill-records-request", expected=400)
    for kind in ("response", "release-package"):
        await town.make_file(request_id, kind)
    assert f"Release Sha256: {sha256}\n" in await last_package(request_id)
    await town.act(request_id, "fulfill-records-request")


async def test_a_letter_for_copies_needs_one_copy_that_goes_out(town):
    request_id, _token = await town.send()
    await original(town, request_id, "Plan")
    await _say(town, request_id, "exempt", "Plan")
    view = await town.view(request_id)
    assert {one["kind"]: one["why_not"] for one in view["kinds"]}["copies"] == answers.ALL_KEPT


# --- offers ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["Other name", "Page 3"])
@pytest.mark.parametrize("decision", ["redact", "exempt"])
async def test_a_decision_in_another_request_stops_the_offer_and_no_page(town, decision, source):
    first = await town.request()
    plan = await original(town, first, "Plan")
    await _say(town, first, "release", "Plan")
    await town.press(await town.view(first))
    await town.finish(first)
    item = await town.say(first)
    holder, _token = await town.send()
    offer, = (await town.before(holder))["items"]
    await town.take(holder, offer)
    await town.press(await town.view(holder))
    await town.finish(holder)

    async def page():
        copy, = (await town.detail(holder))["website"]["copies"]
        return copy["can_put"], copy["why_not"]

    assert await page() == (True, None)
    other = await town.request("Please send the budget of the swimming pool.")
    await document(town, other, "Other name", await file_of_document(plan))
    late = await town.request(name="Dee Quill")
    assert len((await town.before(late))["items"]) == 1
    await _say(town, other, decision, source)
    copy, = await town.copies(first)
    assert (copy["can_offer"], copy["why_not"]) == (False, reuse.ELSEWHERE)
    assert (await town.before(late))["items"] == []
    assert await town.take(late, offer, 409) == released_before.NOT_OFFERED
    # Who has the file already keeps it. Who may have it is asked at the first copy only,
    # so the reused copy has no answer of its own.
    assert await page() == (True, None)
    copy, = await town.copies(holder)
    assert (copy["reused"], copy["stopped"], copy["can_offer"], copy["why_not"], copy["audience"]) == (
        True, False, False, reuse.MADE_ELSEWHERE, None)
    await _say(town, other, "release", "Other name")
    assert (await town.copies(first))[0]["can_offer"]
    offer, = (await town.before(late))["items"]
    assert offer["sha256"] == item["sha256"]
    await town.take(late, offer)


# --- the sentences --------------------------------------------------------------------------------


@pytest.mark.parametrize("title", [
    "Exception report", "401 Main Street", r"Plan <b>\\server {x} `y` https://example.org"])
async def test_a_refusal_sends_the_title_apart_and_unchanged(town, title):
    request_id, _token = await town.send()
    await original(town, request_id, title)
    await town.press(await town.view(request_id))
    await _say(town, request_id, "redact", "Page 3")
    for step, said in (await refusals(town, request_id)).items():
        assert said == {"detail": reuse.STOPS["redact"], "document": title}, step
    await _say(town, request_id, "release", said["document"])
    await town.press(await town.view(request_id))
    assert (await town.finish(request_id))[-1] == "close"


async def test_a_refusal_about_no_document_has_no_such_field(town):
    request_id = await town.request()
    said = await town.act(request_id, "fulfill-records-request", expected=400)
    assert set(said) == {"detail"}


def test_each_sentence_is_short_without_the_title():
    for sentence in (*reuse.OPEN_AGAINST.values(), reuse.KEPT_BACK):
        assert sentence.endswith("Document: {title}")
        assert len(sentence.format(title="")) < 300
    assert all("ocument: " not in sentence for sentence in reuse.STOPS.values())


async def test_no_request_is_changed_by_looking(town):
    request_id, _title, _first = await build(town, "original")
    await _say(town, request_id, "exempt", SURE)
    before = [(str(row.id), row.version, row.approved_at) for row in await rows(RecordsRequest)]
    await town.view(request_id)
    await town.detail(request_id)
    assert before == [(str(row.id), row.version, row.approved_at)
                      for row in await rows(RecordsRequest)]

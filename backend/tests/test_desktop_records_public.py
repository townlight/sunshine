"""Local public intake is anonymous, not an invented staff account."""
import hashlib
import hmac
import re
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414 - explicit re-export for type checkers
from tests.test_desktop_records_lifecycle import operation
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414 - explicit re-export for type checkers
from townlight_records.models.audit import AuditLog
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_workflow import RequestMessage


@pytest.mark.asyncio
async def test_public_contact_boundary_and_actual_anonymous_actor(native_api):
    api, staff_proof, _, app = native_api
    key = bytes.fromhex((app.state.desktop_profile_root / "session-mac-secret.key").read_text().strip())
    proof = hmac.new(key, b"townlight-native-public-records-v1", hashlib.sha256).hexdigest()
    public = {"X-Townlight-Public": proof}
    payload = {"requester": "Synthetic resident", "requesterContact": "test@example.invalid", "summary": "Synthetic request"}
    denied = await api.post("/desktop/v1/public/requests", json=payload)
    assert denied.status_code == 401
    wrong_proof = await api.post("/desktop/v1/public/requests", json=payload, headers={"X-Townlight-Public": staff_proof})
    assert wrong_proof.status_code == 401
    created = await api.post("/desktop/v1/public/requests", json=payload, headers=public)
    assert created.status_code == 200, created.text
    view = created.json()["state"]["records_requests"][0]
    request_id, tracking = view["request_id"], view["public_tracking_number"]
    assert view["requester_contact"] == ""
    assert view["deadline"] == "Pending clerk deadline review"
    assert view["deadline_reviewed_at_unix_seconds"] is None
    await operation(api, staff_proof, request_id, "draft-records-response", {"responseDraft": "Private draft", "citation": "SYN-1"})
    await operation(api, staff_proof, request_id, "add-records-exemption-review", {"exemptionNote": "Private review"})
    public_state = await api.get("/desktop/v1/public/records-state", headers=public)
    assert public_state.json()["records_requests"] == []
    bad = await api.post("/desktop/v1/public/lookup", json={"trackingNumber": tracking, "requesterContact": "wrong"}, headers=public)
    assert bad.json()["accepted"] is False
    message = await api.post("/desktop/v1/public/messages", headers=public, json={
        "trackingNumber": tracking.lower(), "requesterContact": "TEST@EXAMPLE.INVALID", "publicRequestMessage": "Resident clarification",
    })
    assert message.status_code == 200, message.text
    matched = message.json()["state"]["records_requests"][0]
    assert matched["response_draft"] == "" and matched["exemption_reviews"] == []
    assert matched["messages"][0]["body"] == "Resident clarification"
    async with session_factory() as session:
        req = await session.get(RecordsRequest, uuid.UUID(request_id))
        assert req.created_by is None
        entries = (await session.execute(select(AuditLog).where(AuditLog.action.in_(
            ["submit-public-records-request", "add-public-records-message"]
        )))).scalars().all()
        assert len(entries) == 2 and all(entry.user_id is None for entry in entries)
        # Projection-only fixture: real fulfillment is covered by artifact test.
        req.fulfilled_at = datetime.now(UTC)
        await session.commit()
    released = await api.post("/desktop/v1/public/lookup", headers=public, json={
        "trackingNumber": tracking, "requesterContact": payload["requesterContact"],
    })
    # A verified requester keeps their own message thread after fulfillment.
    assert [m["body"] for m in released.json()["state"]["records_requests"][0]["messages"]] == ["Resident clarification"]
    forbidden = await api.get("/desktop/v1/records-state", headers={"X-Townlight-Session": proof})
    assert forbidden.status_code == 401
    app.state.desktop_domain_enabled = False
    disabled = await api.post("/desktop/v1/public/requests", json=payload, headers=public)
    assert disabled.status_code == 503


NO_MATCH = "No local request matched that request number and submitted contact."
EMPTY_LISTS = ("notification_events", "publication_events", "audit_entries")


def public_headers(app):
    key = bytes.fromhex((app.state.desktop_profile_root / "session-mac-secret.key").read_text().strip())
    return {"X-Townlight-Public": hmac.new(key, b"townlight-native-public-records-v1", hashlib.sha256).hexdigest()}


async def walk_up_requests(api, public):
    """Two fulfilled requests and one pending request, each from another person."""
    people = []
    for index, fulfilled in ((1, True), (2, True), (3, False)):
        intake = {"requester": f"Fictional person {index}", "requesterContact": f"person{index}@example.invalid",
                  "summary": f"Private words {index}"}
        created = await api.post("/desktop/v1/public/requests", json=intake, headers=public)
        assert created.status_code == 200, created.text
        answer = created.json()
        view = next(v for v in answer["state"]["records_requests"] if v["public_tracking_number"] in answer["message"])
        people.append({**intake, "tracking": view["public_tracking_number"], "id": view["request_id"], "fulfilled": fulfilled})
        async with session_factory() as session:
            for position, internal in ((1, False), (2, True)):
                session.add(RequestMessage(request_id=uuid.UUID(view["request_id"]), sender_type="staff", sender_id=None,
                    sender_label="Records office", is_internal=internal, position=position,
                    message_text=f"{'Internal' if internal else 'Thread'} note {index}"))
            if fulfilled:
                req = await session.get(RecordsRequest, uuid.UUID(view["request_id"]))
                req.fulfilled_at = datetime.now(UTC)
                req.display_status = "fulfilled"
            await session.commit()
    return people


def assert_nothing_about(response, people):
    """Search the raw answer, not only the fields that a screen shows."""
    for person in people:
        for value in (person["requester"], person["requesterContact"], person["summary"], person["tracking"],
                      person["id"], f"note {person['requester'][-1]}"):
            assert value not in response.text


def assert_only_request(response, person, people):
    assert response.status_code == 200, response.text
    state = response.json()["state"]
    (view,) = state["records_requests"]
    assert (view["public_tracking_number"], view["summary"]) == (person["tracking"], person["summary"])
    assert view["requester_contact"] == ""
    assert all(state[key] == [] for key in EMPTY_LISTS)
    assert "Internal note" not in response.text
    assert_nothing_about(response, [other for other in people if other is not person])
    return view


@pytest.mark.asyncio
async def test_public_state_holds_no_request(native_api):
    api, _, _, app = native_api
    public = public_headers(app)
    empty = await api.get("/desktop/v1/public/records-state", headers=public)
    people = await walk_up_requests(api, public)
    response = await api.get("/desktop/v1/public/records-state", headers=public)
    assert response.status_code == 200
    assert response.json()["records_requests"] == []
    assert_nothing_about(response, people)
    # The answer does not even show that requests exist.
    assert response.content == empty.content


@pytest.mark.asyncio
async def test_public_lookup_returns_only_the_verified_request(native_api):
    api, _, _, app = native_api
    public = public_headers(app)
    people = await walk_up_requests(api, public)
    for index, person in enumerate(people, start=1):
        found = await api.post("/desktop/v1/public/lookup", headers=public, json={
            "trackingNumber": person["tracking"], "requesterContact": person["requesterContact"]})
        assert found.json()["accepted"] is True
        view = assert_only_request(found, person, people)
        assert [message["body"] for message in view["messages"]] == [f"Thread note {index}"]
        assert [event["label"] for event in view["public_status_events"]] == ["Request received"]
        assert (view["fulfilled_at_unix_seconds"] is not None) is person["fulfilled"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "extra"), [("lookup", {}), ("messages", {"publicRequestMessage": "Synthetic text"})])
async def test_public_wrong_number_and_wrong_contact_get_the_same_answer(native_api, path, extra):
    api, _, _, app = native_api
    public = public_headers(app)
    people = await walk_up_requests(api, public)
    fulfilled, other, pending = people
    attempts = [("REQ-9999", fulfilled["requesterContact"]), (fulfilled["tracking"], "wrong@example.invalid"),
                (fulfilled["tracking"], other["requesterContact"]), (pending["tracking"], "wrong@example.invalid")]
    answers = [await api.post(f"/desktop/v1/public/{path}", headers=public, json={
        "trackingNumber": tracking, "requesterContact": contact, **extra}) for tracking, contact in attempts]
    for answer in answers:
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["accepted"] is False and body["message"] == NO_MATCH
        assert body["state"]["records_requests"] == []
        assert_nothing_about(answer, people)
    assert len({answer.content for answer in answers}) == 1


@pytest.mark.asyncio
async def test_public_submit_and_message_return_only_that_request(native_api):
    api, _, _, app = native_api
    public = public_headers(app)
    people = await walk_up_requests(api, public)
    intake = {"requester": "Fictional visitor", "requesterContact": "visitor@example.invalid", "summary": "Visitor words"}
    submitted = await api.post("/desktop/v1/public/requests", headers=public, json=intake)
    tracking = re.search(r"REQ-\d+", submitted.json()["message"]).group()
    visitor = {**intake, "tracking": tracking}
    assert_only_request(submitted, visitor, [*people, visitor])
    sent = await api.post("/desktop/v1/public/messages", headers=public, json={"trackingNumber": tracking,
        "requesterContact": intake["requesterContact"], "publicRequestMessage": "Visitor message"})
    assert sent.json()["accepted"] is True
    view = assert_only_request(sent, visitor, [*people, visitor])
    assert [message["body"] for message in view["messages"]] == ["Visitor message"]

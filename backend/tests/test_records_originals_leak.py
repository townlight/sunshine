"""Fault 5.1: a held-back original attached as the release copy must not go out.

The clerk marks a document "exempt" and the release copy attached to it is the whole original
file. On sunshine master 4d0a593 the release package still carries that file's SHA-256 and the
request closes: the check counts decisions and copies, but never compares the bytes of the
release copy with the document a decision holds back.

Run on master: fails (the held-back file goes out).
Run with the one rule for originals: passes (the copy stays back and the package leaves it out).
"""

import uuid

import pytest
import sqlalchemy as sa

from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_records_files import staged_file
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from tests.test_request_answers import Desk
from townlight_records.models.records_artifacts import RequestArtifact


@pytest.fixture
def desk(native_api):
    return Desk(native_api)


async def last_package(request_id):
    async with session_factory() as session:
        packages = [row for row in await session.scalars(
            sa.select(RequestArtifact).where(RequestArtifact.kind == "release-package"))
            if str(row.request_id) == request_id]
    return max(packages, key=lambda row: row.created_at).content


async def test_an_original_held_back_by_a_decision_does_not_go_out_as_the_release_copy(desk):
    request_id = await desk.request()
    words = f"held back original {uuid.uuid4().hex}".encode()
    made = await desk.api.post(
        f"/desktop/v1/requests/{request_id}/documents", headers=desk.headers, json={
            "title": "Road plan", "citation": "FILE-1",
            "file": staged_file(desk.app, f"{uuid.uuid4().hex}.txt", words)})
    assert made.status_code == 200, made.text
    attachment = made.json()["request"]["documents"][-1]["attachment_id"]
    # The release copy is the whole original file, byte for byte.
    made = await desk.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{attachment}/release-copy",
        headers=desk.headers, json={
            "status": "release-ready copy", "note": "Read by a person",
            "file": staged_file(desk.app, f"copy-{uuid.uuid4().hex[:6]}.txt", words)})
    assert made.status_code == 200, made.text
    sha256 = (await desk.view(request_id))["copies"][0]["sha256"]
    # A second document whose copy is not held back, so the letter still has something to send.
    other = f"open paper {uuid.uuid4().hex}".encode()
    made = await desk.api.post(
        f"/desktop/v1/requests/{request_id}/documents", headers=desk.headers, json={
            "title": "Open paper", "citation": "FILE-2",
            "file": staged_file(desk.app, f"{uuid.uuid4().hex}.txt", other)})
    assert made.status_code == 200, made.text
    other_attachment = made.json()["request"]["documents"][-1]["attachment_id"]
    made = await desk.api.post(
        f"/desktop/v1/requests/{request_id}/documents/{other_attachment}/release-copy",
        headers=desk.headers, json={
            "status": "release-ready copy", "note": "Read by a person",
            "file": staged_file(desk.app, f"copy-{uuid.uuid4().hex[:6]}.txt", other)})
    assert made.status_code == 200, made.text
    await desk.act(request_id, "add-records-exemption-decision", {
        "exemptionSource": "FILE-1", "exemptionKind": "Read by a person",
        "exemptionFinding": "No limit", "exemptionDecision": "exempt",
        "exemptionBasis": "Attorney client privilege"})
    await desk.press(await desk.view(request_id))
    steps = []
    while (step := (await desk.view(request_id))["next_step"]) != "done":
        assert step not in steps and step != "approve", (steps, step)
        steps.append(step)
        if step in ("export", "package"):
            await desk.make_file(
                request_id, "response" if step == "export" else "release-package")
        else:
            await desk.act(request_id, {"fulfil": "fulfill-records-request",
                                        "close": "close-records-request"}[step])
    package = await last_package(request_id)
    assert f"Release Sha256: {sha256}\n" not in package
    assert "Release Status: kept back, not in this answer" in package

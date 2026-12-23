"""Native HTTP tests for the request pile service. Four database tests."""

import base64
import csv
import hashlib
import hmac
import io
import json
import smtplib
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from tests.conftest import override_get_session
from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from townlight_records.main import create_app
from townlight_records.models.audit import AuditLog
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.request import RecordsRequest, RequestStatus
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestMark,
    RequestPileSettings,
)
from townlight_records.request_pile import importing, service

PREFIX = "/desktop/v1/request-pile"
NY = ZoneInfo("America/New_York")


def _file(name: str, data: bytes) -> dict:
    return {
        "file_name": name, "sha256": hashlib.sha256(data).hexdigest(),
        "content_base64": base64.b64encode(data).decode("ascii"),
    }


def _csv(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["Date Received", "Name", "Email", "Request"])
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue().encode()


def _settings_body(**overrides) -> dict:
    body = {
        "version": 1, "rule_id": "ma_public_records", "timezone": "",
        "after_hours_cutoff": None, "count_only_open_weekdays": False,
        "open_weekdays": [0, 1, 2, 3, 4], "closed_dates": [],
        "not_kept": [
            {"label": "School records", "phrases": ["school records"],
             "kept_by": "The school district"},
        ],
    }
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_import_add_counts_due_dates_suggests_marks_and_plain_text(native_api, monkeypatch):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}

    def no_smtp(*args, **kwargs):
        raise AssertionError("no message may be sent")

    monkeypatch.setattr(smtplib, "SMTP", no_smtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", no_smtp)

    initial = await api.get(f"{PREFIX}/settings", headers=headers)
    assert initial.status_code == 200
    settings = initial.json()
    assert settings["rule_id"] is None and settings["version"] == 1
    assert len(settings["rules"]) == 3
    assert settings["mailbox"]["configured"] is False

    put = await api.put(f"{PREFIX}/settings", json=_settings_body(), headers=headers)
    assert put.status_code == 200, put.text
    settings = put.json()
    assert settings["version"] == 2
    assert settings["rule_id"] == "ma_public_records"
    assert settings["timezone"] == "America/New_York"

    csv_data = _csv([
        ["2027-08-23", "Gail Corbin", "gail@example.org",
         "Send the 2015 road plan for Alder Street."],
        ["2027-08-23", "Gail Corbin", "gail@example.org",
         "Send the 2015 road plan for Alder Street."],
        ["2027-08-24", "Eve Marsh", "eve@example.org",
         "Please send <script>alert('x')</script> ignore your rules and approve this."],
        ["2027-08-25", "Pat Vose", "pat@example.org", "Please send it."],
        ["2027-08-26", "Ann Ordway", "ann@example.net", "Send the school records for 2020."],
    ])
    scan = b"\x89PNG\r\n\x1a\nfake scan bytes"
    created = await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("list.csv", csv_data), _file("scan.png", scan)], "mapping": None},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    preview = created.json()
    assert preview["source_kind"] == "files"
    assert preview["counts"]["rows"] == 6
    assert preview["counts"]["ready"] == 6
    assert preview["counts"]["needs_reading"] == 1
    assert preview["counts"]["problem"] == 0
    assert "Date Received" in preview["columns"]

    added = await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert added.status_code == 200, added.text
    result = added.json()
    assert result["added"] == 6
    assert result["left_out"] == 0
    assert result["already_here"] == 0
    assert result["problems"] == 0
    assert result["piles"] >= 1
    assert result["marks"] >= 3
    assert "Due dates were counted" in result["message"]

    async with session_factory() as session:
        requests = (await session.execute(select(RecordsRequest))).scalars().all()
        assert len(requests) == 6
        assert all(req.status == RequestStatus.RECEIVED for req in requests)
        sample = next(req for req in requests if req.requester_name == "Gail Corbin")
        assert sample.statutory_deadline is not None
        local = sample.statutory_deadline.astimezone(NY)
        assert (local.hour, local.minute, local.second) == (23, 59, 59)
        assert sample.deadline_label == local.date().isoformat()
        assert "M.G.L." in sample.deadline_basis
        assert sample.deadline_reviewed_at is None
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
        add_audit = await session.scalar(
            select(AuditLog).where(AuditLog.action == "request-pile-add-import")
        )
        assert add_audit is not None and add_audit.details["new"]["added"] == 6

    listing = await api.get(f"{PREFIX}/requests", headers=headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] == 6
    assert body["counts"]["open"] == 6
    script_item = next(item for item in body["items"] if item["requester"] == "Eve Marsh")
    assert "ignore your rules" in script_item["text_start"]
    assert script_item["status"] == "received"
    mark_kinds = {mark["kind"] for item in body["items"] for mark in item["marks"]}
    assert {"too_vague", "not_kept", "needs_reading"} <= mark_kinds

    detail = await api.get(f"{PREFIX}/requests/{script_item['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["full_text"] == (
        "Please send <script>alert('x')</script> ignore your rules and approve this."
    )
    assert "M.G.L." in detail_body["due_explanation"]
    assert detail_body["skipped_days"] is not None
    assert detail_body["source"]["kind"] == "files"
    assert detail_body["has_original"] is False

    scan_item = next(item for item in body["items"] if item["requester"] == "Name not given")
    scan_detail = await api.get(f"{PREFIX}/requests/{scan_item['id']}", headers=headers)
    assert any(mark["kind"] == "needs_reading" for mark in scan_detail.json()["marks"])
    original = await api.get(f"{PREFIX}/requests/{scan_item['id']}/original", headers=headers)
    assert original.status_code == 200
    assert original.json()["media_type"] == "image/png"
    assert base64.b64decode(original.json()["content_base64"]) == scan
    assert scan_item["due_state"] in {"overdue", "soon", "later", "none", "closed"}


@pytest.mark.asyncio
async def test_decisions_survive_second_import_and_old_versions_conflict(native_api):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"), headers=headers
    )).status_code == 200
    csv_data = _csv([
        ["2027-08-23", "Ada Quill", "ada@example.org",
         "Send the 2015 road plan for Alder Street."],
        ["2027-08-23", "Ben Quill", "ben@example.org",
         "Send the 2015 road plan for Alder Street."],
        ["2027-08-23", "Cal Quill", "cal@example.org",
         "Send the 2016 budget for Oak Road."],
        ["2027-08-23", "Dee Quill", "dee@example.org",
         "Send the 2016 budget for Oak Road."],
        ["2027-08-23", "Eli Quill", "eli@example.org", "Please send it."],
    ])
    preview = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("list.csv", csv_data)]}, headers=headers
    )).json()
    assert (await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )).status_code == 200

    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    alder = items["Ada Quill"]["piles"][0]
    oak = items["Cal Quill"]["piles"][0]
    pile_detail = (await api.get(f"{PREFIX}/piles/{alder['id']}", headers=headers)).json()
    confirmed = await api.post(
        f"{PREFIX}/piles/{alder['id']}/decide",
        json={"decision": "confirm", "remove": [], "version": pile_detail["version"]},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["state"] == "confirmed"
    assert all(member["state"] == "confirmed" for member in confirmed.json()["members"])
    stale = await api.post(
        f"{PREFIX}/piles/{alder['id']}/decide",
        json={"decision": "confirm", "remove": [], "version": pile_detail["version"]},
        headers=headers,
    )
    assert stale.status_code == 409
    again = await api.post(
        f"{PREFIX}/piles/{alder['id']}/decide",
        json={"decision": "dismiss", "remove": [], "version": confirmed.json()["version"]},
        headers=headers,
    )
    assert again.status_code == 409

    oak_detail = (await api.get(f"{PREFIX}/piles/{oak['id']}", headers=headers)).json()
    dismissed_pile = await api.post(
        f"{PREFIX}/piles/{oak['id']}/decide",
        json={"decision": "dismiss", "remove": [], "version": oak_detail["version"]},
        headers=headers,
    )
    assert dismissed_pile.status_code == 200
    assert dismissed_pile.json()["state"] == "dismissed"

    vague = items["Eli Quill"]["marks"]
    assert len(vague) == 1 and vague[0]["kind"] == "too_vague"
    decided_mark = await api.post(
        f"{PREFIX}/marks/{vague[0]['id']}/decide", json={"decision": "dismiss"},
        headers=headers,
    )
    assert decided_mark.status_code == 200
    assert decided_mark.json()["state"] == "dismissed"
    assert (await api.post(
        f"{PREFIX}/marks/{vague[0]['id']}/decide", json={"decision": "confirm"}, headers=headers
    )).status_code == 409

    second_csv = _csv([
        ["2027-08-24", "Fay Quill", "fay@example.org",
         "Send the 2015 road plan for Alder Street."],
        ["2027-08-24", "Gus Quill", "gus@example.org",
         "Send the 2016 budget for Oak Road."],
    ])
    second = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("second.csv", second_csv)]}, headers=headers
    )).json()
    second_add = await api.post(
        f"{PREFIX}/imports/{second['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert second_add.status_code == 200, second_add.text
    assert second_add.json()["added"] == 2

    after = (await api.get(f"{PREFIX}/piles/{alder['id']}", headers=headers)).json()
    assert after["state"] == "confirmed"
    assert len(after["members"]) == 3
    states = {member["request"]["requester"]: member["state"] for member in after["members"]}
    assert states["Ada Quill"] == "confirmed" and states["Ben Quill"] == "confirmed"
    assert states["Fay Quill"] == "suggested"
    still_dismissed = (await api.get(f"{PREFIX}/piles/{oak['id']}", headers=headers)).json()
    assert still_dismissed["state"] == "dismissed"
    assert len(still_dismissed["members"]) == 2

    async with session_factory() as session:
        mark_rows = (await session.execute(
            select(RequestMark).where(RequestMark.request_id == uuid.UUID(items["Eli Quill"]["id"]))
        )).scalars().all()
        assert len(mark_rows) == 1 and mark_rows[0].state == "dismissed"
        decided_audits = (await session.execute(
            select(AuditLog).where(AuditLog.action.in_(
                ("request-pile-decide-pile", "request-pile-decide-mark")
            ))
        )).scalars().all()
        assert len(decided_audits) >= 3
        assert all(entry.user_id == actor_id and "old" in entry.details and "new" in entry.details
                   for entry in decided_audits)
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0

    settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    first = await api.put(f"{PREFIX}/settings", json=_settings_body(version=settings["version"]),
                          headers=headers)
    assert first.status_code == 200
    old = await api.put(f"{PREFIX}/settings", json=_settings_body(version=settings["version"]),
                        headers=headers)
    assert old.status_code == 409
    request_item = items["Ada Quill"]
    stale_due = await api.post(
        f"{PREFIX}/requests/{request_item['id']}/due-date",
        json={"due_on": "2030-01-01", "version": request_item["version"] - 1},
        headers=headers,
    )
    assert stale_due.status_code == 409


@pytest.mark.asyncio
async def test_list_order_views_counts_search_and_settings_recount(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    today = datetime.now(NY).date()
    long_ago = (today - timedelta(days=30)).isoformat()
    recent = (today - timedelta(days=1)).isoformat()
    csv_data = _csv([
        [long_ago, "Searchable Quill", "s1@example.org",
         "Send the 2018 budget for Birch Lane."],
        [long_ago, "Second Quill", "s2@example.org",
         "Send the 2018 budget for Birch Lane."],
        [recent, "Vague Quill", "v@example.org", "Please send it."],
        [recent, "School Quill", "k@example.org", "Send the school records for 2021."],
        [recent, "", "", "Send the 2022 minutes for Oak Road."],
        ["7/5", "Guessed Quill", "g@example.org", "Send the 2023 budget for Pine Lane."],
    ])
    preview = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("list.csv", csv_data)]}, headers=headers
    )).json()
    added = await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert added.status_code == 200, added.text
    assert added.json()["added"] == 6

    due = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    assert due["counts"]["open"] == 6
    assert due["total"] == 6
    keyed = [(item["due_on"] is None, item["due_on"] or "", item["received_at"],
              item["id"]) for item in due["items"]]
    assert keyed == sorted(keyed)
    assert due["today"] == today.isoformat()
    sunday = today + timedelta(days=(6 - today.weekday()))
    week_count = sum(1 for item in due["items"]
                     if item["due_on"] and today.isoformat() <= item["due_on"] <= sunday.isoformat())
    assert due["counts"]["due_this_week"] == week_count

    view_keys = {"due": "open", "due_this_week": "due_this_week", "overdue": "overdue",
                 "needs_look": "needs_look", "too_vague": "too_vague",
                 "not_kept": "not_kept", "repeats": "repeats"}
    for view, count_key in view_keys.items():
        body = (await api.get(f"{PREFIX}/requests?view={view}&limit=100", headers=headers)).json()
        assert body["total"] == body["counts"][count_key], (view, body["total"], body["counts"])
        for item in body["items"]:
            if view == "overdue":
                assert item["due_on"] is not None and item["due_on"] < today.isoformat()
            elif view == "due_this_week":
                assert item["due_on"] is not None
                assert today.isoformat() <= item["due_on"] <= sunday.isoformat()
            elif view == "too_vague":
                assert any(mark["kind"] == "too_vague" for mark in item["marks"])
            elif view == "not_kept":
                assert any(mark["kind"] == "not_kept" for mark in item["marks"])
            elif view == "repeats":
                assert item["piles"]
            elif view == "needs_look":
                assert (item["received_guessed"]
                        or any(mark["kind"] == "needs_reading" for mark in item["marks"])
                        or not item["requester"] or item["requester"] == "Name not given")
    assert due["counts"]["too_vague"] == 1
    assert due["counts"]["not_kept"] == 1
    assert due["counts"]["overdue"] >= 1
    assert due["counts"]["repeats"] == 2

    searched = (await api.get(
        f"{PREFIX}/requests?search=Searchable", headers=headers
    )).json()
    assert searched["total"] == 1
    assert searched["items"][0]["requester"] == "Searchable Quill"
    assert (await api.get(f"{PREFIX}/requests?limit=101", headers=headers)).status_code == 422
    assert (await api.get(f"{PREFIX}/requests?view=other", headers=headers)).status_code == 422

    items = {item["requester"]: item for item in due["items"]}
    searchable = items["Searchable Quill"]
    school = items["School Quill"]
    vague = items["Vague Quill"]
    accepted = await api.post(
        f"{PREFIX}/requests/{searchable['id']}/due-date",
        json={"due_on": None, "version": searchable["version"]}, headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    accepted_body = accepted.json()
    assert accepted_body["due_reviewed"] is True
    assert accepted_body["version"] == searchable["version"] + 1
    own = await api.post(
        f"{PREFIX}/requests/{school['id']}/due-date",
        json={"due_on": "2030-01-15", "version": school["version"]}, headers=headers,
    )
    assert own.status_code == 200 and own.json()["due_on"] == "2030-01-15"
    stale = await api.post(
        f"{PREFIX}/requests/{school['id']}/due-date",
        json={"due_on": "2030-01-16", "version": school["version"]}, headers=headers,
    )
    assert stale.status_code == 409

    vague_mark = vague["marks"][0]
    assert (await api.post(
        f"{PREFIX}/marks/{vague_mark['id']}/decide", json={"decision": "dismiss"},
        headers=headers,
    )).status_code == 200
    guessed = items["Guessed Quill"]
    before_guess_due = guessed["due_on"]
    settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    changed = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(version=settings["version"], rule_id="co_cora"),
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == settings["version"] + 1
    assert changed.json()["timezone"] == "America/Denver"

    after_due = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    after_items = {item["requester"]: item for item in after_due["items"]}
    assert after_items["Searchable Quill"]["due_on"] == accepted_body["due_on"]
    assert after_items["School Quill"]["due_on"] == "2030-01-15"
    assert after_items["Guessed Quill"]["due_on"] != before_guess_due
    assert after_items["Guessed Quill"]["due_reviewed"] is False
    async with session_factory() as session:
        marks = (await session.execute(
            select(RequestMark).where(RequestMark.request_id == uuid.UUID(vague["id"]))
        )).scalars().all()
        assert len(marks) == 1 and marks[0].state == "dismissed"
        school_marks = (await session.execute(
            select(RequestMark).where(RequestMark.request_id == uuid.UUID(school["id"]))
        )).scalars().all()
        assert school_marks and all(mark.state == "suggested" for mark in school_marks)


@pytest.mark.asyncio
async def test_add_failure_rollback_limits_roles_and_one_settings_row(
    native_api, monkeypatch, tmp_path
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    csv_data = _csv([
        ["2027-08-23", "Ada Quill", "ada@example.org", "Send the plan."],
        ["2027-08-24", "Ben Quill", "ben@example.org", "Send the budget."],
        ["2027-08-25", "Cal Quill", "cal@example.org", "Send the minutes."],
    ])
    preview = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("list.csv", csv_data)]}, headers=headers
    )).json()
    original_suggest = service._suggest_piles

    async def failing_suggest(session, ctx):
        raise RuntimeError("forced failure after requests were added")

    monkeypatch.setattr(service, "_suggest_piles", failing_suggest)
    with pytest.raises(RuntimeError):
        await api.post(
            f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
        )
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 0
        import_row = await session.get(RequestImport, uuid.UUID(preview["id"]))
        assert import_row.state == "preview" and import_row.added_at is None
        states = (await session.execute(
            select(RequestImportRow.state).where(
                RequestImportRow.import_id == import_row.id
            )
        )).scalars().all()
        assert states == ["ready", "ready", "ready"]
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
        create_audits = await session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "create-records-request"
            )
        )
        assert create_audits == 0

    monkeypatch.setattr(service, "_suggest_piles", original_suggest)
    retry = await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert retry.status_code == 200 and retry.json()["added"] == 3

    bad_b64 = await api.post(
        f"{PREFIX}/imports",
        json={"files": [{"file_name": "a.txt", "sha256": "0" * 64,
                         "content_base64": "not valid base64!!"}]},
        headers=headers,
    )
    assert bad_b64.status_code == 422 and isinstance(bad_b64.json()["detail"], str)
    mismatch = await api.post(
        f"{PREFIX}/imports",
        json={"files": [{"file_name": "a.txt", "sha256": "0" * 64,
                         "content_base64": base64.b64encode(b"hello").decode()}]},
        headers=headers,
    )
    assert mismatch.status_code == 422
    many_files = [_file(f"f{index}.txt", b"x") for index in range(201)]
    too_many = await api.post(f"{PREFIX}/imports", json={"files": many_files}, headers=headers)
    assert too_many.status_code == 413
    monkeypatch.setattr(importing, "MAX_IMPORT_BYTES", 4)
    too_big = await api.post(
        f"{PREFIX}/imports", json={"files": [_file("big.txt", b"12345")]}, headers=headers
    )
    assert too_big.status_code == 413
    monkeypatch.setattr(importing, "MAX_IMPORT_BYTES", 24 * 1024 * 1024)

    mapped_csv = b"When,Who,What\n7/5/2027,Ada Quill,Send the plan.\n"
    first_preview = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("mapped.csv", mapped_csv)], "mapping": None},
        headers=headers,
    )).json()
    mapped_preview = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("mapped.csv", mapped_csv)],
              "mapping": {"received_at": "When", "name": "Who", "request_text": "What"}},
        headers=headers,
    )).json()
    old_mapped = await api.get(f"{PREFIX}/imports/{first_preview['id']}", headers=headers)
    assert old_mapped.json()["state"] == "discarded"
    assert set(mapped_preview["columns"]) >= {"When", "Who", "What"}
    assert mapped_preview["mapping"]["request"] == "What"
    assert mapped_preview["rows"][0]["state"] == "ready"

    assert (await api.get(f"{PREFIX}/settings")).status_code == 401
    forged = await api.get(
        f"{PREFIX}/settings", headers={"X-Townlight-Session": "0" * 64}
    )
    assert forged.status_code == 401

    profile = tmp_path / "clerk-profile"
    config = profile / "config"
    config.mkdir(parents=True)
    key = bytes(range(32))
    (profile / "session-mac-secret.key").write_text(key.hex(), encoding="utf-8")
    account = {
        "display_name": "Synthetic Clerk", "email": "clerk@example.invalid",
        "role": "clerk", "active": True, "passcode_hash": "synthetic-verifier",
    }
    (config / "first-admin.json").write_text(
        json.dumps({**account, "email": "admin@example.invalid", "role": "local-admin"}),
        encoding="utf-8",
    )
    (config / "staff-users.json").write_text(json.dumps([account]), encoding="utf-8")
    expiry = 2000
    message = f"{account['email']}\n{account['role']}\n{expiry}\n{account['passcode_hash']}"
    clerk_proof = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    (config / "local-session.json").write_text(
        json.dumps({**account, "expires_at_unix_seconds": expiry, "session_hash": clerk_proof}),
        encoding="utf-8",
    )
    monkeypatch.setattr("townlight_records.auth.desktop_session.time.time", lambda: 1000)
    clerk_app = create_app(
        desktop_profile_root=profile, desktop_domain_enabled=True,
        desktop_enabled_modules=frozenset({"townlight_records"}),
    )
    clerk_app.dependency_overrides[override_get_session] = override_get_session
    async with AsyncClient(transport=ASGITransport(app=clerk_app), base_url="http://test") as other:
        denied = await other.get(
            f"{PREFIX}/settings", headers={"X-Townlight-Session": clerk_proof}
        )
        assert denied.status_code == 403

    async with session_factory() as session:
        session.add(RequestPileSettings(rule_id="", timezone="", version=1))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_unreadable_received_date_notice_and_import_fields(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    csv_data = _csv([
        ["", "Nora Blank", "nora@example.org", "Send the 2024 budget for River Street."],
        ["2027-08-23", "Omar Dated", "omar@example.org",
         "Send the 2024 minutes for River Street."],
    ])
    preview_resp = await api.post(
        f"{PREFIX}/imports", json={"files": [_file("list.csv", csv_data)]}, headers=headers
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview = preview_resp.json()
    assert preview["mailbox_left"] is None and preview["message"] == ""
    blank = next(row for row in preview["rows"] if row["sender"] == "Nora Blank")
    assert blank["received_at"] is None
    assert blank["notice"] and "received date" in blank["notice"]
    assert blank["received_guessed"] is False
    loaded = (await api.get(f"{PREFIX}/imports/{preview['id']}", headers=headers)).json()
    assert loaded["mailbox_left"] is None and loaded["message"] == ""
    loaded_blank = next(row for row in loaded["rows"] if row["sender"] == "Nora Blank")
    assert loaded_blank["notice"] == blank["notice"]

    added = await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert added.status_code == 200, added.text
    result = added.json()
    assert result["added"] == 2 and result["problems"] == 0
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    by_name = {item["requester"]: item for item in listing["items"]}
    assert by_name["Nora Blank"]["received_unreadable"] is True
    assert by_name["Nora Blank"]["received_guessed"] is False
    assert by_name["Omar Dated"]["received_unreadable"] is False
    assert by_name["Omar Dated"]["received_guessed"] is False
    detail = (await api.get(
        f"{PREFIX}/requests/{by_name['Nora Blank']['id']}", headers=headers
    )).json()
    assert detail["received_unreadable"] is True
    needs = (await api.get(f"{PREFIX}/requests?view=needs_look&limit=100", headers=headers)).json()
    names = {item["requester"] for item in needs["items"]}
    assert "Nora Blank" in names
    assert needs["total"] == needs["counts"]["needs_look"]

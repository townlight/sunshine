"""Safety tests for the request pile: no lost mail, no undone clerk decision."""

import asyncio
import base64
import csv
import hashlib
import hmac
import io
import json
import logging
import threading
import time as clock
import uuid
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import TEST_DATABASE_URL, override_get_session
from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from townlight_records.main import create_app
from townlight_records.models.audit import AuditLog
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import (
    RequestImport,
    RequestImportRow,
    RequestPileSettings,
)
from townlight_records.models.user import User, UserRole
from townlight_records.request_pile import importing, queries, service
from townlight_records.request_pile.deadlines import RuleError
from townlight_records.request_pile.queries import (
    _PILE_LOCK_KEY,
    build_context,
    get_settings_row,
    pile_lock,
)
from townlight_records.request_pile.town_time import due_day

PREFIX = "/desktop/v1/request-pile"
DENVER = ZoneInfo("America/Denver")
NY = ZoneInfo("America/New_York")


def _settings_body(**overrides):
    body = {
        "version": 1, "rule_id": "ma_public_records", "timezone": "",
        "after_hours_cutoff": None, "count_only_open_weekdays": False,
        "open_weekdays": [0, 1, 2, 3, 4], "closed_dates": [], "not_kept": [],
    }
    body.update(overrides)
    return body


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


async def _actor(session):
    user = await session.scalar(select(User).limit(1))
    return SimpleNamespace(id=user.id, department_id=None)


@pytest.mark.asyncio
async def test_first_visit_is_true_until_settings_are_saved(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    first = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    assert first["first_visit"] is True
    assert first["version"] == 1 and first["rule_id"] is None

    saved = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(version=1, rule_id=None, timezone="America/Denver"),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["rule_id"] is None
    assert body["first_visit"] is False
    assert body["version"] == 2


@pytest.mark.asyncio
async def test_text_with_attachment_keeps_original_and_no_text_never_too_vague(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    eml = (
        b"From: Bea Ordway <bea.ordway@example.com>\r\n"
        b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
        b"Message-ID: <bea-attach@example.com>\r\n"
        b"Subject: Attached scan\r\n"
        b"Content-Type: multipart/mixed; boundary=\"b1\"\r\n\r\n"
        b"--b1\r\n"
        b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
        b"Please see the attached request.\r\n"
        b"--b1\r\n"
        b"Content-Type: application/pdf; name=\"scan.pdf\"\r\n"
        b"Content-Disposition: attachment; filename=\"scan.pdf\"\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\nJVBERi0=\r\n"
        b"--b1--\r\n"
    )
    signature = (
        b"From: Cy Vose <cy.vose@example.com>\r\n"
        b"Date: Mon, 23 Aug 2027 09:05:00 -0400\r\n"
        b"Message-ID: <cy-sig@example.com>\r\n"
        b"Content-Type: multipart/related; boundary=\"rel\"\r\n\r\n"
        b"--rel\r\n"
        b"Content-Type: text/html; charset=\"utf-8\"\r\n\r\n"
        b"<html><body><p>Send the 2024 budget for Oak Road.</p>"
        b"<img src=\"cid:logo9@example.com\"></body></html>\r\n"
        b"--rel\r\n"
        b"Content-Type: image/png; name=\"logo.png\"\r\n"
        b"Content-Disposition: inline; filename=\"logo.png\"\r\n"
        b"Content-ID: <logo9@example.com>\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\naGVsbG8=\r\n"
        b"--rel--\r\n"
    )
    scan = b"\x89PNG\r\n\x1a\nfake scan bytes"
    preview = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [
            _file("note.eml", eml), _file("signature.eml", signature),
            _file("scan.png", scan),
        ]},
        headers=headers,
    )).json()
    added = await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert added.status_code == 200, added.text
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    by_name = {item["requester"]: item for item in listing["items"]}
    note = by_name["Bea Ordway"]
    assert "Please see the attached request." in note["text_start"]
    mark = next(m for m in note["marks"] if m["kind"] == "needs_reading")
    assert mark["evidence"]["attachment_names"] == ["scan.pdf"]
    detail = (await api.get(f"{PREFIX}/requests/{note['id']}", headers=headers)).json()
    assert detail["has_original"] is True
    assert detail["source"]["attachment_names"] == ["scan.pdf"]
    original = await api.get(f"{PREFIX}/requests/{note['id']}/original", headers=headers)
    assert base64.b64decode(original.json()["content_base64"]) == eml

    sig_item = by_name["Cy Vose"]
    assert not any(m["kind"] == "needs_reading" for m in sig_item["marks"])

    scan_item = by_name["Name not given"]
    kinds = {m["kind"] for m in scan_item["marks"]}
    assert kinds == {"needs_reading"}


@pytest.mark.asyncio
async def test_confirmed_pile_new_members_confirm_dismiss_and_removed_stays_out(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"), headers=headers
    )).status_code == 200

    def add_csv(rows):
        preview = None

        async def run():
            nonlocal preview
            preview = (await api.post(
                f"{PREFIX}/imports", json={"files": [_file("list.csv", _csv(rows))]},
                headers=headers,
            )).json()
            return (await api.post(
                f"{PREFIX}/imports/{preview['id']}/add",
                json={"leave_out": []}, headers=headers,
            )).json()

        return run

    alder = "Send the 2015 road plan for Alder Street."
    first = await add_csv([
        ["2027-08-23", "Ada Quill", "ada@example.org", alder],
        ["2027-08-23", "Ben Quill", "ben@example.org", alder],
    ])()
    assert first["added"] == 2
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    pile_id = items["Ada Quill"]["piles"][0]["id"]
    detail = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    ben_id = items["Ben Quill"]["id"]
    confirmed = await api.post(
        f"{PREFIX}/piles/{pile_id}/decide",
        json={"decision": "confirm", "remove": [ben_id], "version": detail["version"]},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["state"] == "confirmed"
    assert [m["request"]["requester"] for m in confirmed.json()["members"]] == ["Ada Quill"]

    second = await add_csv([
        ["2027-08-24", "Fay Quill", "fay@example.org", alder],
    ])()
    assert second["added"] == 1
    after = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    assert after["state"] == "confirmed"
    assert after["new_members"] == 1
    names = {m["request"]["requester"]: m["state"] for m in after["members"]}
    assert names == {"Ada Quill": "confirmed", "Fay Quill": "suggested"}
    assert "Ben Quill" not in names

    confirm_new = await api.post(
        f"{PREFIX}/piles/{pile_id}/decide",
        json={"decision": "confirm", "remove": [], "version": after["version"]},
        headers=headers,
    )
    assert confirm_new.status_code == 200, confirm_new.text
    assert confirm_new.json()["state"] == "confirmed"
    assert confirm_new.json()["new_members"] == 0
    assert {m["request"]["requester"]: m["state"] for m in confirm_new.json()["members"]} == {
        "Ada Quill": "confirmed", "Fay Quill": "confirmed",
    }

    third = await add_csv([
        ["2027-08-25", "Gus Quill", "gus@example.org", alder],
    ])()
    assert third["added"] == 1
    before_dismiss = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    assert before_dismiss["new_members"] == 1
    dismissed_new = await api.post(
        f"{PREFIX}/piles/{pile_id}/decide",
        json={"decision": "dismiss", "remove": [], "version": before_dismiss["version"]},
        headers=headers,
    )
    assert dismissed_new.status_code == 200, dismissed_new.text
    assert dismissed_new.json()["state"] == "confirmed"
    assert dismissed_new.json()["new_members"] == 0
    assert {m["request"]["requester"] for m in dismissed_new.json()["members"]} == {
        "Ada Quill", "Fay Quill",
    }

    fourth = await add_csv([
        ["2027-08-26", "Hana Quill", "hana@example.org", alder],
    ])()
    assert fourth["added"] == 1
    final = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    names = {m["request"]["requester"]: m["state"] for m in final["members"]}
    assert names == {
        "Ada Quill": "confirmed", "Fay Quill": "confirmed", "Hana Quill": "suggested",
    }
    assert "Ben Quill" not in names and "Gus Quill" not in names
    ben_now = next(
        item for item in
        (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()["items"]
        if item["requester"] == "Ben Quill"
    )
    assert all(pile["id"] != pile_id for pile in ben_now["piles"])


@pytest.mark.asyncio
async def test_dismissed_pile_pair_stays_apart_and_new_repeat_is_suggested(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"), headers=headers
    )).status_code == 200
    alder = "Send the 2015 road plan for Alder Street."
    preview = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("list.csv", _csv([
            ["2027-08-23", "Ada Quill", "ada@example.org", alder],
            ["2027-08-23", "Ben Quill", "ben@example.org", alder],
        ]))]},
        headers=headers,
    )).json()
    await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    ada_id, ben_id = items["Ada Quill"]["id"], items["Ben Quill"]["id"]
    # No confirmed pile: the only pile is the suggested pair.
    pile_id = items["Ada Quill"]["piles"][0]["id"]
    detail = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    dismissed = await api.post(
        f"{PREFIX}/piles/{pile_id}/decide",
        json={"decision": "dismiss", "remove": [], "version": detail["version"]},
        headers=headers,
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["state"] == "dismissed"

    second = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("second.csv", _csv([
            ["2027-08-24", "Fay Quill", "fay@example.org", alder],
        ]))]},
        headers=headers,
    )).json()
    added = await api.post(
        f"{PREFIX}/imports/{second['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert added.status_code == 200, added.text
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    fay_piles = items["Fay Quill"]["piles"]
    assert len(fay_piles) == 1
    new_pile = (await api.get(f"{PREFIX}/piles/{fay_piles[0]['id']}", headers=headers)).json()
    assert new_pile["state"] == "suggested"
    member_ids = {member["request"]["id"] for member in new_pile["members"]}
    assert items["Fay Quill"]["id"] in member_ids
    assert len(member_ids & {ada_id, ben_id}) == 1
    assert not (ada_id in member_ids and ben_id in member_ids)
    old = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    assert old["state"] == "dismissed" and len(old["members"]) == 2


@pytest.mark.asyncio
async def test_recount_skips_reviewed_raises_version_and_waits_for_clerk(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    csv_data = _csv([
        ["2027-08-23", "Ada Quill", "ada@example.org", "Send the 2015 plan for Alder Street."],
        ["2027-08-23", "Ben Quill", "ben@example.org", "Send the 2016 budget for Oak Road."],
    ])
    preview = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("list.csv", csv_data)]}, headers=headers
    )).json()
    assert (await api.post(
        f"{PREFIX}/imports/{preview['id']}/add", json={"leave_out": []}, headers=headers
    )).status_code == 200
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    ada_before = items["Ada Quill"]
    ben_before = items["Ben Quill"]

    accepted = await api.post(
        f"{PREFIX}/requests/{ada_before['id']}/due-date",
        json={"due_on": None, "version": ada_before["version"]},
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    ada_reviewed = accepted.json()
    assert ada_reviewed["due_reviewed"] is True

    changed = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(version=2, rule_id="co_cora"),
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    after = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    after_items = {item["requester"]: item for item in after["items"]}
    assert after_items["Ada Quill"]["due_on"] == ada_reviewed["due_on"]
    assert after_items["Ada Quill"]["version"] == ada_reviewed["version"]
    assert after_items["Ben Quill"]["due_on"] != ben_before["due_on"]
    assert after_items["Ben Quill"]["version"] > ben_before["version"]
    stale = await api.post(
        f"{PREFIX}/requests/{ben_before['id']}/due-date",
        json={"due_on": "2030-01-01", "version": ben_before["version"]},
        headers=headers,
    )
    assert stale.status_code == 409

    # Two real sessions: a clerk's date is saved while the recount waits for its row lock.
    ben_id = uuid.UUID(ben_before["id"])
    clerk_dt = datetime(2031, 2, 3, 5, 0, tzinfo=UTC)
    session_clerk = session_factory()
    session_recount = session_factory()
    try:
        row = (await session_clerk.execute(
            update(RecordsRequest)
            .where(RecordsRequest.id == ben_id)
            .values(
                statutory_deadline=clerk_dt,
                deadline_label="2031-02-03",
                deadline_basis="Due date set by staff to 2031-02-03.",
                deadline_reviewed_at=datetime.now(UTC),
                version=RecordsRequest.version + 1,
            )
            .returning(RecordsRequest.version, RecordsRequest.statutory_deadline)
            .execution_options(synchronize_session=False)
        )).one()
        clerk_version, _clerk_saved = row

        async def run_recount():
            settings = await get_settings_row(session_recount)
            ctx = build_context(settings)
            await service._recount_due_dates(session_recount, ctx)
            await session_recount.commit()

        task = asyncio.create_task(run_recount())
        await asyncio.sleep(0.4)
        assert not task.done()
        await session_clerk.commit()
        await asyncio.wait_for(task, timeout=10)
        await session_clerk.close()
        await session_recount.close()
    finally:
        await session_clerk.close()
        await session_recount.close()

    async with session_factory() as session:
        saved = await session.get(RecordsRequest, ben_id)
        assert saved.statutory_deadline == clerk_dt
        assert saved.deadline_label == "2031-02-03"
        assert saved.deadline_reviewed_at is not None
        assert saved.version == clerk_version


@pytest.mark.asyncio
async def test_first_use_and_settings_conflict_are_serialized(native_api):
    _api, _proof, _actor_id, _app = native_api

    async def first_read():
        async with session_factory() as session:
            row = await get_settings_row(session)
            value = row.id
            await session.commit()
            return value

    ids = await asyncio.gather(first_read(), first_read())
    assert len(set(ids)) == 1
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RequestPileSettings)) == 1

    from townlight_records.request_pile.schemas import SettingsIn

    async def save(rule):
        async with session_factory() as session:
            actor = await _actor(session)
            data = SettingsIn(version=1, rule_id=rule, timezone="")
            try:
                result = await service.update_settings(
                    session, data, actor=actor, native_role="records-staff"
                )
                await session.commit()
                return ("ok", result["version"])
            except service.ConflictError:
                await session.rollback()
                return ("conflict", None)

    outcomes = await asyncio.gather(save("co_cora"), save("ma_public_records"))
    assert sorted(kind for kind, _ in outcomes) == ["conflict", "ok"]
    assert [version for kind, version in outcomes if kind == "ok"] == [2]
    async with session_factory() as session:
        rows = (await session.execute(select(RequestPileSettings))).scalars().all()
        assert len(rows) == 1 and rows[0].version == 2


@pytest.mark.asyncio
async def test_import_waits_for_confirm_and_keeps_confirmed_pile(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(rule_id="co_cora"), headers=headers
    )).status_code == 200
    alder = "Send the 2015 road plan for Alder Street."
    first = (await api.post(
        f"{PREFIX}/imports",
        json={"files": [_file("one.csv", _csv([
            ["2027-08-23", "Ada Quill", "ada@example.org", alder],
            ["2027-08-23", "Ben Quill", "ben@example.org", alder],
        ]))]},
        headers=headers,
    )).json()
    await api.post(
        f"{PREFIX}/imports/{first['id']}/add", json={"leave_out": []}, headers=headers
    )
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    items = {item["requester"]: item for item in listing["items"]}
    pile_id = uuid.UUID(items["Ada Quill"]["piles"][0]["id"])
    detail = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    version = detail["version"]

    async with session_factory() as session:
        settings = await get_settings_row(session)
        actor = await _actor(session)
        second = await importing.preview_import(
            session,
            [("two.csv", _csv([
                ["2027-08-24", "Fay Quill", "fay@example.org", alder],
            ]))],
            actor=actor, settings=settings,
        )
        await session.commit()
        second_id = second.id

    async def run_add():
        async with session_factory() as session:
            actor = await _actor(session)
            await service.add_import_with_suggestions(
                session, second_id, actor=actor, native_role="records-staff"
            )
            await session.commit()

    decide_session = session_factory()
    try:
        await pile_lock(decide_session)
        actor = await _actor(decide_session)
        task = asyncio.create_task(run_add())
        await asyncio.sleep(0.4)
        assert not task.done()
        decided = await service.decide_pile(
            decide_session, pile_id, "confirm", [], version,
            actor=actor, native_role="records-staff",
        )
        assert decided["state"] == "confirmed"
        await decide_session.commit()
        await asyncio.wait_for(task, timeout=20)
    finally:
        await decide_session.close()

    after = (await api.get(f"{PREFIX}/piles/{pile_id}", headers=headers)).json()
    assert after["state"] == "confirmed"
    assert after["new_members"] == 1
    states = {m["request"]["requester"]: m["state"] for m in after["members"]}
    assert states == {
        "Ada Quill": "confirmed", "Ben Quill": "confirmed", "Fay Quill": "suggested",
    }


def test_due_day_rule_for_both_towns_summer_and_winter():
    assert due_day(datetime(2027, 7, 5, 0, 0, 0, tzinfo=UTC), "America/Denver") == date(2027, 7, 5)
    assert due_day(datetime(2027, 7, 5, 0, 0, 1, tzinfo=UTC), "America/Denver") == date(2027, 7, 4)
    assert due_day(datetime(2027, 7, 5, 0, 0, 0, tzinfo=UTC), "America/New_York") == date(2027, 7, 5)
    assert due_day(datetime(2027, 7, 5, 0, 0, 1, tzinfo=UTC), "America/New_York") == date(2027, 7, 4)
    assert due_day(datetime(2027, 1, 5, 0, 0, 0, tzinfo=UTC), "America/Denver") == date(2027, 1, 5)
    assert due_day(datetime(2027, 1, 5, 0, 0, 1, tzinfo=UTC), "America/Denver") == date(2027, 1, 4)
    assert due_day(datetime(2027, 1, 5, 0, 0, 0, tzinfo=UTC), "America/New_York") == date(2027, 1, 5)
    assert due_day(datetime(2027, 1, 5, 0, 0, 1, tzinfo=UTC), "America/New_York") == date(2027, 1, 4)
    for zone in ("America/Denver", "America/New_York"):
        for month in (1, 7):
            town = ZoneInfo(zone)
            due_town = datetime(2027, month, 10, 23, 59, 59, tzinfo=town)
            assert due_day(due_town, zone) == date(2027, month, 10)
            assert due_day(datetime(2027, month, 10, 12, 0, 0, tzinfo=town), zone) == date(2027, month, 10)


@pytest.mark.asyncio
async def test_sql_views_counts_and_order_use_the_due_day_rule(native_api, monkeypatch):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(version=1, rule_id="co_cora", timezone="America/Denver"),
        headers=headers,
    )).status_code == 200
    today = date(2027, 7, 7)  # Wednesday in summer time
    today_plus_one = today + timedelta(days=1)
    monkeypatch.setattr(queries, "today_in", lambda ctx: today)
    rows = {
        "old": datetime.combine(today - timedelta(days=1), time(23, 59, 59), tzinfo=DENVER),
        "utc_today": datetime.combine(today, time(0, 0, 0), tzinfo=UTC),
        "town_2330_today": datetime.combine(today, time(23, 30, 0), tzinfo=DENVER),
        "utc_tomorrow": datetime.combine(today_plus_one, time(0, 0, 0), tzinfo=UTC),
        "town_tomorrow": datetime.combine(today_plus_one, time(23, 59, 59), tzinfo=DENVER),
    }
    received = datetime.combine(today - timedelta(days=3), time(12, 0), tzinfo=DENVER)
    async with session_factory() as session:
        for index, (label, deadline) in enumerate(rows.items()):
            session.add(RecordsRequest(
                requester_name=f"{label} Quill", description=f"Ask {label} for Alder Street.",
                date_received=received + timedelta(minutes=index), statutory_deadline=deadline,
                created_by=actor_id,
            ))
        await session.commit()

    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    by_name = {item["requester"].split(" ")[0]: item for item in listing["items"]}
    assert by_name["old"]["due_on"] == (today - timedelta(days=1)).isoformat()
    assert by_name["utc_today"]["due_on"] == today.isoformat()
    assert by_name["town_2330_today"]["due_on"] == today.isoformat()
    assert by_name["utc_tomorrow"]["due_on"] == today_plus_one.isoformat()
    assert by_name["town_tomorrow"]["due_on"] == today_plus_one.isoformat()
    assert by_name["town_2330_today"]["due_state"] == "soon"
    # Raw UTC order would put tomorrow's midnight-UTC request before today's town request.
    due_days = [item["due_on"] for item in listing["items"]]
    assert due_days == sorted(due_days)
    names_order = [item["requester"].split(" ")[0] for item in listing["items"]]
    assert names_order[0] == "old"
    assert names_order.index("town_2330_today") < names_order.index("utc_tomorrow")
    assert listing["counts"]["overdue"] == 1
    assert listing["counts"]["due_this_week"] == 4

    overdue = (await api.get(f"{PREFIX}/requests?view=overdue&limit=100", headers=headers)).json()
    assert [item["requester"].split(" ")[0] for item in overdue["items"]] == ["old"]
    assert overdue["total"] == overdue["counts"]["overdue"] == 1
    week = (await api.get(
        f"{PREFIX}/requests?view=due_this_week&limit=100", headers=headers
    )).json()
    assert week["total"] == 4
    assert "old" not in {item["requester"].split(" ")[0] for item in week["items"]}


@pytest.mark.asyncio
async def test_answers_send_town_time_with_offset(native_api):
    api, proof, actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(version=1, rule_id="co_cora", timezone="America/Denver"),
        headers=headers,
    )).status_code == 200
    received = datetime(2026, 12, 23, 0, 58, tzinfo=UTC)
    async with session_factory() as session:
        request = RecordsRequest(
            requester_name="Ada Quill", description="Send the 2026 plan for Alder Street.",
            date_received=received, created_by=actor_id,
        )
        session.add(request)
        settings_row = await session.scalar(select(RequestPileSettings))
        settings_row.mailbox_last_read_at = received
        await session.commit()
        request_id = request.id
    item = (await api.get(f"{PREFIX}/requests/{request_id}", headers=headers)).json()
    assert item["received_at"] == "2026-12-22T17:58:00-07:00"
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    assert listing["items"][0]["received_at"] == "2026-12-22T17:58:00-07:00"
    settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    assert settings["mailbox"]["last_read_at"] == "2026-12-22T17:58:00-07:00"

    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        actor = await _actor(session)
        preview = await importing.preview_import(
            session,
            [("list.csv", _csv([
                ["2026-12-22 17:58", "Ben Quill", "ben@example.org",
                 "Send the 2026 budget for Oak Road."],
            ]))],
            actor=actor, settings=settings_row,
        )
        await session.commit()
        preview_id = preview.id
    preview_body = (await api.get(f"{PREFIX}/imports/{preview_id}", headers=headers)).json()
    assert preview_body["rows"][0]["received_at"] == "2026-12-22T17:58:00-07:00"


@pytest.mark.asyncio
async def test_patch_statutory_deadline_sets_deadline_reviewed_at(client, admin_token):
    async with session_factory() as session:
        admin = await session.scalar(select(User).where(User.email == "seed-admin@test.internal"))
        request = RecordsRequest(
            requester_name="Ada Quill", description="Send the plan.",
            date_received=datetime(2027, 8, 20, 12, 0, tzinfo=UTC),
            created_by=admin.id,
        )
        session.add(request)
        await session.commit()
        request_id = request.id
    deadline = datetime(2027, 8, 30, 0, 0, tzinfo=UTC)
    response = await client.patch(
        f"/requests/{request_id}",
        json={"statutory_deadline": deadline.isoformat(), "expected_version": 1},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 200, response.text
    async with session_factory() as session:
        saved = await session.get(RecordsRequest, request_id)
        assert saved.statutory_deadline == deadline
        assert saved.deadline_reviewed_at is not None


@pytest.mark.asyncio
async def test_pile_audit_uses_request_state_native_role(client, tmp_path):
    profile = tmp_path / "admin-profile"
    config = profile / "config"
    config.mkdir(parents=True)
    key = bytes(range(32))
    (profile / "session-mac-secret.key").write_text(key.hex(), encoding="utf-8")
    account = {
        "display_name": "Synthetic Local Admin", "email": "local-admin@example.invalid",
        "role": "local-admin", "active": True, "passcode_hash": "synthetic-verifier",
    }
    (config / "first-admin.json").write_text(json.dumps(account), encoding="utf-8")
    (config / "staff-users.json").write_text(json.dumps([]), encoding="utf-8")
    expiry = 2000
    message = f"{account['email']}\n{account['role']}\n{expiry}\n{account['passcode_hash']}"
    proof = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    (config / "local-session.json").write_text(
        json.dumps({**account, "expires_at_unix_seconds": expiry, "session_hash": proof}),
        encoding="utf-8",
    )
    async with session_factory() as session:
        session.add(User(
            id=uuid.uuid4(), email=account["email"], hashed_password="!native-only",
            full_name=account["display_name"], role=UserRole.ADMIN, is_active=True,
            is_superuser=False, is_verified=True, must_change_password=False,
        ))
        await session.commit()
    from townlight_records.auth import desktop_session

    original_time = desktop_session.time.time
    desktop_session.time.time = lambda: 1000
    try:
        app = create_app(
            desktop_profile_root=profile, desktop_domain_enabled=True,
            desktop_enabled_modules=frozenset({"townlight_records"}),
        )
        app.dependency_overrides[override_get_session] = override_get_session
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
            saved = await api.put(
                f"{PREFIX}/settings", json=_settings_body(version=1),
                headers={"X-Townlight-Session": proof},
            )
            assert saved.status_code == 200, saved.text
    finally:
        desktop_session.time.time = original_time
    async with session_factory() as session:
        entry = await session.scalar(
            select(AuditLog).where(AuditLog.action == "request-pile-update-settings")
        )
        assert entry is not None
        assert entry.details["native_role"] == "local-admin"


@pytest.mark.asyncio
async def test_timing_2400_requests_list_and_import_with_piles(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings", json=_settings_body(), headers=headers
    )).status_code == 200
    streets = ["Alder Street", "Oak Road", "Pine Lane", "Elm Street", "Birch Lane",
               "River Road", "Maple Avenue", "Cedar Court"]
    rows = []
    for index in range(2400):
        street = streets[index % len(streets)]
        year = 2010 + (index // len(streets)) % 10
        rows.append([
            "2027-08-23", f"Person {index}", f"person{index}@example.org",
            f"Send the {year} plan for {street}.",
        ])
    csv_data = _csv(rows)
    started = clock.perf_counter()
    preview = await api.post(
        f"{PREFIX}/imports", json={"files": [_file("many.csv", csv_data)]},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    added = await api.post(
        f"{PREFIX}/imports/{preview.json()['id']}/add", json={"leave_out": []},
        headers=headers,
    )
    import_seconds = clock.perf_counter() - started
    assert added.status_code == 200, added.text
    assert added.json()["added"] == 2400
    assert added.json()["piles"] >= 1

    started = clock.perf_counter()
    listing = await api.get(f"{PREFIX}/requests?limit=100", headers=headers)
    list_seconds = clock.perf_counter() - started
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 2400
    print(f"TIMING 2400: import {import_seconds:.2f}s, list {list_seconds:.3f}s")
    assert import_seconds <= 60.0, f"import took {import_seconds:.2f}s"
    assert list_seconds <= 1.0, f"list took {list_seconds:.3f}s"


@pytest.mark.asyncio
async def test_create_import_parses_before_taking_pile_lock(client, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    original = importing.read_file

    def slow_read(name, data, **kwargs):
        started.set()
        release.wait(10)
        return original(name, data, **kwargs)

    monkeypatch.setattr(importing, "read_file", slow_read)
    box: dict = {}

    def run_import():
        async def go():
            engine = create_async_engine(
                TEST_DATABASE_URL, echo=False, poolclass=NullPool
            )
            try:
                maker = async_sessionmaker(
                    engine, class_=AsyncSession, expire_on_commit=False
                )
                async with maker() as session:
                    user = await session.scalar(select(User).limit(1))
                    actor = SimpleNamespace(id=user.id, department_id=None)
                    data = _csv([["2027-08-23", "Ada Quill", "ada@example.org",
                                  "Send the 2015 plan for Alder Street."]])
                    files = [SimpleNamespace(
                        file_name="a.csv", sha256=hashlib.sha256(data).hexdigest(),
                        content_base64=base64.b64encode(data).decode("ascii"),
                    )]
                    await service.create_import(
                        session, files=files, mapping=None, actor=actor,
                        native_role="records-staff",
                    )
                    await session.commit()
            finally:
                await engine.dispose()

        try:
            asyncio.run(go())
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    thread = threading.Thread(target=run_import)
    thread.start()
    try:
        assert await asyncio.to_thread(started.wait, 10), "file parsing did not start"
        sync_url = TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg2")
        engine = create_engine(sync_url)
        try:
            with engine.connect() as connection, connection.begin():
                locked = connection.execute(
                    text("SELECT pg_try_advisory_xact_lock(:key)"),
                    {"key": _PILE_LOCK_KEY},
                ).scalar()
        finally:
            engine.dispose()
        assert locked is True
    finally:
        release.set()
        await asyncio.to_thread(thread.join, 20)
    assert not thread.is_alive()
    assert "error" not in box, box.get("error")
    async with session_factory() as session:
        assert await session.scalar(
            select(func.count()).select_from(RequestImport)
        ) == 1


@pytest.mark.asyncio
async def test_list_answers_while_large_add_runs(native_api):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    assert (await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(rule_id="co_cora", timezone="America/Denver"),
        headers=headers,
    )).status_code == 200
    streets = ["Alder Street", "Oak Road", "Pine Lane", "Elm Street",
               "Birch Lane", "River Road", "Maple Avenue", "Cedar Court"]
    rows = []
    for index in range(600):
        street = streets[index % len(streets)]
        year = 2010 + (index // len(streets)) % 10
        rows.append(["2027-08-23", f"Person {index}", f"person{index}@example.org",
                     f"Send the {year} plan for {street}."])
    preview = await api.post(
        f"{PREFIX}/imports", json={"files": [_file("many.csv", _csv(rows))]},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    import_id = preview.json()["id"]
    latencies: list[float] = []
    answers_while_add = 0
    add_done = asyncio.Event()
    first_answer = asyncio.Event()

    async def poll():
        nonlocal answers_while_add
        while True:
            started = clock.perf_counter()
            async with session_factory() as session:
                listing = await service.list_request_items(
                    session, view="due", search=None, offset=0, limit=100
                )
                await session.rollback()
            latencies.append(clock.perf_counter() - started)
            assert listing["total"] >= 0
            if not add_done.is_set():
                answers_while_add += 1
            first_answer.set()
            if add_done.is_set():
                break
            await asyncio.sleep(0.02)

    async def add():
        try:
            return await api.post(
                f"{PREFIX}/imports/{import_id}/add", json={"leave_out": []},
                headers=headers,
            )
        finally:
            add_done.set()

    poller = asyncio.create_task(poll())
    await asyncio.wait_for(first_answer.wait(), timeout=30)
    answers_while_add = 0
    try:
        added = await add()
        await poller
    finally:
        add_done.set()
        if not poller.done():
            await poller
    assert added.status_code == 200, added.text
    assert added.json()["added"] == 600
    assert answers_while_add >= 2, f"only {answers_while_add} answers while the add ran"
    assert max(latencies) < 5.0, f"max list latency {max(latencies):.3f}s"


def test_suggestions_for_2400_requests_match_baseline():
    from townlight_records.request_pile.grouping import suggest_piles
    from townlight_records.request_pile.marks import suggest_marks
    from townlight_records.request_pile.reading import NotKept, RequestText

    streets = ["Alder Street", "Oak Road", "Pine Lane", "Elm Street",
               "Birch Lane", "River Road", "Maple Avenue", "Cedar Court"]
    items = []
    for index in range(2400):
        if index % 11 == 0:
            text = "Send me everything about it."
        elif index % 7 == 0:
            text = f"Send the text messages from {2010 + index % 10}."
        else:
            street = streets[index % len(streets)]
            year = 2010 + (index // len(streets)) % 10
            text = f"Send the {year} plan for {street}."
        items.append(RequestText(f"request-{index:04d}", text, date(2027, 8, 23)))
    not_kept = (NotKept("text messages", ("text messages", "texts"),
                        "the police department"),)
    piles = suggest_piles(items)
    piles_data = [[p.relation, list(p.member_keys), p.label, p.reasons] for p in piles]
    marks = []
    for item in items:
        for mark in suggest_marks(item, not_kept):
            marks.append([item.key, mark.kind, mark.reason, mark.words])
    assert len(piles) == 90
    assert len(marks) == 530
    assert hashlib.sha256(
        json.dumps(piles_data, sort_keys=True).encode()
    ).hexdigest() == "b8e60e92f2e9716e334fc597cf0c94d65da21b1c91ba46c2f028a8ea211667ab"
    assert hashlib.sha256(
        json.dumps(marks, sort_keys=True).encode()
    ).hexdigest() == "35489ac90d71ee66f39919f70e727e77a423733103a1d628ac35645da269fca6"


@pytest.mark.asyncio
async def test_patch_statutory_deadline_updates_due_explanation(client, admin_token):
    from townlight_records.request_pile.schemas import SettingsIn

    async with session_factory() as session:
        admin = await session.scalar(
            select(User).where(User.email == "seed-admin@test.internal")
        )
        actor = SimpleNamespace(id=admin.id, department_id=None)
        saved = await service.update_settings(
            session, SettingsIn(version=1, rule_id="co_cora", timezone="America/Denver"),
            actor=actor, native_role="admin",
        )
        assert saved["rule_id"] == "co_cora"
        request = RecordsRequest(
            requester_name="Ada Quill", description="Send the 2024 budget for Oak Road.",
            date_received=datetime(2027, 8, 20, 18, 0, tzinfo=UTC), created_by=admin.id,
        )
        session.add(request)
        await session.flush()
        request_id = request.id
        imp = RequestImport(source_kind="files", source_name="a.csv", state="added")
        session.add(imp)
        await session.flush()
        session.add(RequestImportRow(
            import_id=imp.id, position=1, source_hash="patch-hash",
            request_id=request_id, state="added",
        ))
        settings_row = await get_settings_row(session)
        await service._recount_due_dates(session, build_context(settings_row))
        await session.commit()

    async with session_factory() as session:
        before = await queries.request_detail(session, request_id)
        assert before["due_on"] == "2027-08-25"
        assert "August 25" in before["due_explanation"]

    response = await client.patch(
        f"/requests/{request_id}",
        json={"statutory_deadline": datetime(2027, 9, 15, 0, 0, tzinfo=UTC).isoformat(),
              "expected_version": before["version"]},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 200, response.text
    async with session_factory() as session:
        after = await queries.request_detail(session, request_id)
        stored = await session.get(RecordsRequest, request_id)
        assert after["due_on"] == "2027-09-15"
        assert after["due_reviewed"] is True
        assert after["due_explanation"] == "Due date set by staff to 2027-09-15."
        assert stored.deadline_label == "2027-09-15"
        assert stored.deadline_basis == "Due date set by staff to 2027-09-15."


@pytest.mark.asyncio
async def test_broken_rule_file_logs_keeps_zone_and_blocks_due_dates(
    client, monkeypatch, caplog
):
    async with session_factory() as session:
        admin = await session.scalar(
            select(User).where(User.email == "seed-admin@test.internal")
        )
        actor = SimpleNamespace(id=admin.id, department_id=None)
        settings_row = await get_settings_row(session)
        settings_row.rule_id = "co_cora"
        settings_row.timezone = ""
        request = RecordsRequest(
            requester_name="Ada Quill", description="Send the 2024 budget for Oak Road.",
            date_received=datetime(2027, 8, 20, 18, 0, tzinfo=UTC), created_by=admin.id,
            statutory_deadline=datetime(2027, 8, 25, 23, 59, 59, tzinfo=DENVER),
            deadline_label="2027-08-25", deadline_basis="Kept from before.",
        )
        session.add(request)
        await session.flush()
        request_id = request.id
        imp = RequestImport(source_kind="files", source_name="a.csv", state="added")
        session.add(imp)
        await session.flush()
        session.add(RequestImportRow(
            import_id=imp.id, position=1, source_hash="broken-hash",
            request_id=request_id, state="added",
        ))
        await session.commit()

    def broken_rules():
        raise RuleError("broken rule file for test")

    monkeypatch.setattr(queries, "load_rules", broken_rules)
    with caplog.at_level(logging.ERROR):
        ctx = build_context(settings_row)
        settings_body = queries.settings_read(settings_row)
        zone = importing.effective_timezone(settings_row)
        async with session_factory() as session:
            await service._recount_due_dates(session, ctx)
            saved = await session.get(RecordsRequest, request_id)
            assert saved.statutory_deadline == datetime(
                2027, 8, 25, 23, 59, 59, tzinfo=DENVER
            )
            assert saved.deadline_label == "2027-08-25"
            assert saved.deadline_basis == "Kept from before."
            await session.rollback()
            preview = await importing.preview_import(
                session,
                [("a.csv", _csv([["2027-08-23", "Ben Two", "ben@example.org",
                                  "Send the 2016 budget for Oak Road."]]))],
                actor=actor, settings=settings_row,
            )
            result = await service.add_import_with_suggestions(
                session, preview.id, actor=actor, native_role="records-staff",
            )
            await session.commit()
    assert ctx.rule is None
    assert ctx.timezone == "America/Denver"
    assert ctx.problem == (
        "The law rules could not be read. Due dates are not counted. "
        "Ask a Townlight administrator."
    )
    assert zone == "America/Denver"
    assert settings_body["problem"] == ctx.problem
    assert settings_body["timezone"] == "America/Denver"
    assert settings_body["rules"] == []
    assert result["message"] == ctx.problem
    assert "broken rule file for test" in caplog.text


@pytest.mark.asyncio
async def test_rules_broken_refuses_rule_change_and_still_saves_other_settings(
    native_api, monkeypatch
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    saved = await api.put(
        f"{PREFIX}/settings", json=_settings_body(version=1, rule_id="co_cora"),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]

    def broken_rules():
        raise RuleError("broken rule file for test")

    monkeypatch.setattr(queries, "load_rules", broken_rules)

    for bad_rule in ("ma_public_records", ""):
        refused = await api.put(
            f"{PREFIX}/settings",
            json=_settings_body(
                version=version, rule_id=bad_rule,
                closed_dates=["2027-12-24"], timezone="America/Chicago",
            ),
            headers=headers,
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"] == queries.RULES_PROBLEM
        current = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
        assert current["rule_id"] == "co_cora"
        assert current["version"] == version
        assert current["closed_dates"] == []
        assert current["timezone"] == "America/Denver"

    kept = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(
            version=version, rule_id="co_cora", closed_dates=["2027-12-24"],
            timezone="America/Denver",
        ),
        headers=headers,
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["closed_dates"] == ["2027-12-24"]
    assert kept.json()["rule_id"] == "co_cora"
    assert kept.json()["version"] == version + 1


@pytest.mark.asyncio
async def test_unknown_saved_rule_shows_problem_and_keeps_due_dates(client):
    async with session_factory() as session:
        admin = await session.scalar(
            select(User).where(User.email == "seed-admin@test.internal")
        )
        settings_row = RequestPileSettings(
            rule_id="zz_unknown", timezone="America/Denver",
            open_weekdays=[0, 1, 2, 3, 4], closed_dates=[], not_kept=[],
        )
        session.add(settings_row)
        request = RecordsRequest(
            requester_name="Ada Quill", description="Send the 2024 budget for Oak Road.",
            date_received=datetime(2027, 8, 20, 18, 0, tzinfo=UTC), created_by=admin.id,
            statutory_deadline=datetime(2027, 8, 25, 23, 59, 59, tzinfo=DENVER),
            deadline_label="2027-08-25", deadline_basis="Kept from before.",
        )
        session.add(request)
        await session.flush()
        request_id = request.id
        imp = RequestImport(source_kind="files", source_name="a.csv", state="added")
        session.add(imp)
        await session.flush()
        session.add(RequestImportRow(
            import_id=imp.id, position=1, source_hash="unknown-rule-hash",
            request_id=request_id, state="added",
        ))
        await session.commit()

    async with session_factory() as session:
        settings_row = await get_settings_row(session)
        ctx = build_context(settings_row)
        problem_text = (
            "The saved law rule is not in the rule list. Due dates are not counted. "
            "Choose a law rule in settings."
        )
        assert ctx.problem == problem_text
        body = queries.settings_read(settings_row)
        assert body["problem"] == problem_text
        await service._recount_due_dates(session, ctx)
        saved = await session.get(RecordsRequest, request_id)
        assert saved.statutory_deadline == datetime(2027, 8, 25, 23, 59, 59, tzinfo=DENVER)
        assert saved.deadline_label == "2027-08-25"
        assert saved.deadline_basis == "Kept from before."
        await session.rollback()


@pytest.mark.asyncio
async def test_requests_added_while_rules_broken_get_counted_after_repair(
    native_api, monkeypatch
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    saved = await api.put(
        f"{PREFIX}/settings", json=_settings_body(version=1, rule_id="co_cora"),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    original_rules = queries.load_rules

    def broken_rules():
        raise RuleError("broken rule file for test")

    # Phase 1: add while broken, then repair and count on a settings save.
    monkeypatch.setattr(queries, "load_rules", broken_rules)
    first_csv = _csv([
        ["2027-08-23", "Ada Quill", "ada@example.org",
         "Send the 2015 road plan for Alder Street."],
    ])
    first = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("one.csv", first_csv)]}, headers=headers
    )).json()
    first_add = await api.post(
        f"{PREFIX}/imports/{first['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert first_add.status_code == 200, first_add.text
    assert first_add.json()["message"] == queries.RULES_PROBLEM
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    assert listing["items"][0]["due_on"] is None

    monkeypatch.setattr(queries, "load_rules", original_rules)
    settings = (await api.get(f"{PREFIX}/settings", headers=headers)).json()
    saved_again = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(
            version=settings["version"], rule_id="co_cora", closed_dates=["2027-12-24"],
        ),
        headers=headers,
    )
    assert saved_again.status_code == 200, saved_again.text
    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    assert listing["items"][0]["due_on"] is not None
    ada_item = listing["items"][0]
    reviewed = await api.post(
        f"{PREFIX}/requests/{ada_item['id']}/due-date",
        json={"due_on": "2030-01-15", "version": ada_item["version"]}, headers=headers,
    )
    assert reviewed.status_code == 200, reviewed.text

    # Phase 2: add while broken again; the next add after repair must count it.
    monkeypatch.setattr(queries, "load_rules", broken_rules)
    second_csv = _csv([
        ["2027-08-23", "Ben Quill", "ben@example.org", "Send the 2016 budget for Oak Road."],
    ])
    second = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("two.csv", second_csv)]}, headers=headers
    )).json()
    second_add = await api.post(
        f"{PREFIX}/imports/{second['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert second_add.status_code == 200, second_add.text
    assert second_add.json()["message"] == queries.RULES_PROBLEM

    monkeypatch.setattr(queries, "load_rules", original_rules)
    third_csv = _csv([
        ["2027-08-23", "Cal Quill", "cal@example.org", "Send the 2017 minutes for Pine Lane."],
    ])
    third = (await api.post(
        f"{PREFIX}/imports", json={"files": [_file("three.csv", third_csv)]}, headers=headers
    )).json()
    third_add = await api.post(
        f"{PREFIX}/imports/{third['id']}/add", json={"leave_out": []}, headers=headers
    )
    assert third_add.status_code == 200, third_add.text
    assert third_add.json()["added"] == 1

    listing = (await api.get(f"{PREFIX}/requests?limit=100", headers=headers)).json()
    by_name = {item["requester"]: item for item in listing["items"]}
    assert by_name["Ada Quill"]["due_on"] == "2030-01-15"
    assert by_name["Ada Quill"]["due_reviewed"] is True
    assert by_name["Ben Quill"]["due_on"] is not None
    assert by_name["Ben Quill"]["due_reviewed"] is False
    assert by_name["Cal Quill"]["due_on"] is not None
    async with session_factory() as session:
        ben = await session.scalar(
            select(RecordsRequest).where(RecordsRequest.requester_name == "Ben Quill")
        )
        assert ben.statutory_deadline is not None
        assert ben.deadline_basis
        ada = await session.scalar(
            select(RecordsRequest).where(RecordsRequest.requester_name == "Ada Quill")
        )
        assert ada.deadline_basis == "Due date set by staff to 2030-01-15."


@pytest.mark.asyncio
async def test_old_patch_due_day_uses_town_time_for_label_basis_and_list(
    client, admin_token
):
    async with session_factory() as session:
        admin = await session.scalar(
            select(User).where(User.email == "seed-admin@test.internal")
        )
        session.add(RequestPileSettings(
            rule_id="co_cora", timezone="America/Denver",
            open_weekdays=[0, 1, 2, 3, 4], closed_dates=[], not_kept=[],
        ))
        requests = [
            RecordsRequest(
                requester_name=f"Person {label}",
                description="Send the 2024 budget for Oak Road.",
                date_received=datetime(2027, 7, 1, 12, 0, tzinfo=UTC),
                created_by=admin.id,
            )
            for label in ("Denver", "Midnight", "NoRow")
        ]
        session.add_all(requests)
        await session.commit()
        request_ids = [request.id for request in requests]

    async def patch(request_id, deadline_text):
        return await client.patch(
            f"/requests/{request_id}",
            json={"statutory_deadline": deadline_text, "expected_version": 1},
            headers={"Authorization": f"Bearer {admin_token}"},
        )

    response = await patch(request_ids[0], "2027-07-05T05:59:59+00:00")
    assert response.status_code == 200, response.text
    async with session_factory() as session:
        row = await session.get(RecordsRequest, request_ids[0])
        assert row.deadline_label == "2027-07-04"
        assert row.deadline_basis == "Due date set by staff to 2027-07-04."
        detail = await queries.request_detail(session, request_ids[0])
        assert detail["due_on"] == "2027-07-04"
        assert detail["due_explanation"] == row.deadline_basis

    response = await patch(request_ids[1], "2027-07-05T00:00:00+00:00")
    assert response.status_code == 200, response.text
    async with session_factory() as session:
        row = await session.get(RecordsRequest, request_ids[1])
        assert row.deadline_label == "2027-07-05"
        assert row.deadline_basis == "Due date set by staff to 2027-07-05."
        detail = await queries.request_detail(session, request_ids[1])
        assert detail["due_on"] == "2027-07-05"
        assert detail["due_explanation"] == row.deadline_basis

    async with session_factory() as session:
        settings_row = await session.scalar(select(RequestPileSettings))
        await session.delete(settings_row)
        await session.commit()

    response = await patch(request_ids[2], "2027-07-05T05:59:59+00:00")
    assert response.status_code == 200, response.text
    async with session_factory() as session:
        row = await session.get(RecordsRequest, request_ids[2])
        assert row.deadline_label == "2027-07-05"
        assert row.deadline_basis == "Due date set by staff to 2027-07-05."
        assert await session.scalar(
            select(func.count()).select_from(RequestPileSettings)
        ) == 0


@pytest.mark.asyncio
async def test_create_import_conflicts_when_timezone_changes_during_parse(
    native_api, monkeypatch
):
    api, proof, _actor_id, _app = native_api
    headers = {"X-Townlight-Session": proof}
    saved = await api.put(
        f"{PREFIX}/settings",
        json=_settings_body(
            version=1, rule_id="ma_public_records", timezone="America/New_York"
        ),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]
    started = threading.Event()
    release = threading.Event()
    original = importing.read_file

    def slow_read(name, data, **kwargs):
        started.set()
        release.wait(10)
        return original(name, data, **kwargs)

    monkeypatch.setattr(importing, "read_file", slow_read)
    box: dict = {}
    csv_data = _csv([
        ["2027-08-23", "Ada Quill", "ada@example.org",
         "Send the 2015 plan for Alder Street."],
    ])
    files = [SimpleNamespace(
        file_name="a.csv", sha256=hashlib.sha256(csv_data).hexdigest(),
        content_base64=base64.b64encode(csv_data).decode("ascii"),
    )]

    def run_import():
        async def go():
            engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
            try:
                maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
                async with maker() as session:
                    user = await session.scalar(select(User).limit(1))
                    actor = SimpleNamespace(id=user.id, department_id=None)
                    try:
                        await service.create_import(
                            session, files=files, mapping=None, actor=actor,
                            native_role="records-staff",
                        )
                        await session.commit()
                        box["result"] = "ok"
                    except service.ConflictError as error:
                        await session.rollback()
                        box["result"] = "conflict"
                        box["message"] = str(error)
            finally:
                await engine.dispose()

        try:
            asyncio.run(go())
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    thread = threading.Thread(target=run_import)
    thread.start()
    try:
        assert await asyncio.to_thread(started.wait, 5), "file parsing did not start"
        changed = await api.put(
            f"{PREFIX}/settings",
            json=_settings_body(
                version=version, rule_id="ma_public_records", timezone="America/Denver"
            ),
            headers=headers,
        )
        assert changed.status_code == 200, changed.text
    finally:
        release.set()
        await asyncio.to_thread(thread.join, 20)
    assert not thread.is_alive()
    assert "error" not in box, box.get("error")
    assert box.get("result") == "conflict"
    assert box.get("message") == "The settings were changed by someone else. Try again."
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RequestImport)) == 0


@pytest.mark.asyncio
async def test_create_import_does_not_insert_settings_before_parsing(client, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    original = importing.read_file

    def slow_read(name, data, **kwargs):
        started.set()
        release.wait(10)
        return original(name, data, **kwargs)

    monkeypatch.setattr(importing, "read_file", slow_read)
    box: dict = {}

    def run_import():
        async def go():
            engine = create_async_engine(TEST_DATABASE_URL, echo=False, poolclass=NullPool)
            try:
                maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
                async with maker() as session:
                    user = await session.scalar(select(User).limit(1))
                    actor = SimpleNamespace(id=user.id, department_id=None)
                    csv_data = _csv([
                        ["2027-08-23", "Ada Quill", "ada@example.org",
                         "Send the 2015 plan for Alder Street."],
                    ])
                    files = [SimpleNamespace(
                        file_name="a.csv", sha256=hashlib.sha256(csv_data).hexdigest(),
                        content_base64=base64.b64encode(csv_data).decode("ascii"),
                    )]
                    await service.create_import(
                        session, files=files, mapping=None, actor=actor,
                        native_role="records-staff",
                    )
                    await session.commit()
            finally:
                await engine.dispose()

        try:
            asyncio.run(go())
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    thread = threading.Thread(target=run_import)
    thread.start()
    try:
        assert await asyncio.to_thread(started.wait, 5), "file parsing did not start"

        async def read_settings():
            async with session_factory() as session:
                row = await get_settings_row(session)
                value = row.id
                await session.commit()
                return value

        saved_id = await asyncio.wait_for(read_settings(), timeout=5)
        assert saved_id is not None
    finally:
        release.set()
        await asyncio.to_thread(thread.join, 20)
    assert not thread.is_alive()
    assert "error" not in box, box.get("error")
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RequestImport)) == 1

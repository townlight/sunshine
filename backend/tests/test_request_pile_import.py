"""Database tests for the request pile import. Six tests, each rebuilds the test DB."""

import asyncio
import os
import pathlib
import subprocess
import sys
import threading
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, func, select, text

from tests.conftest import TEST_DATABASE_URL
from tests.conftest import test_session_maker as session_factory
from tests.request_pile_samples import sample_files
from townlight_records.models.audit import AuditLog
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.request import RecordsRequest
from townlight_records.models.request_pile import RequestImport, RequestImportRow
from townlight_records.models.request_workflow import RequestTimeline
from townlight_records.models.user import User
from townlight_records.request_pile import importing
from townlight_records.request_pile.importing import add_import, preview_import

NY = "America/New_York"
SETTINGS = SimpleNamespace(timezone=NY)
EML = (
    b"From: Bea Ordway <bea.ordway@example.com>\r\n"
    b"Date: Mon, 23 Aug 2027 09:00:00 -0400\r\n"
    b"Message-ID: <bea-1@example.com>\r\n"
    b"Content-Type: text/plain; charset=\"utf-8\"\r\n\r\n"
    b"Please send the 2015 road plan.\r\n"
)


async def _actor(session):
    user = await session.scalar(select(User).limit(1))
    return SimpleNamespace(id=user.id, department_id=None)


async def test_preview_and_add_creates_requests_without_notifications(client):
    csv_data = (
        b"TOWN LIST\n"
        b"Date Received,Name,Contact,Request\n"
        b"2027-07-05,Ada Quill,ada.quill@example.org; 413-555-0101,Send the plan.\n"
        b"7/6,,,Send\x00the file.\n"
    )
    txt_data = b"Name: Cy Vose\n\nPlease send the minutes.\n"
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(
            session,
            [("list.csv", csv_data), ("bea.eml", EML), ("cy.txt", txt_data)],
            actor=actor,
            settings=SETTINGS,
        )
        await session.commit()
        assert import_row.state == "preview"
        rows = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.import_id == import_row.id)
        )).scalars().all()
        assert len(rows) == 4
        assert all(row.state == "ready" for row in rows)

        before = datetime.now(UTC)
        result = await add_import(
            session, import_row.id, actor=actor, native_role="records clerk"
        )
        await session.commit()
        assert len(result.added) == 4
        assert result.counts == {
            "rows": 4, "ready": 0, "problem": 0, "needs_reading": 0,
            "already_here": 0, "added": 4, "left_out": 0,
        }

    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
        requests = (await session.execute(select(RecordsRequest))).scalars().all()
        assert len(requests) == 4
        by_name = {req.requester_name: req for req in requests}
        ada = by_name["Ada Quill"]
        assert ada.submitted_via == "Imported from a list"
        assert ada.requester_email == "ada.quill@example.org"
        assert ada.requester_phone == "413-555-0101"
        assert ada.requester_contact == "ada.quill@example.org"
        assert ada.date_received == datetime(2027, 7, 5, 12, 0, tzinfo=ZoneInfo(NY))
        assert ada.statutory_deadline is None
        assert ada.public_tracking_number.startswith("REQ-")
        assert ada.desktop_id == f"records-{ada.id}"
        assert ada.created_by is not None
        assert len(ada.description) == len("Send the plan.")
        bea = by_name["Bea Ordway"]
        assert bea.submitted_via == "Imported from email"
        assert bea.requester_email == "bea.ordway@example.com"
        missing = by_name["Name not given"]
        assert "\x00" not in missing.description
        assert missing.description == "Sendthe file."
        cy = by_name["Cy Vose"]
        assert cy.date_received >= before
        cy_note = await session.scalar(
            select(RequestTimeline.description).where(
                RequestTimeline.request_id == cy.id, RequestTimeline.event_type == "intake"
            )
        )
        assert "not readable" in cy_note
        nul_row = await session.scalar(
            select(RequestImportRow).where(
                RequestImportRow.import_id == import_row.id,
                RequestImportRow.sender_name.is_(None),
            )
        )
        assert nul_row.request_id == missing.id
        assert nul_row.problem is None
        assert "NUL" in (nul_row.notice or "")
        audits = (await session.execute(
            select(AuditLog).where(AuditLog.action == "create-records-request")
        )).scalars().all()
        assert len(audits) == 4


async def test_second_add_duplicate_message_id_and_same_text_two_people(client):
    csv_data = (
        b"Date Received,Name,Email,Request\n"
        b"2027-07-05,Ada Quill,ada@example.org,Send the plan.\n"
        b"2027-07-05,Ben Quill,ben@example.org,Send the plan.\n"
    )
    second_eml = EML.replace(b"the 2015 road plan", b"the 2016 budget")
    async with session_factory() as session:
        actor = await _actor(session)
        first = await preview_import(
            session, [("first.eml", EML)], actor=actor, settings=SETTINGS
        )
        duplicate_id = await preview_import(
            session, [("second.eml", second_eml)], actor=actor, settings=SETTINGS
        )
        same_text = await preview_import(
            session, [("people.csv", csv_data)], actor=actor, settings=SETTINGS
        )
        await session.commit()

        result_one = await add_import(session, first.id, actor=actor, native_role="clerk")
        await session.commit()
        repeat = await add_import(session, first.id, actor=actor, native_role="clerk")
        assert repeat.added == result_one.added
        assert repeat.counts == result_one.counts

        result_two = await add_import(session, duplicate_id.id, actor=actor, native_role="clerk")
        await session.commit()
        assert result_two.added == []
        assert result_two.counts["already_here"] == 1

        result_three = await add_import(session, same_text.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(result_three.added) == 2

        again = await preview_import(session, [("first.eml", EML)], actor=actor,
                                     settings=SETTINGS)
        await session.commit()
        rows = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.import_id == again.id)
        )).scalars().all()
        assert rows[0].state == "already_here"
        assert again.counts["already_here"] == 1

    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 3
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0


async def test_sample_files_rows_equal_requests_plus_problems(client):
    files = sample_files()
    assert len(files) == 9
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(session, files, actor=actor, settings=SETTINGS)
        await session.commit()
        assert import_row.counts["rows"] == 11
        assert import_row.counts["problem"] == 2
        assert import_row.counts["ready"] == 9
        assert import_row.counts["needs_reading"] == 3
        assert import_row.counts["already_here"] == 0

        result = await add_import(session, import_row.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(result.added) == 9
        assert result.counts["added"] == 9
        assert result.counts["problem"] == 2
        assert result.counts["rows"] == result.counts["added"] + result.counts["problem"]

    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 9
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0
        problem_rows = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.state == "problem")
        )).scalars().all()
        assert len(problem_rows) == 2
        assert all(row.request_id is None for row in problem_rows)
        added_rows = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.state == "added")
        )).scalars().all()
        assert len(added_rows) == 9
        assert all(row.request_id is not None for row in added_rows)
        email_requests = await session.scalar(
            select(func.count()).select_from(RecordsRequest).where(
                RecordsRequest.submitted_via == "Imported from email"
            )
        )
        assert email_requests == 3


async def test_preview_import_parses_files_in_a_worker_thread(client, monkeypatch):
    main_thread = threading.get_ident()
    seen_threads: list[int] = []
    original = importing.read_file

    def recording_read(name, data, **kwargs):
        seen_threads.append(threading.get_ident())
        return original(name, data, **kwargs)

    monkeypatch.setattr(importing, "read_file", recording_read)
    csv_data = (
        b"Date Received,Name,Request\n"
        b"2027-07-05,Ada Quill,Send the plan.\n"
    )
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(
            session, [("list.csv", csv_data)], actor=actor, settings=SETTINGS
        )
        await session.commit()
        assert import_row.counts["rows"] == 1
    assert seen_threads
    assert all(thread != main_thread for thread in seen_threads)


async def test_concurrent_add_adds_nothing_twice(client):
    csv_data = (
        b"Date Received,Name,Request\n"
        b"2027-07-05,Ada Quill,Send the plan.\n"
        b"2027-07-06,Ben Quill,Send the budget.\n"
    )
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(
            session, [("list.csv", csv_data)], actor=actor, settings=SETTINGS
        )
        await session.commit()
        import_id = import_row.id

    async def run_add():
        async with session_factory() as session:
            actor = await _actor(session)
            result = await add_import(session, import_id, actor=actor, native_role="clerk")
            await session.commit()
            return result

    first, second = await asyncio.gather(run_add(), run_add())
    assert len(first.added) == 2
    assert set(first.added) == set(second.added)
    assert first.counts["added"] == second.counts["added"] == 2
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 2
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0


async def test_rollback_when_one_insert_fails(client, monkeypatch):
    csv_data = (
        b"Date Received,Name,Request\n"
        b"2027-07-05,Ada Quill,Send the plan.\n"
        b"2027-07-06,Ben Quill,Send the budget.\n"
        b"2027-07-07,Cal Quill,Send the invoices.\n"
    )
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(
            session, [("list.csv", csv_data)], actor=actor, settings=SETTINGS
        )
        await session.commit()
        import_id = import_row.id

    original = importing._create_request_for_row
    calls = {"count": 0}

    async def failing_create(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("forced insert failure")
        return await original(*args, **kwargs)

    monkeypatch.setattr(importing, "_create_request_for_row", failing_create)
    async with session_factory() as session:
        actor = await _actor(session)
        try:
            await add_import(session, import_id, actor=actor, native_role="clerk")
            raise AssertionError("the import should have failed")
        except RuntimeError:
            await session.rollback()

    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 0
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0
        import_row = await session.get(RequestImport, import_id)
        assert import_row.state == "preview"
        assert import_row.added_at is None
        states = (await session.execute(
            select(RequestImportRow.state).where(RequestImportRow.import_id == import_id)
        )).scalars().all()
        assert states == ["ready", "ready", "ready"]


async def test_long_contact_values_and_unreadable_date_rows_are_still_added(client):
    long_email = ("a" * 340) + "@example.org"
    long_phone = "+1 " + ("5" * 70)
    csv_data = (
        "Date Received,Name,Email,Phone,Request\n"
        f"2027-07-05,Ada Quill,{long_email},,Send the plan.\n"
        f"2027-07-06,Ben Quill,,{long_phone},Send the budget.\n"
        "not a date,Cal Quill,,,Send the minutes.\n"
    ).encode()
    async with session_factory() as session:
        actor = await _actor(session)
        import_row = await preview_import(
            session, [("list.csv", csv_data)], actor=actor, settings=SETTINGS
        )
        await session.commit()
        assert import_row.counts["rows"] == 3
        assert import_row.counts["ready"] == 3
        assert import_row.counts["problem"] == 0

        rows = (await session.execute(
            select(RequestImportRow)
            .where(RequestImportRow.import_id == import_row.id)
            .order_by(RequestImportRow.position)
        )).scalars().all()
        assert rows[2].state == "ready"
        assert rows[2].problem is None
        assert "date" in (rows[2].notice or "").lower()
        result = await add_import(session, import_row.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(result.added) == 3
        assert result.problems == []
        assert result.counts["added"] == 3

    async with session_factory() as session:
        requests = (await session.execute(
            select(RecordsRequest).order_by(RecordsRequest.requester_name)
        )).scalars().all()
        by_name = {req.requester_name: req for req in requests}
        ada = by_name["Ada Quill"]
        assert ada.requester_email is None
        assert ada.requester_contact == long_email
        ben = by_name["Ben Quill"]
        assert ben.requester_phone is None
        assert ben.requester_contact == long_phone
        cal = by_name["Cal Quill"]
        assert cal.requester_contact == ""
        email_row = await session.scalar(
            select(RequestImportRow).where(RequestImportRow.request_id == ada.id)
        )
        assert "email" in (email_row.notice or "").lower()
        phone_row = await session.scalar(
            select(RequestImportRow).where(RequestImportRow.request_id == ben.id)
        )
        assert "phone" in (phone_row.notice or "").lower()
        assert await session.scalar(select(func.count()).select_from(NotificationLog)) == 0


def _run_alembic(*args: str) -> None:
    backend = str(pathlib.Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=backend,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def _sync_engine():
    return create_engine(TEST_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg2"))


def _table_exists(conn, name: str) -> bool:
    return conn.execute(text("SELECT to_regclass(:name)"), {"name": name}).scalar() is not None


async def test_migration_032_upgrade_downgrade_keeps_old_request(client):
    _run_alembic("downgrade", "031_m365_source_types")
    engine = _sync_engine()
    with engine.connect() as conn:
        assert not _table_exists(conn, "request_imports")
        user_id = conn.execute(text("SELECT id FROM users LIMIT 1")).scalar()
        old_id = conn.execute(text(
            "INSERT INTO records_requests (id, requester_name, description, created_by) "
            "VALUES (gen_random_uuid(), 'Old Request', 'Old description', :uid) "
            "RETURNING id"
        ), {"uid": user_id}).scalar()
        conn.commit()
    _run_alembic("upgrade", "head")
    with engine.connect() as conn:
        assert _table_exists(conn, "request_imports")
        row = conn.execute(text(
            "SELECT requester_name, description, version FROM records_requests WHERE id = :id"
        ), {"id": old_id}).one()
        assert tuple(row) == ("Old Request", "Old description", 1)
    _run_alembic("downgrade", "031_m365_source_types")
    with engine.connect() as conn:
        assert not _table_exists(conn, "request_imports")
        row = conn.execute(text(
            "SELECT requester_name, description, version FROM records_requests WHERE id = :id"
        ), {"id": old_id}).one()
        assert tuple(row) == ("Old Request", "Old description", 1)
    _run_alembic("upgrade", "head")
    with engine.connect() as conn:
        assert _table_exists(conn, "request_imports")
        row = conn.execute(text(
            "SELECT requester_name, description, version FROM records_requests WHERE id = :id"
        ), {"id": old_id}).one()
        assert tuple(row) == ("Old Request", "Old description", 1)
    engine.dispose()


async def test_one_more_row_keeps_identity_and_equal_rows_are_two_requests(client):
    header = "Date Received,Name,Email,Request\n"
    row_a = "2027-07-05,Ada Quill,ada@example.org,Send the 2015 plan for Alder Street.\n"
    row_b = "2027-07-05,Ben Quill,ben@example.org,Send the 2016 budget for Oak Road.\n"
    row_c = "2027-07-06,Cal Quill,cal@example.org,Send the 2017 minutes for Pine Lane.\n"
    async with session_factory() as session:
        actor = await _actor(session)
        first = await preview_import(
            session, [("one.csv", (header + row_a + row_b).encode())],
            actor=actor, settings=SETTINGS,
        )
        await session.commit()
        first_add = await add_import(session, first.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(first_add.added) == 2

        second = await preview_import(
            session, [("two.csv", (header + row_a + row_b + row_c).encode())],
            actor=actor, settings=SETTINGS,
        )
        await session.commit()
        second_rows = (await session.execute(
            select(RequestImportRow)
            .where(RequestImportRow.import_id == second.id)
            .order_by(RequestImportRow.position)
        )).scalars().all()
        assert [row.state for row in second_rows] == ["already_here", "already_here", "ready"]
        second_add = await add_import(session, second.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(second_add.added) == 1 and len(second_add.already_here) == 2

        dup_row = "2027-07-07,Dee Quill,dee@example.org,Send the 2018 filings for Elm Street.\n"
        dup_one = await preview_import(
            session, [("dup.csv", (header + dup_row + dup_row).encode())],
            actor=actor, settings=SETTINGS,
        )
        await session.commit()
        dup_rows = (await session.execute(
            select(RequestImportRow)
            .where(RequestImportRow.import_id == dup_one.id)
            .order_by(RequestImportRow.position)
        )).scalars().all()
        assert [row.state for row in dup_rows] == ["ready", "ready"]
        dup_add = await add_import(session, dup_one.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(dup_add.added) == 2

        dup_again = await preview_import(
            session, [("dup2.csv", (header + dup_row + dup_row).encode())],
            actor=actor, settings=SETTINGS,
        )
        await session.commit()
        again_rows = (await session.execute(
            select(RequestImportRow)
            .where(RequestImportRow.import_id == dup_again.id)
            .order_by(RequestImportRow.position)
        )).scalars().all()
        assert [row.state for row in again_rows] == ["already_here", "already_here"]

        dup_three = await preview_import(
            session, [("dup3.csv", (header + dup_row + dup_row + dup_row).encode())],
            actor=actor, settings=SETTINGS,
        )
        await session.commit()
        three_rows = (await session.execute(
            select(RequestImportRow)
            .where(RequestImportRow.import_id == dup_three.id)
            .order_by(RequestImportRow.position)
        )).scalars().all()
        assert [row.state for row in three_rows] == ["already_here", "already_here", "ready"]
        three_add = await add_import(session, dup_three.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(three_add.added) == 1
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 6


async def test_replace_old_preview_only_matches_exact_checksums_with_audit(client):
    batch_one = [
        ("a.txt", b"Name: Ada Quill\n\nSend the 2015 plan for Alder Street.\n"),
        ("b.txt", b"Name: Ben Quill\n\nSend the 2016 budget for Oak Road.\n"),
        ("c.txt", b"Name: Cal Quill\n\nSend the 2017 minutes for Pine Lane.\n"),
    ]
    batch_two = [
        ("a.csv", b"Date Received,Name,Request\n2027-07-05,Dee Quill,Send the 2018 filings for Elm Street.\n"),
        ("b.csv", b"Date Received,Name,Request\n2027-07-05,Eve Quill,Send the 2019 plan for Birch Lane.\n"),
        ("c.csv", b"Date Received,Name,Request\n2027-07-05,Fay Quill,Send the 2020 budget for River Road.\n"),
    ]
    async with session_factory() as session:
        actor = await _actor(session)
        p1 = await preview_import(session, batch_one, actor=actor, settings=SETTINGS)
        await session.commit()
        assert p1.source_name == "3 files"
        p2 = await preview_import(session, batch_two, actor=actor, settings=SETTINGS)
        await session.commit()
        assert p2.source_name == "3 files"
        p1_row = await session.get(RequestImport, p1.id)
        await session.refresh(p1_row)
        assert p1_row.state == "preview"

        p3 = await preview_import(session, batch_one, actor=actor, settings=SETTINGS)
        await session.commit()
        await session.refresh(p1_row)
        assert p1_row.state == "discarded"
        p2_row = await session.get(RequestImport, p2.id)
        await session.refresh(p2_row)
        assert p2_row.state == "preview"
        audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "request-pile-replace-preview",
                AuditLog.resource_id == str(p1.id),
            )
        )
        assert audit is not None
        assert audit.details["new_import_id"] == str(p3.id)

        p2_add = await add_import(session, p2.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(p2_add.added) == 3
        p4 = await preview_import(session, batch_two, actor=actor, settings=SETTINGS)
        await session.commit()
        await session.refresh(p2_row)
        assert p2_row.state == "added"
        assert p4.state == "preview"


async def test_two_adds_of_different_imports_with_equal_rows(client):
    csv_a = (
        b"Date Received,Name,Request\n"
        b"2027-07-05,Ada Quill,Send the plan.\n"
        b"2027-07-06,Ben Quill,Send the budget.\n"
    )
    csv_b = (
        b"Date Received,Name,Email,Request\n"
        b"2027-07-05,Ada Quill,,Send the plan.\n"
        b"2027-07-06,Ben Quill,,Send the budget.\n"
    )
    async with session_factory() as session:
        actor = await _actor(session)
        one = await preview_import(session, [("a.csv", csv_a)], actor=actor, settings=SETTINGS)
        two = await preview_import(session, [("b.csv", csv_b)], actor=actor, settings=SETTINGS)
        await session.commit()
        one_id, two_id = one.id, two.id

    async def run_add(import_id):
        async with session_factory() as session:
            actor = await _actor(session)
            result = await add_import(session, import_id, actor=actor, native_role="clerk")
            await session.commit()
            return result

    first, second = await asyncio.gather(run_add(one_id), run_add(two_id))
    added = [len(first.added), len(second.added)]
    already = [len(first.already_here), len(second.already_here)]
    assert sorted(added) == [0, 2]
    assert sorted(already) == [0, 2]
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(RecordsRequest)) == 2


async def test_migration_032_matches_models_and_repeats_with_rows(client):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    import townlight_records.models  # noqa: F401 - register every model
    from townlight_records.models.user import Base

    def pile_diffs():
        engine = _sync_engine()
        try:
            with engine.connect() as conn:
                ctx = MigrationContext.configure(conn)
                relevant = []
                tables = {
                    "request_imports", "request_import_rows", "request_piles",
                    "request_pile_members", "request_marks", "request_pile_settings",
                    "request_pile_ai", "request_pile_ai_answers",
                    "request_answer_texts", "request_pile_answers", "request_letters",
                }
                for diff in compare_metadata(ctx, Base.metadata):
                    text = str(diff)
                    if any(table in text for table in tables) or (
                        "ix_records_requests_deadline_status" in text
                    ):
                        relevant.append(diff)
                return relevant
        finally:
            engine.dispose()

    assert pile_diffs() == []
    _run_alembic("downgrade", "031_m365_source_types")
    engine = _sync_engine()
    with engine.connect() as conn:
        user_id = conn.execute(text("SELECT id FROM users LIMIT 1")).scalar()
        old_id = conn.execute(text(
            "INSERT INTO records_requests (id, requester_name, description, created_by) "
            "VALUES (gen_random_uuid(), 'Old Request', 'Old description', :uid) "
            "RETURNING id"
        ), {"uid": user_id}).scalar()
        conn.commit()
    _run_alembic("upgrade", "head")
    engine.dispose()
    assert pile_diffs() == []
    engine = _sync_engine()
    with engine.connect() as conn:
        # Rows present in the pile tables before a downgrade.
        conn.execute(text(
            "INSERT INTO request_pile_settings (id, singleton) "
            "VALUES (gen_random_uuid(), 1)"
        ))
        conn.execute(text(
            "INSERT INTO request_imports (id, source_kind, source_name, state) "
            "VALUES (gen_random_uuid(), 'files', 'a.csv', 'preview')"
        ))
        conn.commit()
    engine.dispose()
    _run_alembic("downgrade", "031_m365_source_types")
    engine = _sync_engine()
    with engine.connect() as conn:
        assert not _table_exists(conn, "request_pile_settings")
        row = conn.execute(text(
            "SELECT requester_name, description, version FROM records_requests WHERE id = :id"
        ), {"id": old_id}).one()
        assert tuple(row) == ("Old Request", "Old description", 1)
    engine.dispose()
    _run_alembic("upgrade", "head")
    engine = _sync_engine()
    with engine.connect() as conn:
        assert _table_exists(conn, "request_pile_settings")
        row = conn.execute(text(
            "SELECT requester_name, description, version FROM records_requests WHERE id = :id"
        ), {"id": old_id}).one()
        assert tuple(row) == ("Old Request", "Old description", 1)
    engine.dispose()
    assert pile_diffs() == []


async def test_known_counts_600_rows_keeps_duplicate_row(client):
    header = "Date Received,Name,Email,Request,Message ID\n"
    lines = [
        f"2027-07-05,Person {i},p{i}@example.org,"
        f"Send the {2000 + i} plan for Alder Street.,<msg-{i:04d}@example.org>"
        for i in range(600)
    ]
    first_csv = (header + "\n".join(lines) + "\n").encode()
    async with session_factory() as session:
        actor = await _actor(session)
        first = await preview_import(
            session, [("one.csv", first_csv)], actor=actor, settings=SETTINGS
        )
        await session.flush()
        stored = (await session.execute(
            select(RequestImportRow).where(RequestImportRow.import_id == first.id)
        )).scalars().all()
        hashes = sorted({row.source_hash for row in stored})
        ids = sorted({row.message_id for row in stored if row.message_id})
        chosen = next(
            row for row in stored
            if hashes.index(row.source_hash) // 500 != ids.index(row.message_id) // 500
        )
        first_result = await add_import(
            session, first.id, actor=actor, native_role="clerk"
        )
        await session.commit()
        assert len(first_result.added) == 600
        duplicate_line = next(line for line in lines if chosen.message_id in line)

    second_csv = (header + "\n".join(lines + [duplicate_line]) + "\n").encode()
    async with session_factory() as session:
        actor = await _actor(session)
        second = await preview_import(
            session, [("two.csv", second_csv)], actor=actor, settings=SETTINGS
        )
        await session.flush()
        states = [row.state for row in (await session.execute(
            select(RequestImportRow).where(RequestImportRow.import_id == second.id)
        )).scalars().all()]
        assert states.count("already_here") == 600
        assert states.count("ready") == 1
        result = await add_import(session, second.id, actor=actor, native_role="clerk")
        await session.commit()
        assert len(result.added) == 1
        assert len(result.already_here) == 600
        assert await session.scalar(
            select(func.count()).select_from(RecordsRequest)
        ) == 601

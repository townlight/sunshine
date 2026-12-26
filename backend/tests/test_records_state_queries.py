"""The main screen reads all requests with a fixed number of queries, and shows the same as before.

`records_state_reference` is the code from before, with its own queries for each request.
All names, places and files are made up.
"""

import random
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi import HTTPException

from tests import records_state_reference as before
from tests.conftest import test_session_maker as session_factory
from tests.test_desktop_records import native_api as native_api  # noqa: PLC0414
from tests.test_desktop_session import native_profile as native_profile  # noqa: PLC0414
from townlight_records.desktop_bridge import projection
from townlight_records.models.document import DataSource, Document, SourceType
from townlight_records.models.fees import FeeLineItem
from townlight_records.models.notifications import NotificationLog
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestEvidenceNote, RequestExemptionDecision
from townlight_records.models.records_files import RequestFileEvidence, RequestReleaseCopy
from townlight_records.models.request import RecordsRequest, RequestDocument, RequestStatus
from townlight_records.models.request_workflow import (
    RequestMessage,
    RequestPublicStatus,
    RequestTimeline,
)
from townlight_records.models.search import SearchQuery, SearchResult, SearchSession

START = datetime(2026, 12, 1, tzinfo=UTC)
NOTES = ("clarification", "search", "exemption", "citation", "approval", "export")


async def fill(actor_id, count, seed=7):
    """Requests with everything that the view can show: ties, empty places and empty lists too."""
    dice = random.Random(seed)

    def when():
        return START + timedelta(minutes=dice.randrange(3))  # Many rows have the same time.

    def place():
        return dice.choice((None, 0, 1, 2))

    def some(most=3):
        return range(dice.randrange(most + 1))

    def word():
        return f"word {dice.randrange(10**6)}"

    def old_id():
        return dice.choice((None, f"old-{uuid.UUID(int=dice.getrandbits(128))}"))

    def finished():
        """A prepared file has no path yet, and the view leaves it out."""
        return dice.choice(({}, {"export_path": str(uuid.UUID(int=dice.getrandbits(128))),
                                 "completed_at": when()}))

    async with session_factory() as session:
        source = DataSource(name=f"Made up {seed}", source_type=SourceType.MANUAL_DROP,
                            connection_config={}, created_by=actor_id)
        searching = SearchSession(user_id=actor_id)
        session.add_all([source, searching])
        await session.flush()
        statuses = list(RequestStatus)
        for number in range(count):
            closed = dice.random() < 0.3
            req = RecordsRequest(
                requester_name=word(), requester_contact=word(), description=word(),
                status=statuses[number % len(statuses)], created_by=actor_id, created_at=when(),
                desktop_id=dice.choice((None, f"records-{seed}-{number}")),
                public_tracking_number=dice.choice((None, f"REQ-{seed}{number:04d}")),
                display_status=dice.choice((None, "in review")), response_draft=word(),
                approved_at=when() if closed else None, fulfilled_at=when() if closed else None,
                closed_at=when() if closed else None)
            session.add(req)
            await session.flush()
            own = {"request_id": req.id}
            session.add_all(
                [RequestEvidenceNote(**own, kind=kind, position=dice.randrange(2), content=word(),
                                     created_at=when()) for kind in NOTES for _ in some()]
                + [FeeLineItem(**own, description=word(), unit_price=1.25, total=2.5,
                               position=place(), legacy_id=old_id(), created_at=when())
                   for _ in some()]
                + [RequestExemptionDecision(
                    **own, position=dice.randrange(2), source=word(), kind=word(), finding=word(),
                    decision=dice.choice(("release", "redact", "exempt")), basis=word(),
                    reviewer_label=word(), legacy_id=old_id(), created_at=when()) for _ in some()]
                + [RequestTimeline(**own, event_type=word(), description=word(), position=place(),
                                   actor_label=dice.choice((None, "", word())),
                                   actor_role=dice.choice((None, "clerk")), legacy_id=old_id(),
                                   created_at=when()) for _ in some(5)]
                + [RequestPublicStatus(**own, label=word(), summary=word(), status="received",
                                       position=place(), legacy_id=old_id(), created_at=when())
                   for _ in some()]
                + [RequestMessage(**own, sender_type=dice.choice(("staff", "requester")),
                                  sender_label=dice.choice((None, word())), message_text=word(),
                                  is_internal=dice.random() < 0.5, position=place(),
                                  legacy_id=old_id(), created_at=when()) for _ in some()]
                + [RequestArtifact(
                    **own, legacy_id=old_id(), position=place(), content=word(), sha256=word(),
                    kind=dice.choice(("response", "release-package")), response_sha256="",
                    actor_id=actor_id,
                    document_count=1, release_artifact_count=2, search_session_count=3,
                    release_count=4, redacted_count=5, exempt_count=6, created_at=when(),
                    **finished()) for _ in some()]
                + [NotificationLog(**own, recipient_email="", channel="local", subject=word(),
                                   body=word(), module_id="townlight_records", created_at=when())
                   for _ in some(1)]
                + [RequestPublication(**own, payload=word(), payload_hash=word(),
                                      actor_id=actor_id,
                                      created_at=START + timedelta(seconds=number))
                   for _ in some(1)])
            for _ in some():
                query = SearchQuery(**own, session_id=searching.id, query_text=word(),
                                    position=place(), legacy_id=old_id(), created_at=when())
                session.add(query)
                await session.flush()
                session.add_all([SearchResult(query_id=query.id, rank=dice.randrange(2),
                                              title=dice.choice((None, word())),
                                              legacy_id=old_id()) for _ in some()])
            for _ in some():
                document = Document(source_id=source.id, source_path=word(), filename="a.txt",
                                    file_type="txt", file_hash=word(), file_size=9)
                session.add(document)
                await session.flush()
                link = RequestDocument(**own, document_id=document.id, attached_by=actor_id)
                session.add(link)
                await session.flush()
                session.add(RequestFileEvidence(
                    id=link.id, **own, legacy_id=old_id(), position=dice.randrange(2),
                    title=word(), original_path=word(), citation=word(), added_by=word(),
                    created_at=when()))
                await session.flush()
                # The newest copy is the one with the highest position, not the last one written.
                for position in dice.sample(range(4), dice.randrange(4)):
                    session.add(RequestReleaseCopy(
                        **own, attachment_id=link.id, original_path=word(),
                        stored_path=str(uuid.UUID(int=dice.getrandbits(128))), file_name=word(),
                        sha256=word(), size_bytes=position, status="release-ready copy", note="",
                        added_by=word(), actor_id=actor_id, position=position, created_at=when()))
        await session.commit()


@contextmanager
def counted():
    statements = []

    def seen(_connection, _cursor, statement, *_rest):
        statements.append(statement)

    sa.event.listen(sa.engine.Engine, "before_cursor_execute", seen)
    try:
        yield statements
    finally:
        sa.event.remove(sa.engine.Engine, "before_cursor_execute", seen)


async def read(function):
    async with session_factory() as session:
        with counted() as statements:
            state = await function(session)
        return state, len(statements)


async def test_the_state_is_the_same_as_before_field_by_field(native_api):
    api, proof, actor_id, _app = native_api
    assert (await read(projection.records_state))[0] == (await read(before.records_state))[0]
    await fill(actor_id, 60)
    old, _count = await read(before.records_state)
    new, _count = await read(projection.records_state)
    views = old.records_requests
    # The data has each kind of thing, or this test proves nothing.
    for field in ("clarification_notes", "search_notes", "exemption_reviews", "citations",
                  "approval_notes", "exports", "search_sessions", "documents", "release_packages",
                  "fee_line_items", "exemption_decisions", "timeline", "public_status_events",
                  "messages"):
        assert any(len(getattr(view, field)) > 1 for view in views), field
    assert any(one.results for view in views for one in view.search_sessions)
    assert any(one.release_sha256 for view in views for one in view.documents)
    assert any(view.closed_at_unix_seconds for view in views)
    assert new.model_dump_json() == old.model_dump_json()
    answer = await api.get("/desktop/v1/records-state", headers={"X-Townlight-Session": proof})
    assert answer.json() == old.model_dump(mode="json")


async def test_one_request_is_the_same_as_before_too(native_api):
    _api, _proof, actor_id, _app = native_api
    await fill(actor_id, 12)
    async with session_factory() as session:
        for req in (await session.scalars(sa.select(RecordsRequest))).all():
            assert (await projection.request_view(session, req)
                    == await before.request_view(session, req))
        # What this session wrote a moment ago is in the view.
        session.add(RequestMessage(request_id=req.id, sender_type="staff", message_text="Just now",
                                   is_internal=False))
        view = await projection.request_view(session, req)
        assert "Just now" in [message.body for message in view.messages]


async def test_the_number_of_queries_does_not_grow_with_the_requests(native_api):
    _api, _proof, actor_id, _app = native_api
    await fill(actor_id, 5)
    _state, few = await read(projection.records_state)
    await fill(actor_id, 45, seed=8)
    state, many = await read(projection.records_state)
    assert len(state.records_requests) == 50
    assert few == many < 20


async def test_a_source_that_is_not_public_any_more_stops_the_view_as_before(native_api):
    _api, _proof, actor_id, _app = native_api
    await fill(actor_id, 10)
    async with session_factory() as session:
        await session.execute(sa.text(
            """UPDATE documents SET metadata = '{"permitting_source": {"source_id": "p"}}'"""
            " WHERE id = (SELECT id FROM documents LIMIT 1)"))
        await session.commit()
    said = []
    for function in (before.records_state, projection.records_state):
        with pytest.raises(HTTPException) as error:
            await read(function)
        said.append((error.value.status_code, error.value.detail))
    assert said[0] == said[1] and said[0][0] == 503

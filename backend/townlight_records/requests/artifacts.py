"""Records export decisions and durable finalization; native code writes bytes."""
import asyncio
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import or_, select

from townlight_records.desktop_bridge.projection import request_view
from townlight_records.desktop_bridge.schemas import ArtifactPlan
from townlight_records.models.exemption import ExemptionFlag
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestExemptionDecision
from townlight_records.models.records_files import RequestFileEvidence, RequestReleaseCopy
from townlight_records.models.request import RequestDocument, RequestStatus
from townlight_records.models.request_answers import RequestLetter
from townlight_records.models.request_pile import RequestMark
from townlight_records.models.request_workflow import RequestTimeline
from townlight_records.request_pile.queries import build_context, read_settings_row
from townlight_records.request_pile.town_time import town_zone
from townlight_records.requests import workflow
from townlight_records.requests.files import managed_records_root, verify_managed_file

COPIES_CHANGED = (
    "The copies changed after the letter was approved. Read and approve the letter again."
)
RECEIVED_CHANGED = (
    "The received date changed after the letter was approved. Read and approve the letter again."
)
FACTS_CHANGED = "The facts behind this letter changed. Reload and read the letter again."
WORDS_CHANGED = (
    "The words of the request changed after the letter was approved. "
    "Read and approve the letter again."
)
NEW_MESSAGE = (
    "The requester sent a message after the letter was approved. "
    "Read it before you close the request."
)


# In the text of an export or a package, at a document whose copy is left out.
STAYS_BACK = "Release Status: kept back, not in this answer"


def text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def require_current_approval(req):
    if not (req.response_draft or "").strip():
        raise ValueError("Draft a records response before exporting.")
    if req.approved_at is None or req.approved_response_sha256 != text_hash(req.response_draft):
        raise ValueError("Approve the current records response before export or fulfillment.")


async def newest_letter(session, request_id, kinds=None):
    """The last letter a person approved or saved for this request."""
    statement = select(RequestLetter).where(RequestLetter.request_id == request_id)
    if kinds is not None:
        statement = statement.where(RequestLetter.kind.in_(kinds))
    return await session.scalar(statement.order_by(
        RequestLetter.created_at.desc(), RequestLetter.id.desc()).limit(1))


async def document_copies(session, request_id):
    """Every document of the request as (document id, title, latest release copy or None)."""
    documents = (await session.execute(
        select(RequestDocument.id, RequestFileEvidence.title)
        .outerjoin(RequestFileEvidence, RequestFileEvidence.id == RequestDocument.id)
        .where(RequestDocument.request_id == request_id)
        .order_by(RequestFileEvidence.position.asc().nulls_last(), RequestDocument.id)
    )).all()
    latest = {copy.attachment_id: copy for copy in await session.scalars(
        select(RequestReleaseCopy).where(RequestReleaseCopy.request_id == request_id)
        .order_by(RequestReleaseCopy.position, RequestReleaseCopy.id))}
    return [(document_id, title or "", latest.get(document_id)) for document_id, title in documents]


def copies_hash(documents, kept=()):
    """Which documents there are, the latest copy of each one, and which of them stay back.

    A document without a copy counts too. A new wording or due date never changes it.
    """
    return text_hash(json.dumps(sorted(
        [str(document_id), str(copy.id) if copy is not None else "",
         copy.sha256 if copy is not None else "",
         *(["stays back"] if copy is not None and copy.id in kept else [])]
        for document_id, _title, copy in documents)))


async def copies_now(session, req):
    """The hashes of an approval, export or package that fits the copies of today.

    An answered request keeps its approval when a decision came later. The file itself is stopped.
    """
    from townlight_records.requests import reuse
    documents = await document_copies(session, req.id)
    hashes = {copies_hash(documents, await reuse.kept_back(session, req.id))}
    if req.fulfilled_at is not None:
        hashes.add(copies_hash(documents))
    return hashes


async def copies_changed(session, req):
    """The approved letter lists copies, and the latest copies are not those any more."""
    letter = await newest_letter(session, req.id, ("copies", "not_kept"))
    return (letter is not None and letter.kind == "copies"
            and letter.text_sha256 == req.approved_response_sha256
            and letter.copies_sha256 not in await copies_now(session, req))


async def letter_redated(session, req, letter):
    """A person corrected the received date to another day after this letter was approved."""
    if letter is None or letter.received_at is None:
        return False
    zone = town_zone(build_context(await read_settings_row(session)).timezone)
    return (letter.received_at.astimezone(zone).date()
            != req.date_received.astimezone(zone).date())


async def received_changed(session, req):
    """The approved letter uses a received date that is not the date of today any more."""
    letter = await newest_letter(session, req.id, ("copies", "not_kept"))
    return (letter is not None and letter.text_sha256 == req.approved_response_sha256
            and await letter_redated(session, req, letter))


async def has_response_letter(session, request_id):
    """A person approved an answer here. Then exports count only with the copies of today."""
    return await newest_letter(session, request_id, ("copies", "not_kept")) is not None


async def finished_artifacts(session, req):
    """The finished exports and packages that still fit the approved response.

    With a letter from the request pile they must fit the release copies too, or a package with a
    withdrawn copy would count. A request without such a letter follows the old rule, but only while
    no copy stays back, in the file or today.
    A file holds the words of the request, so for every request it must fit the words of today.
    A file from before the approval does not count: a changed decision can take the approval away
    and bring the copies back to what they were, and the old file must not come back with them.
    """
    statement = select(RequestArtifact).where(
        RequestArtifact.request_id == req.id, RequestArtifact.completed_at.is_not(None),
        RequestArtifact.response_sha256 == req.approved_response_sha256,
        or_(RequestArtifact.words_sha256.is_(None),
            RequestArtifact.words_sha256 == words_hash(req)),
    )
    if req.approved_at is not None:
        statement = statement.where(RequestArtifact.completed_at >= req.approved_at)
    now = await copies_now(session, req)
    if await has_response_letter(session, req.id):
        statement = statement.where(RequestArtifact.copies_sha256.in_(now))
    rows = (await session.execute(statement)).scalars().all()
    if req.fulfilled_at is None:
        from townlight_records.requests import reuse
        kept = await reuse.kept_back(session, req.id)
        rows = [row for row in rows if row.copies_sha256 in now
                or not kept and STAYS_BACK not in row.content]
    return rows


async def has_unread_file(session, request_id):
    """A scan or a file without readable text, and no person said that they read it.

    "Yes, a person must read this" (confirmed) still means that nobody read it.
    """
    return await session.scalar(select(RequestMark.id).where(
        RequestMark.request_id == request_id, RequestMark.kind == "needs_reading",
        RequestMark.state != "dismissed").limit(1)) is not None


def words_hash(req):
    return text_hash(req.description or "")


def letter_reworded(req, letter):
    """The words of the request are not those that the person read for this letter any more."""
    return (letter is not None and letter.request_sha256 is not None
            and letter.request_sha256 != words_hash(req))


async def message_after(session, req, when):
    """The requester wrote after the approval. Nobody can tell a "thank you" from a new wish, so
    this only warns. The timeline has the true time; the message row has the transaction start."""
    return await session.scalar(select(RequestTimeline.id).where(
        RequestTimeline.request_id == req.id,
        RequestTimeline.event_type == "requester message received",
        RequestTimeline.created_at > when).limit(1)) is not None


async def words_changed(session, req):
    """Only new words of the request stop the close without a package."""
    return (letter_reworded(req, await newest_letter(session, req.id))
            and await _nothing_to_pack(session, req))


async def closes_without_package(session, req):
    """The approval was made for the words of the request as they are now."""
    return (await _nothing_to_pack(session, req)
            and not letter_reworded(req, await newest_letter(session, req.id)))


async def _nothing_to_pack(session, req):
    """Only for "the town does not keep these records", with nothing found or decided.

    A person said that the request asks for nothing else.
    """
    letter = await newest_letter(session, req.id)
    if (letter is None or letter.kind != "not_kept" or not letter.asks_nothing_else
            or req.approved_response_sha256 is None
            or letter.text_sha256 != req.approved_response_sha256):
        return False
    return await nothing_found(session, req) and not await has_unread_file(session, req.id)


async def nothing_found(session, req):
    """No document, copy, decision or flag.

    A web document has no file evidence and a web review leaves a flag, so both count too.
    """
    for model in (RequestDocument, RequestFileEvidence, RequestReleaseCopy,
                  RequestExemptionDecision, ExemptionFlag):
        if await session.scalar(select(model.id).where(model.request_id == req.id).limit(1)):
            return False
    return True


def rows_text(rows):
    if not rows:
        return "None recorded."
    lines = []
    for row in rows:
        if isinstance(row, str):
            lines.append(f"- {row}")
        else:
            fields = row.model_dump() if hasattr(row, "model_dump") else row
            lines.append("\n".join(f"  {key.replace('_', ' ').title()}: {value}" for key, value in fields.items()))
    return "\n".join(lines)


def render(view, kind):
    title = "Records Response" if kind == "response" else "Records Release Package Manifest"
    header = (f"# {title}\n\nTracking number: {view.public_tracking_number or 'Not assigned'}\n"
              f"Requester: {view.requester}\nContact: {view.requester_contact or 'No contact recorded.'}\n"
              f"Submitted via: {view.submitted_via}\nDeadline: {view.deadline}\nDeadline basis: {view.deadline_basis}\n"
              f"Assigned to: {view.assigned_to or 'Unassigned'}\nStatus: {view.status}\nFee estimate: {view.fee_estimate}\n"
              f"\n## Request\n{view.summary}\n")
    sections = [("Request Timeline", view.timeline), ("Request Messages", view.messages),
                ("Request Documents", view.documents), ("Release Packages", view.release_packages),
                ("Fee Review", view.fee_line_items), ("Clarification Notes", view.clarification_notes),
                ("Search Notes", view.search_notes), ("Search Sessions", view.search_sessions),
                ("Exemption Review Notes", view.exemption_reviews), ("Exemption Decisions", view.exemption_decisions),
                ("Citations", view.citations), ("Approval Notes", view.approval_notes)]
    body = "".join(f"\n## {name}\n{rows_text(rows)}\n" for name, rows in sections)
    body += f"\nFee waiver: {view.fee_waiver_reason or 'None recorded.'}\n"
    body += f"\n## {'Approved Response' if kind == 'response' else 'Response Draft Snapshot'}\n{view.response_draft}\n"
    return header + body


def _counts(view):
    return {"document_count": len(view.documents), "release_artifact_count": sum(bool(doc.release_sha256) for doc in view.documents),
            "search_session_count": len(view.search_sessions),
            "release_count": sum(dec.decision == "release" for dec in view.exemption_decisions),
            "redacted_count": sum(dec.decision == "redact" for dec in view.exemption_decisions),
            "exempt_count": sum(dec.decision == "exempt" for dec in view.exemption_decisions)}


def _damaged_copies(profile_root, copies):
    """The names of the copies whose file is gone or not the saved one. Reads the files."""
    names = []
    for copy in copies:
        try:
            verify_managed_file(profile_root, copy)
        except ValueError:
            names.append(" ".join(re.sub(r"[<>{}`\\/\x00-\x1f]", " ", copy.file_name).split())[:120])
    return names


def _going_out(view, kept):
    """The request for an export or a package, without the copies that stay back."""
    names = ("release_original_path", "release_stored_path", "release_file_name", "release_sha256",
             "release_note", "release_added_by")
    return view.model_copy(update={"documents": [
        document.model_copy(update={
            **dict.fromkeys(names, ""), "release_size_bytes": 0,
            "release_added_at_unix_seconds": None, "status": "attached for response review",
            "release_status": STAYS_BACK.partition(": ")[2]})
        if document.attachment_id in kept else document for document in view.documents]})


async def package_problems(session, req, view, profile_root):
    """What a person must still do before the release package can be built. One rule for the
    package and for the screen that says it in advance."""
    from townlight_records.requests import reuse
    stopped = await reuse.stopped_copy(session, req)
    problems = [stopped] if stopped else []
    if not view.documents and not view.search_sessions:
        problems.append("Attach request documents or save a structured search session before building a release package.")
    if not view.exemption_decisions:
        problems.append("Save release, redact, or exempt decisions before building a release package.")
    elif view.documents:
        problems += [f"Attach a {needed} before packaging these decisions."
                     for needed in await reuse.copies_needed(session, req)]
    kept = await reuse.kept_back(session, req.id)
    copies = [copy for _id, _title, copy in await document_copies(session, req.id)
              if copy is not None and copy.id not in kept]
    return problems + [
        f"The file of the release copy {name} is missing or was changed. Attach the release copy again."
        for name in await asyncio.to_thread(_damaged_copies, profile_root, copies)]


async def prepare_artifact(session, req, actor, kind, profile_root, *, demo_fixture=None):
    from townlight_records.requests import reuse
    workflow.ensure_active(req)
    await reuse.refuse_stopped_copy(session, req)
    view = await request_view(session, req)
    documents, kept = await document_copies(session, req.id), await reuse.kept_back(session, req.id)
    out = _going_out(view, {str(document_id) for document_id, _title, copy in documents
                            if copy is not None and copy.id in kept})
    counts = _counts(out)
    if kind == "response":
        require_current_approval(req)
    else:
        problems = await package_problems(session, req, view, profile_root)
        if problems:
            raise ValueError(problems[0])
        if (req.response_draft or "").strip():
            # The package holds the words of the answer. Nobody may send words that are a draft.
            require_current_approval(req)
    if await copies_changed(session, req):
        raise ValueError(COPIES_CHANGED)
    content = render(out, kind)
    if demo_fixture is not None:
        content = ("## Demo Fixture Identity\n"
            f"Municipality: {demo_fixture['municipality_name']}\n"
            f"Fixture: {demo_fixture['fixture_id']} v{demo_fixture['fixture_version']}\n"
            f"Fixture SHA-256: {demo_fixture['fixture_sha256']}\n"
            f"Watermark: {demo_fixture['watermark']}\n\n" + content)
    if kind == "release-package":
        content += "\n## Package Counts\n" + "\n".join(f"{key.replace('_', ' ').title()}: {value}" for key, value in counts.items()) + "\n"
    artifact = RequestArtifact(id=uuid.uuid4(), request_id=req.id, kind=kind, content=content,
                               sha256=text_hash(content), response_sha256=text_hash(req.response_draft or ""),
                               copies_sha256=copies_hash(documents, kept),
                               words_sha256=words_hash(req),
                               actor_id=actor.user.id, **counts)
    session.add(artifact)
    await session.flush()
    # An intent is not an exported file, a successful package or a public event.
    return ArtifactPlan(artifact_id=str(artifact.id), file_name=f"records-{kind}-{artifact.id}.md",
                        content=content, sha256=artifact.sha256,
                        created_at_unix_seconds=int(artifact.created_at.timestamp()))


def verify_export(profile_root, artifact, path_text):
    try:
        path = Path(path_text).resolve(strict=True)
        export_root = managed_records_root(profile_root).parent.parent / "exports" / "records"
        if not path.is_relative_to(export_root.resolve()) or not path.is_file():
            raise ValueError("Outside export directory")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest = json.loads(path.with_name(path.name + ".manifest.json").read_text(encoding="utf-8"))
        if (digest != artifact.sha256 or manifest.get("sha256") != digest
                or manifest.get("size_bytes") != path.stat().st_size or manifest.get("export_file") != path.name):
            raise ValueError("Export verification failed")
    except (OSError, ValueError, TypeError, AttributeError):
        raise ValueError("The Records export or integrity manifest does not match the prepared bytes.") from None
    return str(path)


async def complete_artifact(session, req, actor, artifact_id, path_text, profile_root):
    from townlight_records.requests import reuse
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)
    artifact = await session.get(RequestArtifact, artifact_id, with_for_update=True)
    if artifact is None or artifact.request_id != req.id or artifact.actor_id != actor.user.id:
        raise ValueError("This prepared Records artifact does not belong to this request and actor.")
    path = verify_export(profile_root, artifact, path_text)
    if artifact.completed_at is not None:
        if artifact.export_path != path:
            raise ValueError("This artifact was already completed at another path.")
        return "Records artifact already verified; no duplicate completion was recorded."
    workflow.ensure_active(req)
    await reuse.refuse_stopped_copy(session, req)
    if artifact.kind == "response":
        require_current_approval(req)
        if text_hash(req.response_draft) != artifact.response_sha256:
            raise ValueError("The response changed after export preparation. Prepare the approved current response again.")
    kept = await reuse.kept_back(session, req.id)
    if (artifact.copies_sha256 is not None
            and (kept or STAYS_BACK in artifact.content or await has_response_letter(session, req.id))
            and artifact.copies_sha256 not in await copies_now(session, req)):
        raise ValueError("The copies changed after this file was prepared. Prepare it again.")
    if artifact.words_sha256 not in (None, words_hash(req)):
        raise ValueError(
            "The words of the request changed after this file was prepared. Prepare it again.")
    artifact.export_path = path
    artifact.completed_at = datetime.now(UTC)
    response = artifact.kind == "response"
    status = "response package exported" if response else "release package built"
    await workflow.record_progress(
        session, req, actor, action="export-records-response" if response else "build-records-release-package",
        status=status, canonical_status=req.status, timeline_action=status,
        timeline_note=f"{'Approved response' if response else 'Release package manifest'} written to {path}; sha256 {artifact.sha256}.",
        public_label="Response package exported" if response else "Release package prepared",
        public_summary="The approved response package was exported for release." if response else "Staff prepared the release package for fulfillment.",
        audit_note=f"Verified {artifact.kind} at {path}; sha256 {artifact.sha256}.",
    )
    done = f"Records {artifact.kind} written and verified at {path}."
    return " ".join([done, *kept.values()])


async def fulfill(session, req, actor):
    from townlight_records.requests import reuse
    from townlight_records.requests.planning_sources import validate_request
    await validate_request(session, req.id)
    workflow.ensure_active(req)
    require_current_approval(req)
    await reuse.refuse_stopped_copy(session, req)
    if await copies_changed(session, req):
        raise ValueError(COPIES_CHANGED)
    if await received_changed(session, req):
        raise ValueError(RECEIVED_CHANGED)
    if await words_changed(session, req):
        raise ValueError(FACTS_CHANGED)
    # Retain historical exports, but only the current approved response's
    # completed artifacts can satisfy fulfillment or appear in its receipt.
    completed = await finished_artifacts(session, req)
    if not any(row.kind == "response" for row in completed):
        raise ValueError("Export the current approved records response package before fulfillment.")
    not_kept = await closes_without_package(session, req)
    if not not_kept and not any(row.kind == "release-package" for row in completed):
        raise ValueError("Build the release package for the current approved response before fulfillment.")
    # Only staff see the payload. The notice below is for the requester, so it names no file.
    exports = "; ".join(row.export_path for row in completed if row.kind == "response")
    tracking = req.public_tracking_number or "without tracking number"
    payload = f"Records request {tracking} fulfilled for {req.requester_name}. Deadline: {req.deadline_label}. Exports: {exports}."
    req.fulfilled_at = datetime.now(UTC)
    session.add(RequestPublication(request_id=req.id, payload=payload, payload_hash=text_hash(payload), actor_id=actor.user.id))
    await workflow.record_progress(
        session, req, actor, action="fulfill-records-request", status="fulfilled", canonical_status=RequestStatus.FULFILLED,
        timeline_action="fulfilled",
        timeline_note=("Answered: the town does not keep these records. No records were released or denied."
                       if not_kept else "Approved response package marked fulfilled."),
        public_label="Response ready",
        public_summary="The approved records response has been marked fulfilled.",
        audit_note="Marked records request fulfilled after human approval and export.",
        notification=("requester", f"Records request {tracking} response ready",
                      f"The approved response for {req.requester_name} has been marked fulfilled. Deadline: {req.deadline_label}."),
    )
    return "Records request fulfilled and eligible for public status display."


async def close(session, req, actor):
    if req.closed_at is not None or req.status == RequestStatus.CLOSED:
        raise ValueError("This records request is already closed.")
    if req.fulfilled_at is None:
        raise ValueError("Fulfill the records request before closing it.")
    req.closed_at = datetime.now(UTC)
    await workflow.record_progress(
        session, req, actor, action="close-records-request", status="closed", canonical_status=RequestStatus.CLOSED,
        timeline_action="closed", timeline_note="Fulfilled request closed with audit, export, and notification evidence preserved.",
        public_label="Request closed", public_summary="The fulfilled records request was closed locally.",
        audit_note="Closed fulfilled records request.",
        notification=("records staff", f"Records request {req.public_tracking_number} closed",
                      "The fulfilled records request is closed. Audit, export, publication, and notification evidence remain in the local profile."),
    )
    return "Records request closed with evidence preserved."

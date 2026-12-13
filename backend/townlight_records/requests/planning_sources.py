"""Recheck selected Planning/Permitting evidence; attachment never grants access."""
import hashlib

from fastapi import HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from townlight_records.models.document import Document
from townlight_records.models.request import RequestDocument


async def validate_document(session, document):
    for origin in ("planning", "permitting", "inspections"):
        await _validate_origin(session, document, origin)


async def _validate_origin(session, document, origin):
    provenance = (document.metadata_ or {}).get(f"{origin}_source")
    if provenance is None:
        return
    provider = session.info.get(f"{origin}_source_provider")
    try:
        if not callable(provider):
            raise ValueError("Provider unavailable")  # noqa: TRY004
        sources = await run_in_threadpool(provider, source_id=provenance["source_id"])
        if len(sources) != 1:
            raise ValueError("Source unavailable")
        source = sources[0]
        digest = hashlib.sha256(source["text"].encode("utf-8")).hexdigest()
        if (source["visibility"] != "public" or source["source_id"] != provenance["source_id"]
                or source["sha256"] != digest or provenance["sha256"] != digest
                or document.file_hash != digest):
            raise ValueError("Source changed or restricted")
    except Exception:  # noqa: BLE001
        raise HTTPException(503, f"{origin.capitalize()} evidence unavailable or restricted; no cached release permitted.") from None


async def validate_requests(session, request_ids):
    """Recheck the attached documents of several requests in one query.

    Documents for the whole page load with a single ``IN`` query, then each
    document is validated in turn. Requests are processed in the order given,
    so the first request (and document) that fails raises the same
    ``HTTPException`` a per-request ``validate_request`` call would have.
    An empty page runs no query.
    """
    ids = list(dict.fromkeys(request_ids))
    if not ids:
        return
    rows = (await session.execute(select(Document, RequestDocument.request_id).join(
        RequestDocument, RequestDocument.document_id == Document.id
    ).where(RequestDocument.request_id.in_(ids)))).all()
    by_request = {request_id: [] for request_id in ids}
    for document, request_id in rows:
        by_request[request_id].append(document)
    for request_id in ids:
        for document in by_request[request_id]:
            await validate_document(session, document)


async def validate_request(session, request_id):
    await validate_requests(session, [request_id])

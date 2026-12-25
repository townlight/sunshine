"""Which released copies may be offered to other people.

The program cannot know who a copy is about. So the default is no: a copy is offered only after a
named person said for that copy that anyone who asks may have it. The words below can warn, but no
warning proves nothing.
"""

import itertools
import re
import unicodedata
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select

from townlight_records.models.document import Document
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_files import (
    ReleaseCopyReuse,
    RequestFileEvidence,
    RequestReleaseCopy,
)
from townlight_records.models.request import RecordsRequest, RequestDocument
from townlight_records.request_pile.textbase import load_json
from townlight_records.requests import artifacts
from townlight_records.requests.planning_sources import validate_document

NOT_ANSWERED = "Answer this request first. After that you can say who may have this copy."
MADE_ELSEWHERE = (
    "This copy was released before, for an earlier request. "
    "Who may have it is answered there."
)
OLD_FILE = (
    "This answer came from an older Townlight file. Its copies cannot be offered to others."
)
IN_DEPARTMENT = (
    "The document of this copy belongs to one department. Townlight does not offer it to others."
)
MARKER = "This is a note about a file, not the file itself. Townlight does not offer it to others."
REPLACED = "A newer copy took the place of this copy."
NOT_BLACKED_OUT = (
    "This copy is saved as blacked out, but it is the same file as the original. "
    "Townlight does not offer it to others."
)
NO_APPROVAL = (
    "Townlight finds no valid approval for this answer. Its copies cannot be offered to others."
)
NOT_IN_PACKAGE = (
    "This copy is not in the release package of this answer. "
    "Townlight does not offer it to others."
)
SOURCE_CLOSED = (
    "The source of this document changed or is not public any more. "
    "Townlight does not offer it to others."
)
SAID_NO = "For another answer with the same file, a person said that it must not be offered."
STOPPED = (
    "A copy in this answer is no longer offered to others. "
    "Attach another copy or start a new request."
)
WARNING = "This request may be about the person who asked."

_OWN = {"my", "mine", "myself", "our", "ours", "ourselves", "mi", "mis", "mio", "mia", "mios",
        "mias", "nuestro", "nuestra", "nuestros", "nuestras"}
_ABOUT = {"about", "regarding", "concerning", "involving", "against"}
_NO_NAME = "Name not given"
# The app adds these words to the name when it saved a note, because it could not read the file.
_MARKER = "typed reference marker"


def _words(value) -> list[str]:
    """Plain lower-case words, without accents. An underscore ends a word too."""
    plain = unicodedata.normalize("NFKD", str(value or "")).casefold()
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", plain)


def own_words(text) -> bool:
    """The request says "my file" or "records about me"."""
    words = _words(text)
    return bool(_OWN & set(words)) or any(
        one in _ABOUT and two in ("me", "us") for one, two in itertools.pairwise(words))


def may_be_about_requester(req, title, file_name) -> bool:
    """A hint for the person who decides. False does not mean that the copy is about nobody."""
    if own_words(req.description):
        return True
    if req.requester_name == _NO_NAME:
        return False
    name = {word for word in _words(req.requester_name) if len(word) >= 3}
    # "The Friends of Alder" is not about each "the". But "Will May" keeps both words.
    name = name - set(load_json("common_words.json")["stop_words"]) or name
    return any(name & set(_words(value)) for value in (req.description, title, file_name))


@dataclass(frozen=True)
class Release:
    """A released copy that may be offered now, and where it came from. Always the first copy."""

    copy: RequestReleaseCopy
    request: RecordsRequest
    title: str
    answer: ReleaseCopyReuse


async def _package_problem(session, req, copy) -> str:
    """The approved answer was finished with a package that holds exactly this copy."""
    packages = select(RequestArtifact.id).where(
        RequestArtifact.request_id == req.id, RequestArtifact.kind == "release-package",
        RequestArtifact.completed_at.is_not(None))
    if await session.scalar(packages.where(RequestArtifact.response_sha256 == "").limit(1)):
        return OLD_FILE
    try:
        artifacts.require_current_approval(req)
    except ValueError:
        return NO_APPROVAL
    if not await session.scalar(select(RequestPublication.id).where(
            RequestPublication.request_id == req.id).limit(1)):
        return NO_APPROVAL
    copies = artifacts.copies_hash(await artifacts.document_copies(session, req.id))
    for row in await artifacts.finished_artifacts(session, req):
        if (row.kind == "release-package" and row.created_at >= copy.created_at
                and row.copies_sha256 in (None, copies)
                and f"Release Sha256: {copy.sha256}\n" in row.content):
            return ""
    return NOT_IN_PACKAGE


async def release_problem(session, req, copy) -> str:
    """Why this copy cannot be offered to others, or "". It does not look at its own answer."""
    if copy.reused_from_id is not None:
        return MADE_ELSEWHERE
    if req.fulfilled_at is None:
        return NOT_ANSWERED
    document = await session.scalar(
        select(Document).join(RequestDocument, RequestDocument.document_id == Document.id)
        .where(RequestDocument.id == copy.attachment_id, RequestDocument.request_id == req.id)
        .execution_options(populate_existing=True))
    if document is None:
        return NOT_IN_PACKAGE
    if document.department_id is not None:
        return IN_DEPARTMENT
    if _MARKER in copy.file_name.casefold():
        return MARKER
    if copy.id != await session.scalar(
            select(RequestReleaseCopy.id)
            .where(RequestReleaseCopy.attachment_id == copy.attachment_id)
            .order_by(RequestReleaseCopy.position.desc(), RequestReleaseCopy.id.desc()).limit(1)):
        return REPLACED
    if copy.status == "redacted copy" and copy.sha256 == document.file_hash:
        return NOT_BLACKED_OUT
    problem = await _package_problem(session, req, copy)
    if problem:
        return problem
    try:
        await validate_document(session, document)
    except HTTPException:
        return SOURCE_CLOSED
    # The same file can be released in two answers. One "no" counts for both.
    if await session.scalar(
            select(ReleaseCopyReuse.copy_id)
            .join(RequestReleaseCopy, RequestReleaseCopy.id == ReleaseCopyReuse.copy_id)
            .where(RequestReleaseCopy.sha256 == copy.sha256, RequestReleaseCopy.id != copy.id,
                   ReleaseCopyReuse.audience != "anyone").limit(1)):
        return SAID_NO
    return ""


async def verified_release(session, copy_id, *, for_request=None, lock=False) -> Release | None:
    """The one check for every offer, attach, file and closing. None means: do not offer it.

    A copy of a copy is checked at the first copy, so one withdrawal stops all. With `lock` the
    answer cannot change until the transaction ends. The caller tells nobody why it is None.
    """
    copy = await session.get(RequestReleaseCopy, copy_id)
    if copy is None:
        return None
    if copy.reused_from_id is not None:
        copy = await session.get(RequestReleaseCopy, copy.reused_from_id)
    statement = select(ReleaseCopyReuse).where(ReleaseCopyReuse.copy_id == copy.id)
    answer = await session.scalar(
        (statement.with_for_update(read=True) if lock else statement)
        .execution_options(populate_existing=True))
    if answer is None or answer.audience != "anyone":
        return None
    req = await session.get(RecordsRequest, copy.request_id, populate_existing=True)
    if (for_request is not None and for_request.department_id is not None
            and req.department_id is not None and for_request.department_id != req.department_id):
        return None
    if await release_problem(session, req, copy):
        return None
    evidence = await session.get(RequestFileEvidence, copy.attachment_id)
    return Release(copy, req, evidence.title, answer)


async def has_stopped_copy(session, req, *, lock=False) -> bool:
    """A copy that this request reuses may not be offered any more. Checked again at the closing."""
    reused = {copy.reused_from_id for _id, _title, copy in
              await artifacts.document_copies(session, req.id)
              if copy is not None and copy.reused_from_id is not None}
    for copy_id in sorted(reused):
        if await verified_release(session, copy_id, for_request=req, lock=lock) is None:
            return True
    return False

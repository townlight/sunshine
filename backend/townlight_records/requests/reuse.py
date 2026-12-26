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
from sqlalchemy import select, true

from townlight_records.models.document import Document
from townlight_records.models.records_artifacts import RequestArtifact, RequestPublication
from townlight_records.models.records_evidence import RequestExemptionDecision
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
ORIGINAL = (
    "This copy is the same file as an original that has blacked-out parts. "
    "Townlight does not offer it to others."
)
# A decision names its document in free words, so it "can" be about this one.
_AGAINST = {
    "redact": "A decision in this request is to black out parts, and it can be about this document. ",
    "exempt": "A decision in this request is to keep something back, and it can be about this document. ",
}
_IS_ORIGINAL = "This copy is the same file as the original. "
NOT_OFFERED_ORIGINAL = {
    decision: f"{why}{_IS_ORIGINAL}Townlight does not offer it to others."
    for decision, why in _AGAINST.items()
}
PAGE_AGAINST = {
    decision: f"{why}{_IS_ORIGINAL}Townlight does not give it out."
    for decision, why in _AGAINST.items()
}
OPEN_AGAINST = {
    decision: f"{why}{_IS_ORIGINAL}Attach a copy without the private parts. If the whole document "
              "may go out, save a new decision: release, with the exact title of the document as "
              "the source. Document: {title}"
    for decision, why in _AGAINST.items()
}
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
SAID_NO = (
    "For another answer with the same file, a person said no. "
    "This copy is offered only after that choice is changed to anyone too."
)
STOPPED = (
    "A copy in this answer is no longer offered to others. "
    "Attach another copy or start a new request."
)
WITHDRAWN_FILE = (
    "A copy in this answer is the same file as a copy that was withdrawn in another answer. "
    "Attach another copy, or change that choice first."
)
# Why a copy may not go to the person who made the request. Only staff read these.
PAGE_MARKER = "This is a note about a file, not the file itself. Give the file to the requester another way."
PAGE_REPLACED = "This is not the newest release copy of a document in this request."
PAGE_WITHDRAWN = "A person said that this file must not be given out any more."
PAGE_ORIGINAL = (
    "This copy is the same file as an original that has blacked-out parts. "
    "Townlight does not give out the original."
)
PAGE_NOT_BLACKED_OUT = (
    "This copy is saved as blacked out, but it is the same file as the original. "
    "Townlight does not give it out."
)
PAGE_SAME_AS_ORIGINAL = "This is the same file as the original."
PAGE_NOT_IN_PACKAGE = "This copy is not in the release package of the approved answer."
PAGE_SOURCE_CLOSED = "The source of this document changed or is not public any more."
WARNING = "This request may be about the person who asked."

_OWN = {"my", "mine", "myself", "our", "ours", "ourselves", "mi", "mis", "mio", "mia", "mios",
        "mias", "nuestro", "nuestra", "nuestros", "nuestras"}
_ABOUT = {"about", "regarding", "concerning", "involving", "against"}
_NO_NAME = "Name not given"
# The app adds these words to the name when it saved a note, because it could not read the file.
_MARKER = "typed reference marker"
# The lengths have a limit: a stranger writes this text, and an open pattern is slow on a long one.
_MAIL = re.compile(r"([^\s@<>,;:]{1,100})@([^\s@<>,;:]{1,255})")
_PHONE = re.compile(r"\d[\d\s().+/-]{5,}\d")
# Names of a mailbox that say nothing about a person.
_SHARED_BOXES = {"info", "office", "mail", "email", "contact", "record", "records", "admin", "city",
                 "town", "clerk", "request", "requests", "news", "legal", "hello", "team"}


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
    long = _long_names(req.requester_name)
    for value in (req.description, title, file_name):
        words = _words(value)
        # "Bo Li" has only short parts. Alone they are in many words, so both must stand together.
        if long & set(words) or (not long and _phrase(_words(req.requester_name), words)):
            return True
    return False


def _long_names(name) -> set[str]:
    """The parts of a name that count alone. "The Friends of Alder" is not about each "the"."""
    parts = {word for word in _words(name) if len(word) >= 3}
    return parts - set(load_json("common_words.json")["stop_words"]) or parts


def _phrase(part: list[str], words: list[str]) -> bool:
    return bool(part) and any(words[at:at + len(part)] == part for at in range(len(words)))


def _letters_and_digits(value) -> list[str]:
    """Like `_words`, but "marsh2020" is two words."""
    return [run for word in _words(value) for run in re.findall(r"\d+|\D+", word)]


def names_first_request(req, text) -> bool:
    """The text may name the earlier request, or the person who made it. Only a check of words.

    It finds the number, the name, and parts of the contact. It does not find a nickname, a
    spelling mistake or a hint, so a person still reads the title.
    """
    words, squashed = _letters_and_digits(text), "".join(_words(text))
    digits = re.sub(r"\D", "", str(text or ""))
    number = "".join(_words(req.public_tracking_number))
    count = (re.findall(r"\d+", number) or [""])[-1]
    if (len(number) >= 4 and number in squashed
            or (count.startswith("0") or len(count) >= 5) and count in words
            or re.search(r"req[\W_]{0,20}\d{3}", str(text or "").casefold())):
        return True
    if req.requester_name != _NO_NAME:
        full = "".join(_words(req.requester_name))
        if (_phrase(_letters_and_digits(req.requester_name), words)
                or len(full) >= 4 and full in words
                or any(name == word or len(name) >= 5 and name in word
                       for name in _long_names(req.requester_name) for word in words)):
            return True
    for contact in (req.requester_contact, req.requester_email, req.requester_phone):
        for box, domain in _MAIL.findall(contact or ""):
            box, domain = "".join(_words(box)), "".join(_words(domain))
            if (len(domain) >= 6 and domain in squashed
                    or len(box) >= 4 and box not in _SHARED_BOXES
                    and (box in _words(text) or len(box) >= 6 and box in squashed)):
                return True
        rest = _MAIL.sub(" ", contact or "")
        if any(phone[-7:] in digits for phone in (
                re.sub(r"\D", "", found) for found in _PHONE.findall(rest)) if len(phone) >= 7):
            return True
        # "14 Kestrel" of an address. The street alone says little.
        if any(one.isdigit() and not two.isdigit() and len(two) >= 3 and _phrase([one, two], words)
               for one, two in itertools.pairwise(_letters_and_digits(rest))):
            return True
    return False


@dataclass(frozen=True)
class Release:
    """A released copy that may be offered now, and where it came from. Always the first copy."""

    copy: RequestReleaseCopy
    request: RecordsRequest
    title: str
    answer: ReleaseCopyReuse


async def package_problem(session, req, copy) -> str:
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
    if await _has_blacked_out_copy(session, copy):
        return ORIGINAL
    if against := await decided_against(session, req, copy):
        return NOT_OFFERED_ORIGINAL[against]
    problem = await package_problem(session, req, copy)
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


async def same_as_original(session, copy) -> bool:
    """This copy is byte for byte the document that it is a copy of."""
    return copy.reused_from_id is None and copy.sha256 == await session.scalar(
        select(Document.file_hash)
        .join(RequestDocument, RequestDocument.document_id == Document.id)
        .where(RequestDocument.id == copy.attachment_id))


async def _has_blacked_out_copy(session, copy) -> bool:
    """This file is an original with a blacked-out copy, in any request.

    Also when a newer copy took the place of the blacked-out one. The document of a copy that is
    reused is the released file itself, so it has no original. A "blacked-out" copy with the bytes
    of its own document blacks out nothing. It is often a good copy that was attached as both, so
    it stops no other request.
    """
    return await session.scalar(
        select(Document.id).join(RequestDocument, RequestDocument.document_id == Document.id)
        .join(RequestReleaseCopy, RequestReleaseCopy.attachment_id == RequestDocument.id)
        .where(RequestReleaseCopy.status == "redacted copy",
               RequestReleaseCopy.reused_from_id.is_(None), Document.file_hash == copy.sha256,
               RequestReleaseCopy.sha256 != Document.file_hash)
        .limit(1)) is not None


async def decisions_now(session, req) -> dict:
    """The decisions that count today, in their order: {document or words: decision}.

    A decision names its document in free words. It is sure only when the words are exactly the title
    or the citation of one document. Then the key is this document. Otherwise the key is the words,
    and the decision counts for every document of the request.
    A later decision with the same key takes the place of the earlier one. The table and the audit
    log keep both. But when the words are the title of several documents, a later "release" can be
    about another one, so it takes nothing back.
    """
    names = {row.id: (_words(row.citation), _words(row.title)) for row in await session.execute(
        select(RequestDocument.id, RequestFileEvidence.citation, RequestFileEvidence.title)
        .outerjoin(RequestFileEvidence, RequestFileEvidence.id == RequestDocument.id)
        .where(RequestDocument.request_id == req.id))}
    now: dict = {}
    for source, decision in await session.execute(
            select(RequestExemptionDecision.source, RequestExemptionDecision.decision)
            .where(RequestExemptionDecision.request_id == req.id)
            .order_by(RequestExemptionDecision.position, RequestExemptionDecision.created_at,
                      RequestExemptionDecision.id)):
        words = _words(source)
        exact = [place for place, own in names.items() if words and words in own]
        key = exact[0] if len(exact) == 1 else tuple(words)
        if decision == "release" and key in now and len(exact) > 1:
            continue
        now.pop(key, None)  # It moves to the end: the order says what is later.
        now[key] = decision
    return now


async def decided_against(session, req, copy) -> str:
    """"redact" or "exempt", when this copy is the original and such a decision counts for it.

    A "release" that names exactly this document also answers the unsure decisions before it.
    """
    if not await same_as_original(session, copy):
        return ""
    against = set()
    for key, decision in (await decisions_now(session, req)).items():
        if key == copy.attachment_id and decision == "release":
            against.clear()
        elif decision != "release" and (key == copy.attachment_id or isinstance(key, tuple)):
            against.add(decision)
    return "redact" if "redact" in against else "exempt" if against else ""


async def page_problem(session, req, copy, *, lock=False) -> str:
    """Why this copy may not go to the person who made this request, or "".

    No answer, or the answer "only this requester", does not stop it here: this is that requester.
    With `lock` no answer of a person can change until the transaction ends.
    """
    latest = {found.attachment_id: found for _id, _title, found
              in await artifacts.document_copies(session, req.id) if found is not None}
    if copy.request_id != req.id or copy.attachment_id not in latest or (
            latest[copy.attachment_id].id != copy.id):
        return PAGE_REPLACED
    if _MARKER in copy.file_name.casefold():
        return PAGE_MARKER
    if copy.reused_from_id is not None:
        if await verified_release(session, copy.id, for_request=req, lock=lock) is None:
            return STOPPED
    elif await withdrawn_files(session, req, [copy], lock=lock, own=True):
        return PAGE_WITHDRAWN
    if await _has_blacked_out_copy(session, copy):
        return PAGE_ORIGINAL
    if copy.status == "redacted copy" and await same_as_original(session, copy):
        return PAGE_NOT_BLACKED_OUT
    if against := await decided_against(session, req, copy):
        return PAGE_AGAINST[against]
    if await package_problem(session, req, copy):
        return PAGE_NOT_IN_PACKAGE
    document = await session.scalar(
        select(Document).join(RequestDocument, RequestDocument.document_id == Document.id)
        .where(RequestDocument.id == copy.attachment_id).execution_options(populate_existing=True))
    try:
        await validate_document(session, document)
    except HTTPException:
        return PAGE_SOURCE_CLOSED
    return ""


async def stopped_copy(session, req, *, lock=False) -> str:
    """Why a copy in this open request may not be given out any more, or "".

    A copy that this request reuses is checked with every rule again. A copy that a person attached
    by hand stops when the same file was withdrawn for another answer, or when it is the original
    and a decision of this request speaks against giving it out.
    """
    titles = [(title, copy) for _id, title, copy
              in await artifacts.document_copies(session, req.id) if copy is not None]
    latest = [copy for _title, copy in titles]
    for copy_id in sorted({copy.reused_from_id for copy in latest if copy.reused_from_id}):
        if await verified_release(session, copy_id, for_request=req, lock=lock) is None:
            return STOPPED
    if await withdrawn_files(session, req, latest, lock=lock):
        return WITHDRAWN_FILE
    for title, copy in titles:
        if against := await decided_against(session, req, copy):
            return OPEN_AGAINST[against].format(title=title)
    return ""


async def withdrawn_files(session, req, copies, *, lock=False, own=False) -> set[str]:
    """The hashes of these copies that were withdrawn for another request, with `own` also for this."""
    hashes = {copy.sha256 for copy in copies if copy.reused_from_id is None}
    if not hashes:
        return set()
    statement = (
        select(ReleaseCopyReuse, RequestReleaseCopy.sha256)
        .join(RequestReleaseCopy, RequestReleaseCopy.id == ReleaseCopyReuse.copy_id)
        .where(RequestReleaseCopy.sha256.in_(hashes),
               true() if own else RequestReleaseCopy.request_id != req.id)
        .order_by(ReleaseCopyReuse.copy_id).execution_options(populate_existing=True))
    if lock:
        statement = statement.with_for_update(read=True, of=ReleaseCopyReuse)
    return {sha256 for answer, sha256 in await session.execute(statement)
            if answer.audience == "withdrawn"}


async def refuse_stopped_copy(session, req) -> None:
    """For every step that approves, exports or closes. The answers stay as they are until its end."""
    reason = await stopped_copy(session, req, lock=True)
    if reason:
        raise ValueError(reason)

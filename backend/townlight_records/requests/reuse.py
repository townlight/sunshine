"""Which released copies may be offered to other people.

The program cannot know who a copy is about. So the default is no: a copy is offered only after a
named person said for that copy that anyone who asks may have it. The words below can warn, but no
warning proves nothing.
"""

import itertools
import re
import unicodedata
from dataclasses import dataclass, field

from fastapi import HTTPException
from sqlalchemy import exists, select, true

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
_WHOLE_FILE = "This copy is the same file as the document. "
NOT_OFFERED_ORIGINAL = {
    decision: f"{why}{_WHOLE_FILE}Townlight does not offer it to others."
    for decision, why in _AGAINST.items()
}
ELSEWHERE = (
    "In another request a decision speaks against giving out this same file. "
    "While that decision stands, Townlight does not offer it to others."
)
PAGE_AGAINST = {
    decision: f"{why}{_WHOLE_FILE}Townlight does not give it out."
    for decision, why in _AGAINST.items()
}
# An error answer has these words in "detail" and the name of the document in "document".
STOPS = {
    decision: f"A decision to {what} can be about one document, and a copy in this answer is the "
              "whole file. Attach a copy without the private parts. Or save a new decision with "
              "exactly the name of this document as the source: release to give it out, exempt to "
              "keep it back."
    for decision, what in (("redact", "black out parts"), ("exempt", "keep something back"))
}
# In a list the name follows the words. It is what the clerk must type.
OPEN_AGAINST = {decision: why + " Document: {title}" for decision, why in STOPS.items()}
KEPT_BACK = (
    "One copy stays back and does not go out: a decision keeps its whole document back. "
    "The letter does not list it. To give it out, save the decision release with exactly this name "
    "as the source. Document: {title}"
)
LONGEST_NAME = 200  # The app cuts a longer name, and then nobody can type it.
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
    copies = await artifacts.copies_now(session, req)
    for row in await artifacts.finished_artifacts(session, req):
        if (row.kind == "release-package" and row.created_at >= copy.created_at
                and (row.copies_sha256 is None or row.copies_sha256 in copies)
                and f"Release Sha256: {copy.sha256}\n" in row.content):
            return ""
    return NOT_IN_PACKAGE


async def release_problem(session, req, copy, *, held=False) -> str:
    """Why this copy cannot be offered to others, or "". It does not look at its own answer.

    `held`: another request has the copy already. Then a decision in a third request stops nothing.
    """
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
    if stays := await may_leave(session, req, copy, HELD if held else OFFER):
        return stays.why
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


async def verified_release(
    session, copy_id, *, for_request=None, lock=False, held=False,
) -> Release | None:
    """The one check for every offer, attach, file and closing. None means: do not offer it.

    A copy of a copy is checked at the first copy, so one withdrawal stops all. With `lock` the
    answer cannot change until the transaction ends. The caller tells nobody why it is None.
    `held` is for a request that has the copy already.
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
    if await release_problem(session, req, copy, held=held):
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


# --- may this copy leave in this request? --------------------------------------------------------

# The ways out. OPEN: approve, export, package and close. PAGE: the private page.
# OFFER: to other requests. HELD: like an offer, for a request that has the copy already.
OPEN, PAGE, OFFER, HELD = "open", "page", "offer", "held"
_BY_ATTACH = "Released before"  # The kind of the decision that attaching an offer saves.


class AboutDocument(str):
    """A sentence that ends with the name of a document. An error answer sends them apart, because
    the app hides an error with signs or words that look like code, and a title can have them."""

    detail: str
    document: str

    def __new__(cls, detail: str, document: str):
        self = super().__new__(cls, f"{detail} Document: {document}")
        self.detail, self.document = detail, document
        return self


class RefusedDocument(HTTPException):
    """The error answer {"detail": the sentence without the name, "document": the name}."""

    def __init__(self, status_code: int, why: AboutDocument):
        super().__init__(status_code, why.detail)
        self.document = why.document


def http_error(status_code: int, error: Exception) -> HTTPException:
    """The error answer for a refusal. A document that it is about gets its own field."""
    why = error.args[0] if error.args else ""
    if isinstance(why, AboutDocument):
        return RefusedDocument(status_code, why)
    return HTTPException(status_code, str(error))


@dataclass(frozen=True)
class Stays:
    """This copy does not go out this way. `kept`: it is left out, and the rest can go."""

    why: str
    kept: bool = False


@dataclass
class _Paper:
    """One document of a request, and what the decisions of today say about it."""

    id: object
    title: str
    citation: str
    number: object
    sha256: str
    own: str = ""  # The last decision that names exactly this document.
    unsure: dict = field(default_factory=dict)  # Decisions that can be about it, by their words.

    @property
    def against(self) -> str:
        found = {self.own, *self.unsure.values()}
        return "redact" if "redact" in found else "exempt" if "exempt" in found else ""


class Papers:
    """The documents of one request with the decisions that count today.

    A decision names its document in free words. It is sure only when the words are exactly the title
    or the citation of one document, or the name that Townlight showed for it. Otherwise it is
    unsure and counts for every document of the request.
    A later decision for the same document, or an unsure one with the same words, takes the place of
    the earlier one. A "release" that names exactly one document also answers all unsure decisions
    before it, for this document. When the words are the title of several documents, "release" takes
    nothing back, because it can be about another one. The table and the audit log keep everything.
    """

    def __init__(self, papers: list[_Paper], decisions, attached: dict):
        self.papers = papers
        self.released_words: dict = {}  # A "release" that names no single document.
        by_id = {paper.id: paper for paper in papers}
        for source, decision, kind, saved_at in decisions:
            found = self.resolve(source)
            # The decision of the attaching is about the attached file, whatever its title is. A
            # "redact" there says that the first request blacked out this file.
            by_attach = attached.get(saved_at) if kind == _BY_ATTACH else None
            if by_attach in by_id:
                found = [by_id[by_attach]]
                decision = "blacked out" if decision == "redact" else decision
            if len(found) == 1:
                found[0].own = decision
                if decision in ("release", "blacked out"):
                    found[0].unsure.clear()
                continue
            key = tuple(_words(source))
            if decision != "release":
                self.released_words.pop(key, None)
                for paper in papers:
                    paper.unsure[key] = decision
            elif not found:
                self.released_words[key] = True
                for paper in papers:
                    paper.unsure.pop(key, None)
            elif not any(key in paper.unsure for paper in papers):
                self.released_words[key] = True

    def resolve(self, source) -> list[_Paper]:
        """The documents that these words name exactly."""
        words = _words(source)
        if not words:
            return []
        return ([paper for paper in self.papers
                 if words in (_words(paper.title), _words(paper.citation))]
                or [paper for paper in self.papers
                    if words in map(_words, self._numbered(paper))])

    @staticmethod
    def _numbered(paper) -> list[str]:
        short = f"Attached document {paper.number}"
        return [f"{paper.title} (attached document {paper.number})", short,
                f"Attached document {paper.id}"]

    def name(self, paper) -> str:
        """What a clerk can type as the source, so that a decision is about this document only."""
        return next((name for name in (paper.title, *self._numbered(paper))
                     if len(name) <= LONGEST_NAME and self.resolve(name) == [paper]),
                    f"Attached document {paper.id}")

    def against(self, sha256: str) -> tuple[_Paper, str, bool] | None:
        """The document that forbids these bytes, the decision, and if the document is kept back.

        A decision against a document counts for the same bytes under every title. The document of a
        reused copy is the released file itself, so this holds for a reused copy too.
        """
        same = [paper for paper in self.papers if paper.sha256 == sha256]
        for paper in same:
            if paper.own == "exempt":
                return paper, "exempt", True
        for paper in same:
            if paper.against:
                return paper, paper.against, False
        return None

    def is_kept(self, sha256: str) -> bool:
        found = self.against(sha256)
        return found is not None and found[2]


async def papers_of(session, request_id) -> Papers:
    rows = [_Paper(row.id, row.title or "", row.citation or "",
                   row.position if row.position is not None else row.id, row.file_hash)
            for row in await session.execute(
        select(RequestDocument.id, RequestFileEvidence.title, RequestFileEvidence.citation,
               RequestFileEvidence.position, Document.file_hash)
        .join(Document, Document.id == RequestDocument.document_id)
        .outerjoin(RequestFileEvidence, RequestFileEvidence.id == RequestDocument.id)
        .where(RequestDocument.request_id == request_id)
        .order_by(RequestFileEvidence.position.asc().nulls_last(), RequestDocument.id))]
    decisions = (await session.execute(
        select(RequestExemptionDecision.source, RequestExemptionDecision.decision,
               RequestExemptionDecision.kind, RequestExemptionDecision.created_at)
        .where(RequestExemptionDecision.request_id == request_id)
        .order_by(RequestExemptionDecision.position, RequestExemptionDecision.created_at,
                  RequestExemptionDecision.id))).all()
    # Attaching an offer saves the copy and its decision in one transaction, so with one time.
    attached = dict((await session.execute(
        select(RequestReleaseCopy.created_at, RequestReleaseCopy.attachment_id)
        .where(RequestReleaseCopy.request_id == request_id,
               RequestReleaseCopy.reused_from_id.is_not(None)))).tuples().all()) if decisions else {}
    return Papers(rows, decisions, attached)


async def may_leave(session, req, copy, way, *, lock=False, papers=None) -> Stays | None:
    """The one answer for every way out: None, or why this copy does not go out this way.

    With `lock` no answer of a person about a released copy can change until the transaction ends.
    """
    papers = papers or await papers_of(session, req.id)
    against = papers.against(copy.sha256)
    if against is not None and against[2]:
        return Stays({OPEN: KEPT_BACK.format(title=papers.name(against[0])),
                      PAGE: PAGE_AGAINST["exempt"]}.get(way, NOT_OFFERED_ORIGINAL["exempt"]), kept=True)
    if way in (OPEN, PAGE):
        if copy.reused_from_id is not None:
            if await verified_release(
                    session, copy.id, for_request=req, lock=lock, held=True) is None:
                return Stays(STOPPED)
        elif await withdrawn_files(session, req, [copy], lock=lock, own=way == PAGE):
            return Stays(PAGE_WITHDRAWN if way == PAGE else WITHDRAWN_FILE)
    if way != OPEN:
        if (copy.status == "redacted copy" and copy.reused_from_id is None
                and await same_as_original(session, copy)):
            return Stays(PAGE_NOT_BLACKED_OUT if way == PAGE else NOT_BLACKED_OUT)
        if await _has_blacked_out_copy(session, copy):
            return Stays(PAGE_ORIGINAL if way == PAGE else ORIGINAL)
    if against is not None:
        paper, decision, _kept = against
        return Stays({OPEN: AboutDocument(STOPS[decision], papers.name(paper)),
                      PAGE: PAGE_AGAINST[decision]}.get(way, NOT_OFFERED_ORIGINAL[decision]))
    if way == OFFER and await _against_elsewhere(session, req, copy):
        return Stays(ELSEWHERE)
    return None


async def _against_elsewhere(session, req, copy) -> bool:
    """A decision of today in another request speaks against these bytes. Only offers ask this:
    who has the file already keeps it."""
    others = await session.scalars(
        select(RequestDocument.request_id).distinct()
        .join(Document, Document.id == RequestDocument.document_id)
        .where(Document.file_hash == copy.sha256, RequestDocument.request_id != req.id,
               exists().where(RequestExemptionDecision.request_id == RequestDocument.request_id,
                              RequestExemptionDecision.decision != "release")))
    for request_id in others.all():
        if (await papers_of(session, request_id)).against(copy.sha256) is not None:
            return True
    return False


async def kept_back(session, request_id) -> dict:
    """The latest copies that are left out, because a decision keeps their document back whole:
    {copy id: the sentence for the clerk}."""
    copies = [copy for _id, _title, copy in await artifacts.document_copies(session, request_id)
              if copy is not None]
    if not copies:
        return {}
    papers = await papers_of(session, request_id)
    return {copy.id: KEPT_BACK.format(title=papers.name(papers.against(copy.sha256)[0]))
            for copy in copies if papers.is_kept(copy.sha256)}


async def copies_needed(session, req) -> list[str]:
    """Which kind of copy the decisions of today still need, before the package can be built."""
    papers = await papers_of(session, req.id)
    there = {copy.status for _id, _title, copy in await artifacts.document_copies(session, req.id)
             if copy is not None and not papers.is_kept(copy.sha256)}
    open_papers = [paper for paper in papers.papers if not papers.is_kept(paper.sha256)]
    needed = []
    if "release-ready copy" not in there and (
            papers.released_words or any(paper.own == "release" for paper in open_papers)):
        needed.append("release-ready copy")
    if "redacted copy" not in there and any(
            paper.against == "redact" or paper.own == "blacked out" for paper in open_papers):
        needed.append("redacted copy")
    return needed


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
    if stays := await may_leave(session, req, copy, PAGE, lock=lock):
        return stays.why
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
    """Why this open request cannot go out with its copies, or "".

    A copy whose document is kept back whole stops nothing. It is left out (`kept_back`).
    """
    copies = [copy for _id, _title, copy in await artifacts.document_copies(session, req.id)
              if copy is not None]
    if not copies:
        return ""
    papers = await papers_of(session, req.id)
    for copy in copies:
        stays = await may_leave(session, req, copy, OPEN, lock=lock, papers=papers)
        if stays is not None and not stays.kept:
            return stays.why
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

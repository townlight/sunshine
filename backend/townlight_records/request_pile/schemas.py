"""Request bodies for the request pile routes (base /desktop/v1/request-pile)."""

from __future__ import annotations

import uuid
from datetime import date, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportFileIn(_Strict):
    file_name: str = Field(min_length=1, max_length=500)
    sha256: str
    content_base64: str


class ImportIn(_Strict):
    files: list[ImportFileIn]
    mapping: dict[str, str | int | None] | None = None


class AddIn(_Strict):
    leave_out: list[uuid.UUID] = Field(default_factory=list)


class WebsiteIn(_Strict):
    on: StrictBool
    contact: str = Field(max_length=2_000)
    version: int


class PutOnPageIn(_Strict):
    version: int
    answer: StrictBool
    copy_ids: list[uuid.UUID] = Field(max_length=200)
    days: int = Field(default=30, ge=1, le=90)


class TakeBackIn(_Strict):
    reason: str


class NewLinkIn(_Strict):
    version: int


class LocalAIIn(_Strict):
    enabled: bool


class DueDateIn(_Strict):
    due_on: str | None = None
    version: int


class ReceivedDateIn(_Strict):
    # Required: null means that the date on the screen is right.
    received_on: str | None
    version: int


class PileDecideIn(_Strict):
    decision: Literal["confirm", "dismiss"]
    remove: list[uuid.UUID] = Field(default_factory=list)
    version: int


class MarkDecideIn(_Strict):
    decision: Literal["confirm", "dismiss"]


class NotKeptIn(_Strict):
    label: str
    phrases: list[str] = Field(default_factory=list)
    kept_by: str = ""


class SettingsIn(_Strict):
    version: int
    rule_id: str | None = None
    timezone: str | None = None
    after_hours_cutoff: str | None = None
    count_only_open_weekdays: bool | None = None
    open_weekdays: list[int] | None = None
    closed_dates: list[str] | None = None
    not_kept: list[NotKeptIn] | None = None


class MailboxIn(_Strict):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: str = Field(min_length=1, max_length=320)
    folder: str = Field(min_length=1, max_length=255)
    password: str | None = None


class MailSignInIn(_Strict):
    kind: Literal["microsoft", "google"]
    client_id: str = Field(min_length=1, max_length=255)
    tenant_id: str | None = Field(default=None, max_length=255)
    client_secret: str | None = Field(default=None, max_length=255)
    address: str = Field(min_length=1, max_length=320)
    shared: StrictBool = False
    folder: str = Field(default="Inbox", min_length=1, max_length=255)
    # Empty: the saved day of the same mailbox, else 30 days ago.
    read_from: date | None = None


class MailSignInUseIn(_Strict):
    version: int


_SHA256 = r"^[0-9a-f]{64}$"


class AnswerTextIn(_Strict):
    # Required: a call that forgets the text must not bring back the built-in one.
    body: str | None
    version: int = Field(ge=0)


class PileAnswerIn(_Strict):
    kind: Literal["copies", "not_kept", "question"]
    body: str
    version: int = Field(ge=0)
    pile_version: int


class AnswerIn(_Strict):
    """What one person saw and pressed, for the one request in the path."""

    kind: Literal["copies", "not_kept", "question", "acknowledgement"]
    text: str
    pile_id: uuid.UUID | None = None
    expected_response_sha256: str = Field(pattern=_SHA256)
    basis_sha256: str = Field(pattern=_SHA256)
    # The hash that came with the words of the request on the screen, from the details.
    words_sha256: str = Field(pattern=_SHA256)
    # Only for not_kept: "I read the whole request. It asks for nothing else."
    asks_nothing_else: StrictBool = False


class CopyReuseIn(_Strict):
    """Who may have one released copy. One person says it for the one copy in the path."""

    audience: Literal["anyone", "requester_only", "withdrawn"]
    reason: str = ""
    # "I checked: this copy is not about the requester or another private person."
    checked: StrictBool = False
    version: int = Field(ge=0)


class AttachReleasedIn(_Strict):
    """The copy as one person saw it on the screen: its hash and the version of the answer."""

    sha256: str = Field(pattern=_SHA256)
    version: int = Field(ge=1)
    # Only for a copy with blacked-out parts: the own reason of the person who attaches it.
    reason: str = ""
    # A new title for this request. Empty means: the title of the earlier answer.
    title: str = ""


def parse_hhmm(text: str) -> time:
    parts = text.strip().split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError("Enter the after-hours time as HH:MM, or leave it empty.")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Enter the after-hours time as HH:MM, or leave it empty.")
    return time(hour, minute)


def normalize_not_kept(lines) -> list[dict]:
    result = []
    for line in lines:
        if hasattr(line, "model_dump"):
            line = line.model_dump()
        if not isinstance(line, dict):
            raise TypeError("Each records we do not keep line needs a name and phrases.")
        label = str(line.get("label") or "").strip()
        phrases = [str(p).strip() for p in (line.get("phrases") or []) if str(p).strip()]
        kept_by = str(line.get("kept_by") or "").strip()
        if not label or not phrases:
            raise ValueError("Each records we do not keep line needs a name and phrases.")
        result.append({"label": label, "phrases": phrases, "kept_by": kept_by})
    return result

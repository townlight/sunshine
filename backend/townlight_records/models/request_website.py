"""Tables for requests from the town website. No table here ever holds a token or a file."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from townlight_records.models.user import Base


class RequestWebAccess(Base):
    """One row for each request that came from the website: who may open its private page."""

    __tablename__ = "request_web_access"

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("records_requests.id"), primary_key=True)
    command_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    # SHA-256 of the token in the private link. The token itself is never saved here.
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())
    token_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # When the due date and the marks of this request were made. Empty: not yet. The piles have a
    # count of their own in the settings.
    sorted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class RequestWebClosedLink(Base):
    """The hash of a token that a person replaced. The website must forget this link."""

    __tablename__ = "request_web_closed_links"

    token_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("records_requests.id"), index=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class RequestWebReceipt(Base):
    """A command from the website that is done. The same command again changes nothing."""

    __tablename__ = "request_web_receipts"

    command_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    # The result of a new request. Empty for an answer: the page is read again then.
    result: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)


class RequestWebRelease(Base):
    """The answer or one release copy that a named person put on one private page.

    A row is never deleted. It is bound to the exact text or bytes by hash and size.
    """

    __tablename__ = "request_web_releases"
    __table_args__ = (
        CheckConstraint("kind IN ('answer', 'file')", name="ck_request_web_releases_kind"),
        CheckConstraint("(kind = 'file') = (release_copy_id IS NOT NULL)",
                        name="ck_request_web_releases_copy"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$' AND size_bytes >= 0",
                        name="ck_request_web_releases_bytes"),
        CheckConstraint("available_until > released_at", name="ck_request_web_releases_until"),
        CheckConstraint(
            "(withdrawn_at IS NULL AND withdrawn_by IS NULL AND withdraw_reason = '') OR "
            "(withdrawn_at IS NOT NULL AND withdrawn_by IS NOT NULL "
            "AND btrim(withdraw_reason) <> '')", name="ck_request_web_releases_withdrawal"),
        Index("ix_request_web_releases_request_id", "request_id"),
        Index("ix_request_web_releases_release_copy_id", "release_copy_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("request_web_access.request_id"))
    kind: Mapped[str] = mapped_column(String(10))
    release_copy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("request_release_copies.id"))
    # The name that the requester sees. Empty for the answer.
    file_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    released_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdraw_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    first_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

"""Lossless native file evidence linked to the existing document domain."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from townlight_records.models.user import Base


class RequestFileEvidence(Base):
    __tablename__ = "request_file_evidence"

    id: Mapped[uuid.UUID] = mapped_column(ForeignKey("request_documents.id"), primary_key=True)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("records_requests.id"), index=True)
    legacy_id: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    original_path: Mapped[str] = mapped_column(Text)
    citation: Mapped[str] = mapped_column(Text)
    added_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RequestReleaseCopy(Base):
    __tablename__ = "request_release_copies"
    __table_args__ = (
        Index("uq_request_release_copies_own_path", "stored_path", unique=True,
              postgresql_where=text("reused_from_id IS NULL")),
        Index("uq_request_release_copies_reused_once", "request_id", "reused_from_id", unique=True,
              postgresql_where=text("reused_from_id IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("records_requests.id"), index=True)
    attachment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("request_file_evidence.id"), index=True)
    original_path: Mapped[str] = mapped_column(Text)
    stored_path: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text)
    added_by: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    position: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The first copy that this copy reuses, with the same file. Never a copy of a copy.
    reused_from_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("request_release_copies.id"), index=True, nullable=True)


class ReleaseCopyReuse(Base):
    """What a named person said about who may have one released copy. No row means: nobody."""

    __tablename__ = "release_copy_reuse"
    __table_args__ = (
        CheckConstraint("audience IN ('anyone', 'requester_only', 'withdrawn')",
                        name="ck_release_copy_reuse_audience"),
        CheckConstraint("audience <> 'withdrawn' OR btrim(reason) <> ''",
                        name="ck_release_copy_reuse_reason"),
        CheckConstraint("version >= 1", name="ck_release_copy_reuse_version"),
    )

    copy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("request_release_copies.id"), primary_key=True)
    audience: Mapped[str] = mapped_column(String(20), index=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    decided_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

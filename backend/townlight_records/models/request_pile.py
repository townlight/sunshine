"""Tables for the request pile: imports, piles, marks and settings."""

import uuid
from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from townlight_records.models.user import Base

IMPORT_KINDS = ("files", "mailbox")
IMPORT_STATES = ("preview", "added", "discarded")
ROW_STATES = ("ready", "problem", "already_here", "added", "left_out")
PILE_RELATIONS = ("same_request", "same_subject")
PILE_STATES = ("suggested", "confirmed", "dismissed")
MEMBER_STATES = ("suggested", "confirmed", "removed")
MARK_KINDS = ("too_vague", "not_kept", "needs_reading")
MARK_STATES = ("suggested", "confirmed", "dismissed")

MAX_ORIGINAL_BYTES = 16 * 1024 * 1024


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


class RequestImport(Base):
    __tablename__ = "request_imports"
    __table_args__ = (
        CheckConstraint(_in("source_kind", IMPORT_KINDS), name="ck_request_imports_source_kind"),
        CheckConstraint(_in("state", IMPORT_STATES), name="ck_request_imports_state"),
        Index("ix_request_imports_state", "state"),
        Index("ix_request_imports_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="files")
    source_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="preview")
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    added_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RequestImportRow(Base):
    __tablename__ = "request_import_rows"
    __table_args__ = (
        CheckConstraint(_in("state", ROW_STATES), name="ck_request_import_rows_state"),
        CheckConstraint(
            f"original_bytes IS NULL OR octet_length(original_bytes) <= {MAX_ORIGINAL_BYTES}",
            name="ck_request_import_rows_original_size",
        ),
        Index("ix_request_import_rows_import_position", "import_id", "position"),
        Index("ix_request_import_rows_state", "state"),
        # One added row per source hash.
        Index(
            "uq_request_import_rows_added_hash",
            "source_hash",
            unique=True,
            postgresql_where=text("state = 'added'"),
        ),
        # One added row per message id.
        Index(
            "uq_request_import_rows_added_message_id",
            "message_id",
            unique=True,
            postgresql_where=text("state = 'added' AND message_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    import_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("request_imports.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    sender_phone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_names: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    needs_reading: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    problem: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="ready")
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("records_requests.id", ondelete="SET NULL"), nullable=True
    )
    original_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class RequestPile(Base):
    __tablename__ = "request_piles"
    __table_args__ = (
        CheckConstraint(_in("relation", PILE_RELATIONS), name="ck_request_piles_relation"),
        CheckConstraint(_in("state", PILE_STATES), name="ck_request_piles_state"),
        Index("ix_request_piles_state_relation", "state", "relation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    relation: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="suggested")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class RequestPileMember(Base):
    __tablename__ = "request_pile_members"
    __table_args__ = (
        CheckConstraint(_in("state", MEMBER_STATES), name="ck_request_pile_members_state"),
        Index("ix_request_pile_members_request_state", "request_id", "state"),
        Index(
            "uq_request_pile_members_live",
            "pile_id",
            "request_id",
            unique=True,
            postgresql_where=text("state <> 'removed'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("request_piles.id", ondelete="CASCADE"), nullable=False
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("records_requests.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="suggested")


class RequestMark(Base):
    __tablename__ = "request_marks"
    __table_args__ = (
        CheckConstraint(_in("kind", MARK_KINDS), name="ck_request_marks_kind"),
        CheckConstraint(_in("state", MARK_STATES), name="ck_request_marks_state"),
        Index("ix_request_marks_request_state", "request_id", "state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("records_requests.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict | list | None] = mapped_column(JSONB, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="suggested")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RequestPileSettings(Base):
    __tablename__ = "request_pile_settings"
    __table_args__ = (CheckConstraint("version >= 1", name="ck_request_pile_settings_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="UTC")
    after_hours_cutoff: Mapped[time | None] = mapped_column(Time, nullable=True)
    count_only_open_weekdays: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    open_weekdays: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    closed_dates: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    not_kept: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

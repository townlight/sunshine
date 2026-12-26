"""Tables for the request pile: imports, piles, marks and settings."""

import uuid
from datetime import date, datetime, time

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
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
MAILBOX_KINDS = ("imap", "microsoft", "google")
IMPORT_STATES = ("preview", "added", "discarded")
ROW_STATES = ("ready", "problem", "already_here", "added", "left_out")
PILE_RELATIONS = ("same_request", "same_subject")
PILE_STATES = ("suggested", "confirmed", "dismissed")
MEMBER_STATES = ("suggested", "confirmed", "removed")
MARK_KINDS = ("too_vague", "not_kept", "needs_reading")
MARK_STATES = ("suggested", "confirmed", "dismissed")
AI_PHASES = ("off", "waiting", "downloading", "comparing", "ready", "problem")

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
    mapping: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    columns: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_checksums: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    mailbox_uidvalidity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mailbox_last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mailbox_host: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mailbox_username: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_folder: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Only for a mailbox with a sign-in: the ids of all messages in this preview, and the first day
    # for the next read when this read left nothing behind.
    mailbox_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mailbox_keys: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    mailbox_next_read_from: Mapped[date | None] = mapped_column(Date, nullable=True)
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
        Index("ix_request_import_rows_request_id", "request_id"),
        Index("ix_request_import_rows_source_hash", "source_hash"),
        Index("ix_request_import_rows_message_id", "message_id"),
        Index(
            "uq_request_import_rows_request_id",
            "request_id",
            unique=True,
            postgresql_where=text("request_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    import_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("request_imports.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_guessed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    date_no_time: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    received_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_names: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    needs_reading: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    problem: Mapped[str | None] = mapped_column(Text, nullable=True)
    notice: Mapped[str | None] = mapped_column(Text, nullable=True)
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
        CheckConstraint(_in("relation", PILE_RELATIONS), name="ck_request_pile_members_relation"),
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
    relation: Mapped[str] = mapped_column(String(20), nullable=False)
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
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_request_pile_settings_version"),
        CheckConstraint("singleton = 1", name="ck_request_pile_settings_singleton"),
        Index("uq_request_pile_settings_singleton", "singleton", unique=True),
        CheckConstraint("NOT website_on OR btrim(website_contact) <> ''",
                        name="ck_request_pile_settings_website_contact"),
        CheckConstraint(_in("mailbox_kind", MAILBOX_KINDS),
                        name="ck_request_pile_settings_mailbox_kind"),
        CheckConstraint("mailbox_token IS NULL OR mailbox_kind <> 'imap'",
                        name="ck_request_pile_settings_mailbox_token"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    singleton: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    rule_id: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="")
    after_hours_cutoff: Mapped[time | None] = mapped_column(Time, nullable=True)
    count_only_open_weekdays: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    open_weekdays: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    closed_dates: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    not_kept: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    mailbox_host: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mailbox_username: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_folder: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_password: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    mailbox_uidvalidity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mailbox_last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mailbox_last_read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mailbox_last_problem: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Sign-in with Microsoft or Google. The folder above is used for each kind.
    mailbox_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="imap", server_default="imap"
    )
    mailbox_client_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_tenant_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_shared: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    mailbox_signed_in_as: Mapped[str | None] = mapped_column(Text, nullable=True)
    mailbox_signed_in_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Refresh token and Google client secret, only as `encrypt_json` made it.
    mailbox_token: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    mailbox_read_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The town website: may people send requests there, and who helps them. It has its own version,
    # so that a change of the due date settings never stands in its way.
    website_on: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    website_contact: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    website_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    # How often new requests came in, and how much of that the saved piles know. More wanted than
    # done: somebody must look at the piles again.
    piles_wanted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    piles_done: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    piles_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RequestMailSeen(Base):
    """One message that a person added from a mailbox with a sign-in. It is not offered again."""

    __tablename__ = "request_mail_seen"

    # SHA-256 of kind, address and folder.
    mailbox_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    message_key: Mapped[str] = mapped_column(Text, primary_key=True)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RequestPileAI(Base):
    """One row: is the local AI on, and how far is it? No row means off."""

    __tablename__ = "request_pile_ai"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_request_pile_ai_one_row"),
        CheckConstraint(_in("phase", AI_PHASES), name="ck_request_pile_ai_phase"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1, server_default="1")
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    phase: Mapped[str] = mapped_column(
        String(20), nullable=False, default="off", server_default="off"
    )
    step: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    done: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    total: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    seconds_left: Mapped[int | None] = mapped_column(Integer, nullable=True)
    problem: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    groups: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    signature: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The one server process that does the work. Another one can take over when it is not seen.
    worker: Mapped[str | None] = mapped_column(String(32), nullable=True)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RequestPileAIAnswer(Base):
    """A saved answer. The key is a hash of the question, so no request text is stored here."""

    __tablename__ = "request_pile_ai_answers"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    answer: Mapped[str] = mapped_column(
        String(20), nullable=False, default="", server_default=""
    )
    vector: Mapped[list[float] | None] = mapped_column(Vector(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

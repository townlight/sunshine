"""Tables for draft answers. The letters themselves stay in the request, note or message."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from townlight_records.models.user import Base

_KINDS = "kind IN ('copies', 'not_kept', 'question', 'acknowledgement')"


class RequestAnswerText(Base):
    """The town's own standard text for one kind. No row, or no body, means the built-in text."""

    __tablename__ = "request_answer_texts"
    __table_args__ = (
        CheckConstraint(_KINDS, name="ck_request_answer_texts_kind"),
        CheckConstraint("version >= 1", name="ck_request_answer_texts_version"),
    )

    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    # The row stays after a reset, so the version never goes back.
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RequestPileAnswer(Base):
    """The wording a person wrote for one confirmed pile. It approves nothing."""

    __tablename__ = "request_pile_answers"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('copies', 'not_kept', 'question')", name="ck_request_pile_answers_kind"
        ),
        CheckConstraint("version >= 1", name="ck_request_pile_answers_version"),
    )

    pile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("request_piles.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    written_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    written_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RequestLetter(Base):
    """One row for each letter that a person approved or saved. It holds no letter text."""

    __tablename__ = "request_letters"
    __table_args__ = (
        CheckConstraint(_KINDS, name="ck_request_letters_kind"),
        Index("ix_request_letters_request_created", "request_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("records_requests.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    basis_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    copies_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The person (actor_id) said at created_at: the request asks for nothing else.
    asks_nothing_else: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The words of the request that the person read for it. Only for not_kept.
    request_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The received date behind the letter. Empty when its text does not use it.
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("request_piles.id", ondelete="SET NULL"), nullable=True
    )
    edited: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

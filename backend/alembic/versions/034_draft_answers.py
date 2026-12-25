"""Add the tables for draft answers: standard texts, pile wording and saved letters

Revision ID: 034_draft_answers
Revises: 033_request_pile_ai
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "034_draft_answers"
down_revision = "033_request_pile_ai"
branch_labels = None
depends_on = None

_KINDS = "kind IN ('copies', 'not_kept', 'question', 'acknowledgement')"


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def _now(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "request_answer_texts",
        sa.Column("kind", sa.String(20), primary_key=True),
        # Empty means the built-in text again. The row stays, so its version never goes back.
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        _user("updated_by"),
        _now("updated_at"),
        sa.CheckConstraint(_KINDS, name="ck_request_answer_texts_kind"),
        sa.CheckConstraint("version >= 1", name="ck_request_answer_texts_version"),
    )
    op.create_table(
        "request_pile_answers",
        sa.Column(
            "pile_id", UUID(as_uuid=True),
            sa.ForeignKey("request_piles.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        _user("written_by"),
        _now("written_at"),
        sa.CheckConstraint(
            "kind IN ('copies', 'not_kept', 'question')", name="ck_request_pile_answers_kind"
        ),
        sa.CheckConstraint("version >= 1", name="ck_request_pile_answers_version"),
    )
    op.create_table(
        "request_letters",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "request_id", UUID(as_uuid=True),
            sa.ForeignKey("records_requests.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("basis_sha256", sa.String(64), nullable=False),
        sa.Column("copies_sha256", sa.String(64), nullable=True),
        # The person said: the request asks for nothing else. Only for "we do not keep this".
        sa.Column("asks_nothing_else", sa.Boolean(), nullable=False, server_default="false"),
        # The words of the request that the person read for it.
        sa.Column("request_sha256", sa.String(64), nullable=True),
        # The received date behind the letter. Empty when its text does not use it.
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "pile_id", UUID(as_uuid=True),
            sa.ForeignKey("request_piles.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("edited", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("actor_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        _now("created_at"),
        sa.CheckConstraint(_KINDS, name="ck_request_letters_kind"),
    )
    op.create_index(
        "ix_request_letters_request_created", "request_letters", ["request_id", "created_at"]
    )

    # Which release copies an export or a package was made with. Old rows stay empty.
    op.add_column("request_artifacts", sa.Column("copies_sha256", sa.String(64), nullable=True))
    # The words of the request that the file holds. Old rows stay empty and count as before.
    op.add_column("request_artifacts", sa.Column("words_sha256", sa.String(64), nullable=True))
    # Who checked the received date, and when. The import row keeps the value of the import.
    op.add_column("records_requests", sa.Column(
        "received_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("records_requests", _user("received_checked_by"))


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS(SELECT 1 FROM request_letters) "
        "OR EXISTS(SELECT 1 FROM request_pile_answers) "
        "OR EXISTS(SELECT 1 FROM request_answer_texts WHERE body IS NOT NULL) "
        "OR EXISTS(SELECT 1 FROM records_requests WHERE received_checked_at IS NOT NULL)"
    )):
        raise RuntimeError("Saved answers exist; preserve them and repair forward.")
    op.drop_column("records_requests", "received_checked_by")
    op.drop_column("records_requests", "received_checked_at")
    op.drop_column("request_artifacts", "words_sha256")
    op.drop_column("request_artifacts", "copies_sha256")
    op.drop_table("request_letters")
    op.drop_table("request_pile_answers")
    op.drop_table("request_answer_texts")

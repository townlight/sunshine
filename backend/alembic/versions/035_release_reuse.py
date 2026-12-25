"""Add who may have a released copy, and copies that reuse a released file

Revision ID: 035_release_reuse
Revises: 034_draft_answers
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "035_release_reuse"
down_revision = "034_draft_answers"
branch_labels = None
depends_on = None

_COPIES = "request_release_copies"
# The name that PostgreSQL gave to the constraint of migration 024.
_ONE_PATH = "request_release_copies_stored_path_key"


def upgrade() -> None:
    # No row is made for an old copy. No row means: nobody said that others may have it.
    op.create_table(
        "release_copy_reuse",
        sa.Column("copy_id", UUID(as_uuid=True), sa.ForeignKey(f"{_COPIES}.id"), primary_key=True),
        sa.Column("audience", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("audience IN ('anyone', 'requester_only', 'withdrawn')",
                           name="ck_release_copy_reuse_audience"),
        sa.CheckConstraint("audience <> 'withdrawn' OR btrim(reason) <> ''",
                           name="ck_release_copy_reuse_reason"),
        sa.CheckConstraint("version >= 1", name="ck_release_copy_reuse_version"),
    )
    op.create_index("ix_release_copy_reuse_audience", "release_copy_reuse", ["audience"])

    # The first copy that this copy reuses. Never a copy of a copy.
    op.add_column(_COPIES, sa.Column(
        "reused_from_id", UUID(as_uuid=True), sa.ForeignKey(f"{_COPIES}.id"), nullable=True))
    op.create_index("ix_request_release_copies_reused_from_id", _COPIES, ["reused_from_id"])
    # A reused copy points to the same released file. Every other file still has one row.
    op.drop_constraint(_ONE_PATH, _COPIES, type_="unique")
    op.create_index("uq_request_release_copies_own_path", _COPIES, ["stored_path"], unique=True,
                    postgresql_where=sa.text("reused_from_id IS NULL"))
    op.create_index("uq_request_release_copies_reused_once", _COPIES,
                    ["request_id", "reused_from_id"], unique=True,
                    postgresql_where=sa.text("reused_from_id IS NOT NULL"))
    # For the list of answered requests.
    op.create_index("ix_records_requests_fulfilled_at", "records_requests", ["fulfilled_at"])


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS(SELECT 1 FROM release_copy_reuse) "
        f"OR EXISTS(SELECT 1 FROM {_COPIES} WHERE reused_from_id IS NOT NULL)"
    )):
        raise RuntimeError("Reuse of released copies exists; preserve them and repair forward.")
    op.drop_index("ix_records_requests_fulfilled_at", table_name="records_requests")
    op.drop_index("uq_request_release_copies_reused_once", table_name=_COPIES)
    op.drop_index("uq_request_release_copies_own_path", table_name=_COPIES)
    op.create_unique_constraint(_ONE_PATH, _COPIES, ["stored_path"])
    op.drop_index("ix_request_release_copies_reused_from_id", table_name=_COPIES)
    op.drop_column(_COPIES, "reused_from_id")
    op.drop_table("release_copy_reuse")

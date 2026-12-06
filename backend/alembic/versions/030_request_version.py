"""Add the optimistic-lock version counter to records_requests.

Revision ID: 030_request_version
Revises: 029_audit_checkpoints
"""

import sqlalchemy as sa

from alembic import op

revision = "030_request_version"
down_revision = "029_audit_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # server_default backfills every existing row with 1 in the same statement.
    op.add_column(
        "records_requests",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.execute("UPDATE records_requests SET version = 1 WHERE version IS NULL")


def downgrade() -> None:
    op.drop_column("records_requests", "version")

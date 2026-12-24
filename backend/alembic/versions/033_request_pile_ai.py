"""Add the tables for the local AI step of the repeat finder

Revision ID: 033_request_pile_ai
Revises: 032_request_pile
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "033_request_pile_ai"
down_revision = "032_request_pile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "request_pile_ai",
        sa.Column("id", sa.SmallInteger(), primary_key=True, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("phase", sa.String(20), nullable=False, server_default="off"),
        sa.Column("step", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("done", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("seconds_left", sa.Integer(), nullable=True),
        sa.Column("problem", sa.Text(), nullable=False, server_default=""),
        sa.Column("groups", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("signature", sa.Text(), nullable=False, server_default=""),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker", sa.String(32), nullable=True),
        sa.Column(
            "changed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_request_pile_ai_one_row"),
        sa.CheckConstraint(
            "phase IN ('off', 'waiting', 'downloading', 'comparing', 'ready', 'problem')",
            name="ck_request_pile_ai_phase",
        ),
    )
    op.create_table(
        "request_pile_ai_answers",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("answer", sa.String(20), nullable=False, server_default=""),
        sa.Column("vector", Vector(1024), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("request_pile_ai_answers")
    op.drop_table("request_pile_ai")

"""Add signed audit checkpoint storage.

Revision ID: 029_audit_checkpoints
Revises: 028_document_file_size_bigint
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "029_audit_checkpoints"
down_revision = "028_document_file_size_bigint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("entry_count", sa.Integer(), nullable=False),
        sa.Column("head_hash", sa.String(length=64), nullable=False),
        sa.Column("key_id", sa.String(length=16), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_index(
        "ix_audit_checkpoints_created_at", "audit_checkpoints", ["created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_audit_checkpoints_created_at", table_name="audit_checkpoints")
    op.drop_table("audit_checkpoints")
